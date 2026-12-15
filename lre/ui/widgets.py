"""Widget personalizzati: meter, forma d'onda, curva EQ, strip del mixer, job in background."""

from __future__ import annotations

import math
import threading
import time
import traceback

import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
                               QStyledItemDelegate,
                               QSlider, QVBoxLayout, QWidget)

from .. import dsp
from ..templates import TAG_ORDER, TEMPLATES
from . import theme
from ..i18n import _

METER_FLOOR = -60.0


def db_to_meter(db: float) -> float:
    return max(0.0, min(1.0, (db - METER_FLOOR) / -METER_FLOOR))


# ======================================================================= job

class Job(QObject):
    """Esegue una funzione in un thread; progress(fraction, text) e cancel() disponibili."""

    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def cancelled(self) -> bool:
        return self._cancel

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            res = self.fn(self, *self.args, **self.kwargs)
            self.done.emit(res)
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(str(e))


# ======================================================================= barra di avanzamento

class ProgressBar(QProgressBar):
    """Barra con percentuale e tempo rimanente stimato."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 1000)
        self.setTextVisible(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFormat("0%")
        self.t0 = None
        self._eta = None

    def start(self):
        self.t0 = time.monotonic()
        self._eta = None
        self.setValue(0)
        self.setFormat("0%")
        self.show()

    def set_fraction(self, f: float):
        f = max(0.0, min(1.0, f))
        self.setValue(int(f * 1000))
        text = f"{f * 100:.0f}%"
        if self.t0 is not None and f > 0.02:
            el = time.monotonic() - self.t0
            eta = el * (1 - f) / f
            self._eta = eta if self._eta is None else 0.8 * self._eta + 0.2 * eta
            if el > 2 and self._eta > 1:
                m, sec = divmod(int(self._eta + 0.5), 60)
                text += f"  ·  ~{m}:{sec:02d}"
        self.setFormat(text)


# ======================================================================= meter

class LevelMeter(QWidget):
    """Meter verticale (mono o stereo) con peak hold."""

    def __init__(self, channels=1, parent=None, horizontal=False):
        super().__init__(parent)
        self.channels = channels
        self.horizontal = horizontal
        self.levels = [0.0] * channels
        self.holds = [0.0] * channels
        self.hold_t = [0] * channels
        if horizontal:
            self.setFixedHeight(4 + 6 * channels)
            self.setMinimumWidth(120)
        else:
            self.setFixedWidth(4 + 5 * channels)

    def set_peaks(self, peaks):
        for i, p in enumerate(peaks[: self.channels]):
            v = db_to_meter(dsp.lin2db(p))
            self.levels[i] = max(v, self.levels[i] - 0.025)
            if v >= self.holds[i]:
                self.holds[i], self.hold_t[i] = v, 40
            elif self.hold_t[i] > 0:
                self.hold_t[i] -= 1
            else:
                self.holds[i] = max(0.0, self.holds[i] - 0.01)
        self.update()

    def reset(self):
        """Azzera subito livello e picco (senza la discesa graduale)."""
        self.levels = [0.0] * self.channels
        self.holds = [0.0] * self.channels
        self.hold_t = [0] * self.channels
        self.update()

    def paintEvent(self, _u):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#050506"))
        n = self.channels
        for i in range(n):
            lv, hd = self.levels[i], self.holds[i]
            if self.horizontal:
                h = (self.height() - 2 - (n - 1)) / n
                y = 1 + i * (h + 1)
                w = self.width() - 2
                self._bar_h(p, QRectF(1, y, w, h), lv, hd)
            else:
                w = (self.width() - 2 - (n - 1)) / n
                x = 1 + i * (w + 1)
                h = self.height() - 2
                self._bar_v(p, QRectF(x, 1, w, h), lv, hd)
        p.end()

    @staticmethod
    def _color(frac):
        db = METER_FLOOR * (1 - frac)
        if db > -0.1:
            return QColor(theme.CLIP)
        if db > -6:
            return QColor(theme.WARN)
        return QColor(theme.OK)

    def _bar_v(self, p, r, lv, hd):
        # segmenti colorati
        for lo, hi, col in ((0, db_to_meter(-6), theme.OK), (db_to_meter(-6), db_to_meter(-0.1), theme.WARN),
                            (db_to_meter(-0.1), 1.0, theme.CLIP)):
            a = min(lv, hi)
            if a > lo:
                p.fillRect(QRectF(r.x(), r.bottom() - r.height() * a, r.width(), r.height() * (a - lo)), QColor(col))
        if hd > 0.01:
            y = r.bottom() - r.height() * hd
            p.fillRect(QRectF(r.x(), y, r.width(), 1.5), self._color(hd))

    def _bar_h(self, p, r, lv, hd):
        for lo, hi, col in ((0, db_to_meter(-6), theme.OK), (db_to_meter(-6), db_to_meter(-0.1), theme.WARN),
                            (db_to_meter(-0.1), 1.0, theme.CLIP)):
            a = min(lv, hi)
            if a > lo:
                p.fillRect(QRectF(r.x() + r.width() * lo, r.y(), r.width() * (a - lo), r.height()), QColor(col))
        if hd > 0.01:
            p.fillRect(QRectF(r.x() + r.width() * hd - 1, r.y(), 1.5, r.height()), self._color(hd))


# ======================================================================= forma d'onda

class WaveformView(QWidget):
    seek_requested = Signal(float)   # frazione 0..1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.overview = None
        self.frac = 0.0
        self.duration = 0.0
        self.label = ""
        self.setMinimumHeight(54)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_track(self, overview, duration, label=""):
        self.overview = overview
        self.duration = duration
        self.label = label
        self.update()

    def set_position(self, frac):
        if abs(frac - self.frac) > 1e-5:
            self.frac = frac
            self.update()

    def mousePressEvent(self, e):
        self._seek(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._seek(e)

    def _seek(self, e):
        self.seek_requested.emit(max(0.0, min(1.0, e.position().x() / max(1, self.width()))))

    def paintEvent(self, _u):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor("#08080a"))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawRect(r.adjusted(0, 0, -1, -1))
        mid = r.height() / 2
        w = r.width()
        px = int(self.frac * w)
        if self.overview is not None and len(self.overview) > 1:
            ov = self.overview
            idx = np.linspace(0, len(ov) - 1, max(2, w)).astype(int)
            mn = ov[idx, 0]
            mx = ov[idx, 1]
            peak = max(1e-6, float(np.abs(ov).max()))
            scale = (r.height() / 2 - 4) / peak
            played, rest = QColor("#c8c8cc"), QColor("#4a4a50")
            for x in range(len(idx)):
                p.setPen(played if x < px else rest)
                p.drawLine(x, int(mid - mx[x] * scale), x, int(mid - mn[x] * scale))
        else:
            p.setPen(QColor(theme.DIM))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, _("trascina qui i file audio"))
        # marcatori di tempo
        if self.duration > 0:
            step = next(s for s in (1, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)
                        if self.duration / s <= 16)
            p.setPen(QColor("#2c2c31"))
            t = step
            while t < self.duration:
                x = int(t / self.duration * w)
                p.drawLine(x, r.height() - 5, x, r.height())
                t += step
        p.setPen(QPen(QColor(theme.ACCENT), 1))
        p.drawLine(px, 0, px, r.height())
        if self.label:
            p.setPen(QColor(theme.DIM))
            p.drawText(QRectF(6, 2, w - 12, 14), Qt.AlignmentFlag.AlignLeft, self.label)
        p.end()


# ======================================================================= curva EQ

class EqCurve(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.sos = None
        self.sr = 48000
        self.freqs = np.geomspace(20, 20000, 220)
        self.setMinimumHeight(70)

    def set_sos(self, sos, sr):
        self.sos, self.sr = sos, sr
        self.update()

    def paintEvent(self, _u):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, QColor("#08080a"))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawRect(r)
        rng = 18.0

        def fx(f):
            return r.left() + (math.log10(f) - math.log10(20)) / 3.0 * r.width()

        def fy(db):
            return r.center().y() - db / rng * (r.height() / 2 - 4)

        p.setPen(QPen(QColor("#1d1d21"), 1))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            p.drawLine(QPointF(fx(f), r.top()), QPointF(fx(f), r.bottom()))
        for db in (-12, -6, 6, 12):
            p.drawLine(QPointF(r.left(), fy(db)), QPointF(r.right(), fy(db)))
        p.setPen(QPen(QColor("#33333a"), 1))
        p.drawLine(QPointF(r.left(), fy(0)), QPointF(r.right(), fy(0)))
        p.setPen(QColor(theme.DIM))
        for f, s in ((100, "100"), (1000, "1k"), (10000, "10k")):
            p.drawText(QPointF(fx(f) + 2, r.bottom() - 3), s)
        if self.sos is not None:
            resp = dsp.sos_response_db(self.sos, self.freqs, self.sr)
            path = QPainterPath()
            for i, (f, db) in enumerate(zip(self.freqs, resp)):
                pt = QPointF(fx(f), fy(max(-rng, min(rng, db))))
                path.moveTo(pt) if i == 0 else path.lineTo(pt)
            p.setPen(QPen(QColor(theme.ACCENT), 1.6))
            p.drawPath(path)
        p.end()


# ======================================================================= strip

class _TagDelegate(QStyledItemDelegate):
    """Nell'elenco aperto mostra sigla + nome completo; la casella chiusa resta con la sola sigla."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        full = index.data(Qt.ItemDataRole.UserRole + 1)
        if full:
            option.text = full


