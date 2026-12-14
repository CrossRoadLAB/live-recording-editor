"""Traduzioni dell'interfaccia.

I testi nel codice sono in italiano e passano da `_()`. Le altre lingue sono file JSON in
lre/locales/<codice>.json (testo italiano -> traduzione). Un testo senza traduzione resta in italiano.
"""

from __future__ import annotations

import json
import os
import sys

LANGUAGES = [
    ("it", "Italiano"),
    ("en", "English"),
    ("es", "Español"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("pt", "Português"),
    ("ru", "Русский"),
    ("zh", "中文 (简体)"),
    ("ja", "日本語"),
]

_current = "it"
_table: dict[str, str] = {}


def _locales_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "lre", "locales")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")


def set_language(code: str):
    global _current, _table
    _current = code if any(c == code for c, _n in LANGUAGES) else "it"
    _table = {}
    if _current != "it":
        try:
            with open(os.path.join(_locales_dir(), f"{_current}.json"), encoding="utf-8") as f:
                _table = json.load(f)
        except (OSError, ValueError):
            _table = {}


def language() -> str:
    return _current


def _(text: str) -> str:
    return _table.get(text, text) if _table else text


def _ctx(context: str, text: str) -> str:
    """Come _() ma per parole con piu' significati: "ANNULLA" e' "Cancel" in un dialogo e "Undo"
    nell'editor. La traduzione si cerca prima con la chiave "contesto::testo"."""
    if not _table:
        return text
    return _table.get(f"{context}::{text}") or _table.get(text, text)


def load_saved_language():
    """Legge la lingua scelta nelle preferenze (prima di creare le finestre)."""
    try:
        from PySide6.QtCore import QSettings
        code = QSettings("LiveRecordingEditor", "LiveRecordingEditor").value("language", "")
    except Exception:
        code = ""
    if not code:
        # primo avvio: lingua del sistema, se disponibile
        try:
            from PySide6.QtCore import QLocale
            sys_code = QLocale.system().name()[:2].lower()
        except Exception:
            sys_code = "it"
        code = sys_code if any(c == sys_code for c, _n in LANGUAGES) else "it"
    set_language(str(code))


def save_language(code: str):
    from PySide6.QtCore import QSettings
    QSettings("LiveRecordingEditor", "LiveRecordingEditor").setValue("language", code)
