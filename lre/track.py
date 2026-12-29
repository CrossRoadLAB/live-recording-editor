"""Modello Traccia e Progetto (salvataggio/caricamento JSON)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field

import numpy as np
import soundfile as sf

from . import dsp
from .edl import SILENCE, Edl
from .stream import OverviewBuilder
from .templates import TEMPLATES, guess_tag, template_pan
from .i18n import _

CACHE_DIR = os.path.join(tempfile.gettempdir(), "live_recording_editor_cache")
READ_CHUNK = 1 << 18
PEAK_BLOCK = 256           # risoluzione della forma d'onda in memoria (min/max ogni 256 campioni)
OVERVIEW_POINTS = 4000


class TimelineReader:
    """Legge l'audio della traccia come appare sulla timeline (tagli, silenzi, spostamenti)."""

    def __init__(self, track: "Track"):
        self.t = track
        self.f = track.open()
        self.fpos = 0

    def read(self, pos: int, n: int) -> np.ndarray:
        t = self.t
        out = np.zeros((n, t.channels), dtype=np.float32)
        for off, src, ln in t.edl.pieces(pos, n):
            if src == SILENCE:
                continue
            if src != self.fpos:
                self.f.seek(src)
            x = self.f.read(ln, dtype="float32", always_2d=True)
            out[off:off + len(x)] = x[:, :t.channels]
            self.fpos = src + len(x)
        return out

    def close(self):
        try:
            self.f.close()
        except Exception:
            pass


@dataclass
class TrackParams:
    name: str = ""
    tag: str = "other"
    gain_db: float = 0.0          # fader
    pan: float = 0.0              # -100..100
    width: float = 100.0          # solo tracce stereo
    mute: bool = False
    solo: bool = False
    norm_db: float = 0.0          # guadagno di normalizzazione
    normalized: bool = False
    template_eq: bool = True
    geq: list = field(default_factory=lambda: [0.0] * len(dsp.GEQ_FREQS))
    drive: float = 0.0
    comp_on: bool = False
    comp_thr: float = -18.0
    comp_ratio: float = 3.0
    comp_att: float = 10.0
    comp_rel: float = 120.0
    comp_makeup: float = 0.0
    polarity: bool = False        # polarita' invertita (Ø)


