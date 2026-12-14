"""Edit list non distruttiva: la timeline di una traccia come sequenza di segmenti del file sorgente.

Ogni segmento e' (sorgente, lunghezza): sorgente >= 0 e' il primo campione nel file, -1 e' silenzio.
I file originali non vengono mai modificati: tagli, silenzi e spostamenti cambiano solo questa lista.
"""

from __future__ import annotations

import bisect

import numpy as np

SILENCE = -1
_VERSION = [0]


def _next_version() -> int:
    _VERSION[0] += 1
    return _VERSION[0]


class Edl:
    def __init__(self, frames: int = 0, segments=None, cuts=None):
        self.segs: list[tuple[int, int]] = [tuple(s) for s in segments] if segments is not None else (
            [(0, int(frames))] if frames > 0 else [])
        self.cuts: list[int] = sorted(set(int(c) for c in (cuts or [])))   # divisioni (confini delle clip)
        self.version = _next_version()
        self._index()

    # ------------------------------------------------------------------ base
    def _index(self):
        self._normalize()
        self.starts = []
        t = 0
        for _, ln in self.segs:
            self.starts.append(t)
            t += ln
        self.length = t
        self.cuts = sorted(set(c for c in self.cuts if 0 < c < self.length))

    def _raw_index(self):
        self.starts = []
        t = 0
        for _s, ln in self.segs:
            self.starts.append(t)
            t += ln
        self.length = t

    def _normalize(self):
        out: list[tuple[int, int]] = []
        for src, ln in self.segs:
            if ln <= 0:
                continue
            if out:
                ps, pl = out[-1]
                if (ps == SILENCE and src == SILENCE) or (ps >= 0 and src >= 0 and ps + pl == src):
                    out[-1] = (ps, pl + ln)
                    continue
            out.append((int(src), int(ln)))
        while out and out[-1][0] == SILENCE:       # il silenzio in coda non serve
            out.pop()
        self.segs = out

    def _changed(self):
        self._index()
        self.version = _next_version()     # unico in tutto il programma (sicuro anche con annulla/ripeti)

    def copy(self) -> "Edl":
        e = Edl(segments=list(self.segs), cuts=list(self.cuts))
        e.version = self.version
        return e

    def to_list(self) -> list:
        return [list(s) for s in self.segs]

    def is_identity(self, frames: int) -> bool:
        return self.segs == [(0, frames)]

    # ------------------------------------------------------------------ clip (divisioni)
    def split(self, at: int):
        """Divide la traccia in due clip nel punto indicato (come "Dividi" di Audacity)."""
        if 0 < at < self.length and at not in self.cuts:
            self.cuts.append(int(at))
            self._changed()

    def clip_at(self, t: int) -> tuple[int, int]:
        """Clip (inizio, fine) che contiene il punto t: tra due divisioni, o l'intera traccia."""
        bounds = [0] + self.cuts + [self.length]
        i = max(0, min(bisect.bisect_right(bounds, t) - 1, len(bounds) - 2))
        return bounds[i], bounds[i + 1]

    def _silent_run(self, start: int, direction: int) -> int:
        """Silenzio contiguo prima (direction=-1) o dopo (+1) un punto; dopo la fine e' illimitato."""
        if direction > 0 and start >= self.length:
            return 1 << 62
        room = 0
        if direction < 0:
            for off, src, ln in reversed(list(self.pieces(0, start))):
                if src != SILENCE:
                    break
                room += ln
            return room
        for off, src, ln in self.pieces(start, self.length - start):
            if src != SILENCE:
                return room
            room += ln
        return 1 << 62                                      # silenzio fino in fondo: si puo' andare oltre

    def clip_move_limits(self, a: int, b: int) -> tuple[int, int]:
        """Spostamento possibile di una clip senza sovrapporsi ad altro audio: (min negativo, max positivo)."""
        return -self._silent_run(a, -1), self._silent_run(b, +1)

    def move_clip(self, a: int, b: int, delta: int):
        """Sposta la clip [a, b) di delta campioni dentro il silenzio che la circonda."""
        lo, hi = self.clip_move_limits(a, b)
        delta = int(max(lo, min(hi, delta)))
        if delta == 0 or b <= a:
            return 0
        clip = [(src, ln) for _o, src, ln in self.pieces(a, b - a)]
        cuts = [c for c in self.cuts if not (a <= c <= b)]
        new_a, new_b = a + delta, b + delta
        # tutte le operazioni senza normalizzare in mezzo (il silenzio in coda verrebbe tolto)
        i = self._split(a)
        j = self._split(b)
        self.segs[i:j] = [(SILENCE, b - a)]
        self._raw_index()
        if new_b > self.length:
            self.segs.append((SILENCE, new_b - self.length))
            self._raw_index()
        i = self._split(new_a)
        j = self._split(new_b)
        self.segs[i:j] = clip
        self.cuts = cuts + [new_a, new_b]
        self._changed()
        return delta

    @property
    def lead(self) -> int:
        """Silenzio iniziale (o 0): utile per mostrare gli spostamenti."""
        return self.segs[0][1] if self.segs and self.segs[0][0] == SILENCE else 0

    # ------------------------------------------------------------------ lettura
    def pieces(self, pos: int, n: int):
        """Pezzi che coprono [pos, pos+n): (offset nel blocco, sorgente o -1, lunghezza)."""
        end = min(pos + n, self.length)
        if pos >= end or not self.segs:
            return
        i = max(0, bisect.bisect_right(self.starts, max(pos, 0)) - 1)
        t = max(pos, 0)
        while t < end and i < len(self.segs):
            src, ln = self.segs[i]
            s0 = self.starts[i]
            a = t - s0
            take = min(ln - a, end - t)
            if take > 0:
                yield t - pos, (src + a if src >= 0 else SILENCE), take
                t += take
            i += 1

    # ------------------------------------------------------------------ modifiche
    def _split(self, t: int) -> int:
        """Divide il segmento che contiene t; restituisce l'indice del segmento che inizia in t."""
        if t <= 0:
            return 0
        if t >= self.length:
            return len(self.segs)
        i = bisect.bisect_right(self.starts, t) - 1
        s0 = self.starts[i]
        if s0 == t:
            return i
        src, ln = self.segs[i]
        a = t - s0
        left = (src, a)
        right = (src + a if src >= 0 else SILENCE, ln - a)
        self.segs[i:i + 1] = [left, right]
        self.starts[i:i + 1] = [s0, t]
        return i + 1

    def delete(self, a: int, b: int):
        """Rimuove [a, b) e richiude lo spazio (come "Elimina" di Audacity)."""
        a, b = max(0, a), min(b, self.length)
        if b <= a:
            return
        i = self._split(a)
        j = self._split(b)
        del self.segs[i:j]
        n = b - a
        self.cuts = [c if c < a else c - n for c in self.cuts if not (a < c < b)]
        self._changed()

    def silence(self, a: int, b: int):
        """Sostituisce [a, b) con silenzio, senza spostare il resto."""
        a, b = max(0, a), min(b, self.length)
        if b <= a:
            return
        i = self._split(a)
        j = self._split(b)
        self.segs[i:j] = [(SILENCE, b - a)]
        self._changed()

    def trim(self, a: int, b: int):
        """Tiene solo [a, b): prima diventa silenzio (sincronia salva), dopo viene eliminato."""
        b = min(b, self.length)
        if b < self.length:
            self.delete(b, self.length)
        if a > 0:
            self.silence(0, a)

    def shift(self, delta: int):
        """Sposta tutta la traccia: delta > 0 ritarda (silenzio in testa), delta < 0 anticipa."""
        if delta > 0:
            self.segs.insert(0, (SILENCE, int(delta)))
            self.cuts = [c + int(delta) for c in self.cuts]
            self._changed()
        elif delta < 0:
            self.delete(0, -int(delta))

    def insert_silence(self, at: int, n: int):
        if n <= 0:
            return
        at = min(max(0, at), self.length)
        i = self._split(at)
        self.segs.insert(i, (SILENCE, int(n)))
        self.cuts = [c if c < at else c + int(n) for c in self.cuts]
        self._changed()

    # ------------------------------------------------------------------ forma d'onda
    def map_peaks(self, peaks: np.ndarray, block: int) -> np.ndarray:
        """Picchi della sorgente (min/max per blocco) rimappati sulla timeline."""
        parts = []
        carry = 0
        for src, ln in self.segs:
            nb = (ln + carry) // block
            carry = (ln + carry) % block
            if nb <= 0:
                continue
            if src == SILENCE:
                parts.append(np.zeros((nb, 2), dtype=np.float32))
            else:
                b0 = src // block
                seg = peaks[b0:b0 + nb]
                if len(seg) < nb:
                    seg = np.concatenate([seg, np.zeros((nb - len(seg), 2), np.float32)])
                parts.append(seg)
        return np.concatenate(parts) if parts else np.zeros((1, 2), dtype=np.float32)
