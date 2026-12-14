"""Associazione dei file .lrep al programma su Windows (doppio clic = apri progetto).

Scrive solo nel ramo dell'utente (HKEY_CURRENT_USER\\Software\\Classes): non servono permessi
di amministratore. Viene rifatta a ogni avvio dell'exe, cosi' resta valida anche se sposti il programma.
"""

from __future__ import annotations

import os
import sys

PROG_ID = "LiveRecordingEditor.Project"
EXT = ".lrep"


def command_line() -> tuple[str, str] | None:
    """(comando di apertura, icona) per l'eseguibile o per lo script Python."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return f'"{exe}" "%1"', f'"{exe}",0'
    main = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0].endswith(".py") else None
    if not main:
        return None
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.exists(pyw):
        py = pyw
    ico = os.path.join(os.path.dirname(main), "assets", "icon.ico")
    return f'"{py}" "{main}" "%1"', f'"{ico}",0'


def register() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        import winreg
    except ImportError:
        return False
    cmd = command_line()
    if cmd is None:
        return False
    open_cmd, icon = cmd
    base = r"Software\Classes"
    try:
        def setkey(path, value, name=""):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{base}\\{path}") as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)

        # se e' gia' tutto a posto non riscrivere (evita di aggiornare la shell a ogni avvio)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}\\{PROG_ID}\\shell\\open\\command") as k:
                if winreg.QueryValueEx(k, "")[0] == open_cmd:
                    return True
        except OSError:
            pass
        setkey(EXT, PROG_ID)
        setkey(f"{EXT}\\OpenWithProgids", "", PROG_ID)
        setkey(PROG_ID, "Progetto Live Recording Editor")
        setkey(f"{PROG_ID}\\DefaultIcon", icon)
        setkey(f"{PROG_ID}\\shell\\open", "Apri con Live Recording Editor")
        setkey(f"{PROG_ID}\\shell\\open\\command", open_cmd)
        # avvisa Esplora file che le associazioni sono cambiate (icone aggiornate subito)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
        return True
    except OSError:
        return False
