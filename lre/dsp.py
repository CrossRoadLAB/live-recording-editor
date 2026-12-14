"""Blocchi DSP: biquad (RBJ), EQ grafico, panning, compressore, overdrive, K-weighting."""

from __future__ import annotations

import math

import numpy as np

from .templates import MAX_TEMPLATE_EQ, TEMPLATES

GEQ_FREQS = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
GEQ_Q = 1.41          # circa 1 ottava
GEQ_RANGE = 12.0      # +/- dB
N_SECTIONS = MAX_TEMPLATE_EQ + len(GEQ_FREQS)
IDENTITY = np.array([1.0, 0.0, 0.0, 1.0, 0.0, 0.0])
COMP_HOP = 64          # risoluzione del rilevatore del compressore (campioni)


def db2lin(db: float) -> float:
    return 10.0 ** (db / 20.0)


def lin2db(x: float, floor: float = -150.0) -> float:
    return 20.0 * math.log10(x) if x > 0 else floor


# --------------------------------------------------------------------------- biquad

def _norm(b0, b1, b2, a0, a1, a2):
    return np.array([b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0])


def peaking(f0: float, gain_db: float, q: float, sr: float) -> np.ndarray:
    if abs(gain_db) < 1e-3 or f0 >= sr / 2 * 0.98:
        return IDENTITY.copy()
    A = 10 ** (gain_db / 40)
    w0 = 2 * math.pi * f0 / sr
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    return _norm(1 + alpha * A, -2 * c, 1 - alpha * A, 1 + alpha / A, -2 * c, 1 - alpha / A)


