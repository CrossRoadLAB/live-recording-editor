"""Riproduzione in tempo reale del master (con confronto A/B a parita' di loudness)."""

from __future__ import annotations

import numpy as np
import soundfile as sf

from . import dsp
from .mastering import HOP, LoudnessMeter, MasterChain, MasterParams

try:
    import sounddevice as sd
    _SD_ERROR = None
except Exception as e:
    sd = None
    _SD_ERROR = str(e)

SPEC_N = 4096


class MasterPlayer:
    BLOCK = 1024

    def __init__(self):
        self.src = None
        self.sr = 48000
        self.frames = 0
        self.p: MasterParams | None = None
        self.chain: MasterChain | None = None
        self.file = None
        self.stream = None
        self.pos = 0
        self.playing = False
        self.bypass = False          # True = ascolta il mix (A), False = master (B)
        self.match_db = 0.0          # guadagno per il confronto a parita' di loudness
        self.dirty = False
        self._seek_to = None
        self.error = _SD_ERROR
        self.reset_meters()

    @property
    def available(self) -> bool:
        return sd is not None

    def reset_meters(self):
        self.meter = LoudnessMeter(self.sr)
        self.peak = (0.0, 0.0)
        self.tp_max = 0.0
        self.tpd = dsp.TruePeakDetector(2)
        self.corr = 1.0
        self.comp_gr = 0.0
        self.lim_gr = 0.0
        self.spec = np.zeros(SPEC_N, dtype=np.float32)

    def set_source(self, path: str, p: MasterParams):
        self.stop()
        self.src = path
        info = sf.info(path)
        self.sr, self.frames = info.samplerate, info.frames
        self.p = p
        self.chain = MasterChain(p, self.sr)
        self.reset_meters()

    # ------------------------------------------------------------------ audio
    def _callback(self, outdata, frames, time_info, status):
        try:
            if self._seek_to is not None:
                self.pos = self._seek_to
                self._seek_to = None
                self.file.seek(min(self.pos, self.frames))
                self.chain.reset()
            if self.dirty:
                self.dirty = False
                self.chain.rebuild()
            x = np.zeros((frames, 2), dtype=np.float32)
            if self.pos < self.frames:
                r = self.file.read(min(frames, self.frames - self.pos), dtype="float32", always_2d=True)
                if r.shape[1] == 1:
                    r = np.repeat(r, 2, axis=1)
                x[:len(r)] = r[:, :2]
            pad = (-frames) % HOP
            xp = np.concatenate([x, np.zeros((pad, 2), np.float32)]) if pad else x
            y = self.chain.process(xp)[:frames]      # il master gira sempre (stato coerente per l'A/B)
            if self.bypass:
                y = np.clip(x * dsp.db2lin(self.match_db), -1, 1)
                self.comp_gr = self.lim_gr = 0.0
            else:
                self.comp_gr, self.lim_gr = self.chain.comp_gr, self.chain.lim_gr
            outdata[:] = y
            a = np.abs(y).max(axis=0)
            self.peak = (float(a[0]), float(a[1]))
            self.tp_max = max(self.tp_max, self.tpd.peak(y))
            self.meter.process(y)
            L, R = y[:, 0].astype(np.float64), y[:, 1].astype(np.float64)
            den = np.sqrt((L @ L) * (R @ R))
            if den > 1e-12:
                self.corr = 0.8 * self.corr + 0.2 * float((L @ R) / den)
            mid = (L + R) * 0.5
            self.spec = np.concatenate([self.spec[len(mid):], mid.astype(np.float32)])[-SPEC_N:]
            self.pos += frames
            if self.pos >= self.frames:
                self.playing = False
                raise sd.CallbackStop
        except Exception as e:
            if sd is not None and isinstance(e, sd.CallbackStop):
                raise
            outdata[:] = 0
            self.error = str(e)

    def play(self) -> bool:
        if not self.available or self.src is None:
            return False
        self.stop_stream()
        if self.pos >= self.frames:
            self.pos = 0
        self.file = sf.SoundFile(self.src)
        self.file.seek(self.pos)
        self.chain.reset()
        try:
            self.stream = sd.OutputStream(samplerate=self.sr, channels=2, dtype="float32", blocksize=self.BLOCK,
                                          callback=self._callback, finished_callback=self._finished)
            self.playing = True
            self.stream.start()
        except Exception as e:      # nessuna uscita audio, driver occupato da un altro programma...
            self.stream = None
            self.playing = False
            self.error = str(e)
            return False
        return True

    def _finished(self):
        self.playing = False

    def pause(self):
        self.stop_stream()

    def stop(self):
        self.stop_stream()
        self.pos = 0
        self.reset_meters()

    def stop_stream(self):
        self.playing = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        if self.file is not None:
            try:
                self.file.close()
            except Exception:
                pass
            self.file = None
        self.peak = (0.0, 0.0)

    def seek(self, frame: int):
        frame = max(0, min(int(frame), self.frames))
        if self.playing:
            self._seek_to = frame
        else:
            self.pos = frame

    def spectrum_db(self, freqs: np.ndarray) -> np.ndarray | None:
        """Spettro dell'uscita (1/6 di ottava) per il grafico dell'EQ."""
        if not self.playing:
            return None
        s = self.spec
        if not np.any(s):
            return None
        w = np.hanning(len(s))
        mag = np.abs(np.fft.rfft(s * w)) ** 2
        f = np.fft.rfftfreq(len(s), 1 / self.sr)
        out = np.empty(len(freqs))
        for i, fc in enumerate(freqs):
            lo, hi = fc / 2 ** (1 / 12), fc * 2 ** (1 / 12)
            sel = (f >= lo) & (f < hi)
            v = mag[sel].mean() if sel.any() else mag[int(np.argmin(np.abs(f - fc)))]
            out[i] = 10 * np.log10(max(v, 1e-12))
        return out - 20 * np.log10(w.sum() / 2)