class Track:
    """Una traccia audio su disco + parametri di mix. L'audio viene letto in streaming."""

    def __init__(self, path: str, project_sr: int | None, params: TrackParams | None = None,
                 source_path: str | None = None):
        self.uid = uuid.uuid4().hex[:8]
        self.path = os.path.abspath(path)                # file originale
        self.source_path = source_path or self.path      # file effettivamente letto (eventuale cache)
        info = sf.info(self.source_path)
        self.sr = info.samplerate
        self.channels = min(info.channels, 2)
        self.frames = info.frames
        self.p = params or TrackParams(name=os.path.splitext(os.path.basename(path))[0])
        self.analysis: dict | None = None
        self.comp_recommended: bool = False
        self.comp_reason: str = ""
        self.overview: np.ndarray | None = None     # (OVERVIEW_POINTS, 2) min/max
        self.comp_curve: np.ndarray | None = None    # riduzione dB per blocco COMP_HOP
        self.comp_curve_key: tuple | None = None
        self.comp_lin: np.ndarray | None = None      # stessa curva in guadagno lineare
        self.sos = dsp.build_sos(self.p.tag, self.p.template_eq, self.p.geq, self.sr)
        self.sos_mask = dsp.active_mask(self.sos)
        self.lock = threading.Lock()
        self.edl = Edl(self.frames)                  # montaggio non distruttivo
        self.peaks: np.ndarray | None = None         # min/max della sorgente ogni PEAK_BLOCK campioni
        self.tl_peaks: np.ndarray | None = None      # gli stessi, rimappati sulla timeline
        self._tl_version = None

    # ------------------------------------------------------------------ factory
    @classmethod
    def load(cls, path: str, project_sr: int | None, params: TrackParams | None = None,
             progress=None, analyze: bool = False, cancel=None, on_progress=None, edl=None,
             cuts=None) -> "Track":
        if path.lower().endswith(".wav"):
            # registrazioni delle versioni precedenti (o interrotte da un crash): intestazione classica,
            # cosi' il file si apre anche negli altri programmi. Tocca solo i primi byte del file.
            try:
                from . import wavfix
                if wavfix.needs_fix(path):
                    wavfix.fix_wav_header(path)
            except OSError:
                pass
        info = sf.info(path)
        source = path
        if project_sr and info.samplerate != project_sr:
            source = convert_to_cache(path, project_sr, progress)
        t = cls(path, project_sr, params, source)
        if params is None:
            tag = guess_tag(os.path.basename(path))
            if tag == "oh_l" and t.channels == 2:
                tag = "oh_st"
            t.p.tag = tag
            t.p.pan = template_pan(tag)
            t.p.width = TEMPLATES[tag].get("width", 100)
            t.p.drive = TEMPLATES[tag].get("drive", 0.0)
            t.rebuild_eq()
        if analyze:
            # una sola lettura: forma d'onda + analisi completa
            from .analyzer import analyze_track, recommend_compressor
            ov = OverviewBuilder(t.frames, bucket=PEAK_BLOCK)
            t.analysis = analyze_track(t, cancel, overview=ov, progress=on_progress)
            t.peaks = ov.result()
            if t.analysis:
                t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, t.analysis)
        else:
            t.compute_peaks()
        if edl is not None:
            t.edl = Edl(segments=edl, cuts=cuts)
        t.refresh_overview()
        return t

    def clone_as(self, tag: str) -> "Track":
        p = TrackParams(**{k: (list(v) if isinstance(v, list) else v) for k, v in asdict(self.p).items()})
        p.tag = tag
        p.name = self.p.name + " DRV"
        p.pan = template_pan(tag)
        p.drive = TEMPLATES[tag].get("drive", 0.0)
        p.comp_on = False
        p.solo = False
        t = Track(self.path, None, p, self.source_path)
        t.peaks = self.peaks
        t.edl = self.edl.copy()
        t.refresh_overview()
        t.analysis = self.analysis
        t.rebuild_eq()
        return t

    # ------------------------------------------------------------------ helpers
    @property
    def length(self) -> int:
        """Lunghezza sulla timeline (dopo i tagli), in campioni."""
        return self.edl.length

    @property
    def duration(self) -> float:
        return self.length / self.sr

    def open(self) -> sf.SoundFile:
        return sf.SoundFile(self.source_path, "r")

    def rebuild_eq(self):
        sos = dsp.build_sos(self.p.tag, self.p.template_eq, self.p.geq, self.sr)
        self.sos_mask = dsp.active_mask(sos)
        self.sos = sos

    def comp_key(self) -> tuple:
        p = self.p
        return (round(p.norm_db, 2), round(p.drive, 2), round(p.comp_thr, 2), round(p.comp_ratio, 2),
                round(p.comp_att, 1), round(p.comp_rel, 1), self.edl.version, self._detector_hpf())

    def _detector_hpf(self) -> float:
        """Prima EQ, poi compressore: il compressore 'sente' il segnale gia' ripulito dal filtro passa-alto
        della scheda (rimbombi e basse inutili non lo fanno lavorare a vuoto)."""
        if not self.p.template_eq:
            return 0.0
        for op in TEMPLATES.get(self.p.tag, TEMPLATES["other"])["eq"]:
            if op[0] == "hpf":
                return float(op[1])
        return 0.0

    def read_chunks(self, chunk: int = READ_CHUNK):
        """Audio della timeline a blocchi (con i tagli applicati)."""
        from .stream import wait_if_recording
        if self.edl.is_identity(self.frames):
            with self.open() as f:            # caso comune: lettura sequenziale diretta
                while True:
                    wait_if_recording()       # durante la REC il disco serve alla registrazione
                    x = f.read(chunk, dtype="float32", always_2d=True)
                    if len(x) == 0:
                        break
                    yield x[:, :2]
            return
        r = TimelineReader(self)
        try:
            for pos in range(0, self.length, chunk):
                wait_if_recording()
                yield r.read(pos, min(chunk, self.length - pos))
        finally:
            r.close()

    def swap_source(self, path: str):
        """La traccia legge un altro file della stessa durata (es. la versione con ELIMINA CLIP).
        Montaggio, parametri e nome restano; il progetto salvato punta al nuovo file."""
        info = sf.info(path)
        if info.frames != self.frames or info.samplerate != self.sr:
            raise ValueError("durata o frequenza diverse")
        self.path = os.path.abspath(path)
        self.source_path = self.path
        self.channels = min(info.channels, 2)
        self.comp_curve_key = None           # il compressore va ricalcolato sul nuovo audio
        self.compute_peaks()
        self._tl_version = None
        self.refresh_overview()

    def reload_grown(self):
        """Il file e' cresciuto (registrazione ripresa dopo uno STOP): si legge la nuova durata e il pezzo
        nuovo viene aggiunto in fondo al montaggio."""
        info = sf.info(self.source_path)
        old = self.frames
        if info.frames <= old:
            return
        self.frames = info.frames
        if self.edl.is_identity(old):
            self.edl = Edl(self.frames)
        else:
            self.edl = Edl(segments=list(self.edl.segs) + [(old, self.frames - old)], cuts=list(self.edl.cuts))
        self.comp_curve_key = None
        self.compute_peaks()
        self._tl_version = None
        self.refresh_overview()

    def compute_peaks(self):
        ov = OverviewBuilder(self.frames, bucket=PEAK_BLOCK)
        from .stream import wait_if_recording
        with self.open() as f:
            while True:
                wait_if_recording()
                x = f.read(READ_CHUNK, dtype="float32", always_2d=True)
                if len(x) == 0:
                    break
                ov.feed(x[:, :2])
        self.peaks = ov.result()

    def timeline_peaks(self) -> np.ndarray:
        if self.peaks is None:
            return np.zeros((1, 2), np.float32)
        if self._tl_version != self.edl.version:
            self.tl_peaks = self.edl.map_peaks(self.peaks, PEAK_BLOCK)
            self._tl_version = self.edl.version
        return self.tl_peaks

    def refresh_overview(self):
        """Forma d'onda riassuntiva (mixer, barra di trasporto) dalla timeline attuale."""
        tl = self.timeline_peaks()
        n = len(tl)
        if n <= OVERVIEW_POINTS:
            self.overview = tl.copy()
            return
        edges = np.linspace(0, n, OVERVIEW_POINTS + 1).astype(np.int64)[:-1]
        self.overview = np.stack([np.minimum.reduceat(tl[:, 0], edges), np.maximum.reduceat(tl[:, 1], edges)], axis=1)

    def compute_overview(self):
        if self.peaks is None:
            self.compute_peaks()
        self.refresh_overview()

    def compute_comp_curve(self, cancel=None):
        """Calcola (in background) la curva di riduzione del compressore."""
        p = self.p
        key = self.comp_key()
        hop = dsp.COMP_HOP
        g = dsp.db2lin(p.norm_db)
        sm = dsp.CompressorSmoother(self.sr, p.comp_att, p.comp_rel, hop)
        out = []
        rest = np.zeros((0, self.channels), dtype=np.float32)
        hpf = self._detector_hpf()
        sos = zi = None
        if hpf > 0:
            from scipy.signal import sosfilt
            sos = dsp.highpass(hpf, self.sr)[None, :]
            zi = np.zeros((1, 2, self.channels))
        for x in self.read_chunks(hop * 4096):
            if cancel and cancel():
                return
            x = x[:, :self.channels]
            if sos is not None:
                x, zi = sosfilt(sos, x, axis=0, zi=zi)
                x = x.astype(np.float32)
            x = np.concatenate([rest, x])
            k = len(x) // hop * hop
            blk, rest = x[:k], x[k:]
            if k == 0:
                continue
            blk = dsp.overdrive(blk * g, p.drive)
            env = dsp.block_peak_db(blk, hop)
            out.append(sm.process(dsp.gain_computer(env, p.comp_thr, p.comp_ratio)))
        if len(rest):
            blk = dsp.overdrive(rest * g, p.drive)
            env = np.array([20 * np.log10(max(np.abs(blk).max(), 1e-8))])
            out.append(sm.process(dsp.gain_computer(env, p.comp_thr, p.comp_ratio)))
        curve = np.concatenate(out) if out else np.zeros(1, dtype=np.float32)
        with self.lock:
            self.comp_curve = curve.astype(np.float32)
            self.comp_lin = (10 ** (-self.comp_curve / 20)).astype(np.float32)
            self.comp_curve_key = key

    def comp_ready(self) -> bool:
        return self.comp_lin is not None and self.comp_curve_key == self.comp_key()


