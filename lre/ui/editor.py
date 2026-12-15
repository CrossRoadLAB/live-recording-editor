"""Schermata EDITOR: tracce una sotto l'altra, zoom, selezione, tagli, allineamento, rinomina.

Il montaggio e' non distruttivo (edit list per traccia): mixer, mastering ed export leggono
automaticamente l'audio montato.
"""

from __future__ import annotations

import os

import math

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QSizePolicy, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollBar, QVBoxLayout, QWidget)

from ..templates import TEMPLATES
from ..track import PEAK_BLOCK, TimelineReader, Track
from . import theme
from .widgets import FlowLayout
from ..i18n import _, _ctx

HEADER_W = 200
RULER_H = 26
STEPS = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]


def fmt_t(sec: float, fine: bool = False) -> str:
    neg = sec < 0
    sec = abs(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    body = f"{int(m):02d}:{s:06.3f}" if fine else f"{int(m):02d}:{int(s):02d}"
    if h:
        body = f"{int(h)}:{body}"
    return ("-" if neg else "") + body


# ======================================================================= annulla / ripeti

class UndoStack:
    LIMIT = 100

    def __init__(self):
        self.undo: list = []
        self.redo: list = []

    @staticmethod
    def snapshot(tracks) -> dict:
        return {t.uid: (t.edl.copy(), t.p.name, t.p.polarity, t.path) for t in tracks}

    @staticmethod
    def _restore(snap, tracks):
        changed = []
        for t in tracks:
            if t.uid in snap:
                edl, name, pol, path = snap[t.uid]
                t.edl = edl.copy()
                t.p.name = name
                t.p.polarity = pol
                if path != t.path and os.path.exists(path):
                    t.swap_source(path)         # ELIMINA CLIP annullato/ripetuto: si torna all'altro file
                changed.append(t)
        return changed

    def push(self, tracks, label: str):
        self.undo.append((label, self.snapshot(tracks)))
        self.undo = self.undo[-self.LIMIT:]
        self.redo.clear()

    def do_undo(self, tracks):
        if not self.undo:
            return None, []
        label, snap = self.undo.pop()
        self.redo.append((label, self.snapshot(tracks)))
        return label, self._restore(snap, tracks)

    def do_redo(self, tracks):
        if not self.redo:
            return None, []
        label, snap = self.redo.pop()
        self.undo.append((label, self.snapshot(tracks)))
        return label, self._restore(snap, tracks)

    def clear(self):
        self.undo.clear()
        self.redo.clear()


# ======================================================================= vista timeline

class TimelineView(QWidget):
    """Righello + corsie delle tracce, disegnate su un livello in cache (veloce durante la riproduzione)."""

    selection_changed = Signal()
    view_changed = Signal()

    def __init__(self, page: "EditorPage"):
        super().__init__()
        self.page = page
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(200)
        self.spp = 4800.0           # campioni per pixel
        self.x0 = 0.0               # primo campione visibile
        self.lane_h = 92
        self.y_off = 0
        self.normalize_view = True
        self.mode = "select"        # select | shift
        self.sel: tuple[int, int] | None = None
        self.sel_uids: set[str] = set()
        self.cursor = 0
        self._layer: QPixmap | None = None
        self._dirty = True
        self._cols: dict = {}
        self._drag = None
        self.rename_edit = QLineEdit(self)
        self.rename_edit.hide()
        self.rename_edit.editingFinished.connect(self._rename_done)
        self._rename_track = None

    # ------------------------------------------------------------------ dati
    @property
    def tracks(self) -> list[Track]:
        return self.page.main.engine.tracks

    @property
    def sr(self) -> int:
        return self.page.main.engine.sr

    def wave_w(self) -> int:
        return max(10, self.width() - HEADER_W)

    def total(self) -> int:
        return max(self.page.main.engine.length, int(self.sr * 10))

    def x_of(self, s: float) -> float:
        return HEADER_W + (s - self.x0) / self.spp

    def s_of(self, x: float) -> int:
        return int(round(self.x0 + (x - HEADER_W) * self.spp))

    def lane_at(self, y: float) -> int:
        if y < RULER_H:
            return -1
        i = int((y - RULER_H + self.y_off) // self.lane_h)
        return i if 0 <= i < len(self.tracks) else -1

    def lane_rect(self, i: int) -> QRect:
        return QRect(0, RULER_H + i * self.lane_h - self.y_off, self.width(), self.lane_h)

    def content_h(self) -> int:
        return len(self.tracks) * self.lane_h

    def invalidate(self, cols: bool = False):
        if cols:
            self._cols.clear()
        self._dirty = True
        self.update()

    # ------------------------------------------------------------------ vista
    def set_view(self, x0: float | None = None, spp: float | None = None):
        if spp is not None:
            self.spp = float(min(max(spp, 0.05), max(1.0, self.total() / max(50, self.wave_w()) * 1.2)))
        if x0 is not None:
            self.x0 = x0
        max_x0 = max(0.0, self.total() * 1.05 - self.wave_w() * self.spp)
        self.x0 = float(min(max(self.x0, 0.0), max_x0))
        self._cols.clear()
        self.invalidate()
        self.view_changed.emit()

    def zoom(self, factor: float, anchor_s: float | None = None):
        if anchor_s is None:
            anchor_s = self.cursor if self.x_of(self.cursor) >= HEADER_W and self.x_of(self.cursor) <= self.width() \
                else self.x0 + self.wave_w() * self.spp / 2
        ax = self.x_of(anchor_s)
        new_spp = self.spp / factor
        self.set_view(spp=new_spp)
        self.set_view(x0=anchor_s - (ax - HEADER_W) * self.spp)

    def fit(self):
        self.set_view(x0=0, spp=self.total() * 1.02 / self.wave_w())

    def zoom_sel(self):
        if self.sel:
            a, b = self.sel
            self.set_view(spp=max(0.05, (b - a) * 1.1 / self.wave_w()))
            self.set_view(x0=a - (b - a) * 0.05)

    # ------------------------------------------------------------------ forma d'onda
    def _columns(self, t: Track, shift: int = 0):
        key = (t.uid, t.edl.version, round(self.x0 - shift, 3), round(self.spp, 6), self.wave_w())
        c = self._cols.get(key)
        if c is not None:
            return c
        w = self.wave_w()
        x0 = self.x0 - shift
        if self.spp >= 64:
            tl = t.timeline_peaks()
            edges = ((x0 + np.arange(w + 1) * self.spp) / PEAK_BLOCK).astype(np.int64)
            valid = (edges[:-1] >= 0) & (edges[:-1] < len(tl))
            mn = np.zeros(w, np.float32)
            mx = np.zeros(w, np.float32)
            if valid.any():
                e = np.clip(edges[:-1][valid], 0, len(tl) - 1)
                mn[valid] = np.minimum.reduceat(tl[:, 0], e)
                mx[valid] = np.maximum.reduceat(tl[:, 1], e)
            c = ("cols", mn, mx)
        else:
            s0 = int(math.floor(x0))
            n = int(w * self.spp) + 4
            r = TimelineReader(t)
            try:
                x = r.read(s0, n).mean(axis=1) if s0 + n > 0 else np.zeros(n, np.float32)
            finally:
                r.close()
            if self.spp >= 1:
                idx = (np.arange(w) * self.spp).astype(np.int64)
                c = ("cols", np.minimum.reduceat(x, idx), np.maximum.reduceat(x, idx))
            else:
                c = ("line", s0, x)
        if len(self._cols) > 400:
            self._cols.clear()
        self._cols[key] = c
        return c

    def _track_scale(self, t: Track) -> float:
        if not self.normalize_view:
            return 1.0
        tl = t.timeline_peaks()
        pk = float(max(np.abs(tl).max(), 1e-4)) if len(tl) else 1.0
        return 0.95 / pk

    # ------------------------------------------------------------------ disegno
    def _build_layer(self):
        w, h = self.width(), self.height()
        pm = QPixmap(max(1, w), max(1, h))
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self._draw_ruler(p)
        sel_uid = self.page.main.selected.uid if self.page.main.selected else None
        p.setClipRect(QRect(0, RULER_H, w, h - RULER_H))
        drag_shift = self._drag.get("delta", 0) if self._drag and self._drag.get("kind") == "shift" else 0
        for i, t in enumerate(self.tracks):
            r = self.lane_rect(i)
            if r.bottom() < RULER_H or r.top() > h:
                continue
            shift = drag_shift if self._drag and self._drag.get("uid") == t.uid else 0
            self._draw_lane(p, t, r, t.uid == sel_uid, shift)
        p.end()
        self._layer = pm
        self._dirty = False

    def _draw_ruler(self, p: QPainter):
        w = self.width()
        p.fillRect(QRect(0, 0, w, RULER_H), QColor(theme.PANEL))
        p.setPen(QColor(theme.BORDER))
        p.drawLine(0, RULER_H - 1, w, RULER_H - 1)
        sec_per_px = self.spp / self.sr
        step = next((s for s in STEPS if s / sec_per_px >= 90), STEPS[-1])
        fine = step < 1
        t0 = self.x0 / self.sr
        t = math.floor(t0 / step) * step
        p.setFont(theme.mono_font(8))
        while True:
            x = self.x_of(t * self.sr)
            if x > w:
                break
            if x >= HEADER_W:
                p.setPen(QColor("#3a3a40"))
                p.drawLine(int(x), RULER_H - 8, int(x), RULER_H - 1)
                p.setPen(QColor(theme.DIM))
                p.drawText(int(x) + 3, RULER_H - 9, fmt_t(t, fine))
                for k in range(1, 5):
                    xs = self.x_of((t + step * k / 5) * self.sr)
                    if HEADER_W <= xs <= w:
                        p.setPen(QColor("#2a2a2e"))
                        p.drawLine(int(xs), RULER_H - 4, int(xs), RULER_H - 1)
            t += step
        p.fillRect(QRect(0, 0, HEADER_W, RULER_H), QColor(theme.PANEL))
        p.setPen(QColor(theme.DIM))
        p.drawText(QRect(10, 0, HEADER_W - 10, RULER_H), Qt.AlignmentFlag.AlignVCenter,
                   _('{v0} TRACCE').format(v0=len(self.tracks)))

    def _draw_lane(self, p: QPainter, t: Track, r: QRect, selected: bool, shift: int):
        w = self.width()
        bg = QColor("#17171a" if selected else "#101012")
        p.fillRect(r, bg)
        # area oltre la fine della traccia
        x_end = self.x_of(t.length + shift)
        if x_end < w:
            p.fillRect(QRectF(max(HEADER_W, x_end), r.top(), w - max(HEADER_W, x_end), r.height()), QColor("#0a0a0b"))
        mid = r.top() + r.height() / 2
        half = r.height() / 2 - 6
        p.setPen(QColor("#222226"))
        p.drawLine(HEADER_W, int(mid), w, int(mid))
        # forma d'onda
        kind, *data = self._columns(t, shift)
        scale = self._track_scale(t) * half
        muted = t.p.mute
        col = QColor("#5a5a62" if muted else ("#d8d8dc" if selected else "#9a9aa2"))
        if kind == "cols":
            mn, mx = data
            xs = HEADER_W + np.arange(len(mn), dtype=np.float64)
            top = mid - np.clip(mx * scale, -half, half)
            bot = mid - np.clip(mn * scale, -half, half)
            bot = np.maximum(bot, top + 1)
            pts = [QPointF(x, y) for x, y in zip(xs, top)] + [QPointF(x, y) for x, y in zip(xs[::-1], bot[::-1])]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(QPolygonF(pts))
        else:
            s0, x = data
            xs = HEADER_W + (s0 + np.arange(len(x)) - (self.x0 - shift)) / self.spp
            ys = mid - np.clip(x * scale, -half, half)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(col, 1.2))
            p.drawPolyline(QPolygonF([QPointF(a, b) for a, b in zip(xs, ys)]))
            if self.spp < 0.25:
                p.setBrush(col)
                for a, b in zip(xs, ys):
                    p.drawEllipse(QPointF(a, b), 2, 2)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        # divisioni (confini delle clip)
        if t.edl.cuts:
            p.setPen(QPen(QColor(theme.WARN), 1, Qt.PenStyle.DashLine))
            for c in t.edl.cuts:
                xc = self.x_of(c + shift)
                if HEADER_W <= xc <= w:
                    p.drawLine(QPointF(xc, r.top() + 1), QPointF(xc, r.bottom() - 1))
                    p.setBrush(QColor(theme.WARN))
                    p.drawPolygon(QPolygonF([QPointF(xc - 4, r.top()), QPointF(xc + 4, r.top()), QPointF(xc, r.top() + 6)]))
                    p.setBrush(Qt.BrushStyle.NoBrush)
        # bordo inferiore
        p.setPen(QColor(theme.BORDER))
        p.drawLine(0, r.bottom(), w, r.bottom())
        # intestazione
        hr = QRect(0, r.top(), HEADER_W, r.height())
        p.fillRect(hr, QColor(theme.PANEL2 if selected else theme.PANEL))
        p.setPen(QColor(theme.ACCENT if selected else theme.BORDER))
        p.drawLine(HEADER_W - 1, r.top(), HEADER_W - 1, r.bottom())
        if selected:
            p.fillRect(QRect(0, r.top(), 3, r.height()), QColor(theme.ACCENT))
        idx = self.tracks.index(t) + 1
        p.setFont(theme.mono_font(9, True))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRect(10, r.top() + 6, HEADER_W - 20, 18), Qt.AlignmentFlag.AlignLeft,
                   f"{idx:02d} {t.p.name}"[:22])
        p.setFont(theme.mono_font(8))
        p.setPen(QColor(theme.DIM))
        tag = _(TEMPLATES.get(t.p.tag, TEMPLATES["other"])["short"])
        info = f"{tag}  {fmt_t(t.duration)}"
        if t.edl.lead:
            info += _('  +{v1:.0f}ms').format(v1=t.edl.lead / t.sr * 1000)
        p.drawText(QRect(10, r.top() + 24, HEADER_W - 20, 16), Qt.AlignmentFlag.AlignLeft, info)
        for key, (bx, label, on, oncol) in self._buttons(t, r).items():
            p.setPen(QColor(theme.BORDER))
            p.setBrush(QColor(oncol if on else theme.PANEL2))
            p.drawRect(bx)
            p.setPen(QColor(theme.BG if on else theme.TEXT))
            p.drawText(bx, Qt.AlignmentFlag.AlignCenter, label)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _buttons(self, t: Track, r: QRect) -> dict:
        y = r.top() + r.height() - 26
        if r.height() < 60:
            y = r.top() + r.height() - 22
        return {
            "mute": (QRect(10, y, 26, 18), _("M"), t.p.mute, theme.WARN),
            "solo": (QRect(40, y, 26, 18), _("S"), t.p.solo, theme.OK),
            "polarity": (QRect(70, y, 26, 18), "Ø", t.p.polarity, theme.PHASE),
        }

    def paintEvent(self, _u):
        if self._dirty or self._layer is None or self._layer.size() != self.size():
            self._build_layer()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._layer)
        h = self.height()
        # selezione
        if self.sel:
            a, b = self.sel
            xa, xb = max(HEADER_W, self.x_of(a)), min(self.width(), self.x_of(b))
            if xb > xa:
                for i, t in enumerate(self.tracks):
                    if self.page.all_tracks.isChecked() or t.uid in self.sel_uids:
                        r = self.lane_rect(i)
                        top = max(RULER_H, r.top())
                        p.fillRect(QRectF(xa, top, xb - xa, r.bottom() - top), QColor(255, 255, 255, 38))
                p.fillRect(QRectF(xa, 0, xb - xa, RULER_H), QColor(255, 255, 255, 30))
                p.setPen(QPen(QColor(theme.ACCENT), 1))
                p.drawLine(QPointF(xa, RULER_H), QPointF(xa, h))
                p.drawLine(QPointF(xb, RULER_H), QPointF(xb, h))
        # anteprima spostamento clip
        d = self._drag
        if d and d.get("kind") == "clip":
            idx = next((k for k, t in enumerate(self.tracks) if t.uid == d["uid"]), -1)
            if idx >= 0:
                r = self.lane_rect(idx)
                xa = self.x_of(d["a"] + d["delta"])
                xb = self.x_of(d["b"] + d["delta"])
                ox, ob = self.x_of(d["a"]), self.x_of(d["b"])
                p.fillRect(QRectF(max(HEADER_W, ox), r.top() + 2, max(0, ob - max(HEADER_W, ox)), r.height() - 4),
                           QColor(0, 0, 0, 120))
                p.setPen(QPen(QColor(theme.ACCENT), 1.5))
                p.setBrush(QColor(255, 255, 255, 40))
                p.drawRect(QRectF(max(HEADER_W, xa), r.top() + 2, max(2, xb - max(HEADER_W, xa)), r.height() - 4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                ms = d["delta"] / self.sr * 1000
                p.drawText(QPointF(max(HEADER_W, xa) + 6, r.top() + 16),
                           f"{ms:+.0f} ms" if abs(ms) < 10000 else f"{ms / 1000:+.2f} s")
        # cursore di modifica
        xc = self.x_of(self.cursor)
        if HEADER_W <= xc <= self.width():
            p.setPen(QPen(QColor(theme.WARN), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(xc, RULER_H), QPointF(xc, h))
        # testina di riproduzione
        xp = self.x_of(self.page.main.player.pos)
        if HEADER_W <= xp <= self.width():
            p.setPen(QPen(QColor(theme.ACCENT), 1.5))
            p.drawLine(QPointF(xp, 0), QPointF(xp, h))
            p.setBrush(QColor(theme.ACCENT))
            p.drawPolygon(QPolygonF([QPointF(xp - 5, 0), QPointF(xp + 5, 0), QPointF(xp, 7)]))
        p.end()

    def resizeEvent(self, e):
        self._cols.clear()
        self.invalidate()
        self.view_changed.emit()

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        self.setFocus()
        x, y = e.position().x(), e.position().y()
        lane = self.lane_at(y)
        main = self.page.main
        if y < RULER_H and x >= HEADER_W:                 # righello: sposta la testina
            self._drag = {"kind": "seek"}
            main.player.seek(self.s_of(x))
            self.update()
            return
        if lane < 0:
            return
        t = self.tracks[lane]
        r = self.lane_rect(lane)
        if x < HEADER_W:                                  # intestazione
            for key, (bx, *_r) in self._buttons(t, r).items():
                if bx.contains(int(x), int(y)):
                    setattr(t.p, key, not getattr(t.p, key))
                    main.on_track_changed(t, key)
                    s = main.strips.get(t.uid)
                    if s:
                        s.sync()
                    self.invalidate()
                    return
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.sel_uids ^= {t.uid}
            else:
                self.sel_uids = {t.uid}
            main.select(t)
            self.selection_changed.emit()
            self.update()
            return
        s = self.s_of(x)
        if self.mode == "shift":
            if t.edl.cuts:
                a, b = t.edl.clip_at(s)
                lo, hi = t.edl.clip_move_limits(a, b)
                self._drag = {"kind": "clip", "uid": t.uid, "x": x, "delta": 0, "a": a, "b": b, "lo": lo, "hi": hi,
                              "lane": lane}
            else:
                self._drag = {"kind": "shift", "uid": t.uid, "x": x, "delta": 0}
            main.select(t)
            return
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and self.sel:
            a, b = self.sel
            anchor = b if abs(s - a) < abs(s - b) else a
        else:
            anchor = s
            self.sel_uids = {t.uid}
        self._drag = {"kind": "sel", "anchor": anchor, "lane0": lane, "x": x}
        self.sel = (min(anchor, s), max(anchor, s))
        main.select(t)
        self.selection_changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        x, y = e.position().x(), e.position().y()
        if not self._drag:
            lane = self.lane_at(y)
            self.setCursor(Qt.CursorShape.SizeHorCursor if self.mode == "shift" and lane >= 0 and x > HEADER_W
                           else Qt.CursorShape.IBeamCursor if lane >= 0 and x > HEADER_W else Qt.CursorShape.ArrowCursor)
            return
        d = self._drag
        if d["kind"] == "seek":
            self.page.main.player.seek(max(0, self.s_of(x)))
            self.update()
        elif d["kind"] == "sel":
            s = max(0, self.s_of(min(max(x, HEADER_W), self.width())))
            a = d["anchor"]
            self.sel = (min(a, s), max(a, s))
            lane = self.lane_at(min(max(y, RULER_H + 1), self.height() - 1))
            if lane >= 0:
                lo, hi = sorted((d["lane0"], lane))
                self.sel_uids = {self.tracks[i].uid for i in range(lo, hi + 1)}
            # scorrimento automatico ai bordi
            if x > self.width() - 10:
                self.set_view(x0=self.x0 + 20 * self.spp)
            elif x < HEADER_W + 10 and self.x0 > 0:
                self.set_view(x0=self.x0 - 20 * self.spp)
            self.selection_changed.emit()
            self.update()
        elif d["kind"] == "shift":
            d["delta"] = int((x - d["x"]) * self.spp)
            self.invalidate()
        elif d["kind"] == "clip":
            d["delta"] = int(max(d["lo"], min(d["hi"], (x - d["x"]) * self.spp)))
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        if not d:
            return
        if d["kind"] == "sel" and abs(e.position().x() - d["x"]) < 3:
            # semplice clic: cursore + testina
            s = max(0, self.s_of(e.position().x()))
            self.sel = None
            self.cursor = s
            self.page.main.player.seek(s)
            self.selection_changed.emit()
            self.update()
        elif d["kind"] == "shift":
            if d["delta"]:
                t = next((x for x in self.tracks if x.uid == d["uid"]), None)
                if t:
                    self.page.shift_tracks([t], d["delta"])
            self.invalidate()
        elif d["kind"] == "clip":
            if d["delta"]:
                t = next((x for x in self.tracks if x.uid == d["uid"]), None)
                if t:
                    self.page.move_clip(t, d["a"], d["b"], d["delta"])
            self.update()

    def mouseDoubleClickEvent(self, e):
        x, y = e.position().x(), e.position().y()
        lane = self.lane_at(y)
        if lane < 0:
            return
        t = self.tracks[lane]
        r = self.lane_rect(lane)
        if x < HEADER_W and y < r.top() + 26:
            self._start_rename(t, r)
        elif x >= HEADER_W:
            self.sel = t.edl.clip_at(self.s_of(x)) if t.edl.cuts else (0, t.length)
            self.sel_uids = {t.uid}
            self.selection_changed.emit()
            self.update()

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        mods = e.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.25 if dy > 0 else 0.8, self.s_of(e.position().x()) if e.position().x() > HEADER_W else None)
        elif mods & Qt.KeyboardModifier.ShiftModifier or e.angleDelta().x():
            d = dy or e.angleDelta().x()
            self.set_view(x0=self.x0 - d / 120 * 80 * self.spp)
        else:
            self.page.vbar.setValue(self.page.vbar.value() - int(dy / 120 * self.lane_h / 2))
        e.accept()

    # ------------------------------------------------------------------ rinomina
    def _start_rename(self, t: Track, r: QRect):
        self._rename_track = t
        self.rename_edit.setGeometry(6, r.top() + 4, HEADER_W - 12, 22)
        self.rename_edit.setText(t.p.name)
        self.rename_edit.show()
        self.rename_edit.setFocus()
        self.rename_edit.selectAll()

    def _rename_done(self):
        t = self._rename_track
        self._rename_track = None
        self.rename_edit.hide()
        if t is not None:
            self.page.rename_track(t, self.rename_edit.text().strip())
        self.setFocus()


# ======================================================================= dialog allineamento

class AlignDialog(QDialog):
    def __init__(self, parent, results: list[dict], ref: Track):
        super().__init__(parent)
        self.setWindowTitle(_("Allineamento automatico"))
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        intro = QLabel(_("Riferimento: {v1}.  Gli spostamenti oltre 20 ms con buona confidenza sono selezionati: sono registrazioni partite in momenti diversi. Sotto i 20 ms e' quasi sempre il ritardo acustico tra microfoni (fa parte del suono): lascialo deselezionato.").format(v1=ref.p.name))
        intro.setWordWrap(True)
        intro.setProperty("dim", True)
        lay.addWidget(intro)
        grid = QGridLayout()
        for c, h in enumerate(("", _("TRACCIA"), _("RITARDO"), _("CONFIDENZA"))):
            lab = QLabel(h)
            lab.setProperty("dim", True)
            grid.addWidget(lab, 0, c)
        self.checks = []
        for i, r in enumerate(results, 1):
            cb = QCheckBox()
            cb.setChecked(r["apply"])
            grid.addWidget(cb, i, 0)
            grid.addWidget(QLabel(r["track"].p.name), i, 1)
            ms = r["ms"]
            grid.addWidget(QLabel(_('{ms:+.1f} ms').format(ms=ms) if abs(ms) < 1000 else _('{v0:+.3f} s').format(v0=ms / 1000)), i, 2)
            conf = QLabel(f"{r['conf'] * 100:.0f} %")
            conf.setStyleSheet(f"color:{theme.OK if r['conf'] >= 0.5 else theme.WARN if r['conf'] >= 0.25 else theme.CLIP};")
            grid.addWidget(conf, i, 3)
            self.checks.append((cb, r))
        lay.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(_("APPLICA"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(_("ANNULLA"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def chosen(self):
        return [r for cb, r in self.checks if cb.isChecked()]


class PhaseDialog(QDialog):
    """Risultato di IN FASE: ritardo e polarita' di ogni traccia rispetto al riferimento."""

    def __init__(self, parent, results: list[dict], ref: Track, sr: int):
        super().__init__(parent)
        self.setWindowTitle(_("Messa in fase"))
        self.setMinimumWidth(720)
        lay = QVBoxLayout(self)
        intro = QLabel(_("Riferimento: {v1}. Per ogni microfono che riprende la stessa sorgente si cerca, entro "
                         "+/-20 ms, lo spostamento e la polarita' con cui somma meglio. Le correzioni proposte "
                         "sono selezionate; le tracce di altri strumenti di solito non vanno toccate.").format(v1=ref.p.name))
        intro.setWordWrap(True)
        intro.setProperty("dim", True)
        lay.addWidget(intro)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        heads = ("", _("TRACCIA"), _("SPOSTAMENTO"), _("POLARITA'"), _("CORRELAZIONE ADESSO"), _("DOPO"))
        for c, h in enumerate(heads):
            lab = QLabel(h)
            lab.setProperty("dim", True)
            grid.addWidget(lab, 0, c)
        self.checks = []
        for i, r in enumerate(results, 1):
            cb = QCheckBox()
            cb.setChecked(r["apply"])
            grid.addWidget(cb, i, 0)
            grid.addWidget(QLabel(r["track"].p.name), i, 1)
            shift_ms = -r["ms"]
            if abs(shift_ms) < 0.05:
                txt = _("nessuno")
            else:
                cm = abs(shift_ms) * 34.3
                txt = (_("ritarda {ms:.2f} ms") if shift_ms > 0 else _("anticipa {ms:.2f} ms")).format(ms=abs(shift_ms))
                txt += f"  (~{cm:.0f} cm)"
            grid.addWidget(QLabel(txt), i, 2)
            pol = QLabel(_("INVERTI") if r["flip"] else _("ok"))
            if r["flip"]:
                pol.setStyleSheet(f"color:{theme.PHASE};")
            grid.addWidget(pol, i, 3)

            def corr_label(v):
                lab = QLabel(f"{v:+.2f}")
                lab.setStyleSheet(f"color:{theme.OK if v >= 0.3 else theme.WARN if v >= 0 else theme.CLIP};")
                return lab
            grid.addWidget(corr_label(r["before"]), i, 4)
            grid.addWidget(corr_label(r["after"]), i, 5)
            self.checks.append((cb, r))
        lay.addLayout(grid)
        note = QLabel(_("Correlazione: +1 = stesso segnale, 0 = nessuna relazione, valori negativi = si cancellano. "
                        "La polarita' si puo' cambiare anche a mano con il tasto Ø."))
        note.setWordWrap(True)
        note.setProperty("dim", True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(_("APPLICA"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(_("ANNULLA"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def chosen(self):
        return [r for cb, r in self.checks if cb.isChecked()]


# ======================================================================= pagina editor

class EditorPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("header")
        flow = FlowLayout(bar, hspacing=15, vspacing=6)    # i gruppi vanno a capo invece di tagliare le scritte
        flow.setContentsMargins(10, 6, 10, 6)
        groups = []

        def new_group():
            g = QWidget()
            gl = QHBoxLayout(g)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(5)
            flow.addWidget(g)
            groups.append(gl)
            return gl

        new_group()

        def btn(text, fn, tip, checkable=False):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.clicked.connect(fn)
            groups[-1].addWidget(b)
            return b

        self.b_sel = btn(_("SELEZIONE"), lambda: self.set_mode("select"), _("Seleziona un intervallo (trascina sulle tracce)"), True)
        self.b_shift = btn(_("SPOSTA"), lambda: self.set_mode("shift"), _("Trascina una traccia, o una clip creata con DIVIDI, nel tempo (allineamento manuale)"), True)
        self.b_sel.setChecked(True)
        new_group()
        self.b_del = btn(_("ELIMINA"), self.delete, _("Elimina la selezione e richiude lo spazio  [Canc]"))
        self.b_sil = btn(_("SILENZIO"), self.silence, _("Sostituisce la selezione con silenzio  [Ctrl+L]"))
        self.b_trim = btn(_("RITAGLIA"), self.trim, _("Tiene solo la selezione  [Ctrl+T]"))
        self.b_split = btn(_("DIVIDI"), self.split, _("Divide le tracce nel punto del cursore (o ai bordi della selezione) "
                                                      "in clip separate, spostabili con SPOSTA  [Ctrl+B]"))
        new_group()
        self.b_undo = btn(_ctx("undo", "ANNULLA"), self.undo, _("Annulla  [Ctrl+Z]"))
        self.b_redo = btn(_("RIPETI"), self.redo, _("Ripeti  [Ctrl+Y]"))
        new_group()
        self.b_align = btn(_("ALLINEA AUTO"), self.auto_align, _("Allinea le tracce alla traccia selezionata (cross-correlazione)"))
        self.b_declip = btn(_("ELIMINA CLIP"), self.declip,
                            _("Ricostruisce i picchi tagliati dalla saturazione (clipping) nelle tracce selezionate, "
                              "o in tutte. Crea una copia: gli originali restano intatti"))
        self.b_phase = btn(_("IN FASE"), self.phase_align,
                           _("Mette in fase i microfoni della stessa sorgente (batteria con gli overhead, rullante sopra/sotto, "
                             "basso DI/ampli): piccoli ritardi e polarita'. Riferimento: overhead o traccia selezionata"))
        new_group()
        btn("−", lambda: self.view.zoom(0.5), _("Riduci zoom  [Ctrl+3]  (Ctrl+rotella)"))
        btn("+", lambda: self.view.zoom(2.0), _("Aumenta zoom  [Ctrl+1]  (Ctrl+rotella)"))
        btn(_("SEL"), self.view_zoom_sel, _("Zoom sulla selezione  [Ctrl+E]"))
        btn(_("TUTTO"), lambda: self.view.fit(), _("Mostra tutto  [Ctrl+F]"))
        btn("↕−", lambda: self.lane_height(-20), _("Corsie piu' basse"))
        btn("↕+", lambda: self.lane_height(20), _("Corsie piu' alte"))
        new_group()
        self.all_tracks = QCheckBox(_("SU TUTTE LE TRACCE"))
        self.all_tracks.setChecked(True)
        self.all_tracks.setToolTip(_("Le modifiche si applicano a tutte le tracce (sincronia salva). "
                                   "Toglila per modificare solo le tracce selezionate."))
        self.all_tracks.toggled.connect(lambda _u: self.view.update())
        groups[-1].addWidget(self.all_tracks)
        self.c_norm = QCheckBox(_("ONDA NORMALIZZATA"))
        self.c_norm.setChecked(True)
        self.c_norm.setToolTip(_("Mostra ogni forma d'onda a tutta altezza (solo visualizzazione)"))
        self.c_norm.toggled.connect(self._norm_view)
        groups[-1].addWidget(self.c_norm)
        bar.setMinimumWidth(1)                  # non allarga la finestra sugli schermi stretti
        lay.addWidget(bar)

        mid = QHBoxLayout()
        mid.setSpacing(0)
        self.view = TimelineView(self)
        self.vbar = QScrollBar(Qt.Orientation.Vertical)
        self.vbar.valueChanged.connect(self._vscroll)
        mid.addWidget(self.view, 1)
        mid.addWidget(self.vbar)
        lay.addLayout(mid, 1)
        self.hbar = QScrollBar(Qt.Orientation.Horizontal)
        self.hbar.valueChanged.connect(self._hscroll)
        lay.addWidget(self.hbar)

        foot = QFrame()
        foot.setObjectName("header")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(10, 4, 10, 4)
        self.sel_lbl = QLabel("")
        self.sel_lbl.setFont(theme.mono_font(9, True))
        fl.addWidget(self.sel_lbl)
        fl.addStretch(1)
        hint = QLabel(_("trascina = seleziona · Maiusc+clic = estendi · doppio clic sul nome = rinomina · "
                      "Ctrl+rotella = zoom · Maiusc+rotella = scorri"))
        hint.setProperty("dim", True)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # si accorcia se manca spazio
        hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        fl.addWidget(hint, 1)
        lay.addWidget(foot)

        self.view.selection_changed.connect(self._sel_info)
        self.view.view_changed.connect(self._sync_bars)
        self._updating_bars = False

        for seq, fn in ((QKeySequence.StandardKey.Delete, self.delete), (Qt.Key.Key_Backspace, self.delete),
                        ("Ctrl+L", self.silence), ("Ctrl+T", self.trim), ("Ctrl+B", self.split),
                        (QKeySequence.StandardKey.Undo, self.undo), ("Ctrl+Y", self.redo),
                        (QKeySequence.StandardKey.Redo, self.redo),
                        ("Ctrl+1", lambda: self.view.zoom(2.0)), ("Ctrl+3", lambda: self.view.zoom(0.5)),
                        ("Ctrl+E", self.view_zoom_sel), ("Ctrl+F", lambda: self.view.fit()),
                        ("Ctrl+A", self.select_all)):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            a.triggered.connect(fn)
            self.addAction(a)
        self._first = True
        self._update_buttons()

    # ------------------------------------------------------------------ stato
    def refresh(self, fit=False):
        if fit or self._first:
            self._first = False
            self.view.fit()
        self.view.invalidate(cols=True)
        self._sync_bars()
        self._sel_info()
        self._update_buttons()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh(fit=self._first)

    def set_mode(self, mode):
        self.view.mode = mode
        self.b_sel.setChecked(mode == "select")
        self.b_shift.setChecked(mode == "shift")

    def lane_height(self, d):
        self.view.lane_h = int(min(240, max(44, self.view.lane_h + d)))
        self.view.invalidate()
        self._sync_bars()

    def _norm_view(self, on):
        self.view.normalize_view = on
        self.view.invalidate()

    def _sync_bars(self):
        v = self.view
        self._updating_bars = True
        total_px = int(v.total() * 1.05 / v.spp)
        self.hbar.setRange(0, max(0, total_px - v.wave_w()))
        self.hbar.setPageStep(v.wave_w())
        self.hbar.setSingleStep(max(1, v.wave_w() // 20))
        self.hbar.setValue(int(v.x0 / v.spp))
        avail = max(0, v.height() - RULER_H)
        self.vbar.setRange(0, max(0, v.content_h() - avail))
        self.vbar.setPageStep(avail)
        self.vbar.setSingleStep(v.lane_h // 3)
        self._updating_bars = False

    def _hscroll(self, val):
        if not self._updating_bars:
            self.view.set_view(x0=val * self.view.spp)

    def _vscroll(self, val):
        self.view.y_off = val
        self.view.invalidate()

    def _sel_info(self):
        v = self.view
        sr = self.main.engine.sr
        if v.sel:
            a, b = v.sel
            self.sel_lbl.setText(_('SELEZIONE  {v1}  ->  {v3}   DURATA {v5}').format(v1=fmt_t(a / sr, True), v3=fmt_t(b / sr, True), v5=fmt_t((b - a) / sr, True)))
        else:
            self.sel_lbl.setText(_('CURSORE  {v1}').format(v1=fmt_t(v.cursor / sr, True)))
        self._update_buttons()

    def _update_buttons(self):
        has_sel = self.view.sel is not None and self.view.sel[1] > self.view.sel[0]
        for b in (self.b_del, self.b_sil, self.b_trim):
            b.setEnabled(has_sel)
        u = self.main.undo
        self.b_undo.setEnabled(bool(u.undo))
        self.b_redo.setEnabled(bool(u.redo))
        self.b_undo.setToolTip(_('Annulla: {v1}  [Ctrl+Z]').format(v1=u.undo[-1][0]) if u.undo else _("Niente da annullare"))
        self.b_redo.setToolTip(_('Ripeti: {v1}  [Ctrl+Y]').format(v1=u.redo[-1][0]) if u.redo else _("Niente da ripetere"))
        self.b_align.setEnabled(len(self.main.engine.tracks) > 1)

    def view_zoom_sel(self):
        self.view.zoom_sel()

    def select_all(self):
        v = self.view
        v.sel = (0, self.main.engine.length)
        v.sel_uids = {t.uid for t in v.tracks}
        v.update()
        self._sel_info()

    def on_tick(self):
        """Chiamato dal timer della finestra principale: testina e scorrimento durante l'ascolto."""
        if not self.isVisible():
            return
        v = self.view
        pl = self.main.player
        if pl.playing:
            xp = v.x_of(pl.pos)
            if xp > v.width() - 30 or xp < HEADER_W:
                v.set_view(x0=pl.pos - v.wave_w() * v.spp * 0.1)
            v.update()

    # ------------------------------------------------------------------ modifiche
    def targets(self) -> list[Track]:
        v = self.view
        if self.all_tracks.isChecked():
            return list(v.tracks)
        return [t for t in v.tracks if t.uid in v.sel_uids]

    def _edit(self, label: str, tracks: list[Track], fn):
        if not tracks:
            self.main.status(_("Nessuna traccia selezionata."))
            return
        self.main.undo.push(self.main.engine.tracks, label)
        for t in tracks:
            e = t.edl.copy()          # modifica su copia, poi sostituzione atomica (sicuro durante l'ascolto)
            fn(e, t)
            t.edl = e
        self.main.on_edit(tracks, label)
        self.refresh()

    def delete(self):
        if not self.view.sel:
            return
        a, b = self.view.sel
        self._edit(_('Elimina {v1}').format(v1=fmt_t((b - a) / self.main.engine.sr, True)), self.targets(), lambda e, t: e.delete(a, b))
        self.view.sel = None
        self.view.cursor = a
        self._sel_info()

    def silence(self):
        if not self.view.sel:
            return
        a, b = self.view.sel
        self._edit(_("Silenzio"), self.targets(), lambda e, t: e.silence(a, b))

    def split(self):
        v = self.view
        points = list(v.sel) if v.sel and v.sel[1] > v.sel[0] else [v.cursor]
        points = [p for p in points if p > 0]
        if not points:
            self.main.status(_("Metti il cursore (clic sulla traccia) dove vuoi dividere."))
            return
        self._edit(_("Dividi"), self.targets(), lambda e, t: [e.split(p) for p in points])
        self.main.status(_("Tracce divise. Con SPOSTA trascini la singola clip; doppio clic la seleziona."))

    def move_clip(self, t, a: int, b: int, delta: int):
        ms = delta / self.main.engine.sr * 1000
        self._edit(_("Sposta clip {ms:+.0f} ms").format(ms=ms), [t], lambda e, tr: e.move_clip(a, b, delta))

    def trim(self):
        if not self.view.sel:
            return
        a, b = self.view.sel
        self._edit(_("Ritaglia"), self.targets(), lambda e, t: e.trim(a, b))

    def shift_tracks(self, tracks: list[Track], delta: int):
        ms = delta / self.main.engine.sr * 1000
        self._edit(_('Sposta {ms:+.0f} ms').format(ms=ms), tracks, lambda e, t: e.shift(delta))

    def rename_track(self, t: Track, name: str):
        if not name or name == t.p.name:
            return
        self.main.undo.push(self.main.engine.tracks, _('Rinomina {v1}').format(v1=t.p.name))
        t.p.name = name
        self.main.on_track_changed(t, "name")
        self.view.invalidate()
        self._update_buttons()

    def undo(self):
        label, changed = self.main.undo.do_undo(self.main.engine.tracks)
        if label:
            self._after_history(changed, _('Annullato: {label}').format(label=label))

    def redo(self):
        label, changed = self.main.undo.do_redo(self.main.engine.tracks)
        if label:
            self._after_history(changed, _('Ripetuto: {label}').format(label=label))

    def _after_history(self, changed, msg):
        for t in changed:
            self.main.on_track_changed(t, "name")
        self.main.on_edit(changed, msg)
        self.refresh()

    def declip(self):
        sel = [t for t in self.main.engine.tracks if t.uid in self.view.sel_uids] if self.view.sel_uids else []
        self.main.declip_tracks(sel or list(self.main.engine.tracks))

    def phase_align(self):
        main = self.main
        tracks = main.engine.tracks
        if len(tracks) < 2:
            return
        from ..phase import analyze_phase, default_reference
        ref = default_reference(tracks, main.selected)
        sr = main.engine.sr

        def work(job):
            return analyze_phase(tracks, ref, lambda f: job.progress.emit(f, _('Fase rispetto a {v1}').format(v1=ref.p.name)),
                                 job.cancelled)

        def done(res, cancelled):
            if cancelled or not res:
                main.status(_("Messa in fase annullata."))
                return
            dlg = PhaseDialog(self, res, ref, sr)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            chosen = dlg.chosen()
            if not chosen:
                main.status(_("Nessuna correzione applicata."))
                return
            shifts = {r["track"].uid: -r["lag"] for r in chosen}
            flips = {r["track"].uid for r in chosen if r["flip"]}

            def apply(e, t):
                if shifts[t.uid]:
                    e.shift(shifts[t.uid])
                if t.uid in flips:
                    t.p.polarity = not t.p.polarity
            self._edit(_("In fase"), [r["track"] for r in chosen], apply)
            for t in [r["track"] for r in chosen]:
                s = main.strips.get(t.uid)
                if s:
                    s.sync()
            main.status(_('In fase con {v1}: {n} tracce corrette ({f} con polarita\' invertita).').format(
                v1=ref.p.name, n=len(chosen), f=len(flips)))

        main.run_job(work, done, _('Messa in fase (riferimento: {v1})...').format(v1=ref.p.name))

    def auto_align(self):
        main = self.main
        tracks = main.engine.tracks
        if len(tracks) < 2:
            return
        ref = main.selected or tracks[0]
        from ..align import analyze_alignment

        def work(job):
            return analyze_alignment(tracks, ref, lambda f: job.progress.emit(f, _('Allineamento a {v1}').format(v1=ref.p.name)),
                                     job.cancelled)

        def done(res, cancelled):
            if cancelled or not res:
                main.status(_("Allineamento annullato."))
                return
            dlg = AlignDialog(self, res, ref)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            chosen = dlg.chosen()
            if not chosen:
                main.status(_("Nessuno spostamento applicato."))
                return
            lags = {r["track"].uid: r["lag"] for r in chosen}
            self._edit(_("Allineamento automatico"), [r["track"] for r in chosen],
                       lambda e, t: e.shift(-lags[t.uid]))
            main.status(_('Allineate {v1} tracce a {v3}.').format(v1=len(chosen), v3=ref.p.name))

        main.run_job(work, done, _('Allineamento automatico (riferimento: {v1})...').format(v1=ref.p.name))

