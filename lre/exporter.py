"""Esportazione: WAV 16/24, FLAC 16/24, MP3 128/256/320 - mix stereo o tracce singole."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from math import gcd

import numpy as np
import soundfile as sf

from . import dsp
from .engine import MixEngine
from .i18n import _

FORMATS = {
    "WAV 16 bit": ("wav", "PCM_16", 16),
    "WAV 24 bit": ("wav", "PCM_24", 24),
    "FLAC 16 bit": ("flac", "PCM_16", 16),
    "FLAC 24 bit": ("flac", "PCM_24", 24),
    "MP3 128 kbps": ("mp3", 128, 16),
    "MP3 256 kbps": ("mp3", 256, 16),
    "MP3 320 kbps": ("mp3", 320, 16),
}
MP3_RATES = (32000, 44100, 48000)
BLOCK = 1 << 17


def safe_name(s: str) -> str:
    s = re.sub(r"[^\w\s.\-]", "", s, flags=re.UNICODE).strip()
    return re.sub(r"\s+", " ", s) or "traccia"


_MP3_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_MP3_RATES = [44100, 48000, 32000, 0]


def _id3v23(title: str) -> bytes:
    """Tag ID3v2.3 minimo (titolo + software): molti lettori, incluso quello di Windows, lo cercano."""
    def frame(fid, text):
        body = b"\x01" + "\ufeff".encode("utf-16-le") + text.encode("utf-16-le")
        return fid.encode() + len(body).to_bytes(4, "big") + b"\x00\x00" + body
    frames = frame("TIT2", title) + frame("TSSE", "Live Recording Editor")
    n = len(frames)
    size = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    return b"ID3\x03\x00\x00" + size + frames


class _Mp3Writer:
    def __init__(self, path: str, sr: int, kbps: int):
        self.path = path
        self.sr = sr
        self.kbps = kbps
        self.tmp = None
        self.enc = None
        self.resampler = None
        try:
            import lameenc
        except ImportError:
            lameenc = None
        out_sr = sr if sr in MP3_RATES else (44100 if sr % 44100 == 0 else 48000)
        if out_sr != sr:
            self.resampler = _ChunkResampler(sr, out_sr)
        if lameenc is not None:
            self.enc = lameenc.Encoder()
            self.enc.set_bit_rate(kbps)
            self.enc.set_in_sample_rate(out_sr)
            self.enc.set_channels(2)
            self.enc.set_quality(2)
            self.f = open(path, "wb")
            self.f.write(_id3v23(os.path.splitext(os.path.basename(path))[0]))
            self.info_pos = None      # posizione del frame "Info" (scritto al primo frame audio)
            self.audio_bytes = 0
            self.frame_size = 0
        elif shutil.which("ffmpeg"):
            fd, self.tmp = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            self.sf = sf.SoundFile(self.tmp, "w", sr, 2, subtype="FLOAT")
        else:
            raise RuntimeError(_("Per l'MP3 serve il pacchetto 'lameenc' (pip install lameenc) oppure ffmpeg."))
        self.rng = np.random.default_rng(0)

    def write(self, y: np.ndarray):
        if self.enc is not None:
            if self.resampler:
                y = self.resampler.process(y)
            self._encode(y)
        else:
            self.sf.write(y)

    def _encode(self, y):
        if not len(y):
            return
        y = y + dsp.tpdf_dither(y.shape, 16, self.rng)
        pcm = (np.clip(y, -1.0, 32767 / 32768) * 32768).astype("<i2")
        self._out(self.enc.encode(pcm.tobytes()))

    def _out(self, data: bytes):
        data = bytes(data)
        if not data:
            return
        if self.info_pos is None:
            self._write_info_placeholder(data[:4])
        self.f.write(data)
        self.audio_bytes += len(data)

    def _write_info_placeholder(self, hdr: bytes):
        """Frame 'Info' (CBR) come quello di LAME: numero di frame e byte, compilato alla chiusura."""
        h = bytearray(hdr)
        h[2] &= 0xFD                                   # niente padding
        br = _MP3_BITRATES[h[2] >> 4]
        sr = _MP3_RATES[(h[2] >> 2) & 0x03]
        self.frame_size = 144 * br * 1000 // sr
        side = 17 if (h[3] >> 6) == 3 else 32          # MPEG-1: mono 17, stereo 32 byte di side info
        fr = bytearray(self.frame_size)
        fr[:4] = h
        o = 4 + side
        fr[o:o + 4] = b"Info"
        fr[o + 4:o + 8] = (3).to_bytes(4, "big")       # presenti: numero frame + numero byte
        self.info_off = o + 8
        self.info_pos = self.f.tell()
        self.f.write(bytes(fr))

    def close(self):
        if self.enc is not None:
            if self.resampler:
                self._encode(self.resampler.flush())
            self._out(self.enc.flush())
            if self.info_pos is not None:
                frames = round(self.audio_bytes / (self.frame_size or 1)) + 1
                total = self.audio_bytes + self.frame_size
                self.f.seek(self.info_pos + self.info_off)
                self.f.write(frames.to_bytes(4, "big") + total.to_bytes(4, "big"))
            self.f.close()
        else:
            self.sf.close()
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", self.tmp, "-codec:a", "libmp3lame",
                            "-b:a", f"{self.kbps}k", self.path], check=True)
            os.remove(self.tmp)


class _ChunkResampler:
    """Ricampionamento a blocchi con contesto (per MP3 da sorgenti 88.2/96/192 kHz)."""

    CTX = 4096

    def __init__(self, sr_in: int, sr_out: int):
        from scipy.signal import resample_poly
        self._rp = resample_poly
        g = gcd(sr_in, sr_out)
        self.up, self.down = sr_out // g, sr_in // g
        self.CTX = -(-4096 // self.down) * self.down
        self.buf = np.zeros((0, 2), dtype=np.float32)
        self.hist = np.zeros((self.CTX, 2), dtype=np.float32)

    def process(self, y: np.ndarray, final=False) -> np.ndarray:
        self.buf = np.concatenate([self.buf, y])
        n = len(self.buf) if final else (len(self.buf) - self.CTX) // self.down * self.down
        if n <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        right = self.buf[n:n + self.CTX]
        if len(right) < self.CTX:
            right = np.concatenate([right, np.zeros((self.CTX - len(right), 2), np.float32)])
        seg = np.concatenate([self.hist, self.buf[:n], right])
        r = self._rp(seg, self.up, self.down, axis=0)
        a = self.CTX * self.up // self.down
        out = r[a:a + n * self.up // self.down]
        tail = np.concatenate([self.hist, self.buf[:n]])[-self.CTX:]
        self.hist = tail
        self.buf = self.buf[n:]
        return out.astype(np.float32)

    def flush(self):
        return self.process(np.zeros((0, 2), np.float32), final=True)


class _PcmWriter:
    def __init__(self, path, sr, container, subtype, bits):
        self.f = sf.SoundFile(path, "w", sr, 2, subtype=subtype, format=container.upper())
        self.bits = bits
        self.rng = np.random.default_rng(0)

    def write(self, y):
        if self.bits == 16:
            y = y + dsp.tpdf_dither(y.shape, 16, self.rng)
        self.f.write(np.clip(y, -1.0, 1.0))

    def close(self):
        self.f.close()


def _writer(path, sr, fmt):
    container, q, bits = FORMATS[fmt]
    if container == "mp3":
        return _Mp3Writer(path, sr, q)
    return _PcmWriter(path, sr, container, q, bits)


def export(engine: MixEngine, out_dir: str, base_name: str, fmt: str, mix: bool, stems: bool,
           progress=None, cancel=None) -> dict:
    """Esporta il progetto. Restituisce un riepilogo {file, picchi, clip}."""
    os.makedirs(out_dir, exist_ok=True)
    ext = FORMATS[fmt][0]
    total = engine.length
    sr = engine.sr
    jobs = []
    if mix:
        jobs.append((None, os.path.join(out_dir, f"{safe_name(base_name)}.{ext}")))
    if stems:
        any_solo = any(t.p.solo for t in engine.tracks)
        for i, t in enumerate(engine.tracks):
            if t.p.mute or (any_solo and not t.p.solo):
                continue
            jobs.append((t, os.path.join(out_dir, f"{safe_name(base_name)} - {i + 1:02d} {safe_name(t.p.name)}.{ext}")))
    report = {"files": [], "clipped": []}
    for j, (only, path) in enumerate(jobs):
        w = _writer(path, sr, fmt)
        states: dict = {}
        peak = 0.0
        clipped = 0
        try:
            for pos in range(0, total, BLOCK):
                if cancel and cancel():
                    break
                y = engine.render(states, pos, min(BLOCK, total - pos), only=only, parallel=only is None)
                a = np.abs(y)
                peak = max(peak, float(a.max()))
                clipped += int((a > 1.0).sum())
                w.write(y)
                if progress:
                    label = "Mix stereo" if only is None else only.p.name
                    progress((j + pos / max(1, total)) / len(jobs), _('Esporto {label}').format(label=label))
        finally:
            w.close()
            MixEngine.close_states(states)
        if cancel and cancel():
            try:
                os.remove(path)
            except OSError:
                pass
            break
        report["files"].append((path, dsp.lin2db(peak)))
        if clipped:
            report["clipped"].append((os.path.basename(path), clipped))
    if progress:
        progress(1.0, _("Esportazione completata"))
    return report
