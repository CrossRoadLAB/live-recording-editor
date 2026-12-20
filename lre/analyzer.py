"""Analizzatore: livelli, loudness, dinamica e raccomandazione del compressore."""

from __future__ import annotations

import numpy as np
from scipy.signal import sosfilt

from . import dsp
from .stream import TopK
from .templates import TEMPLATES
from .i18n import _

HIST_LO, HIST_HI, HIST_STEP = -120.0, 12.0, 0.05
_EDGES = np.arange(HIST_LO, HIST_HI + HIST_STEP, HIST_STEP)

# soglie di "loudness range" (dB) oltre le quali consigliare il compressore, per gruppo
# overhead: la guida prevede solo una compressione leggerissima per "incollare" i piatti
LRA_LIMIT_TAG = {"oh_l": 16.0, "oh_r": 16.0, "oh_st": 16.0}
LRA_LIMIT = {"Voci": 0.0, "Basso": 7.0, "Chitarre": 10.0, "Tastiera": 10.0, "Batteria": 13.0, "Altro": 10.0}
# Compressione per strumento (Guida alla Compressione: punti di partenza per un mix rock/punk/live).
# (ratio min, max), (attack ms min, max), (release ms min, max), (riduzione obiettivo dB min, max)
COMP_GUIDE = {
    "kick":       ((4, 6), (15, 30), (50, 100), (3, 6)),
    "snare":      ((4, 6), (10, 20), (50, 120), (3, 6)),
    "oh_l":       ((2, 3), (10, 20), (100, 200), (1, 3)),
    "oh_r":       ((2, 3), (10, 20), (100, 200), (1, 3)),
    "oh_st":      ((2, 3), (10, 20), (100, 200), (1, 3)),
    "tom":        ((3, 4), (15, 25), (100, 150), (2, 4)),
    "floor_tom":  ((3, 4), (15, 25), (100, 150), (2, 4)),
    "bass":       ((4, 8), (10, 20), (80, 150), (4, 8)),
    "bass_drive": ((4, 8), (10, 20), (80, 150), (4, 8)),
    "gtr_vox":    ((2, 3), (15, 30), (100, 150), (1, 3)),
    "gtr_2":      ((2, 3), (15, 30), (100, 150), (1, 3)),
    "keys":       ((2, 3), (10, 20), (150, 250), (2, 4)),
    "lead_vox":   ((4, 6), (5, 10), (50, 100), (4, 8)),
    "choir_1":    ((5, 8), (3, 8), (50, 100), (5, 8)),
    "choir_2":    ((5, 8), (3, 8), (50, 100), (5, 8)),
    "other":      ((2, 4), (10, 20), (80, 150), (2, 4)),
}


def comp_guide(tag: str) -> tuple:
    return COMP_GUIDE.get(tag, COMP_GUIDE["other"])


def comp_guide_text(tag: str) -> str:
    (r0, r1), (a0, a1), (l0, l1), (g0, g1) = comp_guide(tag)
    return _("Guida: ratio {r0:g}-{r1:g}:1 · attack {a0:g}-{a1:g} ms · release {l0:g}-{l1:g} ms · "
             "riduzione {g0:g}-{g1:g} dB").format(r0=r0, r1=r1, a0=a0, a1=a1, l0=l0, l1=l1, g0=g0, g1=g1)


def _percentile_from_hist(hist: np.ndarray, q: float) -> float:
    total = hist.sum()
    if total == 0:
        return HIST_LO
    c = np.cumsum(hist)
    idx = int(np.searchsorted(c, total * q / 100.0))
    return float(_EDGES[min(idx, len(_EDGES) - 1)])


def _hist(db: np.ndarray) -> np.ndarray:
    """Istogramma veloce (bincount) sui bin di _EDGES."""
    idx = np.clip(((db - HIST_LO) / HIST_STEP).astype(np.int64), 0, len(_EDGES) - 2)
    return np.bincount(idx, minlength=len(_EDGES) - 1)


