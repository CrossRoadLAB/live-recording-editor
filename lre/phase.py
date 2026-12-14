"""Messa in fase dei microfoni sulla stessa sorgente (es. cassa e rullante rispetto agli overhead,
rullante sopra/sotto, basso DI/ampli).

Due microfoni che riprendono lo stesso suono a distanze diverse arrivano sfasati di qualche
millisecondo (34 cm = 1 ms) e a volte con polarita' opposta (rullante sotto, cassa dentro/fuori):
sommati si cancellano a certe frequenze e il suono si svuota. Per ogni traccia si cerca, entro
+/- MAX_MS dal riferimento, lo spostamento e la polarita' che massimizzano la correlazione.
Le distanze maggiori (registratori partiti in momenti diversi) sono il lavoro di ALLINEA AUTO.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.signal import butter, sosfiltfilt

from .align import WINDOW_S, _busiest_window, _mono
from .track import Track

MAX_MS = 20.0                 # oltre non e' piu' lo stesso suono ripreso da vicino/lontano
MIN_CONF = 0.15               # correlazione normalizzata minima per proporre la correzione
MIN_SHIFT_MS = 0.05           # sotto i ~2 campioni non vale la pena spostare
DRUM_TAGS = {"kick", "snare", "oh_l", "oh_r", "oh_st", "tom", "floor_tom"}
OH_TAGS = ("oh_st", "oh_l", "oh_r")


def default_reference(tracks: list[Track], selected: Track | None) -> Track | None:
    """Il riferimento naturale della batteria sono gli overhead; altrimenti la traccia selezionata."""
    if selected is not None and selected.p.tag not in DRUM_TAGS - set(OH_TAGS):
        return selected
    for tag in OH_TAGS:
        for t in tracks:
            if t.p.tag == tag:
                return t
    return selected or (tracks[0] if tracks else None)


def related(ref: Track, t: Track) -> bool:
    """Tracce che probabilmente riprendono la stessa sorgente del riferimento (preselezionate)."""
    a, b = ref.p.tag, t.p.tag
    if a in DRUM_TAGS and b in DRUM_TAGS:
        return True
    if {a, b} <= {"bass", "bass_drive"}:
        return True
    return False


def _band(x: np.ndarray, sr: int) -> np.ndarray:
    """40 Hz - 8 kHz: niente rombo sub-sonico ne' fruscio, che falserebbero la correlazione."""
    sos = butter(2, [40, min(8000, sr * 0.45)], btype="bandpass", fs=sr, output="sos")
    return sosfiltfilt(sos, x)


def measure(ref_x: np.ndarray, x: np.ndarray, sr: int, max_ms: float = MAX_MS) -> dict:
    """Ritardo (campioni) e polarita' di x rispetto a ref_x.
    lag > 0: x arriva in ritardo (va anticipata); lag < 0: x e' in anticipo (va ritardata).
    Lo spostamento da applicare alla traccia e' quindi -lag."""
    m = int(max_ms * sr / 1000)
    n = len(ref_x) + len(x) - 1
    nf = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(x, nf) * np.conj(np.fft.rfft(ref_x, nf)), nf)
    lags = np.concatenate([np.arange(0, m + 1), np.arange(-m, 0)])
    vals = np.concatenate([c[:m + 1], c[nf - m:]])
    norm = float(np.sqrt(np.dot(ref_x, ref_x) * np.dot(x, x))) or 1.0
    i = int(np.argmax(np.abs(vals)))
    peak = vals[i]
    lag = int(lags[i])
    # posizione sub-campione (solo per mostrarla: lo spostamento resta a campione intero)
    frac = 0.0
    j0 = i - 1 if i > 0 else None
    j1 = i + 1 if i + 1 < len(vals) else None
    if j0 is not None and j1 is not None and lags[j0] == lag - 1 and lags[j1] == lag + 1:
        y0, y1, y2 = abs(vals[j0]), abs(peak), abs(vals[j1])
        d = y0 - 2 * y1 + y2
        if d != 0:
            frac = 0.5 * (y0 - y2) / d
    return {
        "lag": lag,
        "ms": float((lag + frac) / sr * 1000),
        "flip": bool(peak < 0),
        "conf": abs(float(peak)) / norm,
        "before": float(c[0]) / norm,         # correlazione com'e' adesso (0 = scorrelate, <0 = in controfase)
    }


def analyze_phase(tracks: list[Track], ref: Track, progress=None, cancel=None, max_ms: float = MAX_MS) -> list[dict]:
    """Analizza ogni traccia rispetto al riferimento sulla finestra piu' piena (WINDOW_S secondi).
    La polarita' gia' invertita sulla traccia (Ø) viene tenuta in conto."""
    sr = ref.sr
    length = max(t.length for t in tracks)
    start = _busiest_window(ref, length)
    n = min(int(WINDOW_S * sr), max(1, length - start))
    ref_x = _band(_mono(ref, start, n), sr)
    if ref.p.polarity:
        ref_x = -ref_x
    others = [t for t in tracks if t is not ref]
    done = [0]

    def one(t: Track):
        if cancel is not None and cancel():
            return None
        x = _band(_mono(t, start, n), sr)
        if t.p.polarity:
            x = -x
        r = measure(ref_x, x, sr, max_ms)
        done[0] += 1
        if progress:
            progress(done[0] / max(1, len(others)))
        shift_ms = abs(r["ms"])
        r.update(track=t, related=related(ref, t))
        r["after"] = r["conf"]
        r["apply"] = bool(r["related"] and r["conf"] >= MIN_CONF and (shift_ms >= MIN_SHIFT_MS or r["flip"]))
        if t.p.tag in OH_TAGS and ref.p.tag in OH_TAGS and not r["flip"]:
            r["apply"] = False      # la differenza tra overhead sinistro e destro e' l'immagine stereo: non si tocca
        return r

    with ThreadPoolExecutor(max_workers=4) as ex:
        res = [r for r in ex.map(one, others) if r is not None]
    return res
