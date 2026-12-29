"""Intestazione WAV standard per i file registrati.

Durante la registrazione i WAV sono scritti come RF64 con "downgrade" automatico (cosi' una ripresa
lunga oltre i 4 GB non si rompe). Sotto i 4 GB libsndfile li lascia pero' con un'intestazione insolita:
un chunk JUNK prima di "fmt ", il formato WAVE_FORMAT_EXTENSIBLE anche per un file mono e un chunk
"fact" inutile per il PCM; dopo una ripresa compare anche un chunk "PAD ". Lo standard lo permette,
ma molti programmi audio (lettori, alcune DAW, registratori, librerie semplici) si aspettano "fmt "
come primo chunk e il formato PCM semplice, e rifiutano il file.

Se poi l'app si chiude male durante la registrazione, le dimensioni scritte nell'intestazione restano
a zero: il file sembra vuoto o danneggiato anche se l'audio c'e'.

fix_wav_header() riscrive solo i primi ~100 byte: RIFF, "fmt " classico (PCM o IEEE float), un JUNK di
riempimento e "data" con la dimensione vera ricavata dalla lunghezza del file. I dati audio restano
dove sono, non viene copiato niente: e' istantaneo anche su file di ore.
"""

from __future__ import annotations

import os
import struct

MAX_RIFF = 0xFFFFFFFF
TAG_PCM, TAG_FLOAT, TAG_EXT = 1, 3, 0xFFFE


def _chunks(head: bytes):
    """(id, dimensione, inizio dati) dei chunk prima di "data" compreso."""
    out = []
    p = 12
    while p + 8 <= len(head):
        cid = head[p:p + 4]
        size = struct.unpack("<I", head[p + 4:p + 8])[0]
        out.append((cid, size, p + 8))
        if cid == b"data":
            break
        p += 8 + size + (size & 1)
    return out


def inspect(path: str) -> dict | None:
    """Descrive l'intestazione; None se non e' un WAV/RF64 leggibile."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
        size = os.path.getsize(path)
    except OSError:
        return None
    if len(head) < 44 or head[8:12] != b"WAVE" or head[:4] not in (b"RIFF", b"RF64"):
        return None
    ch = _chunks(head)
    ids = [c[0] for c in ch]
    if b"fmt " not in ids or b"data" not in ids:
        return None
    _fid, flen, fpos = ch[ids.index(b"fmt ")]
    tag, nch, sr, _brate, balign, bits = struct.unpack("<HHIIHH", head[fpos:fpos + 16])
    if tag == TAG_EXT and flen >= 40:
        tag = struct.unpack("<H", head[fpos + 24:fpos + 26])[0]      # primi 2 byte del GUID
    _did, dlen, dpos = ch[ids.index(b"data")]
    real = (size - dpos) // max(1, balign) * balign
    standard = (head[:4] == b"RIFF" and ids[0] == b"fmt " and
                struct.unpack("<H", head[fpos:fpos + 2])[0] in (TAG_PCM, TAG_FLOAT) and
                b"PAD " not in ids and (tag == TAG_FLOAT or b"fact" not in ids) and
                dlen == real and struct.unpack("<I", head[4:8])[0] == size - 8)
    return {"tag": tag, "channels": nch, "sr": sr, "block": balign, "bits": bits, "data_pos": dpos,
            "data_len": dlen, "real_len": real, "size": size, "chunks": ids, "standard": standard}


def needs_fix(path: str) -> bool:
    info = inspect(path)
    return bool(info and not info["standard"] and info["tag"] in (TAG_PCM, TAG_FLOAT)
                and info["data_pos"] + info["real_len"] - 8 <= MAX_RIFF)


def fix_wav_header(path: str) -> bool:
    """Riscrive l'intestazione in forma classica. True se il file e' stato corretto.
    I file oltre 4 GB restano RF64 (il WAV classico non li puo' descrivere)."""
    info = inspect(path)
    if not info or info["standard"] or info["tag"] not in (TAG_PCM, TAG_FLOAT):
        return False
    dpos, dlen = info["data_pos"], info["real_len"]
    if dpos + dlen - 8 > MAX_RIFF:
        return False
    nch, sr, block, bits, tag = info["channels"], info["sr"], info["block"], info["bits"], info["tag"]
    if tag == TAG_PCM:
        fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, TAG_PCM, nch, sr, sr * block, block, bits)
        extra = b""
    else:
        fmt = struct.pack("<4sIHHIIHHH", b"fmt ", 18, TAG_FLOAT, nch, sr, sr * block, block, bits, 0)
        extra = struct.pack("<4sII", b"fact", 4, min(MAX_RIFF, dlen // block))
    head = b"RIFF" + struct.pack("<I", dpos + dlen - 8) + b"WAVE" + fmt + extra
    fill = dpos - 8 - len(head) - 8               # spazio per il JUNK di riempimento
    if fill < 0:
        return False                              # intestazione originale troppo corta: non si tocca
    junk = b"JUNK" + struct.pack("<I", fill - (fill & 1)) + b"\0" * fill
    head += junk + b"data" + struct.pack("<I", dlen)
    assert len(head) == dpos
    with open(path, "r+b") as f:
        f.write(head)
        f.truncate(dpos + dlen)                   # toglie eventuali frammenti di campione a fine file
    return True


def fix_folder(folder: str) -> list[str]:
    """Corregge tutti i WAV di una cartella; restituisce i nomi dei file corretti."""
    fixed = []
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".wav"):
            try:
                if fix_wav_header(os.path.join(folder, name)):
                    fixed.append(name)
            except OSError:
                pass
    return fixed


if __name__ == "__main__":        # uso: python -m lre.wavfix <cartella o file> ...
    import sys
    for arg in sys.argv[1:]:
        if os.path.isdir(arg):
            for n in fix_folder(arg):
                print("corretto:", os.path.join(arg, n))
        elif fix_wav_header(arg):
            print("corretto:", arg)
