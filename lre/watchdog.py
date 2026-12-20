"""Sentinella contro i blocchi: se l'interfaccia non risponde per BLOCK_S secondi, scrive in
"blocchi.log" (cartella delle registrazioni) il punto in cui si trova ogni thread del programma.
Non cambia il comportamento dell'app: serve solo a capire la causa di un blocco segnalato."""

from __future__ import annotations

import datetime
import faulthandler
import os
import platform

BLOCK_S = 20
_file = None


def start(folder: str, version: str):
    global _file
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "blocchi.log")
        if os.path.exists(path) and os.path.getsize(path) > 2_000_000:
            os.replace(path, path + ".old")
        _file = open(path, "a", encoding="utf-8")
        _file.write(f"\n=== avvio {datetime.datetime.now():%Y-%m-%d %H:%M:%S}  Live Recording Editor {version}  "
                    f"{platform.system()} {platform.release()} ===\n")
        _file.flush()
        beat()
    except Exception:
        _file = None


def beat():
    """Chiamata dal timer dell'interfaccia ogni pochi secondi: rimanda l'allarme."""
    if _file is None:
        return
    try:
        _file.write("")
        faulthandler.dump_traceback_later(BLOCK_S, repeat=False, file=_file, exit=False)
    except Exception:
        pass


def note(text: str):
    if _file is None:
        return
    try:
        _file.write(f"{datetime.datetime.now():%H:%M:%S}  {text}\n")
        _file.flush()
    except Exception:
        pass
