"""Finestra Preferenze: lingua, versione, licenza."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

from .. import __author__, __license__, __version__
from ..i18n import LANGUAGES, _, language
from . import theme


def _license_text() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    try:
        with open(os.path.join(base, "LICENSE"), encoding="utf-8") as f:
            text = f.read()
        gpl = os.path.join(base, "LICENSE-GPL-3.0.txt")
        if sys.platform == "win32" and os.path.exists(gpl):     # l'exe per Windows contiene ASIO (GPLv3)
            with open(gpl, encoding="utf-8") as f:
                text += "\n\n" + "=" * 79 + "\n" + f.read()
        return text
    except OSError:
        return f"{__license__} License - Copyright (c) 2026 {__author__}"


class PreferencesDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle(_("Preferenze"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)    # blocca tutte le altre finestre
        self.setMinimumSize(620, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 14)
        lay.setSpacing(12)

        # --- intestazione: icona, nome, versione
        head = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(QPixmap(main.windowIcon().pixmap(72, 72)))
        head.addWidget(icon)
        txt = QVBoxLayout()
        title = QLabel("LIVE RECORDING EDITOR")
        title.setObjectName("title")
        title.setFont(theme.mono_font(13, True))
        txt.addWidget(title)
        ver = QLabel(_("Versione {v}").format(v=__version__))
        ver.setFont(theme.mono_font(10, True))
        txt.addWidget(ver)
        oss = QLabel(_("Software open source") + f"  ·  {__license__}")
        oss.setProperty("dim", True)
        txt.addWidget(oss)
        lab = QLabel(f"© 2026 {__author__}")
        lab.setFont(theme.mono_font(10, True))
        txt.addWidget(lab)
        head.addLayout(txt, 1)
        lay.addLayout(head)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{theme.BORDER};")
        lay.addWidget(line)

        # --- lingua
        g = QGroupBox(_("LINGUA"))
        gl = QVBoxLayout(g)
        row = QHBoxLayout()
        self.lang = QComboBox()
        for code, name in LANGUAGES:
            self.lang.addItem(name, code)
        self.lang.setCurrentIndex([c for c, _n in LANGUAGES].index(language()))
        self.lang.currentIndexChanged.connect(self._lang_changed)
        row.addWidget(self.lang, 1)
        self.b_apply = QPushButton(_("SALVA"))
        self.b_apply.setObjectName("primary")
        self.b_apply.setToolTip(_("Applica subito la lingua scelta"))
        self.b_apply.clicked.connect(self._apply)
        self.b_apply.setEnabled(False)
        row.addWidget(self.b_apply)
        gl.addLayout(row)
        self.lang_note = QLabel(_("La lingua cambia subito, senza riavviare il programma: progetto e ascolto restano come sono."))
        self.lang_note.setProperty("dim", True)
        self.lang_note.setWordWrap(True)
        gl.addWidget(self.lang_note)
        lay.addWidget(g)

        # --- audio (Windows): driver ASIO
        if sys.platform == "win32":
            ga = QGroupBox(_("AUDIO"))
            gal = QVBoxLayout(ga)
            st = QSettings("LiveRecordingEditor", "LiveRecordingEditor")
            mode = str(st.value("asio_mode", "auto"))
            if str(st.value("asio", "true")).lower() == "false":
                mode = "off"
            self.c_asio = QComboBox()
            for label, data in ((_("ASIO: solo driver di mixer e schede audio (consigliato)"), "auto"),
                                (_("ASIO: tutti, anche ASIO4ALL e Realtek ASIO"), "all"),
                                (_("ASIO: disattivato"), "off")):
                self.c_asio.addItem(label, data)
            self.c_asio.setCurrentIndex(max(0, self.c_asio.findData(mode)))

            def _save_asio(_i):
                q = QSettings("LiveRecordingEditor", "LiveRecordingEditor")
                q.setValue("asio_mode", self.c_asio.currentData())
                q.setValue("asio", "true")                       # la vecchia casella non comanda piu'
            self.c_asio.currentIndexChanged.connect(_save_asio)
            gal.addWidget(self.c_asio)
            gen = QLabel(_("ASIO4ALL e Realtek ASIO prendono in esclusiva la scheda audio del PC: mentre l'app e' "
                           "aperta cuffie e casse possono restare mute."))
            gen.setProperty("dim", True)
            gen.setWordWrap(True)
            gal.addWidget(gen)
            note = QLabel(_("Effettivo dal prossimo avvio."))
            note.setProperty("dim", True)
            note.setWordWrap(True)
            gal.addWidget(note)
            lay.addWidget(ga)

        # --- aggiornamenti
        from .update import auto_check_enabled, set_auto_check
        gu = QGroupBox(_("AGGIORNAMENTI"))
        gul = QHBoxLayout(gu)
        self.c_upd = QCheckBox(_("Controlla gli aggiornamenti all'avvio"))
        self.c_upd.setChecked(auto_check_enabled())
        self.c_upd.toggled.connect(set_auto_check)
        gul.addWidget(self.c_upd, 1)
        b_now = QPushButton(_("CERCA AGGIORNAMENTI"))
        b_now.clicked.connect(lambda: main.updates.check(manual=True))
        gul.addWidget(b_now)
        lay.addWidget(gu)

        # --- licenza
        g2 = QGroupBox(_("LICENZA"))
        gl2 = QVBoxLayout(g2)
        lic = QPlainTextEdit(_license_text())
        lic.setReadOnly(True)
        lic.setFont(theme.mono_font(8.5))
        lic.setStyleSheet(f"background:{theme.BG}; border:1px solid {theme.BORDER};")
        gl2.addWidget(lic)
        lay.addWidget(g2, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton(_("CHIUDI"))
        close.clicked.connect(self.accept)
        close.setDefault(True)
        bottom.addWidget(close)
        lay.addLayout(bottom)

    def _lang_changed(self, _i):
        self.b_apply.setEnabled(self.lang.currentData() != language())

    def _apply(self):
        if self.main.job is not None or self.main.record_page.rec.recording:
            QMessageBox.information(self, _("Preferenze"), _("Attendi la fine dell'operazione in corso."))
            return
        code = self.lang.currentData()
        main = self.main
        self.accept()
        QTimer.singleShot(0, lambda: main.apply_language(code))