def analyze_track(track, cancel=None, overview=None, progress=None) -> dict:
    """Una sola lettura del file: livelli, loudness, dinamica (e forma d'onda, se richiesta)."""
    sr = track.sr
    ch = track.channels
    seg = int(round(sr * 0.1))                 # segmenti da 100 ms
    ksos = dsp.k_weighting_sos(sr)
    zi = np.zeros((2, 2, ch))
    hop = dsp.COMP_HOP
    topk = TopK(track.length * 1e-5 + 1)       # picco robusto = percentile 99,999

    env_hist = np.zeros(len(_EDGES) - 1)
    peak = 0.0
    sumsq = 0.0
    dc = np.zeros(ch)
    n_total = 0
    clips = 0
    ms_k = []        # media quadratica K-weighted per segmento da 100 ms
    rms_seg = []     # rms non pesato per segmento
    rest = np.zeros((0, ch), dtype=np.float32)
    prev_clip_run = 0

    from .stream import wait_if_recording
    for x in track.read_chunks(seg * 100):
        if wait_if_recording(cancel):
            return {}
        x = x[:, :ch]
        if overview is not None:
            overview.feed(x)
        amax = np.abs(x).max(axis=1)
        peak = max(peak, float(amax.max()))
        flat = x.ravel()
        sumsq += float(np.dot(flat, flat))
        dc += x.sum(axis=0, dtype=np.float64)
        n_total += len(x)
        topk.feed(amax)
        # clipping: sequenze di >= 3 campioni a fondo scala
        hot = amax >= 0.999
        if hot.any():
            runs = np.diff(np.concatenate([[0], hot.astype(np.int8), [0]]))
            starts, ends = np.where(runs == 1)[0], np.where(runs == -1)[0]
            lens = ends - starts
            if prev_clip_run and len(starts) and starts[0] == 0:
                lens[0] += prev_clip_run
            clips += int((lens >= 3).sum())
            prev_clip_run = int(lens[-1]) if hot[-1] else 0
        else:
            prev_clip_run = 0
        # inviluppo di picco per il compressore
        k = len(amax) // hop * hop
        if k:
            env = amax[:k].reshape(-1, hop).max(axis=1)
            env_hist += _hist(20 * np.log10(np.maximum(env, 1e-9)))
        # loudness
        y = np.concatenate([rest, x]) if len(rest) else x
        kk = len(y) // seg * seg
        blk, rest = y[:kk], y[kk:]
        if kk:
            yk, zi = sosfilt(ksos, blk, axis=0, zi=zi)
            ms_k.append((yk * yk).reshape(-1, seg, ch).mean(axis=1).sum(axis=1))
            b2 = blk.reshape(-1, seg * ch)
            rms_seg.append(np.sqrt(np.einsum("ij,ij->i", b2, b2, dtype=np.float64) / (seg * ch)))
        if progress:
            progress(n_total / max(1, track.length))

    ms_k = np.concatenate(ms_k) if ms_k else np.zeros(1)
    rms_seg = np.concatenate(rms_seg) if rms_seg else np.zeros(1)

    # loudness integrata (blocchi 400 ms, overlap 75%)
    if len(ms_k) >= 4:
        z400 = np.convolve(ms_k, np.ones(4) / 4, mode="valid")
    else:
        z400 = ms_k
    l400 = -0.691 + 10 * np.log10(np.maximum(z400, 1e-12))
    g1 = z400[l400 > -70]
    if len(g1):
        rel = -0.691 + 10 * np.log10(g1.mean()) - 10
        g2 = z400[(l400 > -70) & (l400 > rel)]
        lufs = -0.691 + 10 * np.log10(g2.mean()) if len(g2) else -70.0
    else:
        lufs = -70.0
    # loudness range (finestre 3 s)
    if len(ms_k) >= 30:
        z3 = np.convolve(ms_k, np.ones(30) / 30, mode="valid")[::10]
    else:
        z3 = np.array([ms_k.mean()])
    l3 = -0.691 + 10 * np.log10(np.maximum(z3, 1e-12))
    l3 = l3[l3 > -70]
    if len(l3) > 2:
        rel = -0.691 + 10 * np.log10((10 ** ((l3 + 0.691) / 10)).mean()) - 20
        l3 = l3[l3 > rel]
    lra = float(np.percentile(l3, 95) - np.percentile(l3, 10)) if len(l3) > 2 else 0.0

    rms_db = dsp.lin2db(np.sqrt(sumsq / max(1, n_total * ch)))
    peak_db = dsp.lin2db(peak)
    robust_db = dsp.lin2db(topk.kth())
    seg_db = 20 * np.log10(np.maximum(rms_seg, 1e-9))
    noise_db = float(np.percentile(seg_db, 5))
    active = float((seg_db > max(noise_db + 12, -60)).mean() * 100)

    # percentili dell'inviluppo di picco sulle parti attive (relativi al picco robusto)
    env_active = env_hist.copy()
    cut = np.searchsorted(_EDGES, robust_db - 40)
    env_active[:cut] = 0
    env_p70 = _percentile_from_hist(env_active, 70) - robust_db
    env_p95 = _percentile_from_hist(env_active, 95) - robust_db

    return {
        "peak_db": round(peak_db, 2),
        "robust_peak_db": round(min(robust_db, peak_db), 2),
        "rms_db": round(rms_db, 2),
        "lufs": round(float(lufs), 2),
        "lra": round(lra, 2),
        "crest_db": round(peak_db - rms_db, 2),
        "noise_db": round(noise_db, 2),
        "active_pct": round(active, 1),
        "dc": round(float(np.abs(dc / max(1, n_total)).max()), 5),
        "clips": clips,
        "env_p70_rel": round(env_p70, 2),
        "env_p95_rel": round(env_p95, 2),
    }


