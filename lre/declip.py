"""ELIMINA CLIP: ricostruisce le forme d'onda tagliate (clipping digitale).

Quando un ingresso satura, i picchi vengono "spianati" al valore massimo: piu' campioni di
fila allo stesso livello. Qui ogni tratto spianato viene ricostruito con una spline cubica
(o un polinomio) calcolata sui campioni sani prima e dopo, cioe' si ridisegna il picco che il convertitore ha tagliato.

Non distruttivo: il file originale non viene toccato. Il risultato e' un nuovo file WAV a 32 bit
float (i picchi ricostruiti possono superare 0 dBFS, il float li conserva senza tagliarli di nuovo);
la traccia passa a leggere quel file e con ANNULLA torna all'originale.
Funziona bene su clip brevi (fino a qualche millisecondo); una saturazione lunga e pesante si
attenua ma non si puo' "inventare" del tutto.
"""

from __future__ import annotations

import os
import re

import numpy as np
import soundfile as sf
from scipy.interpolate import CubicSpline

BLOCK = 1 << 19              # campioni per blocco (~11 s a 48 kHz)
MARGIN = 4096                # sovrapposizione tra blocchi: un tratto a cavallo viene visto intero
CONTEXT = 4                  # campioni sani usati da ogni lato per la ricostruzione
MIN_RUN = 2                  # almeno 2 campioni di fila al massimo = clip (un picco singolo e' normale)
LEVEL = 0.999                # soglia rispetto al picco massimo del file
FLAT = 4e-6                  # campioni "piatti": differenza tra vicini sotto questa frazione del picco
                             # (il clip digitale ripete lo stesso valore; un picco vero cambia sempre un po')
MAX_BOOST = 4.0              # un picco ricostruito non supera 4 volte la soglia (+12 dB)


def _runs(mask: np.ndarray) -> np.ndarray:
    """Inizio/fine (esclusa) dei tratti True consecutivi."""
    d = np.diff(np.concatenate([[0], mask.view(np.int8), [0]]))
    return np.stack([np.flatnonzero(d == 1), np.flatnonzero(d == -1)], axis=1)


def clip_mask(x: np.ndarray, thr: float, peak: float) -> np.ndarray:
    """Campioni tagliati: oltre la soglia E piatti (uguali al vicino). Un picco arrotondato di un
    suono grave non viene scambiato per clip."""
    hot = np.abs(x) >= thr
    d = np.abs(np.diff(x)) <= max(peak * FLAT, 1e-9)
    flat = np.zeros(len(x), dtype=bool)
    flat[1:] |= d
    flat[:-1] |= d
    return hot & flat


def file_peak(path: str) -> np.ndarray:
    """Picco assoluto per canale dell'intero file."""
    peak = None
    with sf.SoundFile(path) as f:
        while True:
            x = f.read(BLOCK, dtype="float32", always_2d=True)
            if len(x) == 0:
                break
            p = np.abs(x).max(axis=0)
            peak = p if peak is None else np.maximum(peak, p)
    return peak if peak is not None else np.zeros(1, np.float32)


def scan(path: str, cancel=None) -> dict:
    """Quanti tratti tagliati ci sono (senza modificare nulla)."""
    peak = file_peak(path)
    thr = np.maximum(peak * LEVEL, 1e-4)
    runs = 0
    samples = 0
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        while True:
            if cancel and cancel():
                return {}
            x = f.read(BLOCK, dtype="float32", always_2d=True)
            if len(x) == 0:
                break
            for c in range(x.shape[1]):
                r = _runs(clip_mask(x[:, c], thr[c], peak[c]))
                if len(r):
                    r = r[(r[:, 1] - r[:, 0]) >= MIN_RUN]
                    runs += len(r)
                    samples += int((r[:, 1] - r[:, 0]).sum())
    return {"runs": runs, "samples": samples, "seconds": samples / sr, "peak": float(peak.max())}


