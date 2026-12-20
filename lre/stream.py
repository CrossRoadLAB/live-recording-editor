"""Strumenti per l'elaborazione in streaming: forma d'onda, picco robusto, pool di thread."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

OVERVIEW_POINTS = 4000
WORKERS = max(1, min(8, (os.cpu_count() or 2)))
_POOL: ThreadPoolExecutor | None = None

# Mentre si registra, i lavori pesanti in background (analisi, forme d'onda) si fermano: il disco
# e i processori servono alla registrazione. Riprendono da soli allo STOP.
RECORDING = threading.Event()


def wait_if_recording(cancel=None) -> bool:
    """Attende finche' e' in corso una registrazione. Ritorna True se nel frattempo il lavoro e' stato annullato."""
    while RECORDING.is_set():
        if cancel and cancel():
            return True
        time.sleep(0.2)
    return bool(cancel and cancel())


def pool() -> ThreadPoolExecutor:
    """Pool condiviso: numpy, scipy e libsndfile rilasciano il GIL, quindi le tracce vanno in parallelo."""
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="lre")
    return _POOL


class OverviewBuilder:
    """Min/max per la forma d'onda, calcolato mentre il file viene letto."""

    def __init__(self, total_frames: int, points: int = OVERVIEW_POINTS, bucket: int | None = None):
        self.bucket = bucket or max(1, int(np.ceil(total_frames / points)))
        self.rest = np.zeros(0, dtype=np.float32)
        self.mins: list = []
        self.maxs: list = []

    def feed(self, x: np.ndarray):
        m = x.mean(axis=1) if x.ndim == 2 else x
        if len(self.rest):
            m = np.concatenate([self.rest, m])
        k = len(m) // self.bucket * self.bucket
        if k:
            b = m[:k].reshape(-1, self.bucket)
            self.mins.append(b.min(axis=1))
            self.maxs.append(b.max(axis=1))
        self.rest = m[k:]

    def result(self) -> np.ndarray:
        if len(self.rest):
            self.mins.append(np.array([self.rest.min()]))
            self.maxs.append(np.array([self.rest.max()]))
            self.rest = np.zeros(0, dtype=np.float32)
        if not self.mins:
            return np.zeros((1, 2), dtype=np.float32)
        return np.stack([np.concatenate(self.mins), np.concatenate(self.maxs)], axis=1).astype(np.float32)


class TopK:
    """Tiene i K valori piu' alti visti (per il picco robusto senza istogrammi per campione)."""

    def __init__(self, k: int):
        self.k = max(1, int(k))
        self.vals = np.zeros(0, dtype=np.float32)

    def feed(self, a: np.ndarray):
        if len(self.vals) >= self.k:
            a = a[a > self.vals.min()]
        if not len(a):
            return
        v = np.concatenate([self.vals, a])
        if len(v) > self.k:
            v = np.partition(v, len(v) - self.k)[-self.k:]
        self.vals = v

    def kth(self) -> float:
        return float(self.vals.min()) if len(self.vals) else 0.0
