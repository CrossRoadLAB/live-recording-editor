"""Template di mix predefinito (dalla "Scheda tecnica di mixaggio").

Ogni tag descrive uno strumento: panning, livello target sul meter (picco in dB),
interventi EQ di base e se il compressore e' sempre previsto dalla scheda.

Convenzioni:
  pan   : -100 = tutto a sinistra, 0 = centro, +100 = tutto a destra
  level : (min, max) in dB di picco come da colonna "Volume (Meter)"
  eq    : lista di operazioni
          ("hpf", freq)                 passa-alto 12 dB/oct
          ("lpf", freq)                 passa-basso 12 dB/oct
          ("bell", freq, gain_db, Q)    campana (scavo o esaltazione)
"""

from __future__ import annotations

import re

MAX_TEMPLATE_EQ = 4  # sezioni EQ massime per template (per avere filtri a dimensione fissa)

TEMPLATES: dict[str, dict] = {
    "kick": {
        "label": "Kick (Cassa)", "short": "KICK", "group": "Batteria",
        "pan": 0, "level": (-9, -6),
        "eq": [("hpf", 30), ("bell", 300, -3.0, 1.0)],
        "comp": "auto", "notes": "Bassi solidi, pulisci i rimbombi.",
    },
    "snare": {
        "label": "Snare (Rullante)", "short": "SNARE", "group": "Batteria",
        "pan": 0, "level": (-9, -6),
        "eq": [("hpf", 90)],
        "comp": "auto", "notes": "Taglia sotto 80-100 Hz; deve bucare il mix.",
    },
    "oh_l": {
        "label": "Overhead SX", "short": "OH L", "group": "Batteria",
        "pan": -100, "level": (-15, -12),
        "eq": [("hpf", 250)],
        "comp": "auto", "notes": "Taglia sotto 200-300 Hz; aria e ambiente.",
    },
    "oh_r": {
        "label": "Overhead DX", "short": "OH R", "group": "Batteria",
        "pan": 100, "level": (-15, -12),
        "eq": [("hpf", 250)],
        "comp": "auto", "notes": "Taglia sotto 200-300 Hz; aria e ambiente.",
    },
    "oh_st": {
        "label": "Overheads (stereo)", "short": "OH ST", "group": "Batteria",
        "pan": 0, "width": 100, "level": (-15, -12),
        "eq": [("hpf", 250)],
        "comp": "auto", "notes": "File stereo: apertura 100% L / 100% R.",
    },
    "tom": {
        "label": "Tom DX", "short": "TOM", "group": "Batteria",
        "pan": 35, "level": (-10, -7),
        "eq": [("hpf", 60), ("bell", 350, -4.0, 1.2)],
        "comp": "auto", "notes": "Pulisci i medi fangosi (300-400 Hz).",
    },
    "floor_tom": {
        "label": "Floor Tom", "short": "FLOOR", "group": "Batteria",
        "pan": 75, "level": (-10, -7),
        "eq": [("hpf", 40), ("bell", 350, -4.0, 1.2)],
        "comp": "auto", "notes": "Pulisci i medi fangosi (300-400 Hz).",
    },
    "bass": {
        "label": "Basso", "short": "BASS", "group": "Basso",
        "pan": 0, "level": (-9, -7),
        "eq": [("hpf", 45), ("bell", 225, -3.0, 1.0), ("bell", 1100, 3.0, 0.8)],
        "comp": "auto", "notes": "Taglia <40-50 Hz; scava 200-250 Hz; alza 800 Hz-1.5 kHz.",
    },
    "bass_drive": {
        "label": "Basso Drive (bi-amp)", "short": "BS DRV", "group": "Basso",
        "pan": 0, "level": (-18, -14), "drive": 6.0,
        "eq": [("hpf", 300)],
        "comp": "never", "notes": "Copia distorta del basso, sotto a quella pulita.",
    },
    "gtr_vox": {
        "label": "Chitarra Principale", "short": "GTR 1", "group": "Chitarre",
        "pan": -100, "pan_club": -80, "level": (-12, -8),
        "eq": [("hpf", 90)],
        "comp": "auto", "notes": "Taglia sotto 80-100 Hz per lasciare spazio alla cassa.",
    },
    "gtr_2": {
        "label": "Chitarra 2", "short": "GTR 2", "group": "Chitarre",
        "pan": 100, "level": (-12, -8),
        "eq": [("hpf", 90)],
        "comp": "auto", "notes": "Taglia sotto 80-100 Hz; +2-3 dB sugli assoli.",
    },
    "keys": {
        "label": "Tastiera", "short": "KEYS", "group": "Tastiera",
        "pan": 0, "width": 50, "level": (-14, -10),
        "eq": [("hpf", 135), ("bell", 1750, -2.5, 0.7)],
        "comp": "auto", "notes": "Taglia <120-150 Hz; scava 1-2.5 kHz. Stereo stretto al 50%.",
    },
    "lead_vox": {
        "label": "Voce Principale", "short": "VOX", "group": "Voci",
        "pan": 0, "level": (-6, -4),
        "eq": [("hpf", 100)],
        "comp": "always", "notes": "Taglia <100 Hz + compressore per renderla costante.",
    },
    "choir_1": {
        "label": "Voce Coro 1", "short": "CORO 1", "group": "Voci",
        "pan": -60, "level": (-12, -10),
        "eq": [("hpf", 135), ("bell", 1750, -2.5, 0.7)],
        "comp": "always", "notes": "Taglia <120-150 Hz; scava 1-2.5 kHz; compressore.",
    },
    "choir_2": {
        "label": "Voce Coro 2", "short": "CORO 2", "group": "Voci",
        "pan": 60, "level": (-12, -10),
        "eq": [("hpf", 135), ("bell", 1750, -2.5, 0.7)],
        "comp": "always", "notes": "Taglia <120-150 Hz; scava 1-2.5 kHz; compressore.",
    },
    "other": {
        "label": "Altro", "short": "ALTRO", "group": "Altro",
        "pan": 0, "level": (-12, -8),
        "eq": [],
        "comp": "auto", "notes": "Nessun intervento predefinito.",
    },
}