def _repair(x: np.ndarray, thr: float, lo: int, hi: int, peak: float = 1.0) -> int:
    """Ricostruisce i tratti tagliati di un canale che toccano [lo, hi)."""
    n = len(x)
    clipped = clip_mask(x, thr, peak)
    runs = _runs(clipped)
    if not len(runs):
        return 0
    # anche i tratti iniziati nel blocco precedente: vengono ricalcolati uguali, si scrive solo [lo, hi)
    runs = runs[((runs[:, 1] - runs[:, 0]) >= MIN_RUN) & (runs[:, 1] > lo) & (runs[:, 0] < hi)]
    if not len(runs):
        return 0
    a_all, b_all = runs[:, 0], runs[:, 1]
    k = np.arange(1, CONTEXT + 1)
    # caso comune: CONTEXT campioni sani contigui da entrambi i lati -> calcolo vettoriale per lunghezza
    ok = (a_all >= CONTEXT) & (b_all + CONTEXT <= n)
    cs = np.concatenate([[0], np.cumsum(clipped)])
    ok &= (cs[np.minimum(a_all, n)] - cs[np.maximum(a_all - CONTEXT, 0)]) == 0
    ok &= (cs[np.minimum(b_all + CONTEXT, n)] - cs[np.minimum(b_all, n)]) == 0
    done = 0
    lengths = b_all - a_all
    for L in np.unique(lengths[ok]):
        sel = ok & (lengths == L)
        a = a_all[sel]
        # polinomio di 4° grado ai minimi quadrati sui 2*CONTEXT campioni sani (stessa matrice per tutti)
        pos = np.concatenate([-k[::-1], L - 1 + k]).astype(np.float64) / max(L, 1)
        A = np.vander(pos, 5)
        P = np.linalg.pinv(A)
        idx = np.concatenate([a[:, None] - k[::-1], a[:, None] + L - 1 + k], axis=1)
        coef = x[idx] @ P.T                                   # (runs, 5)
        tgt = np.arange(L, dtype=np.float64) / max(L, 1)
        y = coef @ np.vander(tgt, 5).T                        # (runs, L)
        cols = a[:, None] + np.arange(L)
        orig = x[cols]
        mag = np.clip(np.abs(y), np.abs(orig), thr * MAX_BOOST)
        x[cols] = np.sign(orig) * mag
        done += int(((a >= lo) & (a < hi)).sum())
    # tratti vicini ad altri tratti o ai bordi: spline sui campioni sani disponibili
    for a, b in runs[~ok]:
        left = np.arange(max(0, a - 3 * CONTEXT), a)
        right = np.arange(b, min(n, b + 3 * CONTEXT))
        left = left[~clipped[left]][-CONTEXT:]
        right = right[~clipped[right]][:CONTEXT]
        if len(left) < 2 or len(right) < 2:
            continue
        ii = np.concatenate([left, right])
        try:
            y = CubicSpline(ii, x[ii])(np.arange(a, b))
        except ValueError:
            continue
        mag = np.clip(np.abs(y), np.abs(x[a:b]), thr * MAX_BOOST)   # mai sotto il valore tagliato
        x[a:b] = np.sign(x[a:b]) * mag
        done += int(lo <= a < hi)
    return done


def declip_file(src: str, dst: str, progress=None, cancel=None) -> dict:
    """Scrive in dst la versione ricostruita di src. Ritorna i tratti riparati."""
    peak = file_peak(src)
    thr = np.maximum(peak * LEVEL, 1e-4)
    fixed = 0
    with sf.SoundFile(src) as f:
        total, sr, ch = f.frames, f.samplerate, f.channels
        with sf.SoundFile(dst + ".tmp", "w", samplerate=sr, channels=ch, subtype="FLOAT", format="WAV") as out:
            pos = 0
            while pos < total:
                if cancel and cancel():
                    break
                start = max(0, pos - MARGIN)
                end = min(total, pos + BLOCK + MARGIN)
                f.seek(start)
                x = f.read(end - start, dtype="float64", always_2d=True)
                lo = pos - start
                hi = min(lo + BLOCK, len(x))
                for c in range(ch):
                    col = np.ascontiguousarray(x[:, c])
                    fixed += _repair(col, float(thr[c]), lo, hi, float(peak[c]))
                    x[:, c] = col
                out.write(x[lo:hi].astype(np.float32))
                pos += BLOCK
                if progress:
                    progress(min(1.0, pos / max(1, total)))
    if cancel and cancel():
        os.remove(dst + ".tmp")
        return {"runs": 0}
    os.replace(dst + ".tmp", dst)
    return {"runs": fixed}


def output_path(src: str, cache_dir: str) -> str:
    """'<nome> declip.wav' accanto all'originale (o nella cache se la cartella non e' scrivibile)."""
    stem = os.path.splitext(os.path.basename(src))[0]
    stem = re.sub(r" declip( \d+)?$", "", stem)          # riparando di nuovo non si accumula "declip declip"
    folder = os.path.dirname(os.path.abspath(src))
    if not os.access(folder, os.W_OK):
        folder = cache_dir
        os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{stem} declip.wav")
    i = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem} declip {i}.wav")
        i += 1
    return path