def highpass(f0: float, sr: float, q: float = 0.7071) -> np.ndarray:
    w0 = 2 * math.pi * min(f0, sr * 0.45) / sr
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    return _norm((1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + alpha, -2 * c, 1 - alpha)


def lowpass(f0: float, sr: float, q: float = 0.7071) -> np.ndarray:
    if f0 >= sr / 2 * 0.95:
        return IDENTITY.copy()
    w0 = 2 * math.pi * f0 / sr
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    return _norm((1 - c) / 2, 1 - c, (1 - c) / 2, 1 + alpha, -2 * c, 1 - alpha)


def template_sections(tag: str, sr: float) -> list[np.ndarray]:
    secs = []
    for op in TEMPLATES.get(tag, TEMPLATES["other"])["eq"][:MAX_TEMPLATE_EQ]:
        if op[0] == "hpf":
            secs.append(highpass(op[1], sr))
        elif op[0] == "lpf":
            secs.append(lowpass(op[1], sr))
        elif op[0] == "bell":
            secs.append(peaking(op[1], op[2], op[3], sr))
    return secs


def active_mask(sos: np.ndarray) -> np.ndarray:
    """Sezioni che non sono identita' (le altre si saltano: meno calcoli)."""
    return np.any(np.abs(sos - IDENTITY) > 1e-12, axis=1)


def sosfilt_active(sos, mask, x, zi, axis=0):
    """sosfilt solo sulle sezioni attive, mantenendo lo stato di tutte."""
    from scipy.signal import sosfilt
    if not mask.any():
        return x, zi
    if mask.all():
        return sosfilt(sos, x, axis=axis, zi=zi)
    sub = zi[mask]
    y, sub = sosfilt(sos[mask], x, axis=axis, zi=sub)
    zi[mask] = sub
    zi[~mask] = 0.0
    return y, zi


def build_sos(tag: str, template_on: bool, geq: list[float], sr: float) -> np.ndarray:
    """Catena EQ a dimensione fissa (template + 10 bande) -> sos (N_SECTIONS, 6)."""
    secs = template_sections(tag, sr) if template_on else []
    while len(secs) < MAX_TEMPLATE_EQ:
        secs.append(IDENTITY.copy())
    for f, g in zip(GEQ_FREQS, geq):
        secs.append(peaking(f, g, GEQ_Q, sr))
    return np.vstack(secs)


def sos_response_db(sos: np.ndarray, freqs: np.ndarray, sr: float) -> np.ndarray:
    z = np.exp(-1j * 2 * np.pi * freqs / sr)
    h = np.ones_like(z)
    for b0, b1, b2, a0, a1, a2 in sos:
        h *= (b0 + b1 * z + b2 * z * z) / (a0 + a1 * z + a2 * z * z)
    return 20 * np.log10(np.maximum(np.abs(h), 1e-9))


# --------------------------------------------------------------------------- pan

def pan_gains(pan: float) -> tuple[float, float]:
    """Pan a potenza costante per sorgenti mono, normalizzato a 0 dB al centro."""
    p = max(-100.0, min(100.0, pan)) / 100.0
    theta = (p + 1) * math.pi / 4
    k = math.sqrt(2.0)
    return math.cos(theta) * k, math.sin(theta) * k


def place_stereo(x: np.ndarray, pan: float, width: float) -> np.ndarray:
    """x (n, ch) -> (n, 2). Mono: pan. Stereo: larghezza (0-100%) + bilanciamento."""
    if x.shape[1] == 1:
        gl, gr = pan_gains(pan)
        m = x[:, 0]
        return np.stack([m * gl, m * gr], axis=1)
    L, R = x[:, 0], x[:, 1]
    w = max(0.0, min(100.0, width)) / 100.0
    mid = (L + R) * 0.5
    side = (L - R) * 0.5 * w
    L2, R2 = mid + side, mid - side
    p = max(-100.0, min(100.0, pan)) / 100.0
    gl = 1.0 - max(0.0, p)
    gr = 1.0 + min(0.0, p)
    return np.stack([L2 * gl, R2 * gr], axis=1)


def pan_matrix(channels: int, pan: float, width: float) -> np.ndarray:
    """Matrice (ch, 2) equivalente a place_stereo: una sola moltiplicazione per blocco."""
    if channels == 1:
        gl, gr = pan_gains(pan)
        return np.array([[gl, gr]])
    w = max(0.0, min(100.0, width)) / 100.0
    p = max(-100.0, min(100.0, pan)) / 100.0
    gl = 1.0 - max(0.0, p)
    gr = 1.0 + min(0.0, p)
    a, b = (1 + w) / 2, (1 - w) / 2            # L2 = a*L + b*R ; R2 = b*L + a*R
    return np.array([[a * gl, b * gr], [b * gl, a * gr]])


_ARANGE = np.arange(1 << 18, dtype=np.float64)


def curve_at(curve_lin: np.ndarray, pos: int, n: int, hop: int) -> np.ndarray:
    """Interpolazione lineare veloce di una curva campionata ogni `hop` campioni."""
    idx = (pos + (_ARANGE[:n] if n <= len(_ARANGE) else np.arange(n, dtype=np.float64))) / hop - 0.5
    np.clip(idx, 0, len(curve_lin) - 1, out=idx)
    i0 = idx.astype(np.int64)
    i1 = np.minimum(i0 + 1, len(curve_lin) - 1)
    fr = (idx - i0).astype(np.float32)
    c0 = curve_lin[i0]
    return c0 + (curve_lin[i1] - c0) * fr


# --------------------------------------------------------------------------- drive

def overdrive(x: np.ndarray, drive: float) -> np.ndarray:
    if drive <= 0:
        return x
    d = 1.0 + drive
    return np.tanh(x * d) / math.tanh(d)


# --------------------------------------------------------------------------- compressore

def gain_computer(env_db: np.ndarray, thr: float, ratio: float, knee: float = 6.0) -> np.ndarray:
    """Riduzione di guadagno (dB, >= 0) con knee morbido."""
    over = env_db - thr
    slope = 1.0 - 1.0 / max(ratio, 1.0)
    gr = np.zeros_like(over)
    hk = knee / 2.0
    mid = (over > -hk) & (over < hk)
    hi = over >= hk
    gr[hi] = over[hi] * slope
    gr[mid] = slope * (over[mid] + hk) ** 2 / (2 * knee)
    return gr


class PeakDecay:
    """y[n] = max(x[n], r * y[n-1])  (attacco istantaneo, rilascio esponenziale) senza cicli Python.

    In dominio logaritmico la ricorsione diventa un massimo cumulativo:
    log y[n] = max_m (log x[m] + (m - n) * q),  q = -log r.
    """

    FLOOR = 1e-6

    def __init__(self, r: float):
        self.q = -math.log(min(max(r, 1e-12), 0.999999999))
        self.y = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        n = len(x)
        if n == 0:
            return np.zeros(0)
        idx = np.arange(n, dtype=np.float64) * self.q
        acc = np.maximum.accumulate(np.log(np.maximum(x, self.FLOOR)) + idx)
        acc = np.maximum(acc, math.log(max(self.y, self.FLOOR)) - self.q)
        y = np.exp(acc - idx)
        y[y <= self.FLOOR * 1.0001] = 0.0
        self.y = float(y[-1])
        return y


class CompressorSmoother:
    """Inviluppo della riduzione di guadagno (dB): rilascio esponenziale + attacco a un polo.

    Vettoriale, con stato tra i blocchi (stesso risultato in tempo reale ed export).
    """

    def __init__(self, sr: float, attack_ms: float, release_ms: float, hop: int = COMP_HOP):
        self.a = math.exp(-hop / (sr * max(attack_ms, 0.1) / 1000.0))
        self.peak = PeakDecay(math.exp(-hop / (sr * max(release_ms, 1.0) / 1000.0)))
        self.zi = np.zeros(1)
        self.s = 0.0

    def process(self, target: np.ndarray) -> np.ndarray:
        from scipy.signal import lfilter
        if not len(target):
            return np.zeros(0, dtype=np.float32)
        y = self.peak.process(np.asarray(target, dtype=np.float64))
        out, self.zi = lfilter([1.0 - self.a], [1.0, -self.a], y, zi=self.zi)
        self.s = float(out[-1])
        return out.astype(np.float32)


def block_peak_db(x: np.ndarray, hop: int = COMP_HOP) -> np.ndarray:
    """Picco per blocco (tutti i canali) in dB. x (n, ch), n multiplo di hop."""
    a = np.abs(x).max(axis=1)
    n = len(a) // hop * hop
    pk = a[:n].reshape(-1, hop).max(axis=1)
    return 20 * np.log10(np.maximum(pk, 1e-8))


# --------------------------------------------------------------------------- loudness (BS.1770)

def k_weighting_sos(sr: float) -> np.ndarray:
    G = 3.999843853973347
    f0 = 1681.974450955533
    Q = 0.7071752369554196
    K = math.tan(math.pi * f0 / sr)
    Vh = 10 ** (G / 20)
    Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    shelf = [(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0,
             1.0, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0]
    f0 = 38.13547087602444
    Q = 0.5003270373238773
    K = math.tan(math.pi * f0 / sr)
    a0 = 1 + K / Q + K * K
    hp = [1.0, -2.0, 1.0, 1.0, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0]
    return np.array([shelf, hp])


def tpdf_dither(shape, bits: int, rng: np.random.Generator) -> np.ndarray:
    lsb = 1.0 / (2 ** (bits - 1))
    return ((rng.random(shape) - rng.random(shape)) * lsb).astype(np.float32)


def high_shelf(f0: float, gain_db: float, sr: float, s: float = 1.0) -> np.ndarray:
    if abs(gain_db) < 1e-3 or f0 >= sr / 2 * 0.95:
        return IDENTITY.copy()
    A = 10 ** (gain_db / 40)
    w0 = 2 * math.pi * f0 / sr
    c = math.cos(w0)
    alpha = math.sin(w0) / 2 * math.sqrt((A + 1 / A) * (1 / s - 1) + 2)
    sa = 2 * math.sqrt(A) * alpha
    return _norm(A * ((A + 1) + (A - 1) * c + sa), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sa),
                 (A + 1) - (A - 1) * c + sa, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sa)


class TruePeakDetector:
    """Sovracampionamento 4x con FIR corto (63 tappi) per stimare i picchi inter-campione.

    Mantiene il contesto tra i blocchi, quindi funziona in streaming (limiter, meter, export).
    """

    UP = 4
    TAPS = 63
    _h = None

    def __init__(self, channels: int = 2):
        if TruePeakDetector._h is None:
            from scipy.signal import firwin
            TruePeakDetector._h = (firwin(self.TAPS, 0.95 / self.UP, window=('kaiser', 7.0)) * self.UP).astype(np.float32)
        self.ctx = self.TAPS // self.UP + 1
        self.tail = np.zeros((self.ctx, channels), dtype=np.float32)

    def upsample(self, x: np.ndarray) -> np.ndarray:
        """Restituisce (len(x)*4, ch) allineato a x (ritardo di gruppo compensato)."""
        from scipy.signal import upfirdn
        xx = np.concatenate([self.tail, x.astype(np.float32, copy=False)])
        self.tail = xx[-self.ctx:]
        y = upfirdn(self._h, xx, up=self.UP, axis=0)
        start = self.ctx * self.UP + (self.TAPS - 1) // 2
        out = y[start:start + len(x) * self.UP]
        if len(out) < len(x) * self.UP:
            out = np.concatenate([out, np.zeros((len(x) * self.UP - len(out), x.shape[1]), np.float32)])
        return out

    def peak(self, x: np.ndarray) -> float:
        if not len(x):
            return 0.0
        return float(max(np.abs(x).max(), np.abs(self.upsample(x)).max()))
