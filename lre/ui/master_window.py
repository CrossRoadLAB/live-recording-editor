"""Schermata di Mastering della traccia mixata."""

from __future__ import annotations

import copy
import math
import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget)

from .. import dsp
from .. import mastering as M
from ..master_player import MasterPlayer
from . import theme
from .widgets import Job, LevelMeter, ProgressBar, WaveformView
from ..i18n import _

AUDIO_FILTER = "Audio (*.wav *.flac *.aif *.aiff *.ogg *.mp3);;Tutti i file (*)"      # tradotto al momento dell'uso


def fmt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}" if h else f"{int(m):02d}:{s:04.1f}"


# ======================================================================= widget di misura

class GRMeter(QWidget):
    """Barra di riduzione di guadagno (0..12 dB) con zona ideale evidenziata."""

    def __init__(self, ideal=(1.0, 2.0), maxdb=12.0, parent=None):
        super().__init__(parent)
        self.ideal, self.maxdb = ideal, maxdb
        self.value = 0.0
        self.setFixedHeight(12)

    def set(self, db):
        db = max(0.0, db)
        self.value = db if db > self.value else self.value * 0.85 + db * 0.15
        self.update()

    def paintEvent(self, _u):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor("#050506"))
        w = r.width()
        lo, hi = (v / self.maxdb * w for v in self.ideal)
        p.fillRect(QRectF(lo, 0, hi - lo, r.height()), QColor("#16261c"))
        f = min(1.0, self.value / self.maxdb)
        col = theme.OK if self.value <= self.ideal[1] + 0.5 else (theme.WARN if self.value <= 6 else theme.CLIP)
        p.fillRect(QRectF(0, 2, f * w, r.height() - 4), QColor(col))
        p.setPen(QColor("#2c2c31"))
        for d in range(0, int(self.maxdb) + 1, 3):
            x = d / self.maxdb * w
            p.drawLine(int(x), r.height() - 3, int(x), r.height())
        p.end()


class CorrMeter(QWidget):
    """Correlation meter -1 .. +1 (verde tra +0,5 e +1)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 1.0
        self.setFixedHeight(14)

    def set(self, v):
        self.value = max(-1.0, min(1.0, v))
        self.update()

    def paintEvent(self, _u):
        p = QPainter(self)
        r = self.rect()
        w = r.width()
        p.fillRect(r, QColor("#050506"))
        p.fillRect(QRectF(0.75 * w, 0, 0.25 * w, r.height()), QColor("#16261c"))
        p.setPen(QColor("#2c2c31"))
        p.drawLine(int(w / 2), 0, int(w / 2), r.height())
        x = (self.value + 1) / 2 * w
        col = theme.OK if self.value >= 0.5 else (theme.WARN if self.value >= 0 else theme.CLIP)
        p.fillRect(QRectF(x - 2, 1, 4, r.height() - 2), QColor(col))
        p.end()


class MasterEqView(QWidget):
    """Risposta dell'EQ di mastering + spettro dal vivo + curva della reference."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.freqs = np.geomspace(20, 20000, 160)
        self.resp = None
        self.spec = None
        self.ref = None
        self.setMinimumHeight(150)

    def set_response(self, sos, sr):
        self.resp = dsp.sos_response_db(sos, self.freqs, sr)
        self.update()

    def set_spectrum(self, spec):
        if spec is None:
            self.spec = None
        elif self.spec is None:
            self.spec = spec
        else:
            self.spec = np.maximum(spec, self.spec - 1.5)    # caduta morbida
        self.update()

    def set_reference(self, bands):
        self.ref = None if bands is None else M.relative_bands(bands)
        self.update()

    def paintEvent(self, _u):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, QColor("#08080a"))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawRect(r)
        rng = 6.0

        def fx(f):
            return r.left() + (math.log10(f) - math.log10(20)) / 3.0 * r.width()

        def fy(db):
            return r.center().y() - db / rng * (r.height() / 2 - 8)

        # spettro dal vivo (scala propria: -90 .. -6 dBFS)
        if self.spec is not None:
            path = QPainterPath()
            path.moveTo(QPointF(fx(self.freqs[0]), r.bottom()))
            for f, d in zip(self.freqs, self.spec):
                y = r.bottom() - (max(-90.0, min(-6.0, d)) + 90) / 84 * r.height()
                path.lineTo(QPointF(fx(f), y))
            path.lineTo(QPointF(fx(self.freqs[-1]), r.bottom()))
            path.closeSubpath()
            p.fillPath(path, QColor(255, 255, 255, 22))
        p.setPen(QPen(QColor("#1d1d21"), 1))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            p.drawLine(QPointF(fx(f), r.top()), QPointF(fx(f), r.bottom()))
        for db in (-3, 3):
            p.setPen(QPen(QColor("#3a2a14"), 1, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(r.left(), fy(db)), QPointF(r.right(), fy(db)))
        p.setPen(QPen(QColor("#33333a"), 1))
        p.drawLine(QPointF(r.left(), fy(0)), QPointF(r.right(), fy(0)))
        p.setPen(QColor(theme.DIM))
        for f, s in ((50, "50"), (100, "100"), (500, "500"), (1000, "1k"), (5000, "5k"), (10000, "10k")):
            p.drawText(QPointF(fx(f) + 2, r.bottom() - 3), s)
        p.drawText(QPointF(r.left() + 4, fy(3) - 2), "+3")
        p.drawText(QPointF(r.left() + 4, fy(-3) + 11), "-3")
        if self.resp is not None:
            path = QPainterPath()
            for i, (f, db) in enumerate(zip(self.freqs, self.resp)):
                pt = QPointF(fx(f), fy(max(-rng, min(rng, db))))
                path.moveTo(pt) if i == 0 else path.lineTo(pt)
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawPath(path)
        p.end()


class ParamRow(QWidget):
    def __init__(self, label, lo, hi, scale, fmt, on_change, tip=""):
        super().__init__()
        self.scale, self.fmt, self.on_change = scale, fmt, on_change
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(label)
        lab.setMinimumWidth(78)
        lab.setProperty("dim", True)
        self.s = QSlider(Qt.Orientation.Horizontal)
        self.s.setRange(int(round(lo * scale)), int(round(hi * scale)))
        self.s.setToolTip(tip)
        self.v = QLabel()
        self.v.setFixedWidth(72)
        self.v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(lab)
        lay.addWidget(self.s, 1)
        lay.addWidget(self.v)
        self.s.valueChanged.connect(self._ch)

    def set(self, v):
        self.s.blockSignals(True)
        self.s.setValue(int(round(v * self.scale)))
        self.s.blockSignals(False)
        self.v.setText(self.fmt.format(v))

    def _ch(self, iv):
        v = iv / self.scale
        self.v.setText(self.fmt.format(v))
        self.on_change(v)


def big_label(text="--", size=15):
    l = QLabel(text)
    l.setFont(theme.mono_font(size, True))
    l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return l


def dim_label(text):
    l = QLabel(text)
    l.setProperty("dim", True)
    return l


# ======================================================================= dialog esportazione

class MasterExportDialog(QDialog):
    def __init__(self, parent, p: M.MasterParams, est_lufs: float, default_dir: str, default_name: str):
        super().__init__(parent)
        self.setWindowTitle(_("Esporta master"))
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        g = QGroupBox(_("DESTINAZIONI"))
        gl = QVBoxLayout(g)
        self.checks = {}
        for k, d in M.DESTINATIONS.items():
            row = QHBoxLayout()
            c = QCheckBox(_(d["label"]))
            c.setChecked(k == "streaming")
            c.setFont(theme.mono_font(9, True))
            c.setFixedWidth(120)
            tgt = d["target"] if d["target"] is not None else p.target_lufs
            info = dim_label(_('{v0}  ·  {tgt:.0f} LUFS  {v4:.1f} dBTP').format(v0=_(d['desc']), tgt=tgt, v4=d['ceiling']))
            info.setWordWrap(True)
            row.addWidget(c)
            row.addWidget(info, 1)
            gl.addLayout(row)
            self.checks[k] = c
        lay.addWidget(g)

        g2 = QGroupBox(_("COME SUONERA' IN STREAMING  (master a {v1:.1f} LUFS)").format(v1=p.target_lufs))
        gl2 = QGridLayout(g2)
        for i, (name, lv) in enumerate(M.PLATFORMS):
            delta = min(0.0, lv - p.target_lufs) if name != "YouTube" else lv - p.target_lufs
            gl2.addWidget(QLabel(name), i // 3, (i % 3) * 2)
            v = dim_label(_('{lv:.0f} LUFS  ->  {delta:+.1f} dB').format(lv=lv, delta=delta))
            gl2.addWidget(v, i // 3, (i % 3) * 2 + 1)
        note = dim_label(_("Le piattaforme abbassano i brani piu' forti del loro riferimento senza cambiarne la densita'."))
        note.setWordWrap(True)
        gl2.addWidget(note, 2, 0, 1, 6)
        lay.addWidget(g2)

        g3 = QGroupBox(_("FILE"))
        form = QFormLayout(g3)
        self.dir = QLineEdit(default_dir)
        b = QPushButton("...")
        b.setFixedWidth(34)
        b.clicked.connect(self._browse)
        drow = QHBoxLayout()
        drow.addWidget(self.dir, 1)
        drow.addWidget(b)
        self.name = QLineEdit(default_name)
        self.lead = QCheckBox(_("150 ms di silenzio pulito all'inizio (checklist QC)"))
        self.lead.setChecked(True)
        self.fin = QDoubleSpinBox()
        self.fin.setRange(0, 10)
        self.fin.setSuffix(_(" s"))
        self.fin.setDecimals(1)
        self.fout = QDoubleSpinBox()
        self.fout.setRange(0, 30)
        self.fout.setSuffix(_(" s"))
        self.fout.setDecimals(1)
        fr = QHBoxLayout()
        fr.addWidget(dim_label(_("FADE IN")))
        fr.addWidget(self.fin)
        fr.addSpacing(12)
        fr.addWidget(dim_label(_("FADE OUT")))
        fr.addWidget(self.fout)
        fr.addStretch(1)
        form.addRow(_("CARTELLA"), drow)
        form.addRow(_("NOME"), self.name)
        form.addRow("", self.lead)
        form.addRow("", fr)
        lay.addWidget(g3)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(_("ESPORTA"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(_("ANNULLA"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, _("Cartella"), self.dir.text())
        if d:
            self.dir.setText(d)

    def selected(self):
        return [k for k, c in self.checks.items() if c.isChecked()]

    def _ok(self):
        if not self.selected():
            QMessageBox.warning(self, _("Esporta master"), _("Seleziona almeno una destinazione."))
            return
        self.accept()


# ======================================================================= finestra mastering

class MasterWindow(QWidget):
    """Schermata MASTER: terza pagina della finestra principale (dopo MIXER ed EDITOR)."""

    def __init__(self, main):
        super().__init__(None)
        self.main = main
        self.p: M.MasterParams = main.engine.master
        self.player = MasterPlayer()
        self.src = None
        self.mix = None          # analisi del mix
        self.ref = None          # analisi della reference
        self.fit = None          # ultima stima (loudness, GR limiter)
        self.job: Job | None = None
        self.fit_job: Job | None = None
        self.fit_pending = False

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._content = None
        self._build_content()

        self.refit_timer = QTimer(self)
        self.refit_timer.setSingleShot(True)
        self.refit_timer.timeout.connect(self.refit)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(40)
        self._n = 0
        self.sync()

    def _build_content(self):
        """Tutta l'interfaccia in un contenitore: si puo' ricostruire (cambio lingua) senza chiudere la finestra."""
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        for bar in (self._header(), self._transport()):
            bar.setMinimumWidth(1)
            root.addWidget(bar)
        body = QHBoxLayout()
        body.setContentsMargins(10, 10, 10, 6)
        body.setSpacing(8)
        body.addWidget(self._col_clean(), 0)
        body.addWidget(self._col_eq(), 1)
        body.addWidget(self._col_glue(), 0)
        body.addWidget(self._col_limiter(), 0)
        root.addLayout(body, 1)
        root.addWidget(self._footer())
        if self._content is not None:
            self._outer.removeWidget(self._content)
            self._content.hide()
            self._content.deleteLater()
        self._outer.addWidget(content)
        self._content = content
        if hasattr(self.main, "master_tools_lay"):
            self.main._attach_master_buttons()      # i tasti stanno nella barra in alto della finestra

    def retranslate(self):
        """Ricostruisce i testi nella nuova lingua mantenendo mix, reference, stima e ascolto."""
        self.setUpdatesEnabled(False)
        try:
            overview = self.wave.overview
            self._build_content()
            if self.mix:
                self.wave.set_track(overview, self.mix["duration"], _("MIX STEREO"))
                self.src_lbl.setText(_('MIX  {v1}   {v3} Hz   picco {v5:.1f} dBFS   {v7:.1f} LUFS   LRA {v9:.1f}').format(
                    v1=fmt_time(self.mix["duration"]), v3=self.mix["sr"], v5=self.mix["peak_db"], v7=self.mix["lufs"],
                    v9=self.mix["lra"]))
            if self.ref:
                self.b_ref.setText("REF ✓")
            self.b_ab.setChecked(self.player.bypass)
            self.sync()
        finally:
            self.setUpdatesEnabled(True)

    # ------------------------------------------------------------------ costruzione
    def _header(self):
        h = QFrame()
        h.setObjectName("header")
        lay = QHBoxLayout(h)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        t = QLabel(_("MASTERING"))
        t.setObjectName("title")
        t.setFont(theme.mono_font(11, True))
        lay.addWidget(t)
        lay.addSpacing(12)
        self.src_lbl = dim_label("")
        lay.addWidget(self.src_lbl)
        lay.addStretch(1)

        def btn(text, fn, tip, primary=False):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            if primary:
                b.setObjectName("primary")
            lay.addWidget(b)
            return b

        self.b_refresh = btn(_("AGGIORNA MIX"), self.main.open_master,
                             _("Ricrea la traccia mixata con le regolazioni attuali del mixer"))
        self.b_ref = btn(_("REFERENCE"), self.load_reference,
                         _("Carica un brano commerciale dello stesso genere: diventa la curva target dell'EQ automatico"))
        self.b_auto = btn(_("AUTO MASTER"), self.auto_master, _("Imposta tutta la catena dalla guida e raggiunge il target LUFS"), True)
        lay.addSpacing(10)
        self.b_export = btn(_("ESPORTA MASTER"), self.export, _("Streaming, download, CD, vinile, MP3"), True)
        return h

    def _transport(self):
        f = QFrame()
        f.setObjectName("header")
        lay = QHBoxLayout(f)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(8)
        self.b_play = QPushButton("▶")
        self.b_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_play.setFixedSize(40, 30)
        self.b_play.clicked.connect(self.toggle_play)
        self.b_stop = QPushButton("■")
        self.b_stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_stop.setFixedSize(40, 30)
        self.b_stop.clicked.connect(self.stop)
        self.time_lbl = QLabel("00:00.0 / 00:00.0")
        self.time_lbl.setFont(theme.mono_font(10, True))
        self.time_lbl.setMinimumWidth(170)
        self.wave = WaveformView()
        self.wave.seek_requested.connect(lambda fr: self.player.seek(fr * self.player.frames))
        self.b_ab = QPushButton(_("B · MASTER"))
        self.b_ab.setCheckable(True)
        fm = self.b_ab.fontMetrics()
        self.b_ab.setMinimumWidth(max(fm.horizontalAdvance(t) for t in (_("A · MIX (LEVEL MATCH)"), _("B · MASTER"))) + 36)
        self.b_ab.setToolTip(_("A/B: confronta il mix originale e il master allo stesso loudness percepito"))
        self.b_ab.toggled.connect(self._ab)
        lay.addWidget(self.b_play)
        lay.addWidget(self.b_stop)
        lay.addWidget(self.time_lbl)
        lay.addWidget(self.wave, 1)
        lay.addWidget(self.b_ab)
        self.out_meter = LevelMeter(2, horizontal=True)
        self.out_meter.setFixedWidth(160)
        lay.addWidget(self.out_meter)
        return f

    def _col_clean(self):
        g = QGroupBox(_("1 PULIZIA  ·  2 STEREO"))
        g.setMinimumWidth(240)
        g.setMaximumWidth(320)
        l = QVBoxLayout(g)
        self.trim = ParamRow(_("TRIM IN"), -12, 6, 10, _("{:+.1f} dB"), lambda v: self._set("trim_db", v),
                             _("Guadagno in ingresso alla catena"))
        l.addWidget(self.trim)
        self.c_hpf = QCheckBox(_("FILTRO PASSA-ALTO 12 dB/oct"))
        self.c_hpf.toggled.connect(lambda v: self._set("hpf_on", v, eq=True))
        l.addWidget(self.c_hpf)
        self.hpf = ParamRow(_("FREQ"), 20, 40, 1, _("{:.0f} Hz"), lambda v: self._set("hpf_freq", v, eq=True),
                            _("Toglie l'energia subsonica che satura il limiter (25-30 Hz)"))
        l.addWidget(self.hpf)
        l.addSpacing(8)
        self.c_mono = QCheckBox(_("BASSI MONO (HPF sul Side)"))
        self.c_mono.toggled.connect(lambda v: self._set("mono_on", v, eq=True))
        l.addWidget(self.c_mono)
        self.mono = ParamRow(_("SOTTO"), 60, 200, 1, _("{:.0f} Hz"), lambda v: self._set("mono_freq", v, eq=True),
                             _("Cassa e basso al centro: 100-120 Hz (vinile 150 Hz)"))
        l.addWidget(self.mono)
        self.width = ParamRow(_("WIDTH"), 50, 150, 1, _("{:.0f} %"), lambda v: self._set("width", v),
                              _("Ampiezza stereo (canale Side)"))
        l.addWidget(self.width)
        l.addSpacing(8)
        crow = QHBoxLayout()
        crow.addWidget(dim_label(_("CORRELAZIONE")))
        crow.addStretch(1)
        self.corr_lbl = QLabel("--")
        crow.addWidget(self.corr_lbl)
        l.addLayout(crow)
        self.corr = CorrMeter()
        l.addWidget(self.corr)
        scale = QHBoxLayout()
        for t in ("-1", "0", "+1"):
            lab = dim_label(t)
            lab.setFont(theme.mono_font(7.5))
            scale.addWidget(lab)
            if t != "+1":
                scale.addStretch(1)
        l.addLayout(scale)
        l.addStretch(1)
        tip = dim_label(_("Verifica che resti stabilmente tra +0,5 e +1: in mono voce e rullante non devono perdere volume."))
        tip.setWordWrap(True)
        l.addWidget(tip)
        return g

    def _col_eq(self):
        g = QGroupBox(_("EQ GRAFICO"))
        l = QVBoxLayout(g)
        top = QHBoxLayout()
        self.eq_basis = dim_label("")
        top.addWidget(self.eq_basis, 1)
        b_auto = QPushButton(_("AUTO EQ"))
        b_auto.setToolTip(_("Correzione verso la curva target (o la reference), max ±2 dB"))
        b_auto.clicked.connect(self.auto_eq)
        b_rst = QPushButton(_("RESET"))
        b_rst.clicked.connect(self.reset_eq)
        top.addWidget(b_auto)
        top.addWidget(b_rst)
        l.addLayout(top)
        self.eqview = MasterEqView()
        l.addWidget(self.eqview, 1)
        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        self.geq_s, self.geq_v = [], []
        for i, f in enumerate(M.GEQ_FREQS):
            v = QLabel("0")
            v.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.setFont(theme.mono_font(8))
            s = QSlider(Qt.Orientation.Vertical)
            s.setRange(int(-M.GEQ_RANGE * 4), int(M.GEQ_RANGE * 4))     # passi da 0,25 dB
            s.setMinimumHeight(120)
            s.setToolTip(_('{f} Hz{v2}  doppio clic = 0').format(f=f, v2='  (high-shelf da 12 kHz: aria)' if f >= 16000 else ''))
            s.valueChanged.connect(lambda val, idx=i: self._geq(idx, val))
            s.mouseDoubleClickEvent = lambda e, sl=s: sl.setValue(0)
            lab = dim_label(f"{f // 1000}k" if f >= 1000 else str(f))
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(v, 0, i)
            grid.addWidget(s, 1, i, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(lab, 2, i)
            self.geq_s.append(s)
            self.geq_v.append(v)
        l.addLayout(grid)
        hint = dim_label(_("Mastering: ritocchi di 0,5-2 dB. Oltre ±3 dB (arancione) e' meglio correggere nel mix."))
        hint.setWordWrap(True)
        l.addWidget(hint)
        return g

    def _col_glue(self):
        g = QGroupBox(_("3 GLUE  ·  4 SATURAZIONE"))
        g.setMinimumWidth(250)
        g.setMaximumWidth(330)
        l = QVBoxLayout(g)
        top = QHBoxLayout()
        self.c_comp = QCheckBox(_("COMPRESSORE BUS"))
        self.c_comp.toggled.connect(lambda v: self._set("comp_on", v))
        top.addWidget(self.c_comp)
        top.addStretch(1)
        top.addWidget(dim_label(_("SC HPF 90 Hz")))
        l.addLayout(top)
        self.thr = ParamRow(_("SOGLIA"), -40, 0, 10, _("{:.1f} dB"), lambda v: self._set("comp_thr", v),
                            _("Regola per 1-2 dB di riduzione nei passaggi piu' pieni"))
        self.ratio = ParamRow(_("RATIO"), 1, 4, 10, _("{:.1f}:1"), lambda v: self._set("comp_ratio", v), "1,5:1 - 2:1")
        self.att = ParamRow(_("ATTACK"), 1, 60, 1, _("{:.0f} ms"), lambda v: self._set("comp_att", v),
                            _("20-30 ms: lascia passare la punta di cassa e rullante"))
        self.rel = ParamRow(_("RELEASE"), 20, 300, 1, _("{:.0f} ms"), lambda v: self._set("comp_rel", v), _("50-100 ms"))
        self.mk = ParamRow(_("MAKEUP"), 0, 6, 10, _("{:+.1f} dB"), lambda v: self._set("comp_makeup", v))
        for w in (self.thr, self.ratio, self.att, self.rel, self.mk):
            l.addWidget(w)
        grr = QHBoxLayout()
        grr.addWidget(dim_label(_("GR")))
        self.comp_gr = GRMeter((1.0, 2.0), 8.0)
        grr.addWidget(self.comp_gr, 1)
        self.comp_gr_lbl = QLabel(_("0.0 dB"))
        self.comp_gr_lbl.setFixedWidth(60)
        self.comp_gr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        grr.addWidget(self.comp_gr_lbl)
        l.addLayout(grr)
        l.addSpacing(10)
        self.sat = ParamRow(_("SATURAZ."), 0, 100, 1, _("{:.0f} %"), lambda v: self._set("sat", v),
                            _("Velo di saturazione a nastro: densita' e transienti piu' morbidi"))
        l.addWidget(self.sat)
        self.c_clip = QCheckBox(_("SOFT CLIP prima del limiter"))
        self.c_clip.setToolTip(_("Smussa 1-1,5 dB sui picchi isolati del rullante: il limiter lavora meno"))
        self.c_clip.toggled.connect(lambda v: self._set("clip_on", v))
        l.addWidget(self.c_clip)
        l.addStretch(1)
        return g

    def _col_limiter(self):
        g = QGroupBox(_("5 LIMITER  ·  LOUDNESS"))
        g.setMinimumWidth(270)
        g.setMaximumWidth(350)
        l = QVBoxLayout(g)
        prow = QHBoxLayout()
        prow.addWidget(dim_label(_("PRESET")))
        self.genre = QComboBox()
        for k, gp in M.GENRES.items():
            self.genre.addItem(_(gp["label"]).upper(), k)
        self.genre.setToolTip(_("Preset per genere: imposta tutta la catena (EQ e soglia calcolati sul tuo mix)"))
        self.genre.activated.connect(self._genre)
        prow.addWidget(self.genre, 1)
        l.addLayout(prow)
        self.genre_note = dim_label("")
        self.genre_note.setWordWrap(True)
        l.addWidget(self.genre_note)
        row = QHBoxLayout()
        row.addWidget(dim_label(_("TARGET")))
        self.target = QDoubleSpinBox()
        self.target.setRange(-18, -6)
        self.target.setDecimals(1)
        self.target.setSingleStep(0.5)
        self.target.setSuffix(_(" LUFS"))
        self.target.valueChanged.connect(lambda v: self._set("target_lufs", v, refit=True))
        row.addWidget(self.target, 1)
        row.addWidget(dim_label(_("CEILING")))
        self.ceiling = QDoubleSpinBox()
        self.ceiling.setRange(-3, -0.1)
        self.ceiling.setDecimals(1)
        self.ceiling.setSingleStep(0.1)
        self.ceiling.setSuffix(_(" dBTP"))
        self.ceiling.valueChanged.connect(lambda v: self._set("ceiling", v, refit=True))
        row.addWidget(self.ceiling, 1)
        l.addLayout(row)
        self.c_autogain = QCheckBox(_("GUADAGNO AUTOMATICO verso il target"))
        self.c_autogain.setChecked(True)
        self.c_autogain.toggled.connect(self._autogain)
        l.addWidget(self.c_autogain)
        self.inp = ParamRow(_("INGRESSO"), -12, 24, 10, _("{:+.1f} dB"), lambda v: self._set("input_db", v, refit=False),
                            _("Spinta in ingresso al limiter"))
        l.addWidget(self.inp)
        self.lrel = ParamRow(_("RELEASE"), 10, 500, 1, _("{:.0f} ms"), lambda v: self._set("lim_rel", v))
        l.addWidget(self.lrel)
        grr = QHBoxLayout()
        grr.addWidget(dim_label(_("GR")))
        self.lim_gr = GRMeter((2.0, 4.0), 12.0)
        grr.addWidget(self.lim_gr, 1)
        self.lim_gr_lbl = QLabel(_("0.0 dB"))
        self.lim_gr_lbl.setFixedWidth(60)
        self.lim_gr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        grr.addWidget(self.lim_gr_lbl)
        l.addLayout(grr)
        l.addSpacing(6)
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        self.r_m, self.r_s, self.r_i = big_label(), big_label(), big_label()
        self.r_tp, self.r_lra, self.r_est = big_label(size=11), big_label(size=11), big_label(size=11)
        for i, (name, w) in enumerate(((_("MOMENTARY"), self.r_m), (_("SHORT-TERM"), self.r_s), (_("INTEGRATO"), self.r_i),
                                       (_("TRUE PEAK"), self.r_tp), (_("LRA"), self.r_lra), (_("STIMA MASTER"), self.r_est))):
            grid.addWidget(dim_label(name), i, 0)
            grid.addWidget(w, i, 1)
        l.addLayout(grid)
        l.addSpacing(10)
        l.addWidget(dim_label(_("IN STREAMING")))
        self.platforms = QLabel()
        self.platforms.setFont(theme.mono_font(8.5))
        l.addWidget(self.platforms)
        l.addStretch(1)
        return g

    def _footer(self):
        f = QFrame()
        f.setObjectName("header")
        lay = QHBoxLayout(f)
        lay.setContentsMargins(12, 6, 12, 6)
        self.checks_lbl = QLabel("")
        self.checks_lbl.setWordWrap(True)
        self.checks_lbl.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.checks_lbl, 1)
        right = QVBoxLayout()
        self.msg = dim_label("")
        self.msg.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.progress = ProgressBar()
        self.progress.setFixedWidth(300)
        self.progress.hide()
        right.addWidget(self.msg)
        right.addWidget(self.progress, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(right)
        return f

    # ------------------------------------------------------------------ dati
    def set_source(self, path: str, mix: dict, overview, release_old=True):
        old = self.src
        self.player.set_source(path, self.p)
        self.src = path
        self.mix = mix
        self.wave.set_track(overview, mix["duration"], _("MIX STEREO"))
        self.src_lbl.setText(_('MIX  {v1}   {v3} Hz   picco {v5:.1f} dBFS   {v7:.1f} LUFS   LRA {v9:.1f}').format(v1=fmt_time(mix['duration']), v3=mix['sr'], v5=mix['peak_db'], v7=mix['lufs'], v9=mix['lra']))
        if release_old and old and old != path:
            try:
                os.remove(old)
            except OSError:
                pass
        self.sync()
        self.refit()

    def sync(self):
        p = self.p
        rows = [(self.trim, p.trim_db), (self.hpf, p.hpf_freq), (self.mono, p.mono_freq), (self.width, p.width),
                (self.thr, p.comp_thr), (self.ratio, p.comp_ratio), (self.att, p.comp_att), (self.rel, p.comp_rel),
                (self.mk, p.comp_makeup), (self.sat, p.sat), (self.inp, p.input_db), (self.lrel, p.lim_rel)]
        for w, v in rows:
            w.set(v)
        for w, v in ((self.c_hpf, p.hpf_on), (self.c_mono, p.mono_on), (self.c_comp, p.comp_on), (self.c_clip, p.clip_on)):
            w.blockSignals(True)
            w.setChecked(v)
            w.blockSignals(False)
        for w, v in ((self.target, p.target_lufs), (self.ceiling, p.ceiling)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self.genre.blockSignals(True)
        self.genre.setCurrentIndex(list(M.GENRES).index(p.genre) if p.genre in M.GENRES else 0)
        self.genre.blockSignals(False)
        self.genre_note.setText(_(M.GENRES.get(p.genre, M.GENRES["rock"])["note"]))
        for i, s in enumerate(self.geq_s):
            s.blockSignals(True)
            s.setValue(int(round(p.geq[i] * 4)))
            s.blockSignals(False)
            self._geq_label(i)
        self.inp.setEnabled(not self.c_autogain.isChecked())
        self._update_eq()
        g = _(M.GENRES.get(p.genre, M.GENRES["rock"])["label"])
        self.eq_basis.setText(_('TARGET: {v1}').format(v1='REFERENCE ' + self.ref['name'] if self.ref else _('curva {g}').format(g=g)))
        self.eqview.set_reference(self.ref["bands"] if self.ref else None)
        self._update_checks()

    def _update_eq(self):
        sr = self.player.sr
        self.eqview.set_response(M.master_sos(self.p, sr), sr)

    def _geq_label(self, i):
        g = self.p.geq[i]
        v = self.geq_v[i]
        v.setText(f"{g:+.2g}" if g else "0")
        col = theme.WARN if abs(g) > M.GEQ_WARN else (theme.ACCENT if g else theme.DIM)
        v.setStyleSheet(f"color:{col};")

    def _set(self, field, v, eq=False, refit=True):
        setattr(self.p, field, v)
        if eq or field in ("hpf_on", "hpf_freq", "mono_on", "mono_freq"):
            self.player.dirty = True
            self._update_eq()
        if refit:
            self.schedule_refit()
        self._update_checks()

    def _geq(self, idx, val):
        self.p.geq[idx] = val / 4.0
        self._geq_label(idx)
        self.player.dirty = True
        self._update_eq()
        self.schedule_refit()
        self._update_checks()

    def _genre(self, _u):
        k = self.genre.currentData()
        M.apply_genre(self.p, k, self.mix, self.ref)
        self.player.dirty = True
        self.c_autogain.setChecked(True)
        self.sync()
        self.schedule_refit()
        g = M.GENRES[k]
        self.status(_('Preset {v1}: target {v3:.0f} LUFS, glue {v5}:1, EQ verso la curva del genere.').format(v1=_(g['label']), v3=g['lufs'], v5=g['ratio']))

    def _autogain(self, v):
        self.inp.setEnabled(not v)
        if v:
            self.schedule_refit()

    def _ab(self, on):
        self.player.bypass = on
        self.b_ab.setText(_("A · MIX (LEVEL MATCH)") if on else _("B · MASTER"))

    # ------------------------------------------------------------------ azioni
    def status(self, t):
        self.msg.setText(t)

    def _busy(self, on):
        for b in (self.b_auto, self.b_export, self.b_ref, self.b_refresh):
            b.setEnabled(not on)
        if on:
            self.progress.start()
        else:
            self.progress.hide()

    def run_job(self, fn, done, label):
        if self.job:
            return
        self.job = Job(fn)
        self._busy(True)
        self.status(label)
        self.job.progress.connect(lambda f, t: (self.progress.set_fraction(f), t and self.status(t)))

        def ok(res):
            self.job = None
            self._busy(False)
            done(res)

        def ko(err):
            self.job = None
            self._busy(False)
            self.status(_('Errore: {err}').format(err=err))
            QMessageBox.critical(self, _("Mastering"), err)

        self.job.done.connect(ok)
        self.job.failed.connect(ko)
        self.job.start()

    def schedule_refit(self):
        if self.c_autogain.isChecked():
            self.refit_timer.start(700)
        else:
            self.refit_timer.start(700)   # aggiorna comunque la stima del loudness

    def refit(self):
        """Ricalcola (in background) il guadagno del limiter / la stima di loudness."""
        if not self.src or not self.mix:
            return
        if self.fit_job is not None:
            self.fit_pending = True
            return
        q = copy.deepcopy(self.p)
        auto = self.c_autogain.isChecked()
        src, sr, parts = self.src, self.mix["sr"], M.excerpts(self.mix["frames"], self.mix["sr"])

        def work(job):
            if auto:
                return q, M.fit_input_gain(q, src, sr, parts, q.target_lufs, None, job.cancelled)
            return q, M.measure(q, src, sr, parts, job.cancelled)

        def done(res):
            self.fit_job = None
            q2, fit = res
            if auto:
                self.p.input_db = q2.input_db
                self.inp.set(self.p.input_db)
            self.fit = fit
            self._update_checks()
            if self.fit_pending:
                self.fit_pending = False
                self.refit()

        job = Job(work)
        self.fit_job = job
        job.done.connect(done)
        job.failed.connect(lambda e: setattr(self, "fit_job", None))
        self.r_est.setText("...")
        job.start()

    def auto_master(self):
        if not self.mix:
            return
        q = copy.deepcopy(self.p)
        mix, ref, src = self.mix, self.ref, self.src

        def work(job):
            fit = M.auto_master(q, mix, ref, src, lambda f: job.progress.emit(f, _("Auto master: calibrazione loudness")),
                                job.cancelled)
            return q, fit

        def done(res):
            q2, fit = res
            for k, v in q2.to_dict().items():
                setattr(self.p, k, copy.deepcopy(v))
            self.fit = fit
            self.player.dirty = True
            self.c_autogain.setChecked(True)
            self.sync()
            self.status(_('Auto master: {v1:.1f} LUFS, limiter {v3:.1f} dB nei pieni.').format(v1=fit['lufs'], v3=fit['lim_gr_p95']))

        self.run_job(work, done, _("Auto master..."))

    def auto_eq(self):
        if not self.mix:
            return
        self.p.geq = M.auto_eq(self.mix["bands"], self.ref["bands"] if self.ref else None, self.p.hpf_on, self.p.genre)
        self.player.dirty = True
        self.sync()
        self.schedule_refit()
        self.status(_("EQ automatico applicato (60% della differenza, max ±2 dB)."))

    def reset_eq(self):
        self.p.geq = [0.0] * len(M.GEQ_FREQS)
        self.player.dirty = True
        self.sync()
        self.schedule_refit()

    def load_reference(self):
        if self.ref:
            r = QMessageBox.question(self, _("Reference"), _('Reference attuale: {v1}\n\nRimuoverla?').format(v1=self.ref['name']))
            if r == QMessageBox.StandardButton.Yes:
                self.ref = None
                self.b_ref.setText(_("REFERENCE"))
                self.sync()
            return
        path, _u = QFileDialog.getOpenFileName(self, _("Traccia di riferimento"), "", _(AUDIO_FILTER))
        if not path:
            return

        def done(a):
            self.ref = a
            self.b_ref.setText(_("REF ✓"))
            self.sync()
            self.status(_('Reference {v1}: {v3:.1f} LUFS, picco {v5:.1f} dBFS. Premi AUTO EQ o AUTO MASTER per usarla come curva target.').format(v1=a['name'], v3=a['lufs'], v5=a['peak_db']))

        self.run_job(lambda job: M.analyze_audio(path, lambda f: job.progress.emit(f, _("Analisi reference")), job.cancelled),
                     done, _("Analisi reference..."))

    def export(self):
        if not self.src:
            return
        self.player.pause()
        base_dir = os.path.dirname(self.main.engine.tracks[0].path) if self.main.engine.tracks else os.path.expanduser("~")
        name = os.path.splitext(os.path.basename(self.main.project_path))[0] if self.main.project_path else _("Live")
        dlg = MasterExportDialog(self, self.p, self.fit["lufs"] if self.fit else self.p.target_lufs,
                                 os.path.join(base_dir, "master"), name)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        dests, out_dir, base = dlg.selected(), dlg.dir.text(), dlg.name.text() or _("Live")
        lead = 150.0 if dlg.lead.isChecked() else 0.0
        fin, fout = dlg.fin.value(), dlg.fout.value()
        q = copy.deepcopy(self.p)
        src, sr = self.src, self.mix["sr"]

        def work(job):
            return M.export_master(src, sr, q, dests, out_dir, base, lead, fin, fout,
                                   lambda f, m: job.progress.emit(f, m), job.cancelled)

        self.run_job(work, lambda rep: self._report(rep, out_dir), _("Esportazione master..."))

    def _report(self, rep, out_dir):
        if not rep:
            self.status(_("Esportazione annullata."))
            return
        lines = []
        for r in rep:
            ok_l = abs(r["lufs"] - r["target"]) <= 1.0
            ok_tp = r["tp"] <= r["ceiling"] + 0.05
            ok_lead = 100 <= r["lead_ms"] <= 250
            mark = lambda b: _("OK") if b else "!!"
            lines.append(_('{v0}\n   {v2}  {v4} Hz   LUFS {v6:.1f} [{v8}]   TP {v10:.1f} dBTP [{v12}]   inizio {v14:.0f} ms [{v16}]   LRA {v18:.1f}').format(v0=os.path.basename(r['path']), v2=r['format'], v4=r['sr'], v6=r['lufs'], v8=mark(ok_l), v10=r['tp'], v12=mark(ok_tp), v14=r['lead_ms'], v16=mark(ok_lead), v18=r['lra']))
        lines.append("")
        lines.append(_("Checklist: ascolta il file finale su monitor, cuffie, smartphone e autoradio;"))
        lines.append(_("controlla attacco e coda, click o distorsioni, e coerenza LUFS con gli altri brani."))
        self.status(_('Master esportati in {out_dir}').format(out_dir=out_dir))
        box = QMessageBox(self)
        box.setWindowTitle(_("Master esportati"))
        box.setText(out_dir)
        box.setInformativeText("\n".join(lines))
        box.setFont(theme.mono_font(9))
        box.exec()

    # ------------------------------------------------------------------ trasporto
    def toggle_play(self):
        if self.player.playing:
            self.player.pause()
        else:
            self.main.player.pause()
            if self.player.bypass and self.mix:
                self.player.match_db = (self.fit["lufs"] if self.fit else self.p.target_lufs) - self.mix["lufs"]
            if not self.player.play():
                self.status(_('Riproduzione non disponibile: {v1}').format(v1=self.player.error))

    def stop(self):
        self.player.stop()

    def _tick(self):
        self._n += 1
        pl = self.player
        if self.mix:
            self.player.match_db = (self.fit["lufs"] if self.fit else self.p.target_lufs) - self.mix["lufs"]
        self.b_play.setText("❚❚" if pl.playing else "▶")
        sr = pl.sr or 48000
        self.time_lbl.setText(f"{fmt_time(pl.pos / sr)} / {fmt_time(pl.frames / sr)}")
        self.wave.set_position(pl.pos / pl.frames if pl.frames else 0)
        self.out_meter.set_peaks(pl.peak if pl.playing else (0.0, 0.0))
        self.comp_gr.set(pl.comp_gr if pl.playing else 0.0)
        self.lim_gr.set(pl.lim_gr if pl.playing else 0.0)
        self.comp_gr_lbl.setText(_('{v0:.1f} dB').format(v0=self.comp_gr.value))
        self.lim_gr_lbl.setText(_('{v0:.1f} dB').format(v0=self.lim_gr.value))
        if pl.playing:
            self.corr.set(pl.corr)
            self.corr_lbl.setText(f"{pl.corr:+.2f}")
        if self._n % 3 == 0:
            if pl.playing:
                self.r_m.setText(f"{pl.meter.momentary():6.1f}")
                self.r_s.setText(f"{pl.meter.short_term():6.1f}")
                tp = dsp.lin2db(pl.tp_max)
                self.r_tp.setText(f"{tp:6.1f}")
                self.r_tp.setStyleSheet(f"color:{theme.CLIP if tp > self.p.ceiling + 0.05 else theme.TEXT};")
            if self._n % 12 == 0 and len(pl.meter.ms) > 4:
                self.r_i.setText(f"{pl.meter.integrated():6.1f}")
                self.r_lra.setText(f"{pl.meter.lra():6.1f}")
            self.eqview.set_spectrum(pl.spectrum_db(self.eqview.freqs))
        if self.fit and self.fit_job is None:
            self.r_est.setText(_('{v0:.1f} LUFS').format(v0=self.fit['lufs']))

    def _update_checks(self):
        items = M.mastering_warnings(self.p, self.mix, self.fit)
        parts = []
        for lvl, txt in items:
            col = theme.OK if lvl == "ok" else theme.WARN
            parts.append(_("<span style='color:{col}'>{v3}</span> {txt}").format(col=col, v3='●', txt=txt))
        self.checks_lbl.setText("&nbsp;&nbsp;&nbsp;".join(parts))
        lv = self.fit["lufs"] if self.fit else self.p.target_lufs
        rows = []
        for name, ref in M.PLATFORMS:
            d = ref - lv if name == "YouTube" else min(0.0, ref - lv)
            rows.append(_('{name:<13}{ref:>4.0f} LUFS  {d:+5.1f} dB').format(name=name, ref=ref, d=d))
        self.platforms.setText("\n".join(rows))

    def reset(self):
        """Nuovo progetto / progetto aperto: il mix precedente non vale piu'."""
        self.release()
        old = self.src
        self.src = self.mix = self.fit = None
        self.wave.set_track(None, 0, "")
        self.src_lbl.setText("")
        if old:
            try:
                os.remove(old)
            except OSError:
                pass

    def release(self):
        self.player.stop()

    def closeEvent(self, e):
        self.player.pause()
        super().closeEvent(e)
