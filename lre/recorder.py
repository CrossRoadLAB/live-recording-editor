"""Registrazione multitraccia: rilevamento schede audio / mixer USB e scrittura delle tracce su disco.

Usa PortAudio (sounddevice). Su Windows, con SD_ENABLE_ASIO impostata prima dell'import (vedi main.py),
compaiono anche i driver ASIO: quelli nativi del mixer/scheda oppure ASIO4ALL.

Architettura:
- un solo InputStream con tutti gli ingressi aperti (meter su ogni canale anche quando non si registra);
- il callback audio fa solo il minimo: picchi per i meter e copia del blocco in una coda;
- un thread di scrittura svuota la coda nei file (uno per canale, o uno per coppia stereo);
- ogni 5 secondi le intestazioni dei file vengono aggiornate: se il PC si spegne la registrazione resta leggibile.
"""

from __future__ import annotations

import datetime
import os
import queue
import re
import shutil
import threading
import time
from dataclasses import dataclass, field

import numpy as np
import soundfile as sf

from . import wavfix

try:
    import sounddevice as sd
    SD_ERROR = None
except Exception as e:      # PortAudio mancante
    sd = None
    SD_ERROR = str(e)

RATES = [44100, 48000, 88200, 96000]
BITS = {"16 bit": "PCM_16", "24 bit": "PCM_24", "32 bit float": "FLOAT"}
FORMATS = ["WAV", "FLAC"]
FLUSH_EVERY = 5.0

# marca/modello di mixer o scheda multitraccia: espressioni cercate come parole intere nel nome pulito
# (prima era una ricerca di sottostringhe: "System32" faceva diventare "Midas M32" una cuffia Bluetooth)
KNOWN = [
    (r"ui ?24", "Soundcraft Ui24R"), (r"signature", "Soundcraft Signature MTK"), (r"soundcraft", "Soundcraft"),
    (r"x-?usb", "Behringer X32 / X-USB"), (r"x32", "Behringer X32"), (r"x-?live", "Behringer X-Live"),
    (r"xr ?18", "Behringer XR18"), (r"xr ?16", "Behringer XR16"), (r"xr ?12", "Behringer XR12"),
    (r"wing", "Behringer WING"), (r"behringer", "Behringer"),
    (r"m32[rc]?", "Midas M32"), (r"mr ?18", "Midas MR18"), (r"midas", "Midas"),
    (r"dm3", "Yamaha DM3"), (r"tf[135]?", "Yamaha TF"), (r"yamaha", "Yamaha"), (r"steinberg", "Steinberg"),
    (r"qu-? ?\d+", "Allen & Heath Qu"), (r"sq(-? ?\d+)?", "Allen & Heath SQ"), (r"cq-? ?\d+", "Allen & Heath CQ"),
    (r"dlive", "Allen & Heath dLive"), (r"avantis", "Allen & Heath Avantis"), (r"allen", "Allen & Heath"),
    (r"studiolive", "PreSonus StudioLive"), (r"presonus", "PreSonus"),
    (r"dl ?32", "Mackie DL32"), (r"dl ?16", "Mackie DL16"), (r"mackie", "Mackie"), (r"tascam", "TASCAM"),
    (r"l-?(8|12|20)r?", "Zoom LiveTrak"), (r"l12next", "Zoom LiveTrak"), (r"zoom", "Zoom"),
    (r"focusrite", "Focusrite"), (r"scarlett", "Focusrite Scarlett"), (r"clarett", "Focusrite Clarett"),
    (r"motu", "MOTU"), (r"rme", "RME"), (r"fireface", "RME Fireface"), (r"digiface", "RME Digiface"),
    (r"audient", "Audient"), (r"universal audio", "Universal Audio"), (r"apollo", "UA Apollo"),
    (r"dante", "Dante Virtual Soundcard"),
]
_KNOWN_RE = [(re.compile(r"(?<![a-z0-9])" + k + r"(?![a-z0-9])"), label) for k, label in KNOWN]


def brand(name: str) -> str:
    n = clean_name(name).lower()
    for rx, label in _KNOWN_RE:
        if rx.search(n):
            return label
    return ""


