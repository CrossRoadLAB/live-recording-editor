# Translations

The interface is written in Italian: every string goes through `_("...")` (see `lre/i18n.py`).
The `lre/locales/<language>.json` files are generated from this folder; don't edit them by hand.

- `keys.json` — all the Italian strings, in order. The position in the list (from 0) is the string number.
  A key like `undo::ANNULLA` is a context key, used when one Italian word has different meanings
  (here "Undo" instead of "Cancel"); see `_ctx()` in `lre/i18n.py`.
- `tr/<language>.txt` — one line per string: `number|translation`. Write a newline as `\n`.
  Placeholders in braces (`{n}`, `{v1:.1f}`...) must stay identical.

## Fix a translation
Edit the line in `tr/<language>.txt`, then:

    python tools/build_tr.py

The script checks placeholders and missing lines and rewrites `lre/locales/*.json`.

## Add a new string to the program
1. In the code, write the Italian text inside `_("...")`.
2. `python tools/build_tr.py --check` lists the strings not yet in `keys.json`.
3. Append the string to `keys.json` and a `number|translation` line to every `tr/*.txt`.
4. `python tools/build_tr.py`

## Add a language
1. Copy `tr/en.txt` to `tr/<code>.txt` (e.g. `nl.txt`) and translate every line.
2. Add the language to `LANGUAGES` in `lre/i18n.py`.
3. `python tools/build_tr.py`