class TagCombo(QComboBox):
    """Scelta dello strumento, raggruppata per sezione (batteria, basso, chitarre...)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_TagDelegate(self))
        group = None
        width = 0
        fm = self.fontMetrics()
        for k in TAG_ORDER:
            t = TEMPLATES[k]
            if group is not None and t["group"] != group:
                self.insertSeparator(self.count())
            group = t["group"]
            full = f"{_(t['short']):<7} {_(t['label'])}"
            self.addItem(_(t["short"]), k)
            i = self.count() - 1
            self.setItemData(i, full, Qt.ItemDataRole.UserRole + 1)
            self.setItemData(i, _(t["notes"]), Qt.ItemDataRole.ToolTipRole)
            width = max(width, fm.horizontalAdvance(full))
        self.view().setMinimumWidth(width + 48)


MIME_TRACK = "application/x-lre-track"


class MixerBox(QWidget):
    """Contenitore delle strip: accetta il trascinamento per riordinare i canali."""

    moved = Signal(str, int)        # uid traccia, nuova posizione

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.marker_x = None

    def _index_at(self, x: float) -> int:
        strips = [w for w in self.findChildren(ChannelStrip) if w.isVisible()]
        strips.sort(key=lambda w: w.x())
        for i, w in enumerate(strips):
            if x < w.x() + w.width() / 2:
                return i
        return len(strips)

    def _marker(self, idx):
        strips = sorted([w for w in self.findChildren(ChannelStrip) if w.isVisible()], key=lambda w: w.x())
        if not strips:
            return None
        if idx < len(strips):
            return strips[idx].x() - 4
        return strips[-1].x() + strips[-1].width() + 2

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME_TRACK):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME_TRACK):
            self.marker_x = self._marker(self._index_at(e.position().x()))
            self.update()
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self.marker_x = None
        self.update()

    def dropEvent(self, e):
        self.marker_x = None
        self.update()
        if not e.mimeData().hasFormat(MIME_TRACK):
            e.ignore()
            return
        uid = bytes(e.mimeData().data(MIME_TRACK)).decode()
        self.moved.emit(uid, self._index_at(e.position().x()))
        e.acceptProposedAction()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.marker_x is not None:
            p = QPainter(self)
            p.fillRect(QRectF(self.marker_x, 6, 2, self.height() - 12), QColor(theme.ACCENT))
            p.end()


class ChannelStrip(QFrame):
    selected = Signal(object)
    changed = Signal(object, str)   # track, campo
    move_requested = Signal(object, int)   # track, spostamento (-1 / +1)
    remove_requested = Signal(object)

    WIDTH = 116

    def __init__(self, track, index: int, parent=None):
        super().__init__(parent)
        self.track = track
        self.setObjectName("panel")
        self.setFixedWidth(self.WIDTH)
        self._sel = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(5)

        top = QHBoxLayout()
        self.idx = QLabel(f"{index:02d}")
        self.idx.setProperty("dim", True)
        self.name = QLabel()
        self.name.setFont(theme.mono_font(9, True))
        top.addWidget(self.idx)
        top.addWidget(self.name, 1)
        lay.addLayout(top)

        tools = QHBoxLayout()
        tools.setSpacing(2)
        for text, tip, fn in (("◀", _("Sposta a sinistra"), lambda: self.move_requested.emit(self.track, -1)),
                              ("▶", _("Sposta a destra"), lambda: self.move_requested.emit(self.track, 1)),
                              ("✕", _("Rimuovi traccia"), lambda: self.remove_requested.emit(self.track))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedHeight(18)
            b.setFont(theme.mono_font(7.5))
            b.setStyleSheet("padding: 0px 2px;")
            b.clicked.connect(fn)
            tools.addWidget(b)
        drag = QLabel("⠿")
        drag.setToolTip(_("Trascina il canale per spostarlo"))
        drag.setProperty("dim", True)
        drag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drag.setCursor(Qt.CursorShape.OpenHandCursor)
        tools.insertWidget(0, drag, 1)
        lay.addLayout(tools)

        self.tag = TagCombo()
        self.tag.setToolTip(_("Tag strumento (definisce il template)"))
        self.tag.currentIndexChanged.connect(self._tag_changed)
        lay.addWidget(self.tag)

        badges = QHBoxLayout()
        self.b_norm = QLabel(_("NORM"))
        self.b_comp = QLabel(_("COMP"))
        for b in (self.b_norm, self.b_comp):
            b.setAlignment(Qt.AlignmentFlag.AlignCenter)
            b.setFont(theme.mono_font(7.5, True))
            badges.addWidget(b)
        lay.addLayout(badges)

        pan_row = QHBoxLayout()
        self.pan = QSlider(Qt.Orientation.Horizontal)
        self.pan.setRange(-100, 100)
        self.pan.setToolTip(_("Panning (doppio clic = centro)"))
        self.pan.valueChanged.connect(self._pan_changed)
        self.pan.mouseDoubleClickEvent = lambda e: self.pan.setValue(0)
        self.pan_lbl = QLabel(_("C"))
        self.pan_lbl.setFixedWidth(30)
        self.pan_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pan_row.addWidget(self.pan)
        pan_row.addWidget(self.pan_lbl)
        lay.addLayout(pan_row)

        fr = QHBoxLayout()
        fr.addStretch(1)
        self.fader = QSlider(Qt.Orientation.Vertical)
        self.fader.setRange(-600, 120)
        self.fader.setMinimumHeight(150)
        self.fader.setToolTip(_("Volume (doppio clic = 0 dB)"))
        self.fader.valueChanged.connect(self._fader_changed)
        self.fader.mouseDoubleClickEvent = lambda e: self.fader.setValue(0)
        self.meter = LevelMeter(2 if track.channels == 2 else 1)
        fr.addWidget(self.fader)
        fr.addSpacing(6)
        fr.addWidget(self.meter)
        fr.addStretch(1)
        lay.addLayout(fr, 1)

        self.gain_lbl = QLabel()
        self.gain_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.gain_lbl)

        ms = QHBoxLayout()
        self.mute = QPushButton(_("M"))
        self.mute.setObjectName("mute")
        self.solo = QPushButton(_("S"))
        self.solo.setObjectName("solo")
        self.pol = QPushButton("Ø")
        self.pol.setObjectName("polarity")
        self.pol.setToolTip(_("Inverte la polarita' (fase 180°): per microfoni che si cancellano, es. rullante sotto"))
        for b in (self.mute, self.solo, self.pol):
            b.setCheckable(True)
            b.setFixedHeight(22)
            ms.addWidget(b)
        self.pol.setFixedWidth(26)
        self.pol.toggled.connect(lambda v: self._set("polarity", v))
        self.mute.toggled.connect(lambda v: self._set("mute", v))
        self.solo.toggled.connect(lambda v: self._set("solo", v))
        lay.addLayout(ms)
        self.sync()

    # ------------------------------------------------------------------
    def mousePressEvent(self, e):
        self.selected.emit(self.track)
        self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDrag
        from PySide6.QtWidgets import QApplication
        if not (e.buttons() & Qt.MouseButton.LeftButton) or getattr(self, "_press", None) is None:
            return super().mouseMoveEvent(e)
        if (e.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self._press = None
        md = QMimeData()
        md.setData(MIME_TRACK, self.track.uid.encode())
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(self.grab().scaledToWidth(70, Qt.TransformationMode.SmoothTransformation))
        drag.setHotSpot(drag.pixmap().rect().center())
        drag.exec(Qt.DropAction.MoveAction)

    def set_selected(self, v: bool):
        self._sel = v
        self.setStyleSheet(f"QFrame#panel {{ background: {theme.PANEL2 if v else theme.PANEL}; "
                           f"border: 1px solid {theme.ACCENT if v else theme.BORDER}; border-radius: 4px; }}")

    def set_index(self, i):
        self.idx.setText(f"{i:02d}")

    def sync(self):
        p = self.track.p
        for w in (self.tag, self.pan, self.fader, self.mute, self.solo, self.pol):
            w.blockSignals(True)
        self.name.setText(p.name[:11])
        self.name.setToolTip(p.name)
        self.tag.setCurrentIndex(max(0, self.tag.findData(p.tag if p.tag in TEMPLATES else "other")))
        self.pan.setValue(int(round(p.pan)))
        self.fader.setValue(int(round(p.gain_db * 10)))
        self.mute.setChecked(p.mute)
        self.solo.setChecked(p.solo)
        self.pol.setChecked(p.polarity)
        for w in (self.tag, self.pan, self.fader, self.mute, self.solo, self.pol):
            w.blockSignals(False)
        self._update_labels()
        self.update_badges()

    def _update_labels(self):
        p = self.track.p
        self.gain_lbl.setText(_('{v0:+.1f} dB').format(v0=p.gain_db))
        v = int(round(p.pan))
        self.pan_lbl.setText(_("C") if v == 0 else (_('L{v1}').format(v1=-v) if v < 0 else _('R{v}').format(v=v)))

    def update_badges(self):
        t = self.track
        on = 'color:{v1}; background:{v3}; border-radius:2px;'.format(v1=theme.BG, v3=theme.OK)
        off = "color:#3c3c42; border:1px solid #26262a; border-radius:2px;"
        warn = 'color:{v1}; background:{v3}; border-radius:2px;'.format(v1=theme.BG, v3=theme.WARN)
        self.b_norm.setStyleSheet(on if t.p.normalized else off)
        self.b_norm.setToolTip(_('Normalizzazione: {v1:+.2f} dB').format(v1=t.p.norm_db) if t.p.normalized else _("Non normalizzata"))
        if t.p.comp_on:
            self.b_comp.setStyleSheet(on)
            self.b_comp.setText(_("COMP"))
        elif t.comp_recommended:
            self.b_comp.setStyleSheet(warn)
            self.b_comp.setText(_("COMP!"))
        else:
            self.b_comp.setStyleSheet(off)
            self.b_comp.setText(_("COMP"))
        self.b_comp.setToolTip(t.comp_reason or _("Esegui l'analisi per la raccomandazione"))

    def _set(self, field, value):
        setattr(self.track.p, field, value)
        self.changed.emit(self.track, field)

    def _tag_changed(self, _u):
        self._set("tag", self.tag.currentData())

    def _pan_changed(self, v):
        self.track.p.pan = float(v)
        self._update_labels()
        self.changed.emit(self.track, "pan")

    def _fader_changed(self, v):
        self.track.p.gain_db = v / 10.0
        self._update_labels()
        self.changed.emit(self.track, "gain_db")


class FlowLayout(QLayout):
    """Dispone i widget in riga e va a capo quando lo spazio non basta (come il testo).
    Usato per le barre degli strumenti: su schermi stretti o in lingue con parole lunghe nessuna
    scritta viene tagliata, la barra diventa semplicemente di due righe."""

    def __init__(self, parent=None, hspacing=14, vspacing=6):
        super().__init__(parent)
        self._items = []
        self._h = hspacing
        self._v = vspacing

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            if not it.isEmpty():
                size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for it in self._items:
            if it.isEmpty():                  # widget nascosto: non occupa spazio
                continue
            hint = it.sizeHint()
            nx = x + hint.width() + self._h
            if nx - self._h > r.right() + 1 and line_h > 0:
                x = r.x()
                y += line_h + self._v
                nx = x + hint.width() + self._h
                line_h = 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()