def channel_layout(dev: dict | None) -> list[tuple[str, str]] | None:
    """Nomi dei canali USB per i mixer che non mandano solo gli ingressi. Restituisce (etichetta, tipo)
    per ogni canale, tipo "main", "aux" o "in"; None se i canali sono semplicemente 1..N.

    Soundcraft Ui24R: sui 32 canali USB i primi 10 sono Main L/R e Aux 1-8 (mix gia' processati dal DSP,
    in ritardo di qualche ms rispetto agli ingressi), gli ingressi 1-22 sono sui canali 11-32.
    Il driver Soundcraft non dice il modello: 32 ingressi con driver Soundcraft = Ui24R."""
    if not dev:
        return None
    b = (dev.get("brand") or brand(dev.get("name", ""))).lower()
    if "soundcraft" in b and "signature" not in b and int(dev.get("channels", 0)) == 32:
        return ([("MAIN L", "main"), ("MAIN R", "main")] + [(f"AUX {i}", "aux") for i in range(1, 9)]
                + [(f"IN {i:02d}", "in") for i in range(1, 23)])
    return None


def clean_name(name: str) -> str:
    """Nomi Windows WDM-KS come "Cuffia (@System32\\drivers\\bthhfenum.sys,#2;%1 Hands-Free%0\\r\\n;(LOSC BT))"
    -> "Cuffia (Hands-Free LOSC BT)". Toglie anche a capo e spazi doppi."""
    n = name.replace("\r", " ").replace("\n", " ")
    m = re.match(r"^(.*?)\s*\(@[^;]*;(.*)$", n)
    if m:
        head, tail = m.group(1).strip(), m.group(2).strip()
        if tail.endswith(")"):
            tail = tail[:-1]                      # parentesi che racchiudeva tutto "(@...)"
        parts = []
        for tok in tail.split(";"):
            tok = re.sub(r"%\d", "", tok).strip().strip("()").strip()
            if tok and tok not in parts:
                parts.append(tok)
        n = f"{head} ({' '.join(parts)})" if parts else head
    return re.sub(r"\s+", " ", n).strip()


def available() -> bool:
    return sd is not None


def rescan():
    """Rilegge i dispositivi (dopo aver collegato/acceso un mixer)."""
    if sd is None:
        return
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def host_apis() -> list[str]:
    if sd is None:
        return []
    return [h["name"] for h in sd.query_hostapis()]


# Driver che prendono la scheda in modo ESCLUSIVO: mentre l'app li tiene aperti Windows non puo' usare
# quella scheda (es. l'uscita cuffie del Realtek resta muta e Windows passa agli altoparlanti).
# WDM-KS non serve mai (WASAPI vede gli stessi dispositivi in modo condiviso) e non viene mostrato.
HIDDEN_APIS = {"Windows WDM-KS"}
# ASIO "generici" che avvolgono la scheda di Windows: utili solo se non c'e' altro, mai scelti da soli
GENERIC_ASIO = re.compile(r"asio4all|realtek|flexasio|generic low latency|koordasio|asio2wasapi|fl studio asio", re.I)
SHARED_APIS = {"Windows WASAPI", "MME", "Windows DirectSound", "Core Audio", "ALSA", "JACK Audio Connection Kit"}


def is_exclusive(d: dict) -> bool:
    """True se aprire il dispositivo puo' togliere l'audio a Windows (ASIO generico)."""
    return d["api"] == "ASIO" and bool(GENERIC_ASIO.search(d["name"]))


def input_devices() -> list[dict]:
    """Dispositivi con ingressi, i piu' adatti alla multitraccia per primi."""
    if sd is None:
        return []
    apis = sd.query_hostapis()
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] <= 0:
            continue
        api = apis[d["hostapi"]]["name"]
        if api in HIDDEN_APIS:
            continue
        out.append({
            "index": i, "name": clean_name(d["name"]), "raw_name": d["name"], "api": api, "channels": int(d["max_input_channels"]),
            "default_sr": int(d["default_samplerate"]), "brand": brand(d["name"]),
            "default": i == _default_input(),
        })
    _fix_truncated(out, [clean_name(d["name"]) for d in sd.query_devices()])
    order = {"ASIO": 0, "Windows WASAPI": 1, "Windows WDM-KS": 2, "Core Audio": 0, "JACK Audio Connection Kit": 0,
             "ALSA": 1, "Windows DirectSound": 3, "MME": 4}
    out.sort(key=lambda d: (order.get(d["api"], 5), -d["channels"], d["name"]))
    return out


