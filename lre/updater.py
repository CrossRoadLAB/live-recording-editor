"""Aggiornamenti: controlla l'ultima release su GitHub, scarica il file giusto e lo installa.

- Windows installato (con l'installer): scarica il "-Windows-Setup.exe" e lo avvia in modo silenzioso;
  il setup chiude l'app, la aggiorna nella stessa cartella e la riapre.
- Windows portatile (exe singolo): scarica il nuovo "-Windows-Portable.exe" nella cartella Download.
- Mac: scarica il ".pkg" per il processore del Mac (Apple Silicon o Intel) e lo apre con Installer,
  che sostituisce l'app in Applicazioni.
- Dal sorgente (python main.py): apre la pagina della release.

Nessun dato viene inviato: e' una sola richiesta pubblica all'API di GitHub, solo quando serve.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import urllib.request

from . import __version__

REPO = "CrossRoadLAB/live-recording-editor"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
UA = f"LiveRecordingEditor/{__version__}"


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", (v or "").lstrip("vV").split("-")[0])
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - min(3, len(nums)))


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def install_kind() -> str:
    """Come e' installata questa copia dell'app."""
    if not getattr(sys, "frozen", False):
        return "source"
    if sys.platform == "win32":
        folder = os.path.dirname(sys.executable)
        return "win-installed" if os.path.exists(os.path.join(folder, "unins000.exe")) else "win-portable"
    if sys.platform == "darwin":
        return "mac"
    return "source"


def mac_arch() -> str:
    m = platform.machine().lower()
    return "AppleSilicon" if m in ("arm64", "aarch64") else "Intel"


def fetch_latest(timeout: float = 8.0) -> dict:
    """Ultima release pubblicata (non bozze, non pre-release)."""
    req = urllib.request.Request(API, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return {
        "version": str(data.get("tag_name", "")).lstrip("vV"),
        "notes": data.get("body") or "",
        "page": data.get("html_url") or RELEASES,
        "assets": [{"name": a.get("name", ""), "url": a.get("browser_download_url", ""),
                    "size": int(a.get("size") or 0)} for a in data.get("assets", [])],
    }


def pick_asset(assets: list[dict], kind: str | None = None) -> dict | None:
    """Il file da scaricare per questa installazione."""
    kind = kind or install_kind()
    if kind == "win-installed":
        ends = ("-Windows-Setup.exe",)
    elif kind == "win-portable":
        ends = ("-Windows-Portable.exe", "-Windows.exe")
    elif kind == "mac":
        ends = (f"-Mac-{mac_arch()}.pkg", f"-Mac-{mac_arch()}.dmg")
    else:
        return None
    for end in ends:                                   # in ordine di preferenza
        for a in assets:
            if a["name"].endswith(end):
                return a
    return None


def notes_text(body: str, lang: str = "it") -> str:
    """Le note della release nella lingua giusta: in italiano la parte dentro <details>, altrimenti l'inglese."""
    m = re.search(r"<details><summary>Italiano</summary>(.*?)</details>", body, re.S)
    english = re.split(r"\n\s*<details>", body)[0]
    text = m.group(1) if (lang == "it" and m) else english
    text = re.split(r"\n-{3,}\n", text)[0]            # senza le istruzioni di installazione in fondo
    return text.strip()


def download_dir() -> str:
    d = os.path.join(os.path.expanduser("~"), "Downloads")
    return d if os.path.isdir(d) else os.path.expanduser("~")


def download(asset: dict, dest_dir: str, progress=None, cancelled=None) -> str | None:
    """Scarica in dest_dir; progress(fatto, totale). None se annullato."""
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, asset["name"])
    tmp = path + ".part"
    req = urllib.request.Request(asset["url"], headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
        done = 0
        while True:
            if cancelled and cancelled():
                f.close()
                os.remove(tmp)
                return None
            chunk = r.read(1 << 18)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total and os.path.getsize(tmp) != total:
        os.remove(tmp)
        raise IOError("download incompleto")
    os.replace(tmp, path)
    return path


def launch(path: str, kind: str | None = None):
    """Avvia l'aggiornamento scaricato. Per "win-installed" e "mac" l'app va chiusa subito dopo."""
    kind = kind or install_kind()
    if kind == "win-installed":
        # ShellExecute: il setup chiede i permessi di amministratore (UAC) e poi lavora da solo
        os.startfile(path, "open", "/SILENT /SP- /NOCANCEL /CLOSEAPPLICATIONS /NORESTART")
    elif kind == "mac":
        subprocess.Popen(["open", path])
    elif kind == "win-portable":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
