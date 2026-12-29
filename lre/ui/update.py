"""Controllo aggiornamenti: all'avvio (se attivo nelle preferenze) e da FILE > VERIFICA AGGIORNAMENTI."""

from __future__ import annotations

import tempfile
import threading
import webbrowser

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressDialog, QPushButton,
                               QTextBrowser, QVBoxLayout)

from .. import __version__, updater
from ..i18n import _, language

SETTINGS = ("LiveRecordingEditor", "LiveRecordingEditor")


def auto_check_enabled() -> bool:
    return str(QSettings(*SETTINGS).value("updates/check", "true")).lower() != "false"


def set_auto_check(on: bool):
    QSettings(*SETTINGS).setValue("updates/check", "true" if on else "false")


def _in_background(fn, done):
    """Esegue fn() in un thread e chiama done(risultato, errore) nel thread dell'interfaccia."""
    box = {}

    def run():
        try:
            box["r"] = fn()
        except Exception as e:                      # rete assente, GitHub non raggiungibile...
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()

    def poll():
        if t.is_alive():
            QTimer.singleShot(150, poll)
        else:
            done(box.get("r"), box.get("e"))
    QTimer.singleShot(150, poll)


class UpdateDialog(QDialog):
    def __init__(self, parent, info: dict, manual: bool):
        super().__init__(parent)
        self.setWindowTitle(_("Aggiornamento disponibile"))
        self.setMinimumSize(560, 420)
        self.choice = "later"
        lay = QVBoxLayout(self)
        head = QLabel(_("È disponibile Live Recording Editor {new} (stai usando la {cur}).").format(
            new=info["version"], cur=__version__))
        head.setWordWrap(True)
        head.setObjectName("title")
        lay.addWidget(head)
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(updater.notes_text(info["notes"], language()) or _("Nessuna nota per questa versione."))
        lay.addWidget(notes, 1)
        kind = updater.install_kind()
        how = {"win-installed": _("L'app si chiude, si aggiorna e si riapre da sola. Impostazioni e registrazioni restano come sono."),
               "win-portable": _("Questa è la versione portatile: la nuova viene scaricata nella cartella Download, poi chiudi questa e avvia quella. Con l'installer gli aggiornamenti si fanno da soli."),
               "mac": _("Viene scaricato l'installer per il tuo Mac: si apre Installer, l'app si chiude e viene aggiornata in Applicazioni. Impostazioni e registrazioni restano come sono."),
               "source": _("Stai usando l'app dal codice sorgente: si apre la pagina della release su GitHub.")}[kind]
        lab = QLabel(how)
        lab.setWordWrap(True)
        lab.setProperty("dim", True)
        lay.addWidget(lab)
        row = QHBoxLayout()
        if not manual:
            skip = QPushButton(_("SALTA QUESTA VERSIONE"))
            skip.clicked.connect(lambda: self._done("skip"))
            row.addWidget(skip)
        row.addStretch(1)
        later = QPushButton(_("PIÙ TARDI"))
        later.clicked.connect(lambda: self._done("later"))
        row.addWidget(later)
        upd = QPushButton(_("AGGIORNA ORA"))
        upd.setObjectName("primary")
        upd.setDefault(True)
        upd.clicked.connect(lambda: self._done("update"))
        row.addWidget(upd)
        lay.addLayout(row)

    def _done(self, choice):
        self.choice = choice
        self.accept()


class Updater:
    """Collegato alla finestra principale: main.check_updates() / main.updates.check(manual)."""

    def __init__(self, main):
        self.main = main
        self.busy = False

    def check(self, manual: bool = False):
        if self.busy:
            return
        if not manual and not auto_check_enabled():
            return
        self.busy = True
        _in_background(updater.fetch_latest, lambda r, e: self._checked(r, e, manual))

    def _checked(self, info, err, manual):
        self.busy = False
        main = self.main
        if err is not None or not info:
            if manual:
                QMessageBox.warning(main, _("Aggiornamenti"),
                                    _("Impossibile controllare gli aggiornamenti: {err}").format(err=err))
            return
        if not updater.is_newer(info["version"]):
            if manual:
                QMessageBox.information(main, _("Aggiornamenti"),
                                        _("Stai usando l'ultima versione ({v}).").format(v=__version__))
            return
        st = QSettings(*SETTINGS)
        if not manual and str(st.value("updates/skip", "")) == info["version"]:
            return
        if main.record_page.rec.recording:
            if manual:
                QMessageBox.information(main, _("Aggiornamenti"),
                                        _("Registrazione in corso: l'aggiornamento si potrà fare dopo lo STOP."))
            return                                  # in automatico: si riproverà al prossimo avvio
        dlg = UpdateDialog(main, info, manual)
        dlg.exec()
        if dlg.choice == "skip":
            st.setValue("updates/skip", info["version"])
        elif dlg.choice == "update":
            self._update(info)

    def _update(self, info):
        main = self.main
        kind = updater.install_kind()
        asset = updater.pick_asset(info["assets"], kind)
        if kind == "source" or asset is None:
            webbrowser.open(info["page"])
            return
        dest = updater.download_dir() if kind == "win-portable" else tempfile.mkdtemp(prefix="lre-update-")
        prog = QProgressDialog(_("Scarico {name}…").format(name=asset["name"]), _("ANNULLA"), 0, 1000, main)
        prog.setWindowTitle(_("Aggiornamento"))
        prog.setWindowModality(Qt.WindowModality.ApplicationModal)
        prog.setMinimumDuration(0)
        prog.setValue(0)
        state = {"done": 0, "total": asset.get("size") or 0, "cancel": False}

        def tick():
            if state.get("finished"):
                return
            t = state["total"] or 1
            prog.setValue(min(999, int(1000 * state["done"] / t)))
            prog.setLabelText(_("Scarico {name}…").format(name=asset["name"]) +
                              f"\n{state['done'] / 1e6:.0f} / {t / 1e6:.0f} MB")
            if prog.wasCanceled():
                state["cancel"] = True
            QTimer.singleShot(120, tick)
        QTimer.singleShot(120, tick)

        def work():
            return updater.download(asset, dest,
                                    progress=lambda d, t: state.update(done=d, total=t or state["total"]),
                                    cancelled=lambda: state["cancel"])

        def finished(path, err):
            state["finished"] = True
            prog.close()
            if err is not None:
                QMessageBox.warning(main, _("Aggiornamento"), _("Download non riuscito: {err}").format(err=err))
                return
            if not path:
                return                               # annullato
            if kind == "win-portable":
                updater.launch(path, kind)
                QMessageBox.information(main, _("Aggiornamento"),
                                        _("La nuova versione è in {folder}. Chiudi questa e avvia quella.").format(
                                            folder=dest))
                return
            # installer (Windows) o pkg (Mac): l'app va chiusa perché possa essere sostituita
            main.pending_update = (path, kind)
            main.close()
        _in_background(work, finished)
