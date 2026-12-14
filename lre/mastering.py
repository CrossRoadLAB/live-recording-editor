"""Mastering della traccia mixata (stereo), secondo la "Guida tecnica al mastering per band complete".

Catena:  trim -> 1 HPF + EQ grafico -> 2 Mid/Side (bassi mono, larghezza) -> 3 compressore glue
         (sidechain HPF 90 Hz) -> 4 saturazione -> guadagno limiter -> soft clip -> 5 limiter brickwall

Tutto lavora a blocchi in streaming: lo stesso codice serve per l'ascolto in tempo reale,
la misura del loudness e l'esportazione.
"""

from __future__ import annotations

import copy
import math
import os
from dataclasses import asdict, dataclass, field

import numpy as np
import soundfile as sf
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import resample_poly, sosfilt  # noqa: F401

from . import dsp
from .stream import WORKERS, pool
from .i18n import _

HOP = 32                 # risoluzione di compressore e limiter (campioni)
LOOK = 4                 # lookahead del limiter in hop (~2.7 ms a 48 kHz)
LATENCY = HOP * LOOK
SC_HPF = 90.0            # filtro passa-alto sul sidechain del compressore
GEQ_FREQS = dsp.GEQ_FREQS
GEQ_RANGE = 6.0          # il mastering lavora entro pochi dB
GEQ_WARN = 3.0           # oltre: "regola d'oro, torna al mix"

