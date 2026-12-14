"""Motore di mix: catena per traccia, rendering a blocchi (playback ed export), mix automatico."""

from __future__ import annotations

import threading

import numpy as np

from . import dsp
from .analyzer import analyze_track, recommend_compressor, suggest_comp_settings
from .stream import pool
from .templates import TEMPLATES, target_level, template_pan
from .mastering import MasterParams
from .track import ProjectSettings, TimelineReader, Track
from .i18n import _

try:
    import sounddevice as sd
    _SD_ERROR = None
except Exception as e:  # PortAudio mancante ecc.
    sd = None
    _SD_ERROR = str(e)


class _TrackState:
    """Stato di lettura/filtro di una traccia per uno specifico consumatore."""

    def __init__(self, track: Track):
        self.track = track
        self.reader = TimelineReader(track)
        self.next_pos = 0
        self.zi = np.zeros((dsp.N_SECTIONS, 2, track.channels))
        self.edl_version = track.edl.version

    def read(self, pos: int, n: int) -> np.ndarray:
        t = self.track
        if pos != self.next_pos or self.edl_version != t.edl.version:
            self.zi[:] = 0                      # salto o montaggio cambiato: riparti pulito
            self.edl_version = t.edl.version
        self.next_pos = pos + n
        return self.reader.read(pos, n)

    def close(self):
        self.reader.close()


class MixEngine:
    def __init__(self):
        self.tracks: list[Track] = []
        self.settings = ProjectSettings()
        self.master = MasterParams()
        self.lock = threading.RLock()

    # ----------------------------------------------------------------- info
    @property
    def sr(self) -> int:
        return self.settings.sr or 48000

    @property
    def length(self) -> int:
        return max((t.length for t in self.tracks), default=0)

    # ----------------------------------------------------------------- catena
    def process_track(self, t: Track, st: _TrackState, pos: int, n: int) -> np.ndarray:
        p = t.p
        x = st.read(pos, n)
        if p.polarity:
            x = -x
        g = dsp.db2lin(p.norm_db)
        if p.drive > 0:
            x = dsp.overdrive(x * g, p.drive)
            g = 1.0
        if p.comp_on:
            lin = t.comp_lin
            if lin is not None and t.comp_ready():
                x = x * dsp.curve_at(lin, pos, n, dsp.COMP_HOP)[:, None]
            g *= dsp.db2lin(p.comp_makeup)
        x, st.zi = dsp.sosfilt_active(t.sos, t.sos_mask, x, st.zi)
        m = dsp.pan_matrix(x.shape[1], p.pan, p.width) * (g * dsp.db2lin(p.gain_db))
        return (x @ m).astype(np.float32)

    def render(self, states: dict, pos: int, n: int, only: Track | None = None,
               meters: dict | None = None, parallel: bool = False) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float32)
        tracks = list(self.tracks)
        any_solo = any(t.p.solo for t in tracks)
        jobs = []
        for t in tracks:
            if only is not None and t is not only:
                continue
            st = states.get(t.uid)
            if st is None:
                st = states[t.uid] = _TrackState(t)
            if only is None and (t.p.mute or (any_solo and not t.p.solo)):
                st.next_pos = -1  # forza reset del filtro alla ripresa
                if meters is not None:
                    meters[t.uid] = (0.0, 0.0)
                continue
            jobs.append((t, st))
        if parallel and len(jobs) > 1:
            ys = list(pool().map(lambda j: self.process_track(j[0], j[1], pos, n), jobs))
        else:
            ys = [self.process_track(t, st, pos, n) for t, st in jobs]
        for (t, _u), y in zip(jobs, ys):
            if meters is not None:
                a = np.abs(y).max(axis=0) if len(y) else (0.0, 0.0)
                meters[t.uid] = (float(a[0]), float(a[1]))
            out += y
        out *= dsp.db2lin(self.settings.master_db)
        return out

    @staticmethod
    def close_states(states: dict):
        for st in states.values():
            st.close()
        states.clear()

    # ----------------------------------------------------------------- analisi / normalizzazione
    def analyze(self, progress=None, cancel=None, force=False):
        todo = [t for t in self.tracks if force or not t.analysis]
        for t in self.tracks:
            if t.analysis:
                t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, t.analysis)
        done = [0]

        def one(t):
            if cancel and cancel():
                return
            a = analyze_track(t, cancel)
            if a:
                t.analysis = a
                t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, a)
            done[0] += 1
            if progress:
                progress(done[0] / len(todo), _('Analisi {v1}').format(v1=t.p.name))

        list(pool().map(one, todo))
        if progress:
            progress(1.0, _("Analisi completata"))

    def normalize(self):
        s = self.settings
        for t in self.tracks:
            if not t.analysis:
                continue
            ref = t.analysis["robust_peak_db"] if s.norm_mode == "robust" else t.analysis["peak_db"]
            if ref < -90:
                continue
            t.p.norm_db = round(s.norm_target - ref, 2)
            t.p.normalized = True

    def peak_after_norm(self, t: Track) -> float:
        a = t.analysis or {}
        ref = a.get("robust_peak_db", 0.0) if self.settings.norm_mode == "robust" else a.get("peak_db", 0.0)
        return ref + t.p.norm_db

    def auto_mix(self, progress=None, cancel=None):
        s = self.settings
        for t in self.tracks:
            tpl = TEMPLATES.get(t.p.tag, TEMPLATES["other"])
            t.p.gain_db = round(target_level(t.p.tag), 1)
            t.p.pan = template_pan(t.p.tag, s.guitar_mode)
            t.p.width = tpl.get("width", 100)
            t.p.template_eq = True
            t.p.drive = tpl.get("drive", t.p.drive)
            if t.analysis:
                # i valori della guida per lo strumento vengono preparati su ogni traccia:
                # chi accende COMP a mano trova gia' ratio/attack/release giusti per quello strumento
                for k, v in suggest_comp_settings(t.p.tag, t.analysis, self.peak_after_norm(t)).items():
                    setattr(t.p, k, v)
                t.p.comp_on = bool(t.comp_recommended)
            t.rebuild_eq()
        # curve del compressore
        self.update_comp_curves(lambda f: progress and progress(0.3 * f, _("Compressori")), cancel)
        # rifinitura del master: picco del mix al target
        s.master_db = 0.0
        pk = self.measure_peak(lambda f: progress and progress(0.3 + 0.7 * f, _("Misura picco del mix")), cancel)
        if pk > 0:
            s.master_db = round(s.master_target - dsp.lin2db(pk), 1)
        if progress:
            progress(1.0, _("Mix automatico completato"))

    def update_comp_curves(self, progress=None, cancel=None):
        """Curve dei compressori non aggiornate, calcolate in parallelo."""
        todo = [t for t in self.tracks if t.p.comp_on and not t.comp_ready()]
        done = [0]

        def one(t):
            t.compute_comp_curve(cancel)
            done[0] += 1
            if progress:
                progress(done[0] / len(todo))

        list(pool().map(one, todo))

    def iter_render(self, progress=None, cancel=None, only=None, block: int = 1 << 17):
        """Rendering offline a blocchi grandi, tracce elaborate in parallelo."""
        states: dict = {}
        total = self.length
        try:
            for pos in range(0, total, block):
                if cancel and cancel():
                    break
                yield pos, self.render(states, pos, min(block, total - pos), only=only, parallel=True)
                if progress:
                    progress(min(1.0, (pos + block) / max(1, total)))
        finally:
            self.close_states(states)

    def measure_peak(self, progress=None, cancel=None) -> float:
        pk = 0.0
        for _u, y in self.iter_render(progress, cancel):
            pk = max(pk, float(np.abs(y).max()))
        return pk


