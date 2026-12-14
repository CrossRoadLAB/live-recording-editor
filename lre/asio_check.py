"""Quali driver ASIO caricare, deciso PRIMA di importare sounddevice (Windows).

All'avvio PortAudio apre per un attimo ogni driver ASIO installato per elencarne i canali.
Gli ASIO "generici" (ASIO4ALL, Realtek ASIO, FlexASIO...) avvolgono la scheda audio del PC e,
quando vengono aperti, possono prenderla in esclusiva: l'uscita cuffie resta muta finche' l'app e' aperta.
Per questo ASIO si attiva solo se e' installato almeno un driver ASIO "vero" (mixer o scheda audio),
letto dal registro senza caricare nulla.
"""

from __future__ import annotations

import re
import sys

GENERIC = re.compile(r"asio4all|realtek|flexasio|generic low latency|koordasio|asio2wasapi|fl studio asio|"
                     r"voicemeeter|steinberg built-in", re.I)


def installed_drivers() -> list[str]:
    """Nomi dei driver ASIO registrati in Windows (HKLM\\SOFTWARE\\ASIO, viste 64 e 32 bit)."""
    if sys.platform != "win32":
        return []
    import winreg
    names = set()
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\ASIO", 0, winreg.KEY_READ | view) as k:
                i = 0
                while True:
                    try:
                        names.add(winreg.EnumKey(k, i))
                    except OSError:
                        break
                    i += 1
        except OSError:
            pass
    return sorted(names)


def is_generic(name: str) -> bool:
    return bool(GENERIC.search(name))


def decide(mode: str, drivers: list[str]) -> tuple[bool, str]:
    """mode: "auto" (solo se c'e' un driver di mixer/scheda), "all" (anche i generici), "off".
    Ritorna (attiva ASIO, motivo leggibile per il registro dispositivi)."""
    real = [d for d in drivers if not is_generic(d)]
    if mode == "off":
        return False, "disattivato nelle preferenze"
    if mode == "all":
        return bool(drivers), "tutti i driver" if drivers else "nessun driver ASIO installato"
    if real:
        return True, "driver: " + ", ".join(real)
    if drivers:
        return False, "solo driver generici (" + ", ".join(drivers) + "): non caricati"
    return False, "nessun driver ASIO installato"
