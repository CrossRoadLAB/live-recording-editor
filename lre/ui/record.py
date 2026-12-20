"""Schermata REC: registrazione multitraccia da scheda audio o mixer digitale (USB / ASIO)."""

from __future__ import annotations

import os
import sys

import numpy as np
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import recorder as R
from .. import watchdog
from ..dsp import lin2db
from ..i18n import _
from ..templates import TEMPLATES, guess_tag, template_pan
from ..track import TrackParams
from . import theme
from .widgets import LevelMeter, TagCombo

SETTINGS = ("LiveRecordingEditor", "LiveRecordingEditor")


def fmt_hms(sec: float) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def fmt_size(b: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{int(b)} B"
        b /= 1024


def dim(text):
    l = QLabel(text)
    l.setProperty("dim", True)
    return l


WAVE_FLOOR_DB = -54.0      # la forma d'onda e' in scala dB: anche i canali a basso livello si vedono bene


def _rgb(hex_color: str, alpha: float = 1.0) -> np.uint32:
    c = QColor(hex_color)
    return np.uint32((int(255 * alpha) << 24) | (c.red() << 16) | (c.green() << 8) | c.blue())


class RecWave(QWidget):
    """Forma d'onda della registrazione che si compone man mano (disegnata come immagine numpy)."""

    BG = _rgb("#050506")
    MID = _rgb("#1d1d21")

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(30)
        self.setMinimumWidth(120)
        self.levels = np.zeros(0, dtype=np.float32)   # 0..1 per colonna (pixel)
        self.clipped = np.zeros(0, dtype=bool)
        self.cursor = -1                               # x della fine della registrazione (testina)
        self.active = True
        self.recording = False
        self._img = None
        self._buf = None

    def set_data(self, levels, clipped, cursor, active, recording):
        self.levels, self.clipped, self.cursor = levels, clipped, cursor
        self.active, self.recording = active, recording
        self._img = None
        self.update()

    def _render(self):
        w, h = max(1, self.width()), max(1, self.height())
        buf = np.full((h, w), self.BG, dtype=np.uint32)
        mid = (h - 1) / 2.0
        buf[int(mid)] = self.MID
        k = min(len(self.levels), w)
        if k:
            half = self.levels[:k] * mid
            dist = np.abs(np.arange(h, dtype=np.float32) - mid)[:, None]
            mask = dist <= np.maximum(half, 0.5 * (self.levels[:k] > 0))[None, :]
            base = _rgb(theme.OK if self.active else theme.DIM, 0.95 if self.active else 0.55)
            loud = _rgb(theme.WARN)
            colors = np.full(k, base, dtype=np.uint32)
            if self.active:
                colors[self.levels[:k] > 0.9] = loud                  # sopra circa -6 dBFS
            colors[self.clipped[:k]] = _rgb(theme.CLIP)
            region = buf[:, :k]
            region[mask] = np.broadcast_to(colors[None, :], mask.shape)[mask]
        if 0 <= self.cursor < w:
            buf[:, self.cursor] = _rgb(theme.CLIP if self.recording else theme.DIM)
        self._buf = buf
        self._img = QImage(buf.data, w, h, w * 4, QImage.Format.Format_ARGB32)

    def resizeEvent(self, e):
        self._img = None
        super().resizeEvent(e)

    def paintEvent(self, _e):
        if self._img is None or self._img.width() != self.width() or self._img.height() != self.height():
            self._render()
        p = QPainter(self)
        p.drawImage(0, 0, self._img)
        p.end()


class ChannelRow:
    """Una riga di ingresso: arma, numero, nome, strumento, meter. Ogni ingresso e' sempre un file mono
    (una tastiera con due uscite L/R diventa due tracce separate)."""

    def __init__(self, page: "RecordPage", cfg: R.ChannelCfg, grid: QGridLayout, row: int):
        self.cfg = cfg
        self.page = page
        self.arm = QCheckBox()
        self.arm.setChecked(cfg.armed)
        self.arm.setToolTip(_("Registra questo ingresso"))
        self.arm.toggled.connect(self._armed)
        lay = page.layout_info(cfg.index)
        self.kind = lay[1] if lay else "in"
        self.label = lay[0] if lay else f"IN {cfg.index + 1:02d}"
        self.num = QLabel(self.label)
        self.num.setFont(theme.mono_font(9, True))
        self.name = QLineEdit(cfg.name)
        self.name.setPlaceholderText(self.label if lay else f"CH {cfg.index + 1:02d}")
        self.name.editingFinished.connect(self._named)
        self.tag = TagCombo()
        self.tag.setCurrentIndex(max(0, self.tag.findData(cfg.tag if cfg.tag in TEMPLATES else "other")))
        self.tag.currentIndexChanged.connect(self._tagged)
        self.wave = RecWave()
        self.meter = LevelMeter(1, horizontal=True)
        self.meter.setFixedWidth(110)
        self.peak = QLabel("-∞")
        self.peak.setFixedWidth(52)
        self.peak.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.clip = QLabel("CLIP")
        self.clip.setFont(theme.mono_font(7.5, True))
        self.clip.setFixedWidth(34)
        self.clip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for c, w in enumerate((self.arm, self.num, self.name, self.tag, self.wave, self.meter, self.peak,
                               self.clip)):
            grid.addWidget(w, row, c)
        self.hold = 0.0
        self.hold_t = 0
        self.selected = False
        for w in (self.num, self.wave):
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.mousePressEvent = lambda e, s=self: s.page.select_row(s)
        tip = _("Clic per selezionare la traccia (ELIMINA TRACCIA)")
        if self.kind != "in":
            tip = _("Canale USB {n}: è un mix del mixer ({label}), già processato e in ritardo di qualche "
                    "millisecondo rispetto agli ingressi. Non registrarlo insieme ai microfoni.").format(
                n=cfg.index + 1, label=self.label) + "\n" + tip
        self.num.setToolTip(tip)
        self.update_style()

    def widgets(self):
        return (self.arm, self.num, self.name, self.tag, self.wave, self.meter, self.peak, self.clip)

    def _armed(self, v):
        self.cfg.armed = v
        self.update_style()
        self.page.config_changed()

    def _named(self):
        self.cfg.name = self.name.text().strip()
        if self.cfg.name:
            tag = guess_tag(self.cfg.name)
            if tag != "other" and self.cfg.tag == "other":
                self.tag.setCurrentIndex(self.tag.findData(tag))
        self.page.config_changed()

    def _tagged(self, _i):
        self.cfg.tag = self.tag.currentData()
        if not self.cfg.name:
            short = _(TEMPLATES[self.cfg.tag]["short"])
            if self.cfg.tag != "other":
                self.name.setText(short)
                self.cfg.name = short
        self.page.config_changed()

    def update_style(self, paired=False):
        on = self.cfg.armed
        sel = f"background:{theme.SEL};border-radius:2px;" if getattr(self, "selected", False) else ""
        mix = self.kind != "in"
        col = theme.CLIP if on and not paired else (theme.DIM if paired or mix else theme.TEXT)
        self.num.setStyleSheet(f"color:{col};{'font-style:italic;' if mix else ''}{sel}")
        for w in (self.name, self.tag):
            w.setEnabled(not paired)
        self.arm.setEnabled(not paired)

    def clear_level(self):
        """Meter, picco e spia CLIP a zero, subito."""
        self.meter.reset()
        self.hold, self.hold_t = 0.0, 0
        self.peak.setText("-∞")
        self.peak.setStyleSheet(f"color:{theme.TEXT};")
        self.clip.setStyleSheet("color:#3c3c42; border:1px solid #26262a; border-radius:2px;")

    def set_level(self, pk: float, clipped: bool):
        self.meter.set_peaks([pk])
        if pk >= self.hold:
            self.hold, self.hold_t = pk, 25
        elif self.hold_t > 0:
            self.hold_t -= 1
        else:
            self.hold = pk
        hdb = lin2db(self.hold)
        self.peak.setText(f"{hdb:5.1f}" if hdb > -90 else "-∞")
        self.peak.setStyleSheet(f"color:{theme.CLIP if hdb > -0.5 else (theme.WARN if hdb > -6 else theme.TEXT)};")
        self.clip.setStyleSheet(f"color:{theme.BG}; background:{theme.CLIP}; border-radius:2px;" if clipped
                                else "color:#3c3c42; border:1px solid #26262a; border-radius:2px;")


class RecordPage(QWidget):
    """Quarta pagina della finestra principale."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.rec = R.Recorder()
        self.devices: list[dict] = []
        self.cfg: list[R.ChannelCfg] = []
        self.rows: list[ChannelRow] = []
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._content = None
        self._wave_dirty = True
        self._ui_recording = False
        self._wave_cache = None
        self._wave_gen = 0                 # cambia quando la forma d'onda gia' disegnata va ricalcolata
        self.last_take = None
        self.cleared = set()           # ingressi la cui traccia e' stata eliminata: niente forma d'onda
        st = QSettings(*SETTINGS)
        self.folder = str(st.value("rec/folder", "") or R.default_folder())
        self._build_content()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(40)
        self._loaded_once = False

    # ------------------------------------------------------------------ costruzione
    def _build_content(self):
        content = QWidget()
        root = QHBoxLayout(content)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        root.addWidget(self._left(), 0)
        root.addWidget(self._channels(), 1)
        if self._content is not None:
            self._outer.removeWidget(self._content)
            self._content.hide()
            self._content.deleteLater()
        self._outer.addWidget(content)
        self._content = content

    def _left(self):
        col = QWidget()
        col.setMinimumWidth(300)
        col.setMaximumWidth(380)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # --- trasporto
        g0 = QGroupBox(_("REGISTRAZIONE"))
        l0 = QVBoxLayout(g0)
        self.time_lbl = QLabel("0:00:00")
        self.time_lbl.setFont(theme.mono_font(26, True))
        self.time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l0.addWidget(self.time_lbl)
        row = QHBoxLayout()
        self.b_rec = QPushButton(_("● REC"))
        self.b_rec.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_rec.setMinimumHeight(38)
        self.b_rec.setToolTip(_("Avvia la registrazione degli ingressi armati"))
        self.b_rec.clicked.connect(self.start_rec)
        self.b_stop = QPushButton(_("■ STOP"))
        self.b_stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_stop.setMinimumHeight(38)
        self.b_stop.clicked.connect(self.stop_rec)
        row.addWidget(self.b_rec, 1)
        row.addWidget(self.b_stop, 1)
        l0.addLayout(row)
        self.b_new = QPushButton(_("NUOVA SESSIONE"))
        self.b_new.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_new.setToolTip(_("Dopo uno STOP, REC continua la stessa registrazione dal punto in cui si era fermata. "
                                "NUOVA SESSIONE riparte da zero con file nuovi."))
        self.b_new.clicked.connect(self.new_session)
        l0.addWidget(self.b_new)
        self.c_autoload = QCheckBox(_("Carica le tracce nel progetto allo STOP"))
        self.c_autoload.setChecked(str(QSettings(*SETTINGS).value("rec/autoload", "true")).lower() != "false")
        self.c_autoload.toggled.connect(lambda v: QSettings(*SETTINGS).setValue("rec/autoload", v))
        l0.addWidget(self.c_autoload)
        self.rec_info = QLabel("")
        self.rec_info.setWordWrap(True)
        self.rec_info.setProperty("dim", True)
        l0.addWidget(self.rec_info)
        lay.addWidget(g0)

        # --- dispositivo
        g1 = QGroupBox(_("INGRESSO"))
        l1 = QVBoxLayout(g1)
        r1 = QHBoxLayout()
        r1.addWidget(dim(_("DRIVER")))
        self.c_api = QComboBox()
        self.c_api.currentIndexChanged.connect(self._api_changed)
        r1.addWidget(self.c_api, 1)
        l1.addLayout(r1)
        self.c_dev = QComboBox()
        self.c_dev.currentIndexChanged.connect(self._device_changed)
        l1.addWidget(self.c_dev)
        self.dev_info = QLabel("")
        self.dev_info.setWordWrap(True)
        self.dev_info.setProperty("dim", True)
        l1.addWidget(self.dev_info)
        b_scan = QPushButton(_("RILEVA DISPOSITIVI"))
        b_scan.setToolTip(_("Cerca di nuovo schede audio e mixer (dopo averli collegati o accesi)"))
        b_scan.clicked.connect(lambda: self.scan(rescan=True))
        l1.addWidget(b_scan)
        lay.addWidget(g1)

        # --- qualita'
        g2 = QGroupBox(_("QUALITA'"))
        l2 = QGridLayout(g2)
        l2.addWidget(dim(_("FREQUENZA")), 0, 0)
        self.c_sr = QComboBox()
        self.c_sr.currentIndexChanged.connect(self._quality_changed)
        l2.addWidget(self.c_sr, 0, 1)
        l2.addWidget(dim(_("RISOLUZIONE")), 1, 0)
        self.c_bits = QComboBox()
        for k in R.BITS:
            self.c_bits.addItem(k, R.BITS[k])
        self.c_bits.setCurrentIndex(1)
        self.c_bits.currentIndexChanged.connect(self._quality_changed)
        l2.addWidget(self.c_bits, 1, 1)
        l2.addWidget(dim(_("FORMATO")), 2, 0)
        self.c_fmt = QComboBox()
        self.c_fmt.addItem(_("WAV (consigliato)"), "WAV")
        self.c_fmt.addItem(_("FLAC (meno spazio)"), "FLAC")
        self.c_fmt.currentIndexChanged.connect(self._quality_changed)
        l2.addWidget(self.c_fmt, 2, 1)
        l2.setColumnStretch(0, 0)
        l2.setColumnStretch(1, 1)
        lay.addWidget(g2)

        # --- destinazione
        g3 = QGroupBox(_("DESTINAZIONE"))
        l3 = QVBoxLayout(g3)
        r3 = QHBoxLayout()
        self.e_folder = QLineEdit(self.folder)
        self.e_folder.editingFinished.connect(self._folder_changed)
        b = QPushButton("…")
        b.setToolTip(_("Cartella delle registrazioni"))
        b.setFixedWidth(max(40, b.sizeHint().width()))
        b.clicked.connect(self._browse)
        r3.addWidget(self.e_folder, 1)
        r3.addWidget(b)
        l3.addLayout(r3)
        r4 = QHBoxLayout()
        r4.addWidget(dim(_("SESSIONE")))
        self.e_session = QLineEdit(R.default_session())
        self.e_session.setToolTip(_("Nome della cartella della registrazione (data e ora proposte in automatico)"))
        r4.addWidget(self.e_session, 1)
        l3.addLayout(r4)
        self.space_lbl = QLabel("")
        self.space_lbl.setWordWrap(True)
        self.space_lbl.setProperty("dim", True)
        l3.addWidget(self.space_lbl)
        lay.addWidget(g3)
        lay.addStretch(1)

        for c in (self.c_api, self.c_dev, self.c_sr, self.c_bits, self.c_fmt):
            c.setMinimumContentsLength(8)
            c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        st = QSettings(*SETTINGS)
        self.c_bits.setCurrentIndex(max(0, self.c_bits.findData(st.value("rec/bits", "PCM_24"))))
        self.c_fmt.setCurrentIndex(max(0, self.c_fmt.findData(st.value("rec/format", "WAV"))))
        return col

    def _channels(self):
        g = QGroupBox(_("INGRESSI"))
        l = QVBoxLayout(g)
        top = QHBoxLayout()
        b_all = QPushButton(_("ARMA TUTTI"))
        b_all.clicked.connect(lambda: self._arm_all(True))
        b_none = QPushButton(_("NESSUNO"))
        b_none.clicked.connect(lambda: self._arm_all(False))
        top.addWidget(b_all)
        top.addWidget(b_none)
        top.addSpacing(10)
        self.b_declip = QPushButton(_("ELIMINA CLIP"))
        self.b_declip.setToolTip(_("Ripara le tracce registrate che hanno clippato: ricostruisce i picchi tagliati "
                                   "(in una copia, l'originale resta) e spegne spie e segni rossi. Durante la "
                                   "registrazione spegne solo le spie."))
        self.b_declip.clicked.connect(self.fix_clips)
        top.addWidget(self.b_declip)
        self.b_deltrack = QPushButton(_("ELIMINA TRACCIA"))
        self.b_deltrack.setToolTip(_("Elimina il file registrato della traccia selezionata (clic sul numero IN o sulla "
                                     "forma d'onda): va nel Cestino e viene tolta dal progetto"))
        self.b_deltrack.setEnabled(False)
        self.b_deltrack.clicked.connect(self.delete_track)
        top.addWidget(self.b_deltrack)
        top.addStretch(1)
        self.arm_lbl = QLabel("")
        self.arm_lbl.setFont(theme.mono_font(9, True))
        top.addWidget(self.arm_lbl)
        l.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(4, 1)
        self.grid.setColumnMinimumWidth(5, 160)
        self.scroll.setWidget(self.grid_box)
        l.addWidget(self.scroll, 1)
        self.empty_lbl = dim(_("Nessun dispositivo di ingresso trovato. Collega la scheda audio o il mixer "
                               "(USB) e premi RILEVA DISPOSITIVI."))
        self.empty_lbl.setWordWrap(True)
        l.addWidget(self.empty_lbl)
        return g

    # ------------------------------------------------------------------ dispositivi
    def scan(self, rescan=False):
        if self.rec.recording:
            return
        self.rec.close()
        if rescan:
            R.rescan()
        self.devices = R.input_devices()
        st = QSettings(*SETTINGS)
        want_api = st.value("rec/api", "")
        want_dev = st.value("rec/device", "")
        apis = []
        for d in self.devices:
            if d["api"] not in apis:
                apis.append(d["api"])
        self.c_api.blockSignals(True)
        self.c_api.clear()
        for a in apis:
            self.c_api.addItem(a, a)
        idx = self.c_api.findData(want_api)
        if idx < 0 and apis:
            with_mixer = [a for a in apis if any(d["api"] == a and d["brand"] for d in self.devices)]
            shared = [a for a in apis if a in R.SHARED_APIS]
            idx = self.c_api.findData((with_mixer or shared or apis)[0])
        self.c_api.setCurrentIndex(max(idx, 0))
        self.c_api.blockSignals(False)
        self._fill_devices(want_dev)
        R.log_devices(self.folder, self.devices, error=None if self.devices else (R.SD_ERROR or "nessun ingresso"))
        if not self.devices:
            msg = R.SD_ERROR or _("nessun ingresso")
            self.dev_info.setText(_("Nessun dispositivo: {v}").format(v=msg))
            self._build_rows(0)
        if sys.platform == "win32" and "ASIO" not in apis:
            self.dev_info.setText(self.dev_info.text() + "\n" + _(
                "Nessun driver ASIO di mixer o scheda audio. Per registrare tutti i canali di un mixer installa il suo "
                "driver ASIO (es. Soundcraft, Behringer X-USB) e riavvia l'app."))

    def _fill_devices(self, want_name=""):
        api = self.c_api.currentData()
        self.c_dev.blockSignals(True)
        self.c_dev.clear()
        sel = 0
        for d in self.devices:
            if d["api"] != api:
                continue
            label = f"{d['name']}  ·  {d['channels']} IN"
            if d["brand"]:
                label = "★ " + label
            self.c_dev.addItem(label, d["index"])
            self.c_dev.setItemData(self.c_dev.count() - 1, f"{d['name']}\n{d['api']}  ·  {d['channels']} IN",
                                   Qt.ItemDataRole.ToolTipRole)
            if d["name"] == want_name:
                sel = self.c_dev.count() - 1
        if self.c_dev.count() and not want_name:
            # 1) mixer/scheda riconosciuti  2) mai un ASIO generico  3) l'ingresso predefinito di Windows
            def score(i):
                d = self._dev(self.c_dev.itemData(i))
                return (d["brand"] != "", not R.is_exclusive(d), d.get("default", False), d["channels"])
            sel = max(range(self.c_dev.count()), key=score)
        self.c_dev.setCurrentIndex(sel)
        self.c_dev.blockSignals(False)
        self._device_changed()

    def _dev(self, index) -> dict | None:
        return next((d for d in self.devices if d["index"] == index), None)

    def _api_changed(self, _i):
        QSettings(*SETTINGS).setValue("rec/api", self.c_api.currentData())
        self._fill_devices()

    def _device_changed(self, *_a):
        d = self._dev(self.c_dev.currentData())
        if d is None:
            self.rec.close()
            return
        QSettings(*SETTINGS).setValue("rec/device", d["name"])
        self.c_dev.setToolTip(d["name"])
        rates = R.supported_rates(d["index"], d["channels"]) if self.rec.stream_factory is None else R.RATES
        if not rates:
            rates = [d["default_sr"]]
        want = int(QSettings(*SETTINGS).value("rec/sr", d["default_sr"]) or d["default_sr"])
        self.c_sr.blockSignals(True)
        self.c_sr.clear()
        for r in rates:
            self.c_sr.addItem(f"{r / 1000:g} kHz", r)
        i = self.c_sr.findData(want if want in rates else (48000 if 48000 in rates else rates[0]))
        self.c_sr.setCurrentIndex(max(0, i))
        self.c_sr.blockSignals(False)
        b = d["brand"]
        self.dev_info.setText((f"{b}  ·  " if b else "") + _("{n} ingressi  ·  driver {api}").format(n=d["channels"], api=d["api"]))
        self._load_cfg(d)
        if R.is_exclusive(d):
            self.rec.close()
            self.rec_info.setText(_("Driver ASIO generico: mentre e' aperto Windows non puo' usare la scheda audio "
                                    "(cuffie e casse del PC restano mute). I meter partono solo con REC."))
        else:
            self._open()

    def _quality_changed(self, *_a):
        st = QSettings(*SETTINGS)
        if self.c_sr.currentData():
            st.setValue("rec/sr", int(self.c_sr.currentData()))
        st.setValue("rec/bits", self.c_bits.currentData())
        st.setValue("rec/format", self.c_fmt.currentData())
        if self.sender() is self.c_sr and not self.rec.recording:
            self._open()
        self._update_space()

    def _open(self):
        """Apre l'ingresso per i meter (anche senza registrare)."""
        d = self._dev(self.c_dev.currentData())
        if d is None or self.rec.recording:
            return
        try:
            self.rec.open(d["index"], d["channels"], int(self.c_sr.currentData() or d["default_sr"]))
            self.rec.error = None
        except Exception as e:
            self.rec.error = str(e)
            self.rec_info.setText(_("Ingresso non disponibile: {e}").format(e=e))
        rates = [self.c_sr.itemData(i) for i in range(self.c_sr.count())]
        R.log_devices(self.folder, detail={"device": d, "rates": rates, "error": self.rec.error})

    # ------------------------------------------------------------------ canali
    def _cfg_key(self, d) -> str:
        return "rec/cfg/" + "".join(ch if ch.isalnum() else "_" for ch in f"{d['api']}_{d['name']}")

    def _load_cfg(self, d):
        """Nomi/strumenti/armati salvati per questo dispositivo (ricordati alla volta successiva)."""
        import json
        raw = QSettings(*SETTINGS).value(self._cfg_key(d), "")
        saved = {}
        try:
            saved = {int(k): v for k, v in json.loads(raw).items()} if raw else {}
        except (ValueError, TypeError):
            saved = {}
        self.chan_layout = R.channel_layout(d)
        self.rec.labels = [lab for lab, _k in self.chan_layout] if self.chan_layout else None
        self.cfg = []
        for i in range(d["channels"]):
            s = saved.get(i, {})
            self.cfg.append(R.ChannelCfg(i, s.get("name", ""), s.get("tag", "other"),
                                         bool(s.get("armed", False)), False))   # sempre mono
        self._build_rows(d["channels"])

    def _save_cfg(self):
        import json
        d = self._dev(self.c_dev.currentData())
        if d is None:
            return
        data = {c.index: {"name": c.name, "tag": c.tag, "armed": c.armed} for c in self.cfg}
        QSettings(*SETTINGS).setValue(self._cfg_key(d), json.dumps(data))

    def _build_rows(self, n):
        while self.grid.count():
            it = self.grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()                     # sparisce subito, anche prima che Qt lo distrugga
                w.setParent(None)
                w.deleteLater()
        self.rows = []
        heads = ("", _("IN"), _("NOME"), _("STRUMENTO"), "", _("LIVELLO"), "dBFS", "")
        for c, h in enumerate(heads):
            if h:
                self.grid.addWidget(dim(h), 0, c)
        wh = QHBoxLayout()
        wh.setContentsMargins(0, 0, 0, 0)
        wh.addWidget(dim(_("FORMA D'ONDA")))
        wh.addStretch(1)
        self.scale_lbl = dim("")
        wh.addWidget(self.scale_lbl)
        whw = QWidget()
        whw.setLayout(wh)
        self.grid.addWidget(whw, 0, 4)
        for i, c in enumerate(self.cfg[:n]):
            self.rows.append(ChannelRow(self, c, self.grid, i + 1))
        self.grid.setRowStretch(n + 1, 1)
        self.empty_lbl.setVisible(n == 0)
        self._update_delete_button()
        self._wave_dirty = True
        self.refresh_pairs()
        self.config_changed(save=False)

    def refresh_pairs(self):
        paired = set()
        for c in self.cfg:
            if c.stereo and c.index not in paired:
                paired.add(c.index + 1)
        for r in self.rows:
            r.update_style(paired=r.cfg.index in paired)

    def layout_info(self, i: int):
        lay = getattr(self, "chan_layout", None)
        return lay[i] if lay and i < len(lay) else None

    def _arm_all(self, v):
        """ARMA TUTTI arma solo gli ingressi veri (sull'Ui24R non i Main/Aux); NESSUNO disarma tutto."""
        for r in self.rows:
            r.arm.setChecked(v and r.kind == "in")

    # ------------------------------------------------------------------ elimina traccia registrata
    def select_row(self, row):
        for r in self.rows:
            r.selected = r is row and not r.selected
        self.refresh_pairs()
        self._update_delete_button()

    def _selected_row(self):
        return next((r for r in self.rows if r.selected), None)

    def _take_file_of(self, row) -> int:
        """Indice del file dell'ultima registrazione che contiene l'ingresso della riga (-1 se nessuno)."""
        t = self.last_take
        if t is None or row is None:
            return -1
        for i, cols in enumerate(t.cols):
            if row.cfg.index in cols:
                return i
        return -1

    def _update_delete_button(self):
        if hasattr(self, "b_deltrack"):
            ok = (not self.rec.recording) and self._take_file_of(self._selected_row()) >= 0
            self.b_deltrack.setEnabled(ok)

    def delete_track(self):
        """Elimina il file registrato della traccia selezionata (nel Cestino) e la toglie dal progetto."""
        row = self._selected_row()
        i = self._take_file_of(row)
        if self.rec.recording or i < 0:
            return
        take = self.last_take
        path, name, _tag, _ch = take.files[i]
        dur = fmt_hms(take.seconds)
        r = QMessageBox.question(self, _("Elimina traccia"), _(
            "Eliminare la traccia registrata \"{v1}\" ({file}, {t})?\n\nIl file va nel Cestino e la traccia "
            "viene tolta dal progetto.").format(v1=name, file=os.path.basename(path), t=dur))
        if r != QMessageBox.StandardButton.Yes:
            return
        main = self.main
        for t in [t for t in main.engine.tracks if os.path.normcase(t.path) == os.path.normcase(os.path.abspath(path))]:
            main.remove_track(t)
        main.editor.refresh()
        try:
            from send2trash import send2trash
            send2trash(path)
            where = _("nel Cestino")
        except Exception:
            try:
                os.remove(path)
                where = _("eliminato")
            except OSError as e:
                QMessageBox.warning(self, _("Elimina traccia"), str(e))
                return
        cols = take.cols[i]
        # la forma d'onda di quella traccia sparisce e la sua barra torna a zero
        self.cleared.update(cols)
        if self.rec.wave is not None:
            for c in cols:
                if c < self.rec.wave.channels:
                    self.rec.wave.data[:, c] = 0.0
            self._wave_gen += 1
        for rr in self.rows:
            if rr.cfg.index in cols:
                rr.clear_level()
        self._wave_dirty = True
        del take.files[i]
        del take.cols[i]
        if i < len(take.clipped):
            del take.clipped[i]
        # l'ingresso viene disarmato: REC puo' ancora continuare la stessa registrazione con le altre tracce
        for rr in self.rows:
            if rr.cfg.index in cols:
                rr.arm.setChecked(False)
        if not take.files:
            self.last_take = None
        if main.project_path and main.engine.tracks:
            main.save_project()
        for rr in self.rows:
            rr.selected = False
        self.select_row(None)
        main.status(_('Traccia "{v1}" eliminata ({where}).').format(v1=name, where=where))

    def fix_clips(self):
        """ELIMINA CLIP: ripara davvero le tracce registrate che hanno clippato e spegne le spie.
        Durante la registrazione (o senza registrazioni) spegne solo le spie."""
        self._reset_clips()
        take = self.last_take
        if self.rec.recording or take is None:
            if self.rec.recording:
                self.main.status(_("Spie azzerate. La riparazione delle clip si fa dopo lo STOP."))
            return
        hot = [i for i, c in enumerate(take.clipped) if c]
        if not hot:
            self.main.status(_("Nessuna clip nelle tracce registrate: spie azzerate."))
            return
        paths = [take.files[i][0] for i in hot]
        norm = {os.path.normcase(os.path.abspath(p)): p for p in paths}
        tracks = [t for t in self.main.engine.tracks if os.path.normcase(t.path) in norm]
        loose = [p for p in paths if os.path.normcase(os.path.abspath(p)) not in
                 {os.path.normcase(t.path) for t in tracks}]

        def relink(pairs):
            """Le tracce della ripresa ora sono le copie riparate: REC continuera' a scrivere in quelle."""
            for old, new in pairs:
                for k, (p, name, tag, ch) in enumerate(take.files):
                    if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(old)):
                        take.files[k] = (new, name, tag, ch)
                        take.clipped[k] = False
            if pairs:
                take.subtype = "FLOAT"

        def after_tracks(pairs):
            relink(pairs)
            if loose:                       # poi i file non caricati nel progetto
                QTimer.singleShot(0, lambda: self._declip_files(loose, relink))

        if tracks:
            self.main.declip_tracks(tracks, after=after_tracks)
        elif loose:
            self._declip_files(loose, relink)

    def _declip_files(self, paths, relink):
        """Tracce non caricate nel progetto: si riparano direttamente i file della registrazione
        (nuova copia accanto all'originale, come per le tracce del progetto)."""
        from .. import declip
        from ..track import CACHE_DIR
        main = self.main

        def work(job):
            out = []
            for i, p in enumerate(paths):
                if job.cancelled():
                    break
                job.progress.emit(i / len(paths), _('Ricostruisco i picchi: {v1}').format(v1=os.path.basename(p)))
                info = declip.scan(p, job.cancelled)
                if not info or not info["runs"]:
                    continue
                dst = declip.output_path(p, CACHE_DIR)
                declip.declip_file(p, dst, None, job.cancelled)
                out.append((p, dst))
            return out

        def done(res, cancelled):
            if cancelled:
                return
            relink(res or [])
            main.status(_("Elimina clip: {n} tracce riparate.").format(n=len(res or [])))

        main.run_job(work, done, _("Elimina clip..."))

    def _file_index(self, t, take):
        for i, (p, *_r) in enumerate(take.files):
            if os.path.normcase(os.path.abspath(p)) == os.path.normcase(t.path):
                return i
        return -1

    def _take_clipped(self, t, take) -> bool:
        """Durante la registrazione la spia CLIP di quel file si e' accesa?"""
        i = self._file_index(t, take)
        return 0 <= i < len(take.clipped) and bool(take.clipped[i])

    def _reset_clips(self):
        self.rec.reset_clips()
        if self.rec.wave is not None:
            self.rec.wave.clip_from = self.rec.wave.n
        # aggiorna subito le spie, anche se l'ingresso e' chiuso (dopo lo STOP o con un ASIO esclusivo)
        for r in self.rows:
            r.hold, r.hold_t = 0.0, 0
            r.set_level(0.0, False)
        self._wave_dirty = True
        self._update_waves()

    def config_changed(self, save=True):
        self._wave_dirty = True
        if save:
            self._save_cfg()
        files = R.Recorder.plan(self.cfg)
        n_in = sum(len(c) for c, _n, _t in files)
        self.arm_lbl.setText(_("{f} file  ·  {n} ingressi armati").format(f=len(files), n=n_in))
        self._update_space()

    # ------------------------------------------------------------------ cartella e spazio
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, _("Cartella delle registrazioni"), self.e_folder.text())
        if d:
            self.e_folder.setText(d)
            self._folder_changed()

    def _folder_changed(self):
        self.folder = self.e_folder.text().strip() or R.default_folder()
        QSettings(*SETTINGS).setValue("rec/folder", self.folder)
        self._update_space()

    def _update_space(self):
        free = R.free_space(self.folder)
        bps = self.rec.bytes_per_second(self.cfg, self.c_bits.currentData() or "PCM_24") if self.cfg else 0
        if self.c_fmt.currentData() == "FLAC":
            bps *= 0.6
        if bps > 0:
            self.space_lbl.setText(_("Spazio libero {free}  ·  {rate}/min  ·  autonomia ~{time}").format(
                free=fmt_size(free), rate=fmt_size(bps * 60), time=fmt_hms(free / bps)))
        else:
            self.space_lbl.setText(_("Spazio libero {free}").format(free=fmt_size(free)))

    # ------------------------------------------------------------------ registra / stop
    def start_rec(self):
        if self.rec.recording:
            return
        if self._dev(self.c_dev.currentData()) is None:
            QMessageBox.warning(self, "REC", _("Nessun dispositivo di ingresso trovato. Collega la scheda audio o il mixer "
                                               "(USB) e premi RILEVA DISPOSITIVI."))
            return
        if not self.rec.running:
            self._open()
            if not self.rec.running:
                QMessageBox.warning(self, "REC", _("Ingresso non disponibile: {e}").format(e=self.rec.error))
                return
        if not R.Recorder.plan(self.cfg):
            QMessageBox.information(self, "REC", _("Arma almeno un ingresso (casella a sinistra del numero)."))
            return
        mixes = [r.label for r in self.rows if r.cfg.armed and r.kind != "in"]
        if mixes and any(r.cfg.armed and r.kind == "in" for r in self.rows):
            box = QMessageBox(self)
            box.setWindowTitle("REC")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(_("Stai registrando anche {names}.").format(names=", ".join(mixes)))
            box.setInformativeText(_(
                "Non sono ingressi ma mix del mixer, già processati e in ritardo di qualche millisecondo rispetto "
                "ai microfoni: messi nel mix insieme alle altre tracce suonano sfasati. Gli ingressi del mixer "
                "sono IN 01 - IN 22 (canali USB 11-32)."))
            b_in = box.addButton(_("SOLO GLI INGRESSI"), QMessageBox.ButtonRole.AcceptRole)
            box.addButton(_("REGISTRA TUTTO"), QMessageBox.ButtonRole.DestructiveRole)
            b_no = box.addButton(_("ANNULLA"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(b_in)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_no or clicked is None:
                return
            if clicked is b_in:
                for r in self.rows:
                    if r.kind != "in":
                        r.arm.setChecked(False)
        self.main.player.pause()
        self.main.master_win.player.pause()
        session = self.e_session.text().strip() or R.default_session()
        resume = self.last_take if self._resumable() else None
        try:
            take = self.rec.start(self.cfg, self.folder, session, self.c_bits.currentData(), self.c_fmt.currentData(),
                                  resume=resume)
        except Exception as e:
            QMessageBox.critical(self, "REC", str(e))
            return
        if resume is None:
            self.cleared.clear()
            self._wave_gen += 1             # forma d'onda nuova: niente calcoli riusati dalla ripresa prima
            self._wave_cache = None
        self._set_recording_ui(True)
        watchdog.note(f"REC {'ripresa' if resume is not None else 'nuova'}: {len(take.files)} file in {take.folder}")
        self.main.status(_("Registrazione in corso: {n} file in {folder}").format(n=len(take.files), folder=take.folder))

    def stop_rec(self):
        if not self.rec.recording and not self._ui_recording:
            return
        error = self.rec.error
        watchdog.note("STOP richiesto" + (f" (errore: {error})" if error else ""))
        take = self.rec.stop()
        watchdog.note("STOP completato")
        if error:
            why = (_("il disco o il computer non riuscivano a scrivere l'audio abbastanza in fretta")
                   if error == "backlog" else error)
            QMessageBox.warning(self, "REC", _(
                "La registrazione si è fermata da sola: {why}.\n\nI file registrati fino a quel momento sono "
                "salvati e validi. Dettagli nel file registrazione.log nella cartella della sessione.").format(why=why))
        if take is not None:
            d0 = self._dev(self.c_dev.currentData())
            take.device = d0["name"] if d0 else ""
            self.last_take = take
        self._set_recording_ui(False)
        d = self._dev(self.c_dev.currentData())
        if d is not None and R.is_exclusive(d):
            self.rec.close()                 # restituisce subito la scheda a Windows
        self._wave_dirty = True
        if take is None:
            return
        msg = _("Registrati {t} su {n} file in {folder}").format(t=fmt_hms(take.seconds), n=len(take.files),
                                                                  folder=take.folder)
        if take.overflows:
            msg += "  " + _("ATTENZIONE: {n} interruzioni dell'audio (buffer)").format(n=take.overflows)
        self.main.status(msg)
        if self.c_autoload.isChecked() and take.files and take.seconds > 0.5:
            self.load_take(take)

    def _resumable(self) -> bool:
        """REC dopo STOP riprende la stessa registrazione se dispositivo, cartella, sessione, ingressi
        armati e qualita' sono gli stessi."""
        t = self.last_take
        if t is None:
            return False
        d = self._dev(self.c_dev.currentData())
        session = self.e_session.text().strip() or R.default_session()
        if d is None or d["name"] != t.device:
            return False
        if os.path.normcase(os.path.abspath(t.folder)) != os.path.normcase(
                os.path.abspath(os.path.join(self.folder, R.safe(session)))):
            return False
        return self.rec.can_resume(t, self.cfg, self.c_bits.currentData(), self.c_fmt.currentData())

    def new_session(self):
        """Riparte da zero: nuovo nome di sessione, file nuovi, tempo e forma d'onda azzerati."""
        if self.rec.recording:
            return
        self.last_take = None
        self.cleared.clear()
        self.rec.wave = None
        self.rec.offset = 0
        self._wave_gen += 1                 # mai riusare i calcoli della sessione precedente
        self._wave_cache = None
        self.e_session.setText(R.default_session())
        self.time_lbl.setText("0:00:00")
        self._update_delete_button()
        self._wave_dirty = True
        self._update_waves()

    def _set_recording_ui(self, on: bool):
        self._ui_recording = on
        from ..stream import RECORDING
        if on:
            RECORDING.set()             # analisi e caricamenti in background in pausa
            if self.main.job is not None:
                watchdog.note("lavoro in background messo in pausa durante la registrazione")
        else:
            RECORDING.clear()
        self.b_rec.setStyleSheet(f"background:{theme.CLIP}; color:{theme.BG}; border-color:{theme.CLIP};" if on else "")
        self.b_rec.setText(_("● REGISTRAZIONE") if on else _("● REC"))
        for w in (self.c_api, self.c_dev, self.c_sr, self.c_bits, self.c_fmt, self.e_folder, self.e_session, self.b_new):
            w.setEnabled(not on)
        for r in self.rows:
            for w in (r.arm, r.tag):
                w.setEnabled(not on)
        if not on:
            self.refresh_pairs()
        self._update_delete_button()

    def load_take(self, take: R.TakeResult):
        """Le tracce registrate entrano nel progetto, con nome e strumento scelti nella schermata REC."""
        main = self.main
        if main.job is not None:
            # c'e' ancora un caricamento/analisi in corso (es. la sessione precedente): si aspetta
            # che finisca invece di perdere le tracce registrate
            self.main.status(_("Tracce registrate in attesa: finisce prima il lavoro in corso."))
            QTimer.singleShot(1000, lambda: self.load_take(take))
            return
        watchdog.note(f"carico {len(take.files)} tracce nel progetto (gia' presenti: {len(main.engine.tracks)})")
        paths = {os.path.normcase(os.path.abspath(p)) for p, *_r in take.files}
        already = [t for t in main.engine.tracks if os.path.normcase(t.path) in paths]
        if already:
            # ripresa dopo uno STOP: le tracce sono gia' nel progetto, si allungano con l'audio nuovo
            for t in already:
                t.reload_grown()
            main.on_edit(already, _("Registrazione ripresa: tracce allungate"))
            main.editor.refresh()
            if main.project_path:
                main.save_project()
            return
        if main.engine.tracks:
            box = QMessageBox(self)
            box.setWindowTitle("REC")
            box.setText(_("Dove caricare le tracce registrate?"))
            b_new = box.addButton(_("NUOVO PROGETTO"), QMessageBox.ButtonRole.AcceptRole)
            b_add = box.addButton(_("AGGIUNGI AL PROGETTO"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(_("NON CARICARE"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_new:
                main.new_project(ask=False)
            elif clicked is not b_add:
                return
        entries = []
        files = []
        for path, name, tag, ch in take.files:
            t = TEMPLATES.get(tag, TEMPLATES["other"])
            p = TrackParams(name=name, tag=tag, pan=template_pan(tag, main.engine.settings.guitar_mode),
                            width=t.get("width", 100), drive=t.get("drive", 0.0))
            entries.append({"params": p})
            files.append(path)
        project = os.path.join(take.folder, os.path.basename(take.folder) + ".lrep")
        was_empty = not main.engine.tracks

        def after():
            if was_empty and not main.project_path:
                main.project_path = project
                main.save_project()            # progetto salvato accanto alle tracce registrate
            main.status(_("Tracce registrate caricate nel progetto: le trovi in MIXER ed EDITOR."))

        main.load_files(files, entries, on_done=after)

    # ------------------------------------------------------------------ aggiornamento
    def showEvent(self, e):
        super().showEvent(e)
        if not self._loaded_once:
            self._loaded_once = True
            self.scan()
        elif not self.rec.running:
            d = self._dev(self.c_dev.currentData())
            if d is not None and not R.is_exclusive(d):
                self._open()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not self.rec.recording:
            self.rec.close()             # niente meter in background se non si registra

    def _wave_scale(self, seconds: float) -> float:
        """Larghezza della finestra in secondi: parte da 1 minuto e raddoppia quando si riempie."""
        span = 60.0
        while seconds > span * 0.95:
            span *= 2
        return span

    def _update_waves(self):
        wv = self.rec.wave
        if not self.rows:
            return
        width = max(1, self.rows[0].wave.width())
        if wv is None or wv.n == 0:
            data = None
            n = 0
        else:
            data = wv.view()
            n = len(data)
        span = self._wave_scale(n / R.WAVE_RATE)
        self.scale_lbl.setText(f"0:00 — {fmt_hms(span)}")
        per_px = span * R.WAVE_RATE / width            # colonne dello storico per pixel
        k = min(width, int(np.ceil(n / per_px))) if n else 0
        if k:
            lev, clp = self._wave_columns(wv, data, n, k, per_px, width, span)
        cursor = k if n else -1
        for r in self.rows:
            i = r.cfg.index
            if i in self.cleared:
                r.wave.set_data(np.zeros(0, np.float32), np.zeros(0, bool), 0, False, False)
                continue
            if k and i < lev.shape[1]:
                r.wave.set_data(lev[:, i], clp[:, i], cursor, r.cfg.armed or self._paired(i), self.rec.recording)
            else:
                r.wave.set_data(np.zeros(0, np.float32), np.zeros(0, bool), -1, r.cfg.armed, False)

    def _wave_columns(self, wv, data, n, k, per_px, width, span):
        """Colonne della forma d'onda (livello 0..1 e clip) calcolate in modo incrementale: le colonne gia'
        complete restano in memoria e a ogni aggiornamento si elabora solo l'audio nuovo. Prima si
        rielaborava tutto lo storico 6 volte al secondo: dopo ore di registrazione su molti canali
        diventava pesante e rubava tempo alla scrittura su disco."""
        key = (id(wv), width, span, wv.clip_from, self._wave_gen, wv.channels)
        c = self._wave_cache
        if c is None or c["key"] != key:
            c = self._wave_cache = {"key": key, "done": 0,
                                    "lev": np.zeros((0, wv.channels), np.float32),
                                    "clp": np.zeros((0, wv.channels), bool)}
        done = c["done"]
        true_edges = (np.arange(k + 1) * per_px).astype(np.int64)
        edges = np.minimum(true_edges, n)
        start = int(edges[done]) if done < k else n
        if done < k and start < n:
            sub = data[start:n]
            local = np.minimum(edges[done:k] - start, len(sub) - 1)
            cols = np.maximum.reduceat(sub, local, axis=0)
            hot = sub >= 0.999
            cf = wv.clip_from - start
            if cf > 0:
                hot[:min(cf, len(sub))] = False              # azzerati con ELIMINA CLIP
            clp_new = np.logical_or.reduceat(hot, local, axis=0)
            db = 20 * np.log10(np.maximum(cols, 1e-6))
            lev_new = np.clip((db - WAVE_FLOOR_DB) / -WAVE_FLOOR_DB, 0, 1).astype(np.float32)
            lev = np.concatenate([c["lev"][:done], lev_new])
            clp = np.concatenate([c["clp"][:done], clp_new])
            # colonne chiuse (non riceveranno piu' audio): quelle che finiscono prima della fine dello storico
            complete = int(np.searchsorted(true_edges[1:k + 1], n, side="right"))
            c["lev"], c["clp"], c["done"] = lev, clp, max(done, complete)
        return c["lev"][:k], c["clp"][:k]

    def _paired(self, i: int) -> bool:
        """Canale destro di una coppia stereo armata."""
        return i > 0 and self.cfg[i - 1].stereo and self.cfg[i - 1].armed

    def _tick(self):
        if self._ui_recording and not self.rec.recording:
            self.stop_rec()                 # fermata da sola (errore di scrittura o PC troppo lento)
            return
        if not self.isVisible() and not self.rec.recording:
            return
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self.isVisible() and (self._ticks % 4 == 0 or self._wave_dirty):
            self._wave_dirty = False
            self._update_waves()
        if self.rec.running and self.rows:
            pk = self.rec.read_peaks()
            clips = self.rec.clips
            for r in self.rows:
                i = r.cfg.index
                if i in self.cleared and not r.cfg.armed:
                    r.clear_level()               # traccia eliminata: livello fermo a zero (finche' non la riarmi)
                elif i < len(pk):
                    r.set_level(float(pk[i]), bool(clips[i]))
        if self.rec.recording:
            el = self.rec.elapsed
            self.time_lbl.setText(fmt_hms(el))
            self.time_lbl.setStyleSheet(f"color:{theme.CLIP};" if int(el * 2) % 2 == 0 else "")
            size = self.rec.bytes_per_second(self.cfg, self.c_bits.currentData()) * el
            info = _("{size} scritti  ·  {n} file").format(size=fmt_size(size), n=len(self.rec.take.files))
            if self.rec.overflows:
                info += "  ·  " + _("interruzioni: {n}").format(n=self.rec.overflows)
            if self.rec.backlog_seconds > 2:
                info += "  ·  " + _("il disco non sta al passo")
            self.rec_info.setText(info)
        else:
            self.time_lbl.setStyleSheet("")
            if self.last_take is not None and self._resumable():
                self.rec_info.setText(_("REC continua la registrazione da {t} negli stessi file. NUOVA SESSIONE per "
                                        "ripartire da zero.").format(t=fmt_hms(self.last_take.seconds)))
            elif self.last_take is not None:
                self.rec_info.setText(_("Impostazioni cambiate: REC inizia una registrazione nuova (file nuovi)."))
            elif self.rec.running:
                self.rec_info.setText(_("Ingresso attivo: i meter mostrano i livelli. Arma i canali e premi REC."))

    def retranslate(self):
        self.setUpdatesEnabled(False)
        try:
            self._build_content()
            self.e_folder.setText(self.folder)
            self.scan()
        finally:
            self.setUpdatesEnabled(True)

    def shutdown(self):
        if self.rec.recording:
            self.stop_rec()
        self.rec.close()