class Player:
    """Riproduzione in tempo reale tramite sounddevice/PortAudio."""

    BLOCK = 1024

    def __init__(self, engine: MixEngine):
        self.engine = engine
        self.pos = 0
        self.playing = False
        self.stream = None
        self.states: dict = {}
        self.meters: dict = {}
        self.master_peak = (0.0, 0.0)
        self._seek_to = None
        self.error = _SD_ERROR

    @property
    def available(self) -> bool:
        return sd is not None

    def _callback(self, outdata, frames, time_info, status):
        try:
            if self._seek_to is not None:
                self.pos = self._seek_to
                self._seek_to = None
            y = self.engine.render(self.states, self.pos, frames, meters=self.meters)
            np.clip(y, -1.0, 1.0, out=y)
            outdata[:] = y
            self.master_peak = (float(np.abs(y[:, 0]).max()), float(np.abs(y[:, 1]).max()))
            self.pos += frames
            if self.pos >= self.engine.length:
                self.playing = False
                raise sd.CallbackStop
        except sd.CallbackStop:
            raise
        except Exception as e:  # non bloccare l'audio thread
            outdata[:] = 0
            self.error = str(e)

    def play(self):
        if not self.available or not self.engine.tracks:
            return False
        self.stop_stream()
        if self.pos >= self.engine.length:
            self.pos = 0
        try:
            self.stream = sd.OutputStream(samplerate=self.engine.sr, channels=2, dtype="float32",
                                          blocksize=self.BLOCK, callback=self._callback,
                                          finished_callback=self._finished)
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

    def stop_stream(self):
        self.playing = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        MixEngine.close_states(self.states)
        self.meters.clear()
        self.master_peak = (0.0, 0.0)

    def seek(self, frame: int):
        frame = max(0, min(int(frame), self.engine.length))
        if self.playing:
            self._seek_to = frame
        else:
            self.pos = frame

    def reset_track_states(self):
        """Da chiamare quando la lista tracce cambia durante la riproduzione."""
        if self.playing:
            was = self.pos
            self.stop_stream()
            self.pos = was
            self.play()