# ---------------------------------------------------------------------- resampling

def convert_to_cache(path: str, target_sr: int, progress=None) -> str:
    """Converte un file a una frequenza diversa in un WAV float32 nella cache."""
    from math import gcd

    from scipy.signal import resample_poly

    os.makedirs(CACHE_DIR, exist_ok=True)
    st = os.stat(path)
    name = f"{os.path.splitext(os.path.basename(path))[0]}_{int(st.st_mtime)}_{st.st_size}_{target_sr}.wav"
    out = os.path.join(CACHE_DIR, name)
    if os.path.exists(out):
        return out
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    g = gcd(int(sr), int(target_sr))
    up, down = target_sr // g, sr // g
    if progress:
        progress(_('Ricampionamento {v1} {sr} -> {target_sr} Hz').format(v1=os.path.basename(path), sr=sr, target_sr=target_sr))
    y = resample_poly(data[:, :2], up, down, axis=0).astype(np.float32)
    sf.write(out, y, target_sr, subtype="FLOAT")
    return out


# ---------------------------------------------------------------------- progetto

@dataclass
class ProjectSettings:
    sr: int | None = None
    master_db: float = 0.0
    guitar_mode: str = "hard"          # hard | club
    norm_target: float = 0.0           # dBFS dopo la normalizzazione
    norm_mode: str = "robust"          # robust | peak
    master_target: float = -4.5        # picco master dopo il mix automatico


