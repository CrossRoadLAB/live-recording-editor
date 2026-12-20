"""Live Recording Editor - avvio."""

import os
import sys

from PySide6.QtCore import QEvent, QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

# Windows: driver ASIO. Va deciso PRIMA di importare sounddevice (vedi lre/asio_check.py):
# per default si caricano solo se c'e' il driver di un mixer/scheda, non con i soli ASIO4ALL/Realtek ASIO.
if sys.platform == "win32":
    from lre import asio_check  # noqa: E402
    _st = QSettings("LiveRecordingEditor", "LiveRecordingEditor")
    _mode = str(_st.value("asio_mode", "auto"))
    if str(_st.value("asio", "true")).lower() == "false":      # vecchia preferenza on/off
        _mode = "off"
    _on, _why = asio_check.decide(_mode, asio_check.installed_drivers())
    os.environ["LRE_ASIO_INFO"] = _why
    if _on:
        os.environ.setdefault("SD_ENABLE_ASIO", "1")

from lre import i18n  # noqa: E402

i18n.load_saved_language()          # prima di importare l'interfaccia: i testi vengono tradotti al caricamento

from lre.ui import theme  # noqa: E402
from lre.ui.main_window import APP_NAME, MainWindow, asset  # noqa: E402
from lre.winassoc import register  # noqa: E402

AUDIO_EXT = (".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3")


class App(QApplication):
    """macOS: il doppio clic su un .lrep (o "Apri con") arriva come evento FileOpen, non sulla riga di comando."""

    def __init__(self, argv):
        super().__init__(argv)
        self._lre_main = None
        self._pending: list[str] = []

    def event(self, e):
        if e.type() == QEvent.Type.FileOpen:
            path = e.file()
            if path:
                if self._lre_main is None:
                    self._pending.append(path)      # l'app si sta ancora avviando
                else:
                    QTimer.singleShot(0, lambda p=path: open_paths(self, [p]))
            return True
        return super().event(e)


def open_paths(app, paths):
    paths = [os.path.abspath(f) for f in paths if os.path.isfile(f)]
    projects = [f for f in paths if f.lower().endswith(".lrep")]
    audio = [f for f in paths if os.path.splitext(f)[1].lower() in AUDIO_EXT]
    if projects:
        app._lre_main.open_project(projects[0])
    elif audio:
        app._lre_main.load_files(audio)


def main():
    if sys.platform == "win32":  # icona corretta nella barra delle applicazioni
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("live.recording.editor")
        except Exception:
            pass
    app = App(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(asset("icon.png")))
    theme.apply(app)
    w = MainWindow()
    app._lre_main = w
    w.show_initial()
    # sentinella contro i blocchi: se l'interfaccia resta ferma, "blocchi.log" dice dove
    from lre import __version__, watchdog
    from lre import recorder as _rec
    folder = str(QSettings("LiveRecordingEditor", "LiveRecordingEditor").value("rec/folder", "") or _rec.default_folder())
    watchdog.start(folder, __version__)
    app._lre_beat = QTimer()
    app._lre_beat.timeout.connect(watchdog.beat)
    app._lre_beat.start(3000)
    register()                      # Windows: doppio clic su un .lrep apre il progetto
    files = sys.argv[1:] + app._pending
    app._pending = []
    if files:
        QTimer.singleShot(0, lambda: open_paths(app, files))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