def recommend_compressor(tag: str, a: dict) -> tuple[bool, str]:
    t = TEMPLATES.get(tag, TEMPLATES["other"])
    mode = t["comp"]
    if mode == "always":
        return True, _("Scheda tecnica: compressore sempre previsto su questa voce.")
    if mode == "never" or not a:
        return False, _("Non previsto per questo strumento.")
    limit = LRA_LIMIT_TAG.get(tag, LRA_LIMIT.get(t["group"], 10.0))
    if a["lra"] > limit:
        return True, _('Dinamica ampia: LRA {v1:.1f} dB > {limit:.0f} dB.').format(v1=a['lra'], limit=limit)
    if t["group"] in ("Basso", "Chitarre", "Tastiera") and a["crest_db"] > 20:
        return True, _('Picchi molto alti rispetto alla media (crest {v1:.1f} dB).').format(v1=a['crest_db'])
    return False, _('Dinamica regolare (LRA {v1:.1f} dB).').format(v1=a['lra'])


def suggest_comp_settings(tag: str, a: dict, peak_after_norm_db: float) -> dict:
    """Ratio, attack e release al centro dei valori della guida per lo strumento; la soglia viene
    calcolata sulla registrazione in modo che sulle parti forti (95° percentile dell'inviluppo) la
    riduzione sia al centro dell'obiettivo della guida (es. cassa 3-6 dB -> 4.5 dB)."""
    (r0, r1), (a0, a1), (l0, l1), (g0, g1) = comp_guide(tag)
    ratio = (r0 + r1) / 2
    if tag == "lead_vox" and a.get("lra", 0) > 12:
        ratio = r1                     # voce molto dinamica (urla): rapporto piu' deciso
    att = (a0 + a1) / 2
    rel = (l0 + l1) / 2
    gr = (g0 + g1) / 2
    loud = peak_after_norm_db + a.get("env_p95_rel", -3.0)
    thr = loud - gr / (1 - 1 / ratio)
    thr = max(min(thr, peak_after_norm_db - 2.0), peak_after_norm_db - 40.0)
    expected = max(0.0, loud - thr) * (1 - 1 / ratio)
    return {
        "comp_thr": round(thr, 1), "comp_ratio": round(ratio, 1), "comp_att": round(att, 1), "comp_rel": round(rel),
        "comp_makeup": round(min(expected * 0.5, 6.0), 1),     # make-up: stesso volume percepito prima/dopo
    }