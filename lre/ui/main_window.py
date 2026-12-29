"""Finestra principale di Live Recording Editor."""

from __future__ import annotations

import os
import sys
import uuid

import soundfile as sf

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QCheckBox, QStatusBar, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from .. import dsp, exporter
from ..analyzer import recommend_compressor, suggest_comp_settings, comp_guide_text
from ..engine import MixEngine, Player
from ..templates import TEMPLATES, describe_eq, template_pan
from ..mastering import AudioAnalyzer, MasterParams
from ..stream import OverviewBuilder, pool
from ..track import CACHE_DIR, ProjectSettings, Track, read_project, save_project
from . import theme
from .editor import EditorPage, UndoStack
from .master_window import MasterWindow
from .prefs import PreferencesDialog
from .record import RecordPage
from .widgets import ChannelStrip, EqCurve, FlowLayout, Job, LevelMeter, MixerBox, ProgressBar, WaveformView
from ..i18n import _

APP_NAME = "Live Recording Editor"
AUDIO_FILTER = "Audio (*.wav *.flac *.aif *.aiff *.ogg *.mp3);;Tutti i file (*)"      # tradotti al momento dell'uso
PROJECT_FILTER = "Progetto Live Recording Editor (*.lrep)"


def asset(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(base, "assets", name)


def fmt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}" if h else f"{int(m):02d}:{s:04.1f}"


# ======================================================================= pannello dettagli

class ParamSlider(QWidget):
    """Riga etichetta + slider orizzontale + valore."""

    def __init__(self, label, lo, hi, scale, fmt, on_change, parent=None):
        super().__init__(parent)
        self.scale, self.fmt, self.on_change = scale, fmt, on_change
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(label)
        lbl.setMinimumWidth(64)
        lbl.setProperty("dim", True)
        self.s = QSlider(Qt.Orientation.Horizontal)
        self.s.setRange(int(lo * scale), int(hi * scale))
        self.val = QLabel()
        self.val.setFixedWidth(66)
        self.val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(lbl)
        lay.addWidget(self.s, 1)
        lay.addWidget(self.val)
        self.s.valueChanged.connect(self._changed)

    def set(self, v):
        self.s.blockSignals(True)
        self.s.setValue(int(round(v * self.scale)))
        self.s.blockSignals(False)
        self.val.setText(self.fmt.format(v))

    def _changed(self, iv):
        v = iv / self.scale
        self.val.setText(self.fmt.format(v))
        self.on_change(v)


class DetailPanel(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.track: Track | None = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 8)
        lay.setSpacing(8)

        # --- info / analisi
        g_info = QGroupBox(_("TRACCIA"))
        gi = QVBoxLayout(g_info)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(_("nome traccia"))
        self.name_edit.editingFinished.connect(self._name_changed)
        gi.addWidget(self.name_edit)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        gi.addWidget(self.info, 1)
        row = QHBoxLayout()
        self.btn_biamp = QPushButton(_("BI-AMP"))
        self.btn_biamp.setToolTip(_("Duplica il basso in una traccia distorta (HPF 300 Hz + overdrive) da mixare sotto"))
        self.btn_biamp.clicked.connect(lambda: self.win.bi_amp(self.track))
        self.btn_remove = QPushButton(_("RIMUOVI"))
        self.btn_remove.clicked.connect(lambda: self.track and self.win.ask_remove_track(self.track))
        row.addWidget(self.btn_biamp)
        row.addWidget(self.btn_remove)
        gi.addLayout(row)
        g_info.setMinimumWidth(300)
        lay.addWidget(g_info, 3)

        # --- EQ
        g_eq = QGroupBox(_("EQ"))
        ge = QVBoxLayout(g_eq)
        self.tpl_eq = QCheckBox(_("EQ scheda"))
        self.tpl_eq.toggled.connect(self._tpl_eq_changed)
        ge.addWidget(self.tpl_eq)
        self.curve = EqCurve()
        ge.addWidget(self.curve)
        bands = QGridLayout()
        bands.setHorizontalSpacing(2)
        bands.setVerticalSpacing(2)
        self.geq_sliders = []
        self.geq_vals = []
        for i, f in enumerate(dsp.GEQ_FREQS):
            v = QLabel("0")
            v.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.setFont(theme.mono_font(7.5))
            s = QSlider(Qt.Orientation.Vertical)
            s.setRange(int(-dsp.GEQ_RANGE * 2), int(dsp.GEQ_RANGE * 2))  # passi da 0.5 dB
            s.setMinimumHeight(70)
            s.setToolTip(_('{f} Hz (doppio clic = 0)').format(f=f))
            s.valueChanged.connect(lambda val, idx=i: self._geq_changed(idx, val))
            s.mouseDoubleClickEvent = lambda e, sl=s: sl.setValue(0)
            lab = QLabel(f"{f // 1000}k" if f >= 1000 else str(f))
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setFont(theme.mono_font(7.5))
            lab.setProperty("dim", True)
            bands.addWidget(v, 0, i)
            bands.addWidget(s, 1, i, Qt.AlignmentFlag.AlignHCenter)
            bands.addWidget(lab, 2, i)
            self.geq_sliders.append(s)
            self.geq_vals.append(v)
        ge.addLayout(bands)
        rst = QPushButton(_("RESET EQ GRAFICO"))
        rst.clicked.connect(self._geq_reset)
        ge.addWidget(rst)
        lay.addWidget(g_eq, 4)

        # --- compressore
        g_c = QGroupBox(_("COMPRESSORE"))
        gc = QVBoxLayout(g_c)
        top = QHBoxLayout()
        self.comp_on = QCheckBox(_("ATTIVO"))
        self.comp_on.toggled.connect(lambda v: self._set("comp_on", v))
        self.gr = QLabel(_("GR  0.0 dB"))
        self.gr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.comp_on)
        top.addWidget(self.gr, 1)
        gc.addLayout(top)
        self.comp_reason = QLabel()
        self.comp_reason.setWordWrap(True)
        self.comp_reason.setProperty("dim", True)
        gc.addWidget(self.comp_reason)
        self.comp_guide = QLabel()
        self.comp_guide.setWordWrap(True)
        self.comp_guide.setProperty("dim", True)
        gc.addWidget(self.comp_guide)
        self.p_thr = ParamSlider(_("SOGLIA"), -60, 0, 10, _("{:.1f} dB"), lambda v: self._set("comp_thr", v))
        self.p_ratio = ParamSlider(_("RATIO"), 1, 20, 10, _("{:.1f}:1"), lambda v: self._set("comp_ratio", v))
        self.p_att = ParamSlider(_("ATTACK"), 0.1, 100, 10, _("{:.1f} ms"), lambda v: self._set("comp_att", v))
        self.p_rel = ParamSlider(_("RELEASE"), 10, 1000, 1, _("{:.0f} ms"), lambda v: self._set("comp_rel", v))
        self.p_mk = ParamSlider(_("MAKEUP"), 0, 24, 10, _("{:+.1f} dB"), lambda v: self._set("comp_makeup", v))
        for w in (self.p_thr, self.p_ratio, self.p_att, self.p_rel, self.p_mk):
            gc.addWidget(w)
        sug = QPushButton(_("SUGGERISCI DALL'ANALISI"))
        sug.clicked.connect(self._suggest)
        gc.addWidget(sug)
        gc.addStretch(1)
        lay.addWidget(g_c, 3)

        # --- livello / stereo
        g_s = QGroupBox(_("LIVELLO / STEREO"))
        gs = QVBoxLayout(g_s)
        nrow = QHBoxLayout()
        nl = QLabel(_("NORM"))
        nl.setMinimumWidth(64)
        nl.setProperty("dim", True)
        self.norm = QDoubleSpinBox()
        self.norm.setRange(-60, 60)
        self.norm.setDecimals(2)
        self.norm.setSuffix(_(" dB"))
        self.norm.setSingleStep(0.5)
        self.norm.valueChanged.connect(self._norm_changed)
        nrow.addWidget(nl)
        nrow.addWidget(self.norm, 1)
        gs.addLayout(nrow)
        self.p_width = ParamSlider(_("WIDTH"), 0, 100, 1, _("{:.0f} %"), lambda v: self._set("width", v))
        self.p_drive = ParamSlider(_("DRIVE"), 0, 20, 10, _("{:.1f}"), lambda v: self._set("drive", v))
        gs.addWidget(self.p_width)
        gs.addWidget(self.p_drive)
        self.tpl_info = QLabel()
        self.tpl_info.setWordWrap(True)
        self.tpl_info.setProperty("dim", True)
        gs.addWidget(self.tpl_info)
        gs.addStretch(1)
        lay.addWidget(g_s, 3)

        self.setEnabled(False)

    # ------------------------------------------------------------------
    def set_track(self, t: Track | None):
        self.track = t
        self.setEnabled(t is not None)
        self.sync()

    def sync(self):
        t = self.track
        widgets = [self.tpl_eq, self.comp_on, self.norm, self.name_edit] + self.geq_sliders
        for w in widgets:
            w.blockSignals(True)
        if t is None:
            self.name_edit.setText("")
            self.info.setText(_("Seleziona una traccia nel mixer."))
            self.curve.set_sos(None, 48000)
            for w in widgets:
                w.blockSignals(False)
            return
        p = t.p
        tpl = TEMPLATES.get(p.tag, TEMPLATES["other"])
        self.name_edit.setText(p.name)
        a = t.analysis
        lines = [
            f"{os.path.basename(t.path)}",
            _('{v0} Hz  {v2}  {v4}').format(v0=t.sr, v2='stereo' if t.channels == 2 else 'mono', v4=fmt_time(t.duration)),
            _('tag   {v1}').format(v1=_(tpl['label'])),
        ]
        if a:
            lines += [
                "",
                _('picco      {v1:7.2f} dBFS').format(v1=a['peak_db']),
                _('picco rob. {v1:7.2f} dBFS').format(v1=a['robust_peak_db']),
                _('RMS        {v1:7.2f} dBFS').format(v1=a['rms_db']),
                _('loudness   {v1:7.2f} LUFS').format(v1=a['lufs']),
                _('LRA        {v1:7.2f} LU').format(v1=a['lra']),
                _('crest      {v1:7.2f} dB').format(v1=a['crest_db']),
                _('rumore     {v1:7.2f} dBFS').format(v1=a['noise_db']),
                _("attivita'  {v1:6.1f} %").format(v1=a['active_pct']),
            ]
            warn = []
            if a["clips"]:
                warn.append(_('! {v1} clip nel file sorgente').format(v1=a['clips']))
            if a["dc"] > 0.005:
                warn.append(_('! offset DC {v1:.3f}').format(v1=a['dc']))
            if warn:
                lines += [""] + warn
        else:
            lines += ["", _("non analizzata")]
        self.info.setText("\n".join(lines))
        self.tpl_eq.setChecked(p.template_eq)
        self.tpl_eq.setText(_('EQ SCHEDA: {v1}').format(v1=describe_eq(p.tag)))
        for i, s in enumerate(self.geq_sliders):
            s.setValue(int(round(p.geq[i] * 2)))
            self.geq_vals[i].setText(f"{p.geq[i]:+.1f}" if p.geq[i] else "0")
        self.curve.set_sos(t.sos, t.sr)
        self.comp_on.setChecked(p.comp_on)
        self.comp_reason.setText(t.comp_reason or _("Esegui ANALIZZA per la raccomandazione."))
        self.comp_guide.setText(comp_guide_text(t.p.tag))
        self.p_thr.set(p.comp_thr)
        self.p_ratio.set(p.comp_ratio)
        self.p_att.set(p.comp_att)
        self.p_rel.set(p.comp_rel)
        self.p_mk.set(p.comp_makeup)
        self.norm.setValue(p.norm_db)
        self.p_width.set(p.width)
        self.p_width.setEnabled(t.channels == 2)
        self.p_drive.set(p.drive)
        lo, hi = tpl["level"]
        self.tpl_info.setText(_('Scheda: pan {v1:+d}, meter {lo} / {hi} dB.\n{v7}').format(v1=template_pan(p.tag, self.win.engine.settings.guitar_mode), lo=lo, hi=hi, v7=_(tpl['notes'])))
        self.btn_biamp.setVisible(p.tag == "bass")
        for w in widgets:
            w.blockSignals(False)

    def _set(self, field, v):
        if self.track is None:
            return
        setattr(self.track.p, field, v)
        self.win.on_track_changed(self.track, field)

    def _name_changed(self):
        if self.track:
            self._set("name", self.name_edit.text().strip() or self.track.p.name)

    def _tpl_eq_changed(self, v):
        self._set("template_eq", v)
        self._refresh_eq()

    def _geq_changed(self, idx, val):
        if not self.track:
            return
        g = val / 2.0
        self.track.p.geq[idx] = g
        self.geq_vals[idx].setText(f"{g:+.1f}" if g else "0")
        self.win.on_track_changed(self.track, "geq")
        self._refresh_eq()

    def _geq_reset(self):
        if not self.track:
            return
        self.track.p.geq = [0.0] * len(dsp.GEQ_FREQS)
        self.win.on_track_changed(self.track, "geq")
        self.sync()

    def _refresh_eq(self):
        if self.track:
            self.curve.set_sos(self.track.sos, self.track.sr)

    def _norm_changed(self, v):
        if self.track:
            self.track.p.normalized = True
            self._set("norm_db", v)

    def _suggest(self):
        t = self.track
        if not t or not t.analysis:
            self.win.status(_("Esegui prima ANALIZZA."))
            return
        for k, v in suggest_comp_settings(t.p.tag, t.analysis, self.win.engine.peak_after_norm(t)).items():
            setattr(t.p, k, v)
        t.p.comp_on = True
        self.win.on_track_changed(t, "comp_on")
        self.sync()


# ======================================================================= dialog export

class ExportDialog(QDialog):
    def __init__(self, parent, default_dir, default_name):
        super().__init__(parent)
        self.setWindowTitle(_("Esporta"))
        self.setMinimumWidth(480)
        form = QFormLayout(self)
        self.fmt = QComboBox()
        self.fmt.addItems(list(exporter.FORMATS))
        self.fmt.setCurrentText(_("WAV 24 bit"))
        self.mix = QCheckBox(_("Traccia unica mixata (stereo)"))
        self.mix.setChecked(True)
        self.stems = QCheckBox(_("Tracce singole (processate, con pan e master)"))
        self.dir = QLineEdit(default_dir)
        b = QPushButton("...")
        b.setFixedWidth(34)
        b.clicked.connect(self._browse)
        drow = QHBoxLayout()
        drow.addWidget(self.dir, 1)
        drow.addWidget(b)
        self.name = QLineEdit(default_name)
        form.addRow(_("FORMATO"), self.fmt)
        form.addRow("", self.mix)
        form.addRow("", self.stems)
        form.addRow(_("CARTELLA"), drow)
        form.addRow(_("NOME"), self.name)
        note = QLabel(_("16 bit e MP3 con dither TPDF. Le tracce singole sommate danno il mix."))
        note.setProperty("dim", True)
        note.setWordWrap(True)
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(_("ESPORTA"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(_("ANNULLA"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, _("Cartella di esportazione"), self.dir.text())
        if d:
            self.dir.setText(d)

    def _ok(self):
        if not (self.mix.isChecked() or self.stems.isChecked()):
            QMessageBox.warning(self, _("Esporta"), _("Seleziona almeno una delle due modalita'."))
            return
        self.accept()


# ======================================================================= finestra principale

class MainWindow(QMainWindow):
    def __init__(self, state: dict | None = None):
        super().__init__()
        state = state or {}
        self.engine = state.get("engine") or MixEngine()
        self.player = state.get("player") or Player(self.engine)
        self.strips: dict[str, ChannelStrip] = {}
        self.selected: Track | None = None
        self.project_path: str | None = state.get("project_path")
        self.job: Job | None = None
        self.comp_jobs: dict[str, Job] = {}
        self._tick_n = 0
        self._error_shown = None
        self.undo = state.get("undo") or UndoStack()
        self.master_win = MasterWindow(self)       # pagina MASTER (resta viva anche quando cambia la lingua)
        self.record_page = RecordPage(self)        # pagina REC
        from .update import Updater
        self.updates = Updater(self)
        self.pending_update = None

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(asset("icon.png")))
        self.resize(1400, 900)
        self.setAcceptDrops(True)

        self._build_ui()
        self.show_view(0)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self.sync_settings()
        self._update_buttons()
        if not self.player.available:
            self.status(_('Riproduzione non disponibile (PortAudio): {v1}').format(v1=self.player.error))
        if state:
            self._restore_state(state)

    # ------------------------------------------------------------------ costruzione UI
    def _build_ui(self):
        """Costruisce tutta l'interfaccia (rifatta quando cambia la lingua, senza chiudere la finestra)."""
        for act in self.actions():          # scorciatoie della versione precedente
            self.removeAction(act)
            act.deleteLater()
        self.strips = {}
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.header_bar = self._build_header()
        root.addWidget(self.header_bar)
        self.transport_bar = self._build_transport()
        root.addWidget(self.transport_bar)
        for bar in (self.header_bar, self.transport_bar):
            bar.setMinimumWidth(1)              # su schermi stretti si accorciano invece di allargare la finestra

        split = QSplitter(Qt.Orientation.Vertical)
        split.setHandleWidth(4)
        self.mixer_area = QScrollArea()
        self.mixer_area.setWidgetResizable(True)
        self.mixer_box = MixerBox()
        self.mixer_box.moved.connect(self._drop_move)
        self.mixer_lay = QHBoxLayout(self.mixer_box)
        self.mixer_lay.setContentsMargins(8, 8, 8, 8)
        self.mixer_lay.setSpacing(6)
        self.empty = QLabel(_("NESSUNA TRACCIA\n\nFILE > Aggiungi tracce (Ctrl+I) oppure trascina qui i file WAV / FLAC / AIFF"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("dim", True)
        self.mixer_lay.addWidget(self.empty, 1)
        self.mixer_lay.addStretch(0)
        self.mixer_area.setWidget(self.mixer_box)
        split.addWidget(self.mixer_area)
        self.detail = DetailPanel(self)
        det_scroll = QScrollArea()
        det_scroll.setWidgetResizable(True)
        det_scroll.setWidget(self.detail)
        split.addWidget(det_scroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([420, 360])
        self.pages = QStackedWidget()
        self.pages.addWidget(split)
        self.editor = EditorPage(self)
        self.pages.addWidget(self.editor)
        self.pages.addWidget(self.master_win)
        self.pages.addWidget(self.record_page)      # indice 3
        self._attach_master_buttons()
        root.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.msg = QLabel(_("Pronto."))
        self.progress = ProgressBar()
        self.progress.setFixedWidth(300)
        self.progress.hide()
        self.cancel_btn = QPushButton(_("ANNULLA"))
        self.cancel_btn.hide()
        self.cancel_btn.clicked.connect(lambda: self.job and self.job.cancel())
        sb.addWidget(self.msg, 1)
        sb.addPermanentWidget(self.progress)
        sb.addPermanentWidget(self.cancel_btn)

        for seq, fn in ((Qt.Key.Key_Space, self.space_play), (Qt.Key.Key_Home, self.space_stop),
                        (Qt.Key.Key_F1, lambda: self.show_view(0)), (Qt.Key.Key_F2, lambda: self.show_view(1)),
                        (Qt.Key.Key_F3, lambda: self.goto_master()), (Qt.Key.Key_F4, lambda: self.show_view(3)),
                        ):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(fn)
            self.addAction(a)



    def _build_header(self):
        h = QFrame()
        h.setObjectName("header")
        flow = FlowLayout(h, hspacing=14, vspacing=6)   # su schermi stretti va a capo invece di tagliare i tasti
        flow.setContentsMargins(10, 8, 10, 8)

        def group():
            w = QWidget()
            gl = QHBoxLayout(w)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(6)
            flow.addWidget(w)
            return w, gl

        _g, lay = group()
        icon = QLabel()
        icon.setPixmap(QPixmap(asset("icon.png")).scaled(26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
        title = QLabel(_("LIVE RECORDING EDITOR"))
        title.setObjectName("title")
        title.setFont(theme.mono_font(11, True))
        lay.addWidget(icon)
        lay.addWidget(title)
        _g, lay = group()
        self.b_file = QPushButton(_("FILE  ▾"))
        self.b_file.setToolTip(_("Tracce e progetti"))
        self.file_menu = QMenu(self)
        self.a_add = self.file_menu.addAction(_("AGGIUNGI TRACCE"), lambda: self.add_tracks(), QKeySequence("Ctrl+I"))
        self.file_menu.addSeparator()
        self.a_new = self.file_menu.addAction(_("NUOVO PROGETTO"), lambda: self.new_project(), QKeySequence("Ctrl+N"))
        self.a_open = self.file_menu.addAction(_("APRI PROGETTO"), lambda: self.open_project(), QKeySequence.StandardKey.Open)
        self.recent_menu = self.file_menu.addMenu(_("PROGETTI RECENTI"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.file_menu.addSeparator()
        self.a_save = self.file_menu.addAction(_("SALVA"), lambda: self.save_project(), QKeySequence.StandardKey.Save)
        self.a_save_as = self.file_menu.addAction(_("SALVA CON NOME"), lambda: self.save_project(ask=True),
                                                  QKeySequence("Ctrl+Shift+S"))
        self.file_menu.addSeparator()
        self.file_menu.addAction(_("RIPARA WAV REGISTRATI"), lambda: self.repair_wavs())
        self.file_menu.addAction(_("CERCA AGGIORNAMENTI"), lambda: self.updates.check(manual=True))
        self.file_menu.addSeparator()
        self.file_menu.addAction(_("PREFERENZE"), lambda: self.open_preferences(), QKeySequence("Ctrl+,"))
        self.file_menu.addSeparator()
        self.file_menu.addAction(_("ESCI"), lambda: self.close(), QKeySequence("Ctrl+Q"))
        for a in self.file_menu.actions():
            a.setShortcutVisibleInContextMenu(True)
            self.addAction(a)               # scorciatoie attive anche a menu chiuso
        for m in (self.file_menu, self.recent_menu):
            m.setFont(theme.mono_font(9))       # stesso font dei tasti (su Windows i menu non lo ereditano)
        self.b_file.setMenu(self.file_menu)
        lay.addWidget(self.b_file)
        lay.addSpacing(8)
        self.v_rec = QPushButton("REC")
        self.v_mixer = QPushButton(_("MIXER"))
        self.v_editor = QPushButton(_("EDITOR"))
        self.v_master = QPushButton("MASTER")
        for b, idx, tip in ((self.v_rec, 3, _("Registrazione multitraccia da scheda audio o mixer  [F4]")),
                            (self.v_mixer, 0, _("Mixer: fader, pan, EQ, compressori  [F1]")),
                            (self.v_editor, 1, _("Editor: tracce una sotto l'altra, tagli, allineamento  [F2]")),
                            (self.v_master, 2, _("Mastering della traccia mixata ed export per lo streaming  [F3]"))):
            b.setCheckable(True)
            b.setToolTip(tip)
            if idx == 2:
                b.clicked.connect(lambda _u=False: self.goto_master())
            else:
                b.clicked.connect(lambda _u=False, i=idx: self.show_view(i))
            lay.addWidget(b)
        self.v_mixer.setChecked(True)

        # --- strumenti del MIXER (nascosti in EDITOR e MASTER)
        self.mixer_tools, ml = group()

        def btn(text, fn, tip="", primary=False):
            b = QPushButton(text)
            b.clicked.connect(fn)
            b.setToolTip(tip)
            if primary:
                b.setObjectName("primary")
            ml.addWidget(b)
            return b

        self.b_an = btn(_("1 ANALIZZA"), self.analyze, _("Livelli, loudness, dinamica e necessita' di compressore"), True)
        self.b_norm = btn(_("2 NORMALIZZA"), self.normalize, _("Porta il picco di ogni traccia al target"), True)
        self.b_auto = btn(_("3 MIX AUTO"), self.auto_mix, _("Applica la scheda: volumi, pan, EQ, compressori e master"), True)
        ml.addSpacing(14)
        self.b_exp = btn(_("ESPORTA"), self.export, _("WAV / FLAC / MP3, mix o tracce singole"))
        self.mixer_opts, ml = group()          # impostazioni del mixer: gruppo a parte, puo' andare a capo

        def lab(t):
            l = QLabel(t)
            l.setProperty("dim", True)
            ml.addWidget(l)

        lab(_("CHITARRE"))
        self.c_gtr = QComboBox()
        self.c_gtr.addItem(_("HARD 100/100"), "hard")
        self.c_gtr.addItem(_("CLUB 80/100"), "club")
        self.c_gtr.setToolTip(_("Panning chitarre: hard panning o panning da club"))
        self.c_gtr.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.c_gtr.currentIndexChanged.connect(self._settings_changed)
        ml.addWidget(self.c_gtr)
        lab(_("NORM"))
        self.c_norm = QComboBox()
        self.c_norm.addItem(_("PICCO ROBUSTO"), "robust")
        self.c_norm.addItem(_("PICCO REALE"), "peak")
        self.c_norm.setToolTip(_("Robusto: ignora i click/colpi isolati tipici dei live"))
        self.c_norm.currentIndexChanged.connect(self._settings_changed)
        ml.addWidget(self.c_norm)
        self.s_norm = QDoubleSpinBox()
        self.s_norm.setRange(-24, 0)
        self.s_norm.setDecimals(1)
        self.s_norm.setSuffix(_(" dBFS"))
        self.s_norm.setToolTip(_("Target della normalizzazione"))
        self.s_norm.valueChanged.connect(self._settings_changed)
        ml.addWidget(self.s_norm)

        # --- strumenti del MASTER (i tasti della schermata di mastering, mostrati solo in MASTER)
        self.master_tools, self.master_tools_lay = group()
        self.master_tools.hide()
        self.header_fill, _gl = group()            # in EDITOR la barra resta pulita
        self.header_fill.hide()
        h.setMinimumWidth(1)
        return h

    def _build_transport(self):
        f = QFrame()
        f.setObjectName("header")
        lay = QHBoxLayout(f)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)
        self.b_play = QPushButton("▶")
        self.b_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)     # lo Spazio non deve "premere" il tasto
        self.b_play.setFixedSize(40, 30)
        self.b_play.setToolTip(_("Play / Pausa (Spazio)"))
        self.b_play.clicked.connect(self.toggle_play)
        self.b_stop = QPushButton("■")
        self.b_stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_stop.setFixedSize(40, 30)
        self.b_stop.setToolTip(_("Stop (Home)"))
        self.b_stop.clicked.connect(self.stop)
        self.time_lbl = QLabel("00:00.0 / 00:00.0")
        self.time_lbl.setFont(theme.mono_font(10, True))
        self.time_lbl.setMinimumWidth(170)
        self.wave = WaveformView()
        self.wave.seek_requested.connect(self._seek_frac)
        lay.addWidget(self.b_play)
        lay.addWidget(self.b_stop)
        lay.addWidget(self.time_lbl)
        lay.addWidget(self.wave, 1)

        mb = QVBoxLayout()
        mrow = QHBoxLayout()
        ml = QLabel(_("MASTER"))
        ml.setProperty("dim", True)
        self.master = QSlider(Qt.Orientation.Horizontal)
        self.master.setRange(-300, 120)
        self.master.setFixedWidth(150)
        self.master.setToolTip(_("Guadagno master (doppio clic = 0 dB)"))
        self.master.valueChanged.connect(self._master_changed)
        self.master.mouseDoubleClickEvent = lambda e: self.master.setValue(0)
        self.master_lbl = QLabel(_("+0.0 dB"))
        self.master_lbl.setFixedWidth(64)
        mrow.addWidget(ml)
        mrow.addWidget(self.master)
        mrow.addWidget(self.master_lbl)
        mb.addLayout(mrow)
        self.master_meter = LevelMeter(2, horizontal=True)
        mb.addWidget(self.master_meter)
        self.master_peak_lbl = QLabel(_("picco --"))
        self.master_peak_lbl.setProperty("dim", True)
        mb.addWidget(self.master_peak_lbl)
        lay.addLayout(mb)
        self._master_hold = 0.0
        return f

    # ------------------------------------------------------------------ utilita'
    def status(self, text: str):
        self.msg.setText(text)

    def _update_buttons(self):
        has = bool(self.engine.tracks)
        busy = self.job is not None
        for b in (self.b_an, self.b_norm, self.b_auto, self.v_master, self.b_exp, self.a_save, self.a_save_as):
            b.setEnabled(has and not busy)
        for a in (self.a_add, self.a_open, self.a_new, self.recent_menu):
            a.setEnabled(not busy)
        self.empty.setVisible(not has)

    def run_job(self, fn, on_done, label, *args):
        if self.job is not None:
            return
        job = Job(fn, *args)
        self.job = job
        self.progress.start()
        self.cancel_btn.show()
        self.status(label)
        job.progress.connect(lambda f, t: (self.progress.set_fraction(f), t and self.status(t)))

        def finish(res):
            self.job = None
            self.progress.hide()
            self.cancel_btn.hide()
            self._update_buttons()
            on_done(res, job.cancelled())

        def fail(err):
            self.job = None
            self.progress.hide()
            self.cancel_btn.hide()
            self._update_buttons()
            self.status(_('Errore: {err}').format(err=err))
            QMessageBox.critical(self, APP_NAME, err)

        job.done.connect(finish)
        job.failed.connect(fail)
        self._update_buttons()
        job.start()

    def sync_settings(self):
        s = self.engine.settings
        for w in (self.c_gtr, self.c_norm, self.s_norm, self.master):
            w.blockSignals(True)
        self.c_gtr.setCurrentIndex(0 if s.guitar_mode == "hard" else 1)
        self.c_norm.setCurrentIndex(0 if s.norm_mode == "robust" else 1)
        self.s_norm.setValue(s.norm_target)
        self.master.setValue(int(round(s.master_db * 10)))
        self.master_lbl.setText(_('{v0:+.1f} dB').format(v0=s.master_db))
        for w in (self.c_gtr, self.c_norm, self.s_norm, self.master):
            w.blockSignals(False)

    def _settings_changed(self):
        s = self.engine.settings
        s.guitar_mode = self.c_gtr.currentData()
        s.norm_mode = self.c_norm.currentData()
        s.norm_target = self.s_norm.value()
        self.detail.sync()

    def _master_changed(self, v):
        self.engine.settings.master_db = v / 10.0
        self.master_lbl.setText(_('{v0:+.1f} dB').format(v0=v / 10))

    def sync_all(self):
        for st in self.strips.values():
            st.sync()
        self.detail.sync()
        self.sync_settings()
        self._update_wave()

    # ------------------------------------------------------------------ tracce
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        files = [f for f in files if os.path.splitext(f)[1].lower() in (".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3")]
        if files:
            self.load_files(sorted(files))

    def add_tracks(self):
        files, _u = QFileDialog.getOpenFileNames(self, _("Aggiungi tracce"), "", _(AUDIO_FILTER))
        if files:
            self.load_files(files)

    def load_files(self, files, entries=None, on_done=None):
        def work(job, files):
            n = len(files)
            fr = [0.0] * n

            def load(i):
                if job.cancelled():
                    return None
                e = entries[i] if entries else None
                params = e["params"] if e else None
                has_analysis = bool(e and e.get("analysis"))

                def onp(f, i=i):
                    fr[i] = f
                    job.progress.emit(sum(fr) / n, _('Carico e analizzo {v1} tracce').format(v1=len(files)))

                t = Track.load(files[i], self.engine.settings.sr, params, analyze=not has_analysis,
                               cancel=job.cancelled, on_progress=onp, edl=e.get("edl") if e else None,
                               cuts=e.get("cuts") if e else None)
                if has_analysis:
                    t.analysis = e.get("analysis")
                    t.comp_recommended = e.get("comp_recommended", False)
                    if t.analysis:
                        t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, t.analysis)
                    else:
                        t.comp_reason = e.get("comp_reason", "")
                    t.rebuild_eq()
                onp(1.0)
                return t

            first = load(0)            # la prima traccia decide la frequenza del progetto
            if first is None:
                return []
            if self.engine.settings.sr is None:
                self.engine.settings.sr = first.sr
            rest = list(pool().map(load, range(1, n)))
            return [t for t in [first] + rest if t is not None]

        def done(tracks, cancelled):
            for t in tracks:
                self._add_track(t)
            self._update_buttons()
            if tracks and self.selected is None:
                self.select(tracks[0])
            self.status(_('{v0} tracce caricate @ {v2} Hz.').format(v0=len(tracks), v2=self.engine.sr))
            if on_done:
                on_done()

        self.run_job(work, done, _("Caricamento tracce..."), files)

    def _add_track(self, t: Track, after: Track | None = None):
        if after is not None and after in self.engine.tracks:
            self.engine.tracks.insert(self.engine.tracks.index(after) + 1, t)
        else:
            self.engine.tracks.append(t)
        strip = ChannelStrip(t, len(self.engine.tracks))
        strip.selected.connect(self.select)
        strip.changed.connect(self.on_track_changed)
        strip.move_requested.connect(lambda tr, d: self.move_track(tr, self.engine.tracks.index(tr) + d))
        strip.remove_requested.connect(self.ask_remove_track)
        self.strips[t.uid] = strip
        self._relayout_strips()

    def _relayout_strips(self):
        while self.mixer_lay.count():
            self.mixer_lay.takeAt(0)
        if not self.engine.tracks:
            self.mixer_lay.addWidget(self.empty, 1)
            if hasattr(self, "editor"):
                self.editor.refresh()
            return
        for i, t in enumerate(self.engine.tracks):
            s = self.strips[t.uid]
            s.set_index(i + 1)
            self.mixer_lay.addWidget(s)
        self.mixer_lay.addStretch(1)
        self.empty.hide()
        if hasattr(self, "editor"):
            self.editor.refresh()

    def _attach_master_buttons(self):
        """Porta nella barra in alto i tasti del mastering (AGGIORNA MIX, REFERENCE, AUTO MASTER, ESPORTA MASTER)."""
        m = self.master_win
        if m is None or not hasattr(m, "b_export"):
            return
        keep = [m.b_refresh, m.b_ref, m.b_auto, m.b_export]
        lay = self.master_tools_lay
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None and w not in keep:     # tasti di una versione precedente (cambio lingua)
                w.hide()
                w.deleteLater()
        for i, b in enumerate(keep):
            if i == 3:
                lay.addSpacing(14)
            lay.addWidget(b)
            b.show()
        lay.addStretch(1)

    def goto_master(self):
        """MASTER: se il mix non e' ancora stato creato lo prepara, poi apre la schermata."""
        if not self.engine.tracks:
            self.show_view(self.pages.currentIndex())
            return
        if self.master_win.src is None:
            self.open_master()
        else:
            self.show_view(2)

    def show_view(self, i: int):
        # le pagine nascoste non devono imporre la loro larghezza minima (altrimenti la finestra
        # diventa piu' larga dello schermo e il mixer viene tagliato a destra)
        for k in range(self.pages.count()):
            pol = QSizePolicy.Policy.Preferred if k == i else QSizePolicy.Policy.Ignored
            self.pages.widget(k).setSizePolicy(pol, pol)
        self.pages.setCurrentIndex(i)
        self.v_mixer.setChecked(i == 0)
        self.v_editor.setChecked(i == 1)
        self.v_master.setChecked(i == 2)
        self.v_rec.setChecked(i == 3)
        # prima si nasconde quello che esce, poi si mostra quello che entra: mai due gruppi visibili insieme
        groups = ((self.mixer_tools, i == 0), (self.mixer_opts, i == 0), (self.master_tools, i == 2),
                  (self.header_fill, i in (1, 3)))
        for w_, show in groups:
            if not show:
                w_.hide()
        for w_, show in groups:
            if show:
                w_.show()
        self.transport_bar.setVisible(i in (0, 1))  # master e REC hanno il loro trasporto
        if i in (2, 3):
            self.player.pause()
        if i != 2:
            self.master_win.player.pause()
        if i == 1:
            self.editor.view.setFocus()

    def on_edit(self, tracks, label: str = ""):
        """Dopo un montaggio: aggiorna forme d'onda, durata e avvisa il mastering."""
        for t in tracks:
            t.refresh_overview()
        self._update_wave()
        if label:
            self.status(_('{label}.  Durata progetto {v2}').format(label=label, v2=fmt_time(self.engine.length / self.engine.sr)))
        if self.master_win.src:
            self.master_win.status(_("Il montaggio e' cambiato: premi AGGIORNA MIX per riportarlo nel mastering."))

    def repair_wavs(self, folder: str | None = None):
        """Riscrive in forma classica l'intestazione dei WAV di una cartella (registrazioni delle versioni
        precedenti o interrotte da un crash), cosi' si aprono anche negli altri programmi audio."""
        from .. import wavfix
        if folder is None:
            from .. import recorder as R
            start = str(QSettings("LiveRecordingEditor", "LiveRecordingEditor").value("rec/folder", "")
                        or R.default_folder())
            folder = QFileDialog.getExistingDirectory(self, _("Cartella con i WAV da riparare"), start)
            if not folder:
                return
        try:
            fixed = wavfix.fix_folder(folder)
        except OSError as e:
            QMessageBox.warning(self, _("RIPARA WAV REGISTRATI"), str(e))
            return
        if fixed:
            msg = _("{n} file riparati: ora si aprono anche negli altri programmi audio.").format(n=len(fixed))
        else:
            msg = _("Nessun file da riparare in questa cartella.")
        QMessageBox.information(self, _("RIPARA WAV REGISTRATI"), msg)

    def declip_tracks(self, tracks: list[Track], after=None):
        """ELIMINA CLIP sulle tracce indicate: trova i picchi tagliati e li ricostruisce in un nuovo file
        (l'originale resta intatto; ANNULLA torna all'originale)."""
        from .. import declip
        tracks = [t for t in tracks if t in self.engine.tracks]
        if not tracks or self.job is not None:
            return
        self.player.pause()
        self.master_win.player.pause()

        def work(job):
            out = []
            n = len(tracks)
            for i, t in enumerate(tracks):
                if job.cancelled():
                    break
                job.progress.emit(i / n, _('Cerco le clip: {v1}').format(v1=t.p.name))
                info = declip.scan(t.source_path, job.cancelled)
                if not info or info["runs"] == 0:
                    out.append((t, info, None))
                    continue
                dst = declip.output_path(t.path, CACHE_DIR)
                job.progress.emit(i / n, _('Ricostruisco i picchi: {v1}').format(v1=t.p.name))
                declip.declip_file(t.source_path, dst,
                                   lambda f, i=i: job.progress.emit((i + f) / n, ""), job.cancelled)
                out.append((t, info, dst))
            return out

        def done(res, cancelled):
            if cancelled or not res:
                self.status(_("Elimina clip annullato."))
                return
            fixed = [(t, info, dst) for t, info, dst in res if dst]
            old_paths = {t.uid: t.path for t, _i, _d in fixed}
            if fixed:
                self.undo.push(self.engine.tracks, _("Elimina clip"))
                for t, _info, dst in fixed:
                    t.swap_source(dst)
                self.on_edit([t for t, _i, _d in fixed])
                self.editor.refresh()
            lines = []
            for t, info, dst in res:
                if dst:
                    lines.append(_("{v1}: {n} picchi tagliati ricostruiti ({ms:.0f} ms in tutto)").format(
                        v1=t.p.name, n=info["runs"], ms=info["seconds"] * 1000))
                else:
                    lines.append(_("{v1}: nessuna clip").format(v1=t.p.name))
            self.status(_("Elimina clip: {n} tracce riparate.").format(n=len(fixed)))
            msg = "\n".join(lines)
            if fixed:
                msg += "\n\n" + _("I file originali non sono stati modificati: le tracce ora leggono le copie "
                                     "'declip' accanto agli originali. ANNULLA (Ctrl+Z) torna agli originali.")
            QMessageBox.information(self, _("Elimina clip"), msg)
            if after:
                after([(old_paths[t.uid], dst) for t, _i, dst in fixed])

        self.run_job(work, done, _("Elimina clip..."))

    def move_track(self, t: Track, index: int):
        """Sposta una traccia nella posizione indicata (ordine dei canali e delle tracce esportate)."""
        tracks = self.engine.tracks
        if t not in tracks:
            return
        index = max(0, min(index, len(tracks) - 1))
        if tracks.index(t) == index:
            return
        tracks.remove(t)
        tracks.insert(index, t)
        self._relayout_strips()
        self.select(t)
        self.mixer_area.ensureWidgetVisible(self.strips[t.uid])

    def _drop_move(self, uid: str, index: int):
        t = next((x for x in self.engine.tracks if x.uid == uid), None)
        if t is None:
            return
        cur = self.engine.tracks.index(t)
        self.move_track(t, index - 1 if index > cur else index)

    def ask_remove_track(self, t: Track):
        r = QMessageBox.question(self, APP_NAME, _('Rimuovere la traccia "{v1}" dal progetto?\n\nIl file audio originale non viene toccato.').format(v1=t.p.name))
        if r == QMessageBox.StandardButton.Yes:
            self.remove_track(t)

    def remove_track(self, t: Track | None):
        if t is None:
            return
        was_playing = self.player.playing
        self.player.pause()
        self.engine.tracks.remove(t)
        s = self.strips.pop(t.uid)
        s.setParent(None)
        s.deleteLater()
        self._relayout_strips()
        self.select(self.engine.tracks[0] if self.engine.tracks else None)
        if not self.engine.tracks:
            self.engine.settings.sr = None
            self.player.pos = 0
        self._update_buttons()
        if was_playing and self.engine.tracks:
            self.player.play()

    def bi_amp(self, t: Track | None):
        if t is None:
            return
        nt = t.clone_as("bass_drive")
        lo, hi = TEMPLATES["bass_drive"]["level"]
        nt.p.gain_db = (lo + hi) / 2
        self._add_track(nt, after=t)
        self._update_buttons()
        self.select(nt)
        self.status(_("Traccia BASSO DRIVE creata: HPF 300 Hz + overdrive, volume sotto il basso pulito."))

    def select(self, t: Track | None):
        self.selected = t
        for uid, s in self.strips.items():
            s.set_selected(t is not None and uid == t.uid)
        self.detail.set_track(t)
        self._update_wave()
        if hasattr(self, "editor"):
            self.editor.view.invalidate()

    def _update_wave(self):
        t = self.selected
        if t is None:
            self.wave.set_track(None, self.engine.length / self.engine.sr if self.engine.tracks else 0)
        else:
            self.wave.set_track(t.overview, t.duration, t.p.name)

    def on_track_changed(self, t: Track, field: str):
        if field == "tag":
            tpl = TEMPLATES[t.p.tag]
            t.p.pan = template_pan(t.p.tag, self.engine.settings.guitar_mode)
            t.p.width = tpl.get("width", 100)
            t.p.drive = tpl.get("drive", 0.0)
            if t.analysis:
                t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, t.analysis)
        if field in ("tag", "geq", "template_eq"):
            t.rebuild_eq()
        strip = self.strips.get(t.uid)
        if strip and field in ("tag", "name", "comp_on", "norm_db"):
            strip.sync()
        if field in ("tag", "name") and t is self.selected:
            self.detail.sync()
            self._update_wave()
        if field in ("tag", "name", "mute", "solo", "polarity"):
            self.editor.view.invalidate()

    # ------------------------------------------------------------------ flusso di lavoro
    def analyze(self, then=None):
        def work(job):
            self.engine.analyze(lambda f, m: job.progress.emit(f, m), job.cancelled)

        def done(_u, cancelled):
            if cancelled:
                self.status(_("Analisi annullata."))
                return
            self.sync_all()
            need = [t.p.name for t in self.engine.tracks if t.comp_recommended]
            self.status(_('Analisi completata. Compressore consigliato su: {v1}.').format(v1=', '.join(need) or _('nessuna traccia')))
            if then:
                then()

        self.run_job(work, done, _("Analisi..."))

    def normalize(self, then=None):
        if not all(t.analysis for t in self.engine.tracks):
            self.analyze(then=lambda: self.normalize(then))
            return
        self.engine.normalize()
        self.sync_all()
        s = self.engine.settings
        self.status(_('Tracce normalizzate a {v1:.1f} dBFS ({v3}).').format(v1=s.norm_target, v3=_('picco robusto') if s.norm_mode == 'robust' else _('picco reale')))
        if then:
            then()

    def auto_mix(self):
        if not all(t.analysis for t in self.engine.tracks):
            self.analyze(then=self.auto_mix)
            return
        if not all(t.p.normalized for t in self.engine.tracks):
            self.normalize(then=self.auto_mix)
            return

        def work(job):
            self.engine.auto_mix(lambda f, m: job.progress.emit(f, m), job.cancelled)

        def done(_u, cancelled):
            self.sync_all()
            if cancelled:
                self.status(_("Mix automatico interrotto."))
            else:
                self.status(_('Mix automatico applicato. Master {v1:+.1f} dB (picco a {v3:.1f} dBFS).').format(v1=self.engine.settings.master_db, v3=self.engine.settings.master_target))

        self.run_job(work, done, _("Mix automatico..."))

    def export(self):
        first = self.engine.tracks[0].path
        default_dir = os.path.join(os.path.dirname(first), "export")
        name = os.path.splitext(os.path.basename(self.project_path))[0] if self.project_path else _("Live mix")
        dlg = ExportDialog(self, default_dir, name)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        fmt, out_dir, base = dlg.fmt.currentText(), dlg.dir.text(), dlg.name.text() or _("Live mix")
        mix, stems = dlg.mix.isChecked(), dlg.stems.isChecked()

        def work(job):
            self.engine.update_comp_curves(lambda f: job.progress.emit(0.0, _("Compressori")), job.cancelled)
            return exporter.export(self.engine, out_dir, base, fmt, mix, stems,
                                   lambda f, m: job.progress.emit(f, m), job.cancelled)

        def done(rep, cancelled):
            if cancelled:
                self.status(_("Esportazione annullata."))
                return
            lines = [_('{v0}   picco {pk:.1f} dBFS').format(v0=os.path.basename(p), pk=pk) for p, pk in rep["files"]]
            if rep["clipped"]:
                lines.append("")
                lines += [_('ATTENZIONE clip: {n} ({c} campioni) - abbassa il master').format(n=n, c=c) for n, c in rep["clipped"]]
            self.status(_('Esportati {v1} file in {out_dir}').format(v1=len(rep['files']), out_dir=out_dir))
            QMessageBox.information(self, _("Esportazione completata"), f"{out_dir}\n\n" + "\n".join(lines))

        self.run_job(work, done, _("Esportazione..."))

    def open_master(self):
        """Crea la traccia mixata (stereo, float) e apre la schermata di mastering."""
        if not self.engine.tracks or self.job:
            return
        self.player.pause()
        self.master_win.player.pause()
        engine = self.engine

        def work(job):
            engine.update_comp_curves(lambda f: job.progress.emit(0.05 * f, _("Compressori")), job.cancelled)
            os.makedirs(CACHE_DIR, exist_ok=True)
            path = os.path.join(CACHE_DIR, f"mix_{uuid.uuid4().hex[:8]}.wav")
            total = engine.length
            an = AudioAnalyzer(engine.sr, total, "mix")
            ov = OverviewBuilder(total)
            with sf.SoundFile(path, "w", engine.sr, 2, subtype="FLOAT", format="RF64") as f:
                for _u, y in engine.iter_render(lambda fr: job.progress.emit(0.05 + 0.95 * fr, _("Creo e analizzo la traccia mixata")),
                                               job.cancelled):
                    f.write(y)
                    an.feed(y)
                    ov.feed(y)
            if job.cancelled():
                os.remove(path)
                return None
            return path, an.result(), ov.result()

        def done(res, cancelled):
            if cancelled or not res:
                self.status(_("Mastering annullato."))
                return
            path, mix, overview = res
            self.master_win.set_source(path, mix, overview)
            self.show_view(2)
            self.status(_('Mix pronto per il mastering: {v1:.1f} LUFS, picco {v3:.1f} dBFS.').format(v1=mix['lufs'], v3=mix['peak_db']))

        self.run_job(work, done, _("Preparo il mix per il mastering..."))

    # ------------------------------------------------------------------ progetto
    def save_project(self, ask: bool = False):
        if not self.engine.tracks:
            return
        path = None if ask else self.project_path
        if not path:
            start = self.project_path or os.path.dirname(self.engine.tracks[0].path)
            path, _u = QFileDialog.getSaveFileName(self, _("Salva progetto"), start, _(PROJECT_FILTER))
            if not path:
                return
            if not path.lower().endswith(".lrep"):
                path += ".lrep"
        save_project(path, self.engine.settings, self.engine.tracks, self.engine.master.to_dict())
        self.project_path = path
        self.setWindowTitle(f"{APP_NAME} - {os.path.basename(path)}")
        self._add_recent(path)
        self.status(_('Progetto salvato: {path}').format(path=path))

    # ------------------------------------------------------------------ progetti recenti
    def _recent(self) -> list[str]:
        v = QSettings("LiveRecordingEditor", "LiveRecordingEditor").value("recent", [])
        if isinstance(v, str):
            v = [v]
        return [p for p in (v or []) if os.path.exists(p)]

    def _add_recent(self, path: str):
        path = os.path.abspath(path)
        r = [path] + [p for p in self._recent() if os.path.normcase(p) != os.path.normcase(path)]
        QSettings("LiveRecordingEditor", "LiveRecordingEditor").setValue("recent", r[:10])

    def _fill_recent(self):
        self.recent_menu.clear()
        items = self._recent()
        if not items:
            a = self.recent_menu.addAction(_("NESSUN PROGETTO"))
            a.setEnabled(False)
            return
        for i, p in enumerate(items, 1):
            self.recent_menu.addAction(f"{i}  {os.path.basename(p)}", lambda p=p: self.open_project(p)).setToolTip(p)

    # ------------------------------------------------------------------ cambio lingua senza riavvio
    def _restore_state(self, st: dict):
        for t in self.engine.tracks:
            strip = ChannelStrip(t, 0)
            strip.selected.connect(self.select)
            strip.changed.connect(self.on_track_changed)
            strip.move_requested.connect(lambda tr, d: self.move_track(tr, self.engine.tracks.index(tr) + d))
            strip.remove_requested.connect(self.ask_remove_track)
            self.strips[t.uid] = strip
        self._relayout_strips()
        self.sync_settings()
        sel = st.get("selected")
        self.select(sel if sel in self.engine.tracks else (self.engine.tracks[0] if self.engine.tracks else None))
        self.show_view(st.get("view", 0))
        if self.project_path:
            self.setWindowTitle(f"{APP_NAME} - {os.path.basename(self.project_path)}")
        if st.get("geometry") is not None:
            self.restoreGeometry(st["geometry"])
        self._update_buttons()

    def _refresh_reasons(self):
        """Motivazioni del compressore nella lingua attuale (sono testi calcolati dall'analisi)."""
        for t in self.engine.tracks:
            if t.analysis:
                t.comp_recommended, t.comp_reason = recommend_compressor(t.p.tag, t.analysis)

    def apply_language(self, code: str):
        """Applica la nuova lingua ricostruendo l'interfaccia nella stessa finestra:
        progetto, ascolto, annulla e mastering restano intatti."""
        from ..i18n import save_language, set_language
        save_language(code)
        set_language(code)
        view = self.pages.currentIndex()
        sel = self.selected
        self._refresh_reasons()
        self.setUpdatesEnabled(False)
        try:
            self.master_win.setParent(None)            # la pagina master sopravvive alla ricostruzione
            self.record_page.setParent(None)
            self._build_ui()
            self._restore_state({"selected": sel, "view": view})
            self.master_win.retranslate()
            self.record_page.retranslate()
        finally:
            self.setUpdatesEnabled(True)
        self.status(_("Lingua cambiata."))

    def open_preferences(self):
        PreferencesDialog(self).exec()

    def new_project(self, ask: bool = True):
        if self.job or not self.engine.tracks:
            return
        if ask:
            r = QMessageBox.question(self, APP_NAME, _("Chiudere il progetto attuale e iniziarne uno nuovo?\n\n"
                                     "Le modifiche non salvate andranno perse."))
            if r != QMessageBox.StandardButton.Yes:
                return
        self.player.stop()
        for st in self.strips.values():
            st.setParent(None)
            st.deleteLater()
        self.strips.clear()
        self.engine.tracks.clear()
        self.engine.settings = ProjectSettings()
        for k, v in MasterParams().to_dict().items():
            setattr(self.engine.master, k, v)
        self.master_win.reset()
        if self.pages.currentIndex() == 2:
            self.show_view(0)
        self.undo.clear()
        self.project_path = None
        self.setWindowTitle(APP_NAME)
        self.select(None)
        self.sync_settings()
        self._relayout_strips()
        self._update_buttons()
        self.status(_("Nuovo progetto."))

    def open_project(self, path: str | None = None):
        if self.job:
            return
        if not path:
            path, _u = QFileDialog.getOpenFileName(self, _("Apri progetto"), "", _(PROJECT_FILTER))
        if not path:
            return
        try:
            settings, entries, master = read_project(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, _('Progetto non valido: {e}').format(e=e))
            return
        missing = [e["path"] for e in entries if not os.path.exists(e["resolved"])]
        entries = [e for e in entries if os.path.exists(e["resolved"])]
        self.player.stop()
        for s in self.strips.values():
            s.setParent(None)
            s.deleteLater()
        self.strips.clear()
        self.engine.tracks.clear()
        self.undo.clear()
        self.select(None)
        settings.sr = None
        self.engine.settings = settings
        mp = MasterParams.from_dict(master)
        for k, v in mp.to_dict().items():
            setattr(self.engine.master, k, v)
        self.master_win.reset()
        if self.pages.currentIndex() == 2:
            self.show_view(0)
        self.sync_settings()
        self.project_path = path
        self._add_recent(path)
        self.setWindowTitle(f"{APP_NAME} - {os.path.basename(path)}")
        self._relayout_strips()
        if missing:
            QMessageBox.warning(self, APP_NAME, _("File non trovati:\n") + "\n".join(missing))
        if entries:
            self.load_files([e["resolved"] for e in entries], entries)
        self._update_buttons()

    # ------------------------------------------------------------------ trasporto
    def space_play(self):
        """Barra spaziatrice: comanda il trasporto della schermata visibile (mixer/editor oppure master)."""
        if self.pages.currentIndex() == 2:
            self.master_win.toggle_play()
        elif self.pages.currentIndex() == 3:
            return
        else:
            self.toggle_play()

    def space_stop(self):
        if self.pages.currentIndex() == 2:
            self.master_win.stop()
        elif self.pages.currentIndex() == 3:
            return
        else:
            self.stop()

    def toggle_play(self):
        if not self.engine.tracks:
            return
        if self.player.playing:
            self.player.pause()
        else:
            self.master_win.player.pause()
            if not self.player.play():
                self.status(_('Riproduzione non disponibile: {v1}').format(v1=self.player.error))

    def stop(self):
        self.player.stop()

    def _seek_frac(self, frac):
        dur = self.selected.length if self.selected else self.engine.length
        self.player.seek(frac * dur)

    def _tick(self):
        self._tick_n += 1
        self.editor.on_tick()
        pl = self.player
        sr = self.engine.sr
        total = self.engine.length
        self.b_play.setText("❚❚" if pl.playing else "▶")
        self.time_lbl.setText(f"{fmt_time(pl.pos / sr)} / {fmt_time(total / sr)}")
        dur = self.selected.length if self.selected else total
        self.wave.set_position(pl.pos / dur if dur else 0)
        for uid, s in self.strips.items():
            l, r = pl.meters.get(uid, (0.0, 0.0)) if pl.playing else (0.0, 0.0)
            s.meter.set_peaks([l, r] if s.meter.channels == 2 else [max(l, r)])
        mp = pl.master_peak if pl.playing else (0.0, 0.0)
        self.master_meter.set_peaks(mp)
        if pl.playing:
            self._master_hold = max(self._master_hold, *mp)
            self.master_peak_lbl.setText(_('picco {v1:6.1f} dBFS').format(v1=dsp.lin2db(self._master_hold)))
        t = self.selected
        if t is not None:
            if t.p.comp_on and t.comp_ready() and pl.playing:
                i = min(len(t.comp_curve) - 1, pl.pos // dsp.COMP_HOP)
                self.detail.gr.setText(_('GR {v1:5.1f} dB').format(v1=-t.comp_curve[i]))
            elif t.p.comp_on and not t.comp_ready():
                self.detail.gr.setText("calcolo...")
            else:
                self.detail.gr.setText(_("GR  0.0 dB"))
        if pl.error and pl.error != self._error_shown and pl.available:
            self._error_shown = pl.error
            self.status(_('Audio: {v1}').format(v1=pl.error))
        if self._tick_n % 12 == 0:
            self._schedule_comp()

    def _schedule_comp(self):
        """Ricalcola in background le curve del compressore non aggiornate."""
        if self.job is not None:
            return
        for t in self.engine.tracks:
            if not t.p.comp_on or t.comp_ready() or t.uid in self.comp_jobs:
                continue
            key = t.comp_key()

            def work(job, t=t, key=key):
                t.compute_comp_curve(cancel=lambda: t.comp_key() != key)

            job = Job(work)
            self.comp_jobs[t.uid] = job
            job.done.connect(lambda _u, uid=t.uid: self.comp_jobs.pop(uid, None))
            job.failed.connect(lambda _u, uid=t.uid: self.comp_jobs.pop(uid, None))
            job.start()

    def show_initial(self):
        """All'avvio: a schermo intero, a meno che l'ultima volta la finestra fosse stata ridimensionata."""
        st = QSettings("LiveRecordingEditor", "LiveRecordingEditor")
        geo = st.value("window/geometry")
        maximized = str(st.value("window/maximized", "true")).lower() != "false"
        if geo is not None and not maximized:
            self.restoreGeometry(geo)
            self.show()
        else:
            self.showMaximized()
        # controllo aggiornamenti qualche secondo dopo l'avvio (si disattiva nelle preferenze)
        QTimer.singleShot(6000, lambda: self.updates.check(manual=False))

    def closeEvent(self, e):
        if self.record_page.rec.recording:
            r = QMessageBox.question(self, APP_NAME, _("Registrazione in corso. Fermarla, salvare i file e chiudere?"))
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
        self.record_page.shutdown()
        st = QSettings("LiveRecordingEditor", "LiveRecordingEditor")
        st.setValue("window/maximized", self.isMaximized() or self.isFullScreen())
        if not self.isMaximized():
            st.setValue("window/geometry", self.saveGeometry())
        self.player.stop()
        if self.master_win is not None:
            self.master_win.release()
            if self.master_win.src:
                try:
                    os.remove(self.master_win.src)
                except OSError:
                    pass
        super().closeEvent(e)
        if e.isAccepted() and getattr(self, "pending_update", None):
            from .. import updater
            path, kind = self.pending_update
            self.pending_update = None
            try:
                updater.launch(path, kind)       # il setup / Installer aggiorna l'app appena chiusa
            except OSError as err:
                QMessageBox.warning(None, APP_NAME, str(err))