TAG_ORDER = list(TEMPLATES.keys())

# Parole chiave nel nome file -> tag (riconoscimento automatico all'import)
_KEYWORDS: list[tuple[str, str]] = [
    (r"bass.?(drv|drive|dist)", "bass_drive"),
    (r"kick|cassa|\bbd\b|bassdrum", "kick"),
    (r"snare|rullante|\bsn\b|\bsd\b", "snare"),
    (r"(oh|over(head)?s?).?(st|stereo)", "oh_st"),
    (r"(oh|over(head)?s?).?(l|sx|left)\b|(oh|over).?l\d*$", "oh_l"),
    (r"(oh|over(head)?s?).?(r|dx|right)\b|(oh|over).?r\d*$", "oh_r"),
    (r"floor|timpano|\bft\b", "floor_tom"),
    (r"tom", "tom"),
    (r"bass|basso|\bbs\b|\bbx\b", "bass"),
    (r"(gtr|chit|guit)\w*\s*(1\b|princ|lead|vox|voc|cant)|(cant|princ|lead).*(gtr|chit|guit)", "gtr_vox"),
    (r"(gtr|chit|guit)", "gtr_2"),
    (r"key|tastier|synth|piano|organ|tast", "keys"),
    (r"cor[oi].?2|choir.?2|bv.?2|back.?2", "choir_2"),
    (r"cor[oi]|choir|\bbv|back", "choir_1"),
    (r"vox|voc|voce|lead|cant", "lead_vox"),
]


def guess_tag(filename: str) -> str:
    name = filename.lower()
    name = re.sub(r"\.[a-z0-9]+$", "", name)
    name = name.replace("_", " ").replace("-", " ")
    for pattern, tag in _KEYWORDS:
        if re.search(pattern, name):
            return tag
    return "other"


def target_level(tag: str) -> float:
    lo, hi = TEMPLATES[tag]["level"]
    return (lo + hi) / 2.0


def template_pan(tag: str, guitar_mode: str = "hard") -> int:
    t = TEMPLATES[tag]
    if guitar_mode == "club" and "pan_club" in t:
        return t["pan_club"]
    return t["pan"]


def describe_eq(tag: str) -> str:
    parts = []
    for op in TEMPLATES[tag]["eq"]:
        if op[0] == "hpf":
            parts.append(f"HPF {op[1]:.0f} Hz")
        elif op[0] == "lpf":
            parts.append(f"LPF {op[1]:.0f} Hz")
        elif op[0] == "bell":
            f = op[1]
            fs = f"{f/1000:.2g}k" if f >= 1000 else f"{f:.0f}"
            parts.append(f"{op[2]:+.1f} dB @ {fs} Hz")
    return " | ".join(parts) if parts else "-"