def _default_input() -> int:
    try:
        return int(sd.default.device[0])
    except Exception:
        return -1


def supported_rates(device: int, channels: int) -> list[int]:
    if sd is None:
        return []
    ok = []
    for r in RATES:
        try:
            sd.check_input_settings(device=device, channels=channels, samplerate=r, dtype="float32")
            ok.append(r)
        except Exception:
            pass
    return ok


# ---------------------------------------------------------------------- registro dispositivi
LOG_JSON = "dispositivi.json"
LOG_TXT = "dispositivi.txt"
_log_lock = threading.Lock()


def _system_info() -> str:
    import platform
    pa = ""
    if sd is not None:
        try:
            pa = sd.get_portaudio_version()[1]
        except Exception:
            pa = "?"
    asio = ("si'" if os.environ.get("SD_ENABLE_ASIO") else "no") + (
        f" ({os.environ['LRE_ASIO_INFO']})" if os.environ.get("LRE_ASIO_INFO") else "")
    return f"{platform.system()} {platform.release()} ({platform.version()})  ·  {pa or 'PortAudio assente'}  ·  ASIO: {asio}"


def log_devices(folder: str, devices: list[dict] | None = None, detail: dict | None = None, error: str | None = None):
    """Registro automatico di tutti i dispositivi audio visti (dispositivi.txt + .json nella cartella delle
    registrazioni). Si aggiorna da solo a ogni rilevamento: niente da premere. Non fa mai fallire l'app.
    detail = {"device": dict, "rates": [...], "error": str|None} per il dispositivo selezionato."""
    try:
        import json
        from . import __version__
        with _log_lock:
            os.makedirs(folder, exist_ok=True)
            jp = os.path.join(folder, LOG_JSON)
            try:
                with open(jp, encoding="utf-8") as f:
                    db = json.load(f)
            except (OSError, ValueError):
                db = {}
            devs = db.setdefault("devices", {})
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            db["app"] = f"Live Recording Editor {__version__}"
            db["system"] = _system_info()
            db["updated"] = now
            if error:
                db["last_error"] = f"{now}  {error}"
            for d in devices or []:
                key = f"{d['api']} | {d['name']}"
                e = devs.setdefault(key, {"first_seen": now, "count": 0})
                e.update(api=d["api"], name=d["name"], inputs=d["channels"], default_sr=d["default_sr"],
                         brand=d.get("brand", ""), last_seen=now)
                e["count"] = e.get("count", 0) + 1
            if detail and detail.get("device"):
                d = detail["device"]
                e = devs.setdefault(f"{d['api']} | {d['name']}", {"first_seen": now, "count": 1,
                                                                  "api": d["api"], "name": d["name"]})
                if detail.get("rates"):
                    e["rates"] = list(detail["rates"])
                if detail.get("error"):
                    e["last_error"] = f"{now}  {detail['error']}"
                elif "error" in detail:
                    e["opened_ok"] = now
            with open(jp + ".tmp", "w", encoding="utf-8") as f:
                json.dump(db, f, ensure_ascii=False, indent=1)
            os.replace(jp + ".tmp", jp)
            lines = [f"{db['app']} - dispositivi audio rilevati (file aggiornato automaticamente)",
                     f"Sistema: {db['system']}", f"Aggiornato: {db['updated']}"]
            if db.get("last_error"):
                lines.append(f"Ultimo errore: {db['last_error']}")
            lines.append("")
            for key in sorted(devs, key=lambda k: (devs[k].get("api", ""), devs[k].get("name", ""))):
                e = devs[key]
                mark = f"  * {e['brand']}" if e.get("brand") else ""
                lines.append(f"[{e.get('api', '?')}] {e.get('name', '?')}{mark}")
                info = f"   ingressi {e.get('inputs', '?')}  ·  predefinita {e.get('default_sr', '?')} Hz"
                if e.get("rates"):
                    info += "  ·  supportate " + ", ".join(str(r) for r in e["rates"])
                lines.append(info)
                lines.append(f"   visto {e.get('count', 1)} volte, dal {e.get('first_seen', '?')} al "
                             f"{e.get('last_seen', '?')}" + (f"  ·  aperto ok {e['opened_ok']}" if e.get("opened_ok") else ""))
                if e.get("last_error"):
                    lines.append(f"   ultimo errore: {e['last_error']}")
            with open(os.path.join(folder, LOG_TXT), "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
    except Exception:
        pass


MME_MAXLEN = 31     # Windows MME tronca i nomi dei dispositivi a 31 caratteri


def _fix_truncated(devices: list[dict], all_names: list[str]):
    """I nomi MME arrivano tagliati ("Gruppo microfoni (Realtek(R) Au"): si prende il nome completo
    dello stesso dispositivo visto da un altro driver (WASAPI, DirectSound, WDM-KS). Se non c'e', si
    chiude la parentesi lasciata aperta e si aggiunge "…"."""
    for d in devices:
        n = d["name"]
        if d["api"] != "MME" or len(n) != MME_MAXLEN:
            continue
        longer = sorted({a for a in all_names if a.startswith(n) and len(a) > len(n)}, key=len)
        if longer:
            d["name"] = longer[0]
        else:
            d["name"] = n.rstrip() + "…" + (")" * max(0, n.count("(") - n.count(")")))
        d["brand"] = brand(d["name"])


def safe(s: str) -> str:
    s = re.sub(r"[^\w\s.\-]", "", s, flags=re.UNICODE).strip()
    return re.sub(r"\s+", " ", s) or "CH"


@dataclass
class ChannelCfg:
    index: int                    # ingresso della scheda (0 = primo)
    name: str = ""
    tag: str = "other"
    armed: bool = False
    stereo: bool = False          # coppia con l'ingresso successivo (un file stereo)


@dataclass
class TakeResult:
    folder: str
    files: list = field(default_factory=list)       # (percorso, nome, tag, canali)
    seconds: float = 0.0
    overflows: int = 0
    clipped: list = field(default_factory=list)     # per file: la spia CLIP si e' accesa durante la ripresa
    cols: list = field(default_factory=list)        # ingressi di ogni file (per poter riprendere)
    sr: int = 0
    subtype: str = ""
    fmt: str = "WAV"
    device: str = ""                                # impostato dalla schermata REC


WAVE_RATE = 20          # colonne di forma d'onda al secondo (una ogni 50 ms)


class WaveHistory:
    """Picchi per canale a passo fisso, accumulati man mano che l'audio viene scritto.
    2 ore x 32 canali = ~18 MB. Scritto da un solo thread, letto dalla GUI senza lock
    (l'array viene sostituito prima di aggiornare il contatore)."""

    def __init__(self, channels: int, sr: int):
        self.channels = channels
        self.hop = max(1, int(sr // WAVE_RATE))
        self.data = np.zeros((1200, channels), dtype=np.float32)
        self.n = 0
        self.clip_from = 0          # AZZERA CLIP: i segni rossi prima di questo punto non si mostrano piu'
        self._acc = np.zeros(channels, dtype=np.float32)
        self._acc_n = 0

    def add(self, block: np.ndarray):
        L = len(block)
        pos = 0
        while pos < L:
            take = min(self.hop - self._acc_n, L - pos)
            np.maximum(self._acc, np.abs(block[pos:pos + take]).max(axis=0), out=self._acc)
            self._acc_n += take
            pos += take
            if self._acc_n >= self.hop:
                if self.n >= len(self.data):
                    grown = np.zeros((len(self.data) * 2, self.channels), dtype=np.float32)
                    grown[:self.n] = self.data[:self.n]
                    self.data = grown
                self.data[self.n] = self._acc
                self.n += 1
                self._acc[:] = 0
                self._acc_n = 0

    def view(self) -> np.ndarray:
        n = self.n
        return self.data[:n]


class Recorder:
    def __init__(self):
        self.stream = None
        self.device = None
        self.channels = 0
        self.sr = 48000
        self.peaks = np.zeros(0, dtype=np.float32)       # picchi dall'ultima lettura dei meter
        self.clips = np.zeros(0, dtype=bool)
        self.recording = False
        self.frames = 0
        self.overflows = 0
        self.error = SD_ERROR
        self.labels: list[str] | None = None             # nomi dei canali del dispositivo (es. Ui24R)
        self._q: queue.Queue = queue.Queue()
        self._writer = None
        self._files = []
        self._lock = threading.Lock()
        self.stream_factory = None                       # per i test (ingresso simulato)
        self.take: TakeResult | None = None
        self.started_at = 0.0
        self.wave: WaveHistory | None = None             # forma d'onda della registrazione in corso / ultima
        self.take_clips = np.zeros(0, dtype=bool)
        self._plan_cols = []
        self.offset = 0                                  # campioni gia' scritti prima di uno STOP (ripresa)
        self._queued = 0                                 # campioni in coda non ancora scritti
        self.error = None                                # errore che ha fermato la registrazione

    # ------------------------------------------------------------------ ingresso
    @property
    def running(self) -> bool:
        return self.stream is not None

    def open(self, device: int, channels: int, sr: int):
        """Apre l'ingresso (monitor dei livelli). Tutti i canali, cosi' i meter funzionano sempre."""
        self.close()
        self.device, self.channels, self.sr = device, channels, sr
        self.peaks = np.zeros(channels, dtype=np.float32)
        self.clips = np.zeros(channels, dtype=bool)
        self.overflows = 0
        if self.wave is not None and self.wave.channels != channels:
            self.wave = None
        if self.stream_factory is not None:
            self.stream = self.stream_factory(channels, sr, self._callback)
        else:
            if sd is None:
                raise RuntimeError(SD_ERROR or "PortAudio non disponibile")
            self.stream = sd.InputStream(device=device, channels=channels, samplerate=sr, dtype="float32",
                                         blocksize=0, latency="high", callback=self._callback)
        self.stream.start()

    def close(self):
        if self.recording:
            self.stop()
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def _callback(self, indata, frames, time_info, status):
        # SOLO operazioni veloci: questo gira nel thread audio
        if status and getattr(status, "input_overflow", False):
            self.overflows += 1
        pk = np.abs(indata).max(axis=0)
        np.maximum(self.peaks, pk, out=self.peaks)
        self.clips |= pk >= 0.999
        if self.recording:
            self.take_clips |= pk >= 0.999            # non si azzera con AZZERA CLIP: serve a ELIMINA CLIP
            if self._queued > MAX_BACKLOG_S * self.sr:
                # il disco (o il PC) non sta al passo da troppo tempo: si ferma qui, i file restano validi
                self.error = "backlog"
                self.recording = False
                return
            self._queued += frames
            self._q.put(indata.copy())

    def read_peaks(self) -> np.ndarray:
        p = self.peaks.copy()
        self.peaks[:] = 0
        return p

    def reset_clips(self):
        self.clips[:] = False

    # ------------------------------------------------------------------ registrazione
    def default_name(self, col: int) -> str:
        """Nome di un canale senza nome: quello del dispositivo (es. "MAIN L", "IN 03") o "CH NN"."""
        if self.labels and col < len(self.labels):
            return self.labels[col]
        return f"CH {col + 1:02d}"

    @staticmethod
    def plan(cfg: list[ChannelCfg]) -> list[tuple[list[int], str, str]]:
        """File da scrivere: (ingressi, nome, tag). Ogni ingresso armato e' un file mono a se'
        (una tastiera con uscite L/R diventa due tracce separate)."""
        return [([c.index], c.name, c.tag) for c in cfg if c.armed]

    def bytes_per_second(self, cfg: list[ChannelCfg], subtype: str) -> float:
        n = sum(len(cols) for cols, _n, _t in self.plan(cfg))
        size = {"PCM_16": 2, "PCM_24": 3, "FLOAT": 4}.get(subtype, 3)
        return self.sr * n * size

    def can_resume(self, take: TakeResult | None, cfg: list[ChannelCfg], subtype: str, fmt: str) -> bool:
        """STOP e poi REC continua gli stessi file se nulla e' cambiato (ingressi armati, qualita', formato).
        Solo WAV: il FLAC non si puo' riaprire per aggiungere audio."""
        if take is None or not take.files or fmt != "WAV" or take.fmt != "WAV":
            return False
        if take.sr != self.sr or (take.subtype != subtype and take.subtype != "FLOAT"):
            return False                  # dopo ELIMINA CLIP i file sono float: si puo' continuare a scriverci
        if [cols for cols, _n, _t in self.plan(cfg)] != take.cols:
            return False
        for p, *_r in take.files:
            if not os.path.exists(p):
                return False
            try:
                with open(p, "rb") as fh:
                    riff = fh.read(4) == b"RIFF"
                if riff and os.path.getsize(p) > WAV_SAFE_BYTES:
                    return False                 # WAV classico vicino ai 4 GB: si continua in file nuovi
            except OSError:
                return False
        return True

    def start(self, cfg: list[ChannelCfg], folder: str, session: str, subtype: str, fmt: str = "WAV",
              resume: TakeResult | None = None) -> TakeResult:
        if not self.running:
            raise RuntimeError("Ingresso non aperto")
        plan = self.plan(cfg)
        if not plan:
            raise RuntimeError("Nessun canale armato")
        if resume is not None and self.can_resume(resume, cfg, subtype, fmt):
            return self._resume(resume)
        out_dir = os.path.join(folder, safe(session))
        os.makedirs(out_dir, exist_ok=True)
        ext = ".flac" if fmt == "FLAC" else ".wav"
        if fmt == "FLAC" and subtype == "FLOAT":
            subtype = "PCM_24"                              # FLAC non supporta il virgola mobile
        self._files = []
        self.take = TakeResult(folder=out_dir)
        used = set()
        for n, (cols, name, tag) in enumerate(plan, 1):
            base = f"{n:02d} {safe(name or self.default_name(cols[0]))}"
            while base.lower() in used:
                base += "_"
            used.add(base.lower())
            path = os.path.join(out_dir, base + ext)
            if os.path.exists(path):                        # mai sovrascrivere una registrazione
                stamp = datetime.datetime.now().strftime("%H%M%S")
                path = os.path.join(out_dir, f"{base} {stamp}{ext}")
            f = open_for_writing(path, self.sr, len(cols), subtype, fmt)
            self._files.append((cols, f))
            self.take.files.append((path, name or self.default_name(cols[0]), tag, len(cols)))
        self.take.cols = [cols for cols, _n, _t in plan]
        self.take.sr, self.take.subtype, self.take.fmt = self.sr, subtype, fmt
        self.offset = 0
        self._q = queue.Queue()
        self._queued = 0
        self.error = None
        self.frames = 0
        self.overflows = 0
        self.reset_clips()
        self.take_clips = np.zeros(self.channels, dtype=bool)
        self.wave = WaveHistory(self.channels, self.sr)
        self._writer = threading.Thread(target=self._write_loop, daemon=True, name="lre-rec-writer")
        self._writer.start()
        self.started_at = time.monotonic()
        self.recording = True
        return self.take

    def _resume(self, take: TakeResult) -> TakeResult:
        """Riapre i file della ripresa precedente e continua a scrivere dalla fine: tempo, forma d'onda e
        file proseguono da dove si era premuto STOP."""
        self._files = []
        frames = None
        for cols, (path, *_r) in zip(take.cols, take.files):
            f = sf.SoundFile(path, "r+")
            f.seek(0, sf.SEEK_END)
            frames = f.frames if frames is None else min(frames, f.frames)
            self._files.append((cols, f))
        self.take = take
        self.offset = frames or 0
        self._q = queue.Queue()
        self._queued = 0
        self.error = None
        self.frames = 0
        self.overflows = take.overflows
        self.reset_clips()
        if len(self.take_clips) != self.channels:
            self.take_clips = np.zeros(self.channels, dtype=bool)
        if self.wave is None or self.wave.channels != self.channels:
            self.wave = WaveHistory(self.channels, self.sr)
        self._writer = threading.Thread(target=self._write_loop, daemon=True, name="lre-rec-writer")
        self._writer.start()
        self.started_at = time.monotonic()
        self.recording = True
        return self.take

    def _log(self, text: str):
        try:
            if self.take is not None:
                with open(os.path.join(self.take.folder, "registrazione.log"), "a", encoding="utf-8") as f:
                    f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
        except Exception:
            pass

    def _write_loop(self):
        """Scrive su disco a pezzi di ~mezzo secondo: con i driver ASIO arrivano centinaia di blocchi piccoli al
        secondo, e scriverli uno per uno su 20-30 file consumava troppa CPU (in qualche ora l'audio in attesa
        cresceva fino a bloccare il PC)."""
        last_flush = last_log = time.monotonic()
        self._log(f"REC  {len(self._files)} file, {self.channels} ingressi, {self.sr} Hz, da {self.offset} campioni")
        stop = False
        while not stop:
            try:
                first = self._q.get(timeout=0.5)
            except queue.Empty:
                first = None
            if first is None and not self.recording and self._q.empty():
                break
            blocks = []
            if first is _STOP:
                stop = True
            elif first is not None:
                blocks.append(first)
            # raccoglie tutto quello che e' gia' in coda (fino a ~BATCH_S secondi)
            n = sum(len(b) for b in blocks)
            while n < BATCH_S * self.sr:
                try:
                    b = self._q.get_nowait()
                except queue.Empty:
                    break
                if b is _STOP:
                    stop = True
                    continue
                blocks.append(b)
                n += len(b)
            if stop:                                    # dopo lo STOP si scrive tutto quello che resta
                while True:
                    try:
                        b = self._q.get_nowait()
                    except queue.Empty:
                        break
                    if b is not _STOP:
                        blocks.append(b)
            if blocks:
                chunk = blocks[0] if len(blocks) == 1 else np.concatenate(blocks)
                try:
                    for cols, f in self._files:
                        f.write(chunk[:, cols] if len(cols) > 1 else chunk[:, cols[0]])
                except Exception as e:                  # disco pieno, rimosso, file troppo grande...
                    self.error = f"{type(e).__name__}: {e}"
                    self.recording = False
                    self._log(f"ERRORE di scrittura: {self.error}")
                    break
                self.frames += len(chunk)
                self._queued = max(0, self._queued - len(chunk))
                try:
                    self.wave.add(chunk)                # dopo la scrittura: il disco ha la precedenza
                except Exception:
                    pass
            now = time.monotonic()
            if now - last_log > LOG_EVERY:
                self._log(f"{self.elapsed / 60:7.1f} min  in attesa {self.backlog_seconds:5.1f} s  "
                          f"interruzioni {self.overflows}  memoria {process_memory_mb():.0f} MB")
                last_log = now
            if now - last_flush > FLUSH_EVERY:
                for _c, f in self._files:
                    try:
                        f.flush()                           # aggiorna l'intestazione: file leggibile anche dopo un crash
                    except Exception:
                        pass
                last_flush = time.monotonic()

    def stop(self) -> TakeResult | None:
        """Ferma e chiude i file. Funziona anche se la registrazione si e' gia' fermata da sola per un errore."""
        if not self.recording and not self._files:
            return None
        self.recording = False
        self._q.put(_STOP)
        if self._writer is not None:
            self._writer.join(timeout=60)
            self._writer = None
        self._log("STOP  " + (f"fermata da errore: {self.error}" if self.error else "normale") +
                  f"  durata {self.elapsed / 60:.1f} min  interruzioni {self.overflows}")
        self._plan_cols = list(self._files)
        for _c, f in self._files:
            try:
                f.close()
            except Exception:
                pass
            # intestazione WAV classica: senza, molti programmi audio non aprono il file
            try:
                if f.name.lower().endswith(".wav"):
                    wavfix.fix_wav_header(f.name)
            except Exception as e:
                self._log(f"intestazione WAV non corretta per {os.path.basename(f.name)}: {e}")
        self._files = []
        take = self.take
        if take is not None:
            take.seconds = (self.offset + self.frames) / self.sr
            take.overflows = self.overflows
            take.clipped = [bool(self.take_clips[cols].any()) for cols, _f in self._plan_cols]
        return take

    @property
    def backlog_seconds(self) -> float:
        """Audio in attesa di essere scritto (se cresce, il disco non sta al passo)."""
        try:
            return self._queued / self.sr if self.sr else 0.0
        except Exception:
            return 0.0

    @property
    def elapsed(self) -> float:
        """Durata della ripresa, comprese le parti prima di uno STOP se si e' ripreso."""
        return (self.offset + self.frames) / self.sr if self.sr else 0.0


_STOP = object()
MAX_BACKLOG_S = 120.0      # audio in attesa oltre questo limite: si ferma in modo pulito invece di esaurire la RAM
BATCH_S = 0.5              # il thread di scrittura raccoglie i blocchi e scrive a pezzi di ~mezzo secondo
LOG_EVERY = 60.0           # una riga di stato al minuto in "registrazione.log" nella cartella della sessione
WAV_SAFE_BYTES = 3_900_000_000   # oltre ~4 GB un file WAV classico non si puo' piu' allungare


def process_memory_mb() -> float:
    """Memoria usata dal programma (per il registro di registrazione). 0 se non disponibile."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),
                                                      ctypes.byref(c), c.cb)
            return c.WorkingSetSize / 1e6
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6
    except Exception:
        try:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e3 if os.name != "darwin" else 1e6)
        except Exception:
            return 0.0


def open_for_writing(path: str, sr: int, channels: int, subtype: str, fmt: str) -> sf.SoundFile:
    """WAV: scritto come RF64 con "downgrade" automatico, cosi' una registrazione oltre i 4 GB diventa RF64
    invece di rompersi (il WAV classico si ferma a 4 GB). Allo STOP wavfix riscrive l'intestazione in
    forma classica, che tutti i programmi audio aprono."""
    if fmt == "WAV":
        try:
            f = sf.SoundFile(path, "w", sr, channels, subtype=subtype, format="RF64")
            sf._snd.sf_command(f._file, 0x1210, sf._ffi.NULL, 1)     # SFC_RF64_AUTO_DOWNGRADE
            return f
        except Exception:
            pass
    return sf.SoundFile(path, "w", sr, channels, subtype=subtype, format=fmt)


def free_space(path: str) -> int:
    p = path
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p or ".").free
    except OSError:
        return 0


def default_folder() -> str:
    home = os.path.expanduser("~")
    for sub in ("Music", "Musica", "Documents", "Documenti"):
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            return os.path.join(p, "Live Recording Editor")
    return os.path.join(home, "Live Recording Editor")


def default_session() -> str:
    return "Live " + datetime.datetime.now().strftime("%Y-%m-%d %H%M")


class FakeInput:
    """Ingresso simulato per i test: N canali con toni e colpi diversi, a blocchi di 1024 campioni."""

    def __init__(self, channels, sr, callback):
        self.ch, self.sr, self.cb = channels, sr, callback
        self.t = 0
        self._run = False
        self._th = None

    def start(self):
        self._run = True
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()

    def _loop(self):
        n = 1024
        while self._run:
            t = (self.t + np.arange(n)) / self.sr
            data = np.stack([0.3 * np.sin(2 * np.pi * (110 * (c + 1)) * t) * self._env(c, t)
                             for c in range(self.ch)], axis=1).astype(np.float32)
            self.cb(data, n, None, None)
            self.t += n
            time.sleep(n / self.sr / 4)                     # 4x tempo reale: test piu' veloci

    @staticmethod
    def _env(c, t):
        """Inviluppi diversi per canale: colpi (batteria), frasi (voce/chitarre), livello lento."""
        kind = c % 3
        if kind == 0:
            rate = 2.0 + (c % 2)
            return np.exp(-((t * rate) % 1.0) * 8) * 3.0
        if kind == 1:
            return (0.5 + 0.5 * np.sin(2 * np.pi * 0.5 * t + c)) * ((t + c) % 9 < 6)
        return 0.15 + 0.85 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.03 * (c + 1) * t))

    def stop(self):
        self._run = False
        if self._th:
            self._th.join()

    def close(self):
        pass