# Preset per genere: punto di partenza per tutta la catena.
#   lufs  target integrato        ratio/att/rel  compressore glue        gr  riduzione voluta nei pieni (dB)
#   sat   saturazione %           clip  soft clip    width %   mono  Hz   lim_rel ms
#   tilt  scostamento (dB per banda) dalla curva target "band completa" usata dall'AUTO EQ
GENRES = {
    "rock": dict(label="Rock", lufs=-9.0, ratio=2.0, att=25, rel=80, gr=1.5, sat=20, clip=True, width=100, mono=110,
                 lim_rel=80, tilt=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                 note="Denso e compatto, batteria con botta. La scheda della guida."),
    "metal": dict(label="Metal / Hardcore", lufs=-8.0, ratio=2.0, att=30, rel=60, gr=2.0, sat=25, clip=True, width=105,
                  mono=120, lim_rel=60, tilt=[-1, 0.5, 0.5, -0.5, -1, -0.5, 0, 0.5, 0.5, 0],
                  note="Molto denso: medi scavati, cassa e presenza in evidenza, basse strette in mono."),
    "punk": dict(label="Punk / Garage", lufs=-8.5, ratio=2.0, att=20, rel=70, gr=2.0, sat=30, clip=True, width=100,
                 mono=110, lim_rel=70, tilt=[0, 0, 0, 0, 0, 0.5, 0.5, 0, 0, -0.5],
                 note="Grezzo e diretto: piu' saturazione, medi in avanti."),
    "pop": dict(label="Pop", lufs=-9.0, ratio=1.5, att=30, rel=100, gr=1.5, sat=15, clip=True, width=105, mono=110,
                lim_rel=100, tilt=[0, 0.5, 0, -0.5, -0.5, 0, 0, 0, 0.5, 1],
                note="Voce davanti, alti brillanti e aria, medio-bassi puliti."),
    "indie": dict(label="Indie / Alternative", lufs=-10.0, ratio=1.5, att=30, rel=100, gr=1.5, sat=20, clip=True,
                  width=100, mono=110, lim_rel=100, tilt=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                  note="Compatto ma con un po' di respiro dinamico."),
    "hiphop": dict(label="Hip-hop / Trap", lufs=-8.0, ratio=2.0, att=30, rel=100, gr=1.5, sat=15, clip=True, width=100,
                   mono=120, lim_rel=100, tilt=[1.5, 1.5, 0.5, -0.5, -0.5, 0, 0, 0, 0, 0],
                   note="Sub e basse protagoniste, rigorosamente in mono."),
    "edm": dict(label="Elettronica / EDM", lufs=-8.0, ratio=2.0, att=10, rel=50, gr=2.0, sat=20, clip=True, width=110,
                mono=120, lim_rel=50, tilt=[1, 1, 0, -0.5, -0.5, -0.5, 0, 0.5, 0.5, 1],
                note="Forte e largo, attacchi rapidi, basse mono."),
    "reggae": dict(label="Reggae / Ska", lufs=-10.0, ratio=2.0, att=30, rel=120, gr=1.5, sat=15, clip=True, width=100,
                   mono=120, lim_rel=100, tilt=[0.5, 1, 0.5, 0, -0.5, 0, 0, 0, 0, 0],
                   note="Basso caldo e rotondo, medi morbidi."),
    "blues": dict(label="Jazz / Blues", lufs=-13.0, ratio=1.5, att=30, rel=150, gr=1.0, sat=10, clip=False, width=100,
                  mono=100, lim_rel=150, tilt=[-0.5, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                  note="Dinamico e naturale, limiter leggero."),
    "acoustic": dict(label="Acustico / Folk", lufs=-13.0, ratio=1.5, att=30, rel=150, gr=1.0, sat=10, clip=False,
                     width=100, mono=100, lim_rel=150, tilt=[-1, -0.5, 0, 0, 0, 0, 0, 0, 0.5, 0.5],
                     note="Dinamico (-14/-12 LUFS dalla guida), poca compressione."),
    "classical": dict(label="Classica / Orchestrale", lufs=-16.0, ratio=1.5, att=40, rel=200, gr=0.5, sat=0, clip=False,
                      width=100, mono=80, lim_rel=200, tilt=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                      note="Massima dinamica: il limiter interviene solo sui picchi."),
    "live": dict(label="Live naturale", lufs=-11.0, ratio=1.5, att=30, rel=100, gr=1.0, sat=15, clip=True, width=100,
                 mono=110, lim_rel=100, tilt=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                 note="Concerto: tiene l'energia della sala senza schiacciarla."),
}
LEGACY_GENRES = {"dense": "rock", "balanced": "live", "dynamic": "acoustic"}

PLATFORMS = [("Spotify", -14.0), ("Apple Music", -16.0), ("YouTube", -14.0), ("Tidal", -14.0),
             ("Amazon Music", -14.0), ("Deezer", -15.0)]

# Livelli relativi per ottava di un mix "band" bilanciato (riferimento per l'EQ automatico
# quando non e' caricata una traccia di riferimento).
DEFAULT_TARGET_BANDS = [-3.0, 1.0, 1.0, 0.0, -1.0, -2.0, -3.5, -5.0, -7.0, -12.0]

DESTINATIONS = {
    "streaming": {"label": "STREAMING", "desc": "Spotify, Apple Music, YouTube, Tidal, Amazon, Deezer",
                  "formats": ["WAV 24 bit"], "ceiling": -1.0, "target": None, "sr": None, "mono": None},
    "download": {"label": "DOWNLOAD", "desc": "Bandcamp e store digitali (24 bit + 16 bit con dither)",
                 "formats": ["WAV 24 bit", "WAV 16 bit"], "ceiling": -1.0, "target": None, "sr": None, "mono": None},
    "cd": {"label": "CD AUDIO", "desc": "Red Book: WAV 16 bit / 44,1 kHz, dither TPDF, -0,3 dBTP",
           "formats": ["WAV 16 bit"], "ceiling": -0.3, "target": None, "sr": 44100, "mono": None},
    "vinyl": {"label": "VINILE", "desc": "Master dedicato -12 LUFS, bassi mono sotto 150 Hz",
              "formats": ["WAV 24 bit"], "ceiling": -1.0, "target": -12.0, "sr": None, "mono": 150.0},
    "mp3": {"label": "MP3 320", "desc": "Anteprima per social, promoter, locali",
            "formats": ["MP3 320 kbps"], "ceiling": -1.0, "target": None, "sr": None, "mono": None},
}


SUFFIX = {"streaming": "Streaming", "download": "Download", "cd": "CD", "vinyl": "Vinile", "mp3": "MP3"}


@dataclass
class MasterParams:
    trim_db: float = 0.0
    hpf_on: bool = True
    hpf_freq: float = 30.0
    geq: list = field(default_factory=lambda: [0.0] * len(GEQ_FREQS))
    mono_on: bool = True
    mono_freq: float = 110.0
    width: float = 100.0
    comp_on: bool = True
    comp_thr: float = -18.0
    comp_ratio: float = 2.0
    comp_att: float = 25.0
    comp_rel: float = 80.0
    comp_makeup: float = 1.0
    sat: float = 20.0
    clip_on: bool = True
    genre: str = "rock"
    target_lufs: float = -9.0
    ceiling: float = -1.0
    input_db: float = 0.0
    lim_rel: float = 80.0

    @classmethod
    def from_dict(cls, d: dict | None) -> "MasterParams":
        if not d:
            return cls()
        known = set(cls.__dataclass_fields__)
        p = cls(**{k: v for k, v in d.items() if k in known})
        p.genre = LEGACY_GENRES.get(p.genre, p.genre)
        if p.genre not in GENRES:
            p.genre = "rock"
        return p

    def to_dict(self) -> dict:
        return asdict(self)


# =========================================================================== filtri

def master_sos(p: MasterParams, sr: float) -> np.ndarray:
    secs = [dsp.highpass(p.hpf_freq, sr) if p.hpf_on else dsp.IDENTITY.copy()]
    for f, g in zip(GEQ_FREQS, p.geq):
        if f >= 16000:
            secs.append(dsp.high_shelf(12000.0, g, sr))     # "aria" come high-shelf sopra 12 kHz
        else:
            secs.append(dsp.peaking(f, g, 1.0, sr))
    return np.vstack(secs)


def side_sos(p: MasterParams, sr: float) -> np.ndarray:
    if not p.mono_on:
        return np.vstack([dsp.IDENTITY, dsp.IDENTITY])
    return np.vstack([dsp.highpass(p.mono_freq, sr, 0.5412), dsp.highpass(p.mono_freq, sr, 1.3066)])


def soft_clip(y: np.ndarray, t: float) -> np.ndarray:
    c0 = t * 10 ** (-3 / 20)
    a = np.abs(y)
    over = a > c0
    if over.any():
        y = y.copy()
        y[over] = np.sign(y[over]) * (c0 + (t - c0) * np.tanh((a[over] - c0) / (t - c0)))
    return y


def _ramp(prev: float, vals: np.ndarray) -> np.ndarray:
    starts = np.concatenate([[prev], vals[:-1]])
    t = np.arange(1, HOP + 1, dtype=np.float64) / HOP
    return (starts[:, None] + (vals - starts)[:, None] * t).ravel()


def true_peak(y: np.ndarray) -> float:
    if len(y) < 8:
        return float(np.abs(y).max()) if len(y) else 0.0
    return float(max(np.abs(y).max(), np.abs(resample_poly(y, 4, 1, axis=0)).max()))


class MasterChain:
    """Catena di mastering con stato (filtri, compressore, limiter con lookahead)."""

    def __init__(self, p: MasterParams, sr: int):
        self.p = p
        self.sr = sr
        self.ceiling_offset = 0.1   # piccolo margine: il sovracampionamento a blocchi non e' perfetto
        self.rebuild()
        self.reset()

    def rebuild(self):
        self.sos_main = master_sos(self.p, self.sr)
        self.mask_main = dsp.active_mask(self.sos_main)
        self.sos_side = side_sos(self.p, self.sr)
        self.sos_sc = dsp.highpass(SC_HPF, self.sr)[None, :]

    def reset(self):
        self.zi_main = np.zeros((len(GEQ_FREQS) + 1, 2, 2))
        self.zi_side = np.zeros((2, 2))
        self.zi_sc = np.zeros((1, 2))
        self.comp_sm = None
        self.comp_key = None
        self.lim_peak = None
        self.tpd = dsp.TruePeakDetector(2)
        self.lim_buf = np.zeros((LATENCY, 2))
        self.lim_req = np.ones(LOOK)
        self.lim_req_prev = 1.0
        self.lim_g = 1.0
        self.comp_gr = 0.0      # ultimo valore (dB) per i meter
        self.lim_gr = 0.0
        self.lim_hops: list | None = None   # se lista: raccoglie la GR del limiter per hop

    def process(self, x: np.ndarray) -> np.ndarray:
        """x: (n, 2) float, n multiplo di HOP."""
        p, sr = self.p, self.sr
        x = np.asarray(x, dtype=np.float64) * dsp.db2lin(p.trim_db)
        # 1 - pulizia + EQ grafico
        x, self.zi_main = dsp.sosfilt_active(self.sos_main, self.mask_main, x, self.zi_main)
        # 2 - Mid/Side
        m = (x[:, 0] + x[:, 1]) * 0.5
        s = (x[:, 0] - x[:, 1]) * 0.5
        if p.mono_on:
            s, self.zi_side = sosfilt(self.sos_side, s, zi=self.zi_side)
        s = s * (p.width / 100.0)
        # 3 - compressore glue (sidechain filtrato)
        if p.comp_on:
            sc, self.zi_sc = sosfilt(self.sos_sc, m, zi=self.zi_sc)
            env = 20 * np.log10(np.maximum(np.abs(sc).reshape(-1, HOP).max(axis=1), 1e-8))
            tgt = dsp.gain_computer(env, p.comp_thr, p.comp_ratio, knee=6.0)
            key = (p.comp_att, p.comp_rel)
            if self.comp_sm is None or self.comp_key != key:
                old = self.comp_sm
                self.comp_sm = dsp.CompressorSmoother(sr, p.comp_att, p.comp_rel, HOP)
                if old is not None:      # cambio parametri in ascolto: mantieni lo stato
                    self.comp_sm.zi[:] = old.zi
                    self.comp_sm.peak.y = old.peak.y
                    self.comp_sm.s = old.s
                self.comp_key = key
            prev = self.comp_sm.s
            out = self.comp_sm.process(tgt).astype(np.float64)
            gr = _ramp(prev, out)
            g = 10 ** ((p.comp_makeup - gr) / 20)
            m = m * g
            s = s * g
            self.comp_gr = float(out.max()) if len(out) else 0.0
        else:
            self.comp_gr = 0.0
        y = np.stack([m + s, m - s], axis=1)
        # 4 - saturazione armonica
        if p.sat > 0:
            k = p.sat / 100.0 * 0.6
            y = (1 - k) * y + k * np.tanh(y * 1.2) / 1.2
        # 5 - guadagno, soft clip, limiter
        y = y * dsp.db2lin(p.input_db)
        ceil = dsp.db2lin(p.ceiling - self.ceiling_offset)
        if p.clip_on:
            y = soft_clip(y, ceil * dsp.db2lin(1.5))
        y = self._limit(y, ceil)
        np.clip(y, -ceil, ceil, out=y)
        return y.astype(np.float32)

    def _limit(self, x: np.ndarray, ceil: float) -> np.ndarray:
        nh = len(x) // HOP
        # rilevazione true peak: picchi sul segnale sovracampionato 4x (picchi inter-campione)
        xo = self.tpd.upsample(x)
        pk = np.maximum(np.abs(x).reshape(nh, HOP, 2).max(axis=(1, 2)),
                        np.abs(xo).reshape(nh, HOP * 4, 2).max(axis=(1, 2)))
        req_new = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
        req_all = np.concatenate([self.lim_req, req_new])
        sig_all = np.concatenate([self.lim_buf, x])
        win = sliding_window_view(req_all, LOOK + 1).min(axis=1)[:nh]
        prev_req = np.concatenate([[self.lim_req_prev], req_all[:nh - 1]])
        targets = np.minimum(win, prev_req)
        r = math.exp(-HOP / (self.sr * max(self.p.lim_rel, 1.0) / 1000))
        if self.lim_peak is None:
            self.lim_peak = dsp.PeakDecay(r)
        else:
            self.lim_peak.q = -math.log(r)
        g0 = self.lim_g
        gr_db = self.lim_peak.process(-20 * np.log10(np.maximum(targets, 1e-9)))
        gains = 10 ** (-gr_db / 20)
        g = float(gains[-1]) if nh else g0
        self.lim_g = g
        self.lim_req_prev = req_all[nh - 1]
        self.lim_req = req_all[nh:]
        self.lim_buf = sig_all[nh * HOP:]
        self.lim_gr = -20 * math.log10(max(gains.min(), 1e-9)) if nh else 0.0
        if self.lim_hops is not None:
            self.lim_hops.append(-20 * np.log10(np.maximum(gains, 1e-9)))
        return sig_all[:nh * HOP] * _ramp(g0, gains)[:, None]


def render(chain: MasterChain, f: sf.SoundFile, start: int, length: int, block: int = 1 << 15):
    """Genera blocchi di uscita allineati (compensando la latenza del limiter)."""
    total = f.frames
    f.seek(max(0, min(start, total)))
    skip = LATENCY
    produced = 0
    remaining_in = length + LATENCY
    pos = start
    while produced < length:
        n = min(block, remaining_in)
        if n <= 0:
            break
        x = np.zeros((n, 2), dtype=np.float32)
        if pos < total:
            r = f.read(min(n, total - pos), dtype="float32", always_2d=True)
            if r.shape[1] == 1:
                r = np.repeat(r, 2, axis=1)
            x[:len(r)] = r[:, :2]
        pos += n
        remaining_in -= n
        pad = (-n) % HOP
        if pad:
            x = np.concatenate([x, np.zeros((pad, 2), np.float32)])
        y = chain.process(x)[:n]
        if skip:
            cut = min(skip, len(y))
            y = y[cut:]
            skip -= cut
        y = y[:length - produced]
        produced += len(y)
        if len(y):
            yield y


# =========================================================================== loudness

class LoudnessMeter:
    """Loudness EBU R128 / BS.1770 in streaming (momentary, short-term, integrated, LRA)."""

    def __init__(self, sr: int):
        self.sos = dsp.k_weighting_sos(sr)
        self.zi = np.zeros((2, 2, 2))
        self.seg = int(round(sr * 0.1))
        self.rest = np.zeros((0, 2))
        self.ms: list[float] = []

    def process(self, y: np.ndarray):
        yk, self.zi = sosfilt(self.sos, y, axis=0, zi=self.zi)
        b = np.concatenate([self.rest, yk])
        k = len(b) // self.seg * self.seg
        if k:
            self.ms.extend((b[:k] ** 2).reshape(-1, self.seg, 2).mean(axis=1).sum(axis=1).tolist())
        self.rest = b[k:]

    @staticmethod
    def _lufs(ms) -> float:
        return -0.691 + 10 * math.log10(ms) if ms > 1e-12 else -70.0

    def momentary(self) -> float:
        return self._lufs(np.mean(self.ms[-4:])) if len(self.ms) >= 1 else -70.0

    def short_term(self) -> float:
        return self._lufs(np.mean(self.ms[-30:])) if len(self.ms) >= 1 else -70.0

    def integrated(self) -> float:
        if len(self.ms) < 4:
            return -70.0
        ms = np.asarray(self.ms)
        z = np.convolve(ms, np.ones(4) / 4, mode="valid")
        lv = -0.691 + 10 * np.log10(np.maximum(z, 1e-12))
        g1 = z[lv > -70]
        if not len(g1):
            return -70.0
        rel = -0.691 + 10 * np.log10(g1.mean()) - 10
        g2 = z[(lv > -70) & (lv > rel)]
        return self._lufs(g2.mean()) if len(g2) else -70.0

    def lra(self) -> float:
        if len(self.ms) < 30:
            return 0.0
        z = np.convolve(np.asarray(self.ms), np.ones(30) / 30, mode="valid")[::10]
        lv = -0.691 + 10 * np.log10(np.maximum(z, 1e-12))
        lv = lv[lv > -70]
        if len(lv) < 3:
            return 0.0
        rel = -0.691 + 10 * np.log10((10 ** ((lv + 0.691) / 10)).mean()) - 20
        lv = lv[lv > rel]
        return float(np.percentile(lv, 95) - np.percentile(lv, 10)) if len(lv) > 2 else 0.0


# =========================================================================== analisi

def octave_bands(freqs: np.ndarray, power: np.ndarray) -> list[float]:
    out = []
    for f in GEQ_FREQS:
        lo, hi = f / math.sqrt(2), f * math.sqrt(2)
        sel = (freqs >= lo) & (freqs < hi)
        out.append(10 * math.log10(max(float(power[sel].sum()), 1e-20)) if sel.any() else -200.0)
    return out


class AudioAnalyzer:
    """Analisi di un segnale stereo in streaming (mix o traccia di riferimento)."""

    NFFT = 8192

    def __init__(self, sr: int, frames: int, name: str = ""):
        self.sr, self.frames, self.name = sr, frames, name
        self.meter = LoudnessMeter(sr)
        self.sc_sos = dsp.highpass(SC_HPF, sr)[None, :]
        self.zi_sc = np.zeros((1, 2))
        self.edges = np.arange(-120, 12.05, 0.1)
        self.env_hist = np.zeros(len(self.edges) - 1)
        self.win = np.hanning(self.NFFT).astype(np.float32)
        self.stride = max(1, (frames // self.NFFT) // 3000)     # al massimo ~3000 finestre FFT
        self.power = np.zeros(self.NFFT // 2 + 1)
        self.n_spec = 0
        self.frame_idx = 0
        self.peak = 0.0
        self.sll = self.srr = self.slr = 0.0
        self.rest = np.zeros(0, dtype=np.float32)

    def feed(self, x: np.ndarray):
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        x = x[:, :2]
        self.meter.process(x)
        self.peak = max(self.peak, float(np.abs(x).max()))
        L = np.ascontiguousarray(x[:, 0], dtype=np.float32)
        R = np.ascontiguousarray(x[:, 1], dtype=np.float32)
        self.sll += float(L @ L)
        self.srr += float(R @ R)
        self.slr += float(L @ R)
        m = (L + R) * 0.5
        sc, self.zi_sc = sosfilt(self.sc_sos, m, zi=self.zi_sc)
        k = len(sc) // HOP * HOP
        if k:
            env = 20 * np.log10(np.maximum(np.abs(sc[:k]).reshape(-1, HOP).max(axis=1), 1e-8))
            idx = np.clip(((env + 120) / 0.1).astype(np.int64), 0, len(self.edges) - 2)
            self.env_hist += np.bincount(idx, minlength=len(self.edges) - 1)
        # spettro medio: finestre FFT a campione
        mm = np.concatenate([self.rest, m]) if len(self.rest) else m
        nf = len(mm) // self.NFFT
        if nf:
            frames = mm[:nf * self.NFFT].reshape(nf, self.NFFT)
            sel = (self.frame_idx + np.arange(nf)) % self.stride == 0
            if sel.any():
                self.power += (np.abs(np.fft.rfft(frames[sel] * self.win, axis=1)) ** 2).sum(axis=0)
                self.n_spec += int(sel.sum())
            self.frame_idx += nf
        self.rest = mm[nf * self.NFFT:]

    def result(self) -> dict:
        peak_db = dsp.lin2db(self.peak)
        edges = self.edges
        active = self.env_hist.copy()
        active[: int(np.searchsorted(edges, peak_db - 40))] = 0
        c = np.cumsum(active)
        sc_p95 = float(edges[min(int(np.searchsorted(c, c[-1] * 0.95)), len(edges) - 1)]) if c[-1] > 0 else -20.0
        freqs = np.fft.rfftfreq(self.NFFT, 1 / self.sr)
        bands = octave_bands(freqs, self.power / max(1, self.n_spec))
        corr = self.slr / math.sqrt(self.sll * self.srr) if self.sll > 0 and self.srr > 0 else 1.0
        return {
            "sr": self.sr, "frames": self.frames, "duration": self.frames / self.sr,
            "lufs": round(self.meter.integrated(), 2), "lra": round(self.meter.lra(), 2), "peak_db": round(peak_db, 2),
            "sc_p95": round(sc_p95, 2), "corr": round(corr, 3), "bands": [round(b, 2) for b in bands],
            "name": self.name,
        }


def analyze_audio(path: str, progress=None, cancel=None) -> dict:
    info = sf.info(path)
    an = AudioAnalyzer(info.samplerate, info.frames, os.path.basename(path))
    done = 0
    with sf.SoundFile(path) as f:
        while True:
            if cancel and cancel():
                return {}
            x = f.read(1 << 18, dtype="float32", always_2d=True)
            if not len(x):
                break
            an.feed(x)
            done += len(x)
            if progress:
                progress(done / max(1, info.frames))
    return an.result()


def relative_bands(bands: list[float]) -> np.ndarray:
    b = np.asarray(bands, dtype=float)
    return b - b[2:8].mean()


def genre_target(genre: str) -> list[float]:
    tilt = GENRES.get(genre, GENRES["rock"])["tilt"]
    return [a + b for a, b in zip(DEFAULT_TARGET_BANDS, tilt)]


def auto_eq(mix_bands: list[float], target_bands: list[float] | None, hpf_on: bool = True,
            genre: str = "rock") -> list[float]:
    tgt = relative_bands(target_bands if target_bands else genre_target(genre))
    d = tgt - relative_bands(mix_bands)
    d -= d[2:8].mean()
    corr = np.clip(0.6 * d, -2.0, 2.0)
    corr = np.round(corr * 4) / 4
    if hpf_on:
        corr[0] = min(corr[0], 0.0)     # sotto i 40 Hz si pulisce, non si esalta
    return [float(v) for v in corr]


def excerpts(frames: int, sr: int) -> list[tuple[int, int, int]]:
    """Porzioni (start, lunghezza, preroll) per misurare il loudness in fretta e in parallelo."""
    pre = 2 * sr
    if frames <= 180 * sr:
        n = max(1, min(WORKERS, frames // (20 * sr)))
        edges = np.linspace(0, frames, n + 1).astype(int)
        return [(int(a), int(b - a), pre if a > 0 else 0) for a, b in zip(edges[:-1], edges[1:])]
    n, length = 18, 10 * sr
    starts = np.linspace(pre, frames - length, n).astype(int)
    return [(int(s), length, pre) for s in starts]


def _measure_part(p: MasterParams, src: str, sr: int, part, cancel=None):
    start, length, pre = part
    meter = LoudnessMeter(sr)
    chain = MasterChain(p, sr)
    chain.lim_hops = []
    tp = 0.0
    skip = pre
    with sf.SoundFile(src) as f:
        for y in render(chain, f, start - pre, length + pre, block=1 << 16):
            if cancel and cancel():
                break
            if skip:
                c = min(skip, len(y))
                y = y[c:]
                skip -= c
            if len(y):
                meter.process(y)
                tp = max(tp, float(np.abs(y).max()))
    hops = np.concatenate(chain.lim_hops) if chain.lim_hops else np.zeros(1)
    return meter.ms, hops[pre // HOP:] if len(hops) > pre // HOP else hops, tp


def measure(p: MasterParams, src: str, sr: int, parts, cancel=None) -> dict:
    res = list(pool().map(lambda pt: _measure_part(p, src, sr, pt, cancel), parts))
    meter = LoudnessMeter(sr)
    for ms, _u, _u in res:
        meter.ms.extend(ms)
    gr_all = np.concatenate([h for _u, h, _u in res]) if res else np.zeros(1)
    tp = max((t for _u, _u, t in res), default=0.0)
    return {"lufs": meter.integrated(), "lim_gr_p95": float(np.percentile(gr_all, 95)),
            "lim_gr_max": float(gr_all.max()), "peak": dsp.lin2db(tp)}


def fit_input_gain(p: MasterParams, src: str, sr: int, parts, target: float, progress=None, cancel=None) -> dict:
    """Regola il guadagno d'ingresso del limiter finche' il loudness integrato raggiunge il target."""
    res = {}
    for it in range(6):
        if cancel and cancel():
            break
        if progress:
            progress(min(0.95, it / 4))
        res = measure(p, src, sr, parts, cancel)
        err = target - res["lufs"]
        if abs(err) < 0.15 or res["lufs"] <= -69:
            break
        step = err if err < 0 else err * 1.1   # verso l'alto il limiter "frena": spingi un po' di piu'
        p.input_db = float(np.clip(p.input_db + step, -24.0, 24.0))
    if progress:
        progress(1.0)
    return res


def apply_genre(p: MasterParams, genre: str, mix: dict | None = None, ref: dict | None = None):
    """Applica il preset del genere a tutta la catena (EQ e soglia calcolati sul mix, se disponibile)."""
    g = GENRES.get(genre, GENRES["rock"])
    p.genre = genre
    p.target_lufs = g["lufs"]
    p.comp_on = True
    p.comp_ratio, p.comp_att, p.comp_rel = g["ratio"], float(g["att"]), float(g["rel"])
    p.sat = float(g["sat"])
    p.clip_on = g["clip"]
    p.width = float(g["width"])
    p.mono_on, p.mono_freq = True, float(g["mono"])
    p.hpf_on, p.hpf_freq = True, 30.0
    p.lim_rel = float(g["lim_rel"])
    if mix:
        # soglia: la riduzione voluta (gr) nei passaggi piu' pieni (percentile 95 del sidechain)
        p.comp_thr = round(float(np.clip(mix["sc_p95"] + p.trim_db - g["gr"] / (1 - 1 / p.comp_ratio), -40.0, -3.0)), 1)
        p.comp_makeup = round(g["gr"] * 0.6, 1)
        p.geq = auto_eq(mix["bands"], ref["bands"] if ref else None, True, genre)
        if mix.get("corr", 1.0) < 0.3:
            p.width = min(p.width, 85.0)    # immagine troppo larga / problemi di fase: stringi un po'


def auto_master(p: MasterParams, mix: dict, ref: dict | None, src: str, progress=None, cancel=None) -> dict:
    """Impostazioni automatiche dalla guida e dal preset del genere, poi loudness al target."""
    sr = mix["sr"]
    p.trim_db = 0.0
    target = p.target_lufs                  # il target scelto dall'utente resta quello
    apply_genre(p, p.genre, mix, ref)
    p.target_lufs = target
    p.input_db = round(p.target_lufs - mix["lufs"] - 1.0, 1)
    return fit_input_gain(p, src, sr, excerpts(mix["frames"], sr), p.target_lufs, progress, cancel)


def mastering_warnings(p: MasterParams, mix: dict | None, fit: dict | None) -> list[tuple[str, str]]:
    """Controlli della guida: (livello 'ok'|'warn', testo)."""
    out = []
    if mix:
        pk = mix["peak_db"]
        if pk > -1.0:
            out.append(("warn", _('Mix troppo caldo: picco {pk:.1f} dBFS (serve -6/-3). Abbassa il MASTER del mix.').format(pk=pk)))
        elif pk < -12:
            out.append(("warn", _('Mix molto basso: picco {pk:.1f} dBFS.').format(pk=pk)))
        else:
            out.append(("ok", _('Headroom del mix: picco {pk:.1f} dBFS.').format(pk=pk)))
        if mix.get("corr", 1) < 0.5:
            out.append(("warn", _("Correlazione stereo bassa ({v1:+.2f}): verifica l'ascolto in mono.").format(v1=mix['corr'])))
        else:
            out.append(("ok", _('Correlazione stereo {v1:+.2f} (ok tra +0,5 e +1).').format(v1=mix['corr'])))
    big = [f"{f if f < 1000 else str(f // 1000) + 'k'}" for f, g in zip(GEQ_FREQS, p.geq) if abs(g) > GEQ_WARN]
    if big:
        out.append(("warn", _('EQ oltre ±{GEQ_WARN:.0f} dB su {v3} Hz: meglio correggere nel mix.').format(GEQ_WARN=GEQ_WARN, v3=', '.join(big))))
    if fit:
        gr = fit.get("lim_gr_p95", 0.0)
        if gr > 5.0:
            out.append(("warn", _('Limiter: {gr:.1f} dB di riduzione nei pieni (>5 dB). Abbassa il target LUFS.').format(gr=gr)))
        else:
            out.append(("ok", _('Limiter: {gr:.1f} dB di riduzione nei pieni (ideale 2-4 dB).').format(gr=gr)))
    return out


# =========================================================================== esportazione

def resample_file(src: str, out_sr: int, progress=None, cancel=None) -> str:
    """Copia ricampionata (float) della traccia mixata, per lavorare direttamente alla frequenza finale."""
    import tempfile
    from .exporter import _ChunkResampler
    info = sf.info(src)
    out = os.path.join(tempfile.gettempdir(), "live_recording_editor_cache",
                       f"{os.path.splitext(os.path.basename(src))[0]}_{out_sr}.wav")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return out
    rs = _ChunkResampler(info.samplerate, out_sr)
    done = 0
    with sf.SoundFile(src) as f, sf.SoundFile(out, "w", out_sr, 2, subtype="FLOAT", format="RF64") as g:
        while True:
            if cancel and cancel():
                break
            x = f.read(1 << 17, dtype="float32", always_2d=True)
            if not len(x):
                break
            g.write(rs.process(x[:, :2]))
            done += len(x)
            if progress:
                progress(done / max(1, info.frames))
        g.write(rs.flush())
    return out


def export_master(src: str, sr: int, p: MasterParams, dest_keys: list[str], out_dir: str, base: str,
                  lead_ms: float = 0.0, fade_in: float = 0.0, fade_out: float = 0.0,
                  progress=None, cancel=None) -> list[dict]:
    """Un render per ogni master diverso (target, ceiling, frequenza, bassi mono), in parallelo."""
    from concurrent.futures import ThreadPoolExecutor

    from .exporter import FORMATS, _writer, safe_name

    os.makedirs(out_dir, exist_ok=True)
    groups: dict[tuple, list[str]] = {}
    for k in dest_keys:
        d = DESTINATIONS[k]
        key = (d["target"] if d["target"] is not None else p.target_lufs, d["ceiling"], d["sr"] or sr, d["mono"])
        groups.setdefault(key, []).append(k)
    items = list(groups.items())
    fracs = [0.0] * len(items)
    msg = [""]

    def prog(i, f, m):
        fracs[i] = f
        msg[0] = m
        if progress:
            progress(sum(fracs) / len(fracs), m)

    # sorgenti ricampionate (es. CD a 44,1 kHz) preparate una volta sola
    sources = {sr: src}
    for (_u, _u, out_sr, _u), _u in items:
        if out_sr not in sources:
            sources[out_sr] = resample_file(src, out_sr, lambda f: progress and progress(0.0, _('Ricampionamento {out_sr} Hz {f:.0%}').format(out_sr=out_sr, f=f)),
                                            cancel)

    def do_group(i, key, keys):
        target, ceiling, out_sr, mono = key
        gsrc = sources[out_sr]
        frames = sf.info(gsrc).frames
        label = ", ".join(DESTINATIONS[k]["label"] for k in keys)
        q = copy.deepcopy(p)
        q.target_lufs, q.ceiling = target, ceiling
        if mono:
            q.mono_on, q.mono_freq = True, max(q.mono_freq, mono)
        prog(i, 0.0, _('{label}: calibrazione loudness').format(label=label))
        fit = fit_input_gain(q, gsrc, out_sr, excerpts(frames, out_sr), target,
                             lambda f: prog(i, 0.2 * f, _('{label}: calibrazione loudness').format(label=label)), cancel)
        offset = 0.1
        out = []
        for attempt in range(3):
            if cancel and cancel():
                return out
            files = []
            for k in keys:
                for fmt in DESTINATIONS[k]["formats"]:
                    ext = FORMATS[fmt][0]
                    suffix = SUFFIX[k] + (" 16bit" if k == "download" and "16" in fmt else "")
                    files.append((k, fmt, os.path.join(out_dir, f"{safe_name(base)} - Master {suffix}.{ext}")))
            writers = [_writer(path, out_sr, fmt) for _u, fmt, path in files]
            meter = LoudnessMeter(out_sr)
            chain = MasterChain(q, out_sr)
            chain.ceiling_offset = offset
            tpd = dsp.TruePeakDetector(2)
            st = {"tp": 0.0, "first": None, "written": 0}

            def emit(y):
                if not len(y):
                    return
                st["tp"] = max(st["tp"], tpd.peak(y))
                meter.process(y)
                if st["first"] is None:
                    loud = np.where(np.abs(y).max(axis=1) > 1e-3)[0]
                    if len(loud):
                        st["first"] = st["written"] + int(loud[0])
                for w in writers:
                    w.write(y)
                st["written"] += len(y)

            try:
                lead = int(out_sr * lead_ms / 1000)
                if lead:
                    emit(np.zeros((lead, 2), np.float32))
                pos = 0
                with sf.SoundFile(gsrc) as f:
                    for y in render(chain, f, 0, frames, block=1 << 16):
                        if cancel and cancel():
                            break
                        n = len(y)
                        if fade_in > 0 and pos < fade_in * out_sr:
                            y = y * np.clip((pos + np.arange(n)) / (fade_in * out_sr), 0, 1)[:, None]
                        if fade_out > 0 and pos + n > frames - fade_out * out_sr:
                            y = y * np.clip((frames - (pos + np.arange(n))) / (fade_out * out_sr), 0, 1)[:, None]
                        pos += n
                        emit(y)
                        prog(i, 0.2 + 0.8 * pos / frames, _('{label}: render').format(label=label) + (_(' (passo {v1})').format(v1=attempt + 1) if attempt else ""))
            finally:
                for w in writers:
                    w.close()
            tp_db = dsp.lin2db(st["tp"])
            if tp_db <= ceiling + 0.05 or (cancel and cancel()):
                break
            offset += tp_db - ceiling + 0.15       # true peak oltre il limite: ripeti con margine
        lufs = meter.integrated()
        for k, fmt, path in files:
            out.append({
                "dest": k, "format": fmt, "path": path, "lufs": round(lufs, 2), "tp": round(tp_db, 2),
                "ceiling": ceiling, "target": target, "lra": round(meter.lra(), 1),
                "lead_ms": round((st["first"] or 0) / out_sr * 1000, 0), "lim_gr": round(fit.get("lim_gr_p95", 0.0), 1),
                "sr": out_sr,
            })
        prog(i, 1.0, _('{label}: completato').format(label=label))
        return out

    with ThreadPoolExecutor(max_workers=min(len(items), 3)) as ex:
        results = list(ex.map(lambda a: do_group(*a), [(i, k, v) for i, (k, v) in enumerate(items)]))
    if progress:
        progress(1.0, _("Esportazione master completata"))
    return [r for res in results for r in res]