def save_project(path: str, settings: ProjectSettings, tracks: list[Track], master: dict | None = None):
    base = os.path.dirname(os.path.abspath(path))
    data = {
        "app": "Live Recording Editor", "version": 1,
        "settings": asdict(settings),
        "tracks": [],
        "master": master,
    }
    for t in tracks:
        try:
            rel = os.path.relpath(t.path, base)
        except ValueError:
            rel = t.path
        data["tracks"].append({
            "path": t.path, "relpath": rel, "params": asdict(t.p), "edl": t.edl.to_list(), "cuts": list(t.edl.cuts),
            "analysis": t.analysis, "comp_recommended": t.comp_recommended, "comp_reason": t.comp_reason,
        })
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def read_project(path: str) -> tuple[ProjectSettings, list[dict], dict | None]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    settings = ProjectSettings(**data.get("settings", {}))
    base = os.path.dirname(os.path.abspath(path))
    entries = []
    for e in data.get("tracks", []):
        p = e["path"]
        if not os.path.exists(p):
            alt = os.path.normpath(os.path.join(base, e.get("relpath", "")))
            if os.path.exists(alt):
                p = alt
        e["resolved"] = p
        known = set(TrackParams.__dataclass_fields__)
        e["params"] = TrackParams(**{k: v for k, v in e["params"].items() if k in known})
        entries.append(e)
    return settings, entries, data.get("master")
