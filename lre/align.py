"""Allineamento automatico delle tracce (es. registratori diversi avviati in momenti diversi).

1. stima grossolana: correlazione degli inviluppi di attacco (onset) a risoluzione 2 ms, +/- MAX_LAG;
2. affinamento al campione: GCC-PHAT sull'audio, in una finestra stretta attorno alla stima.
La confidenza e' la correlazione normalizzata degli inviluppi al ritardo trovato (0..1).
"""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from .stream import pool
from .track import PEAK_BLOCK, TimelineReader, Track

MAX_LAG_S = 30.0          # ricerca fino a +/- 30 secondi
WINDOW_S = 240.0          # porzione analizzata (la parte piu' piena del riferimento)
HOP_S = 0.002             # risoluzione dell'inviluppo
APPLY_MIN_MS = 20.0       # sotto questa soglia e' ritardo acustico tra microfoni: non si applica di default
MIN_CONF = 0.25


def _busiest_window(ref: Track, length: int) -> int:
    """Inizio (campioni) della finestra di WINDOW_S piu' piena del riferimento."""
    tl = ref.timeline_peaks()
    win = int(WINDOW_S * ref.sr / PEAK_BLOCK)
    if len(tl) <= win:
        return 0
    e = (tl[:, 1] - tl[:, 0]).astype(np.float64) ** 2
    c = np.concatenate([[0.0], np.cumsum(e)])
    sums = c[win:] - c[:-win]
    start = int(np.argmax(sums)) * PEAK_BLOCK
    return max(0, min(start, length - int(WINDOW_S * ref.sr)))


def _mono(track: Track, start: int, n: int) -> np.ndarray:
    r = TimelineReader(track)
    try:
        x = r.read(start, n)
    finally:
        r.close()
    return x.mean(axis=1).astype(np.float64)


def _onset_env(x: np.ndarray, hop: int) -> np.ndarray:
    k = len(x) // hop * hop
    e = np.abs(x[:k]).reshape(-1, hop).max(axis=1)
    le = np.log(e + 1e-5)
    on = np.maximum(0.0, np.diff(le, prepend=le[0]))
    on -= on.mean()
    sd = on.std()
    return on / sd if sd > 0 else on


def _xcorr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Correlazione c[k] = sum a[n] b[n+k] (k da -(len(a)-1) a len(b)-1), via FFT."""
    n = len(a) + len(b) - 1
    nf = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.conj(np.fft.rfft(a, nf)) * np.fft.rfft(b, nf), nf)
    return np.concatenate([c[nf - len(a) + 1:], c[:len(b)]])


def estimate_lag(ref: Track, other: Track, start: int, n: int, ref_audio=None) -> tuple[int, float]:
    """Ritardo di `other` rispetto a `ref` (campioni, > 0 = other arriva dopo) e confidenza."""
    sr = ref.sr
    hop = max(1, int(HOP_S * sr))
    maxlag = int(MAX_LAG_S * sr)
    xa = ref_audio if ref_audio is not None else _mono(ref, start, n)
    b0 = max(0, start - maxlag)
    xb = _mono(other, b0, n + (start - b0) + maxlag)
    ea, eb = _onset_env(xa, hop), _onset_env(xb, hop)
    if not ea.any() or not eb.any():
        return 0, 0.0
    c = _xcorr(ea, eb)
    lags = np.arange(-(len(ea) - 1), len(eb))           # in hop, relativi a b0
    rel = lags * hop + b0 - start                        # in campioni, relativi a start
    ok = np.abs(rel) <= maxlag
    i = int(np.argmax(np.where(ok, c, -np.inf)))
    coarse = int(rel[i])
    conf = float(c[i] / max(1, len(ea)))                 # correlazione normalizzata (inviluppi a varianza 1)
    # --- affinamento al campione (GCC-PHAT su 10 s nella parte piu' forte)
    L = min(len(xa), int(10 * sr))
    seg_e = np.abs(xa[: len(xa) // L * L]).reshape(-1, L).mean(axis=1) if len(xa) >= L else np.array([1.0])
    s0 = int(np.argmax(seg_e)) * L
    W = 4 * hop
    hp = butter(2, 150, "highpass", fs=sr, output="sos")
    a = sosfilt(hp, xa[s0:s0 + L])
    off = start + s0 + coarse - W - b0
    if off < 0 or off + L + 2 * W > len(xb):
        return coarse, max(0.0, min(1.0, conf))
    b = sosfilt(hp, xb[off:off + L + 2 * W])
    nf = 1 << (len(a) + len(b)).bit_length()
    A, B = np.fft.rfft(a, nf), np.fft.rfft(b, nf)
    R = np.conj(A) * B
    R /= np.abs(R) + 1e-12
    cc = np.fft.irfft(R, nf)[: 2 * W + 1]
    fine = int(np.argmax(cc)) - W
    return coarse + fine, max(0.0, min(1.0, conf))


def analyze_alignment(tracks: list[Track], ref: Track, progress=None, cancel=None) -> list[dict]:
    length = ref.length
    sr = ref.sr
    n = min(length, int(WINDOW_S * sr))
    start = _busiest_window(ref, length)
    ref_audio = _mono(ref, start, n)
    others = [t for t in tracks if t is not ref]
    done = [0]

    def one(t):
        if cancel and cancel():
            return None
        lag, conf = estimate_lag(ref, t, start, n, ref_audio)
        done[0] += 1
        if progress:
            progress(done[0] / max(1, len(others)))
        ms = lag / sr * 1000
        return {"track": t, "lag": lag, "ms": ms, "conf": conf,
                "apply": conf >= MIN_CONF and abs(ms) >= APPLY_MIN_MS}

    res = [r for r in pool().map(one, others) if r is not None]
    return res
