"""Builds lre/locales/<language>.json from the translations in tools/tr/<language>.txt.

- tools/keys.json: the source (Italian) strings in order; the position is the string number.
- tools/tr/<language>.txt: one line per string, "number|translation" (newline written as \\n).
- Checks that {..} placeholders match and that no line is missing.

Usage:  python tools/build_tr.py           (rebuild the languages)
        python tools/build_tr.py --check   (list _("...") strings in the code not yet in keys.json)
"""
import json, re, sys, glob, os
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
keys=json.load(open('keys.json',encoding='utf-8'))

if '--check' in sys.argv:
    import ast
    root = os.path.join(HERE, '..')
    files = glob.glob(os.path.join(root, 'lre', '**', '*.py'), recursive=True) + [os.path.join(root, 'main.py')]
    known, missing = set(keys), []
    for f in files:
        for n in ast.walk(ast.parse(open(f, encoding='utf-8').read())):
            if (isinstance(n, ast.Call) and getattr(n.func, 'id', None) == '_' and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                t = n.args[0].value
                # strings made only of numbers/placeholders/acronyms need no translation
                if t not in known and t not in missing and re.search(r'[A-Za-zÀ-ù]{3}', re.sub(r'\{[^}]*\}', '', t)):
                    missing.append(t)
    print(f'{len(missing)} untranslated strings:')
    for t in missing:
        print('  ', repr(t))
    sys.exit(0)
ph=lambda s: sorted(re.findall(r"\{[^{}]*\}", s))
out_dir=os.path.join(HERE, '..', 'lre', 'locales'); os.makedirs(out_dir,exist_ok=True)
ok=True
for f in sorted(glob.glob('tr/*.txt')):
    code=os.path.basename(f)[:-4]; d={}; seen=set()
    for line in open(f,encoding='utf-8').read().split('\n'):
        if not line.strip(): continue
        i,txt=line.split('|',1); i=int(i); seen.add(i)
        txt=txt.replace('\\n','\n'); src=keys[i]
        if ph(txt)!=ph(src): print(code,i,'PLACEHOLDERS',ph(src),ph(txt)); ok=False
        try: txt.format(**{p.strip('{}').split(':')[0].split('!')[0]:1.0 for p in ph(src)}) 
        except (ValueError,KeyError,IndexError) as e:
            if ph(src): print(code,i,'FORMAT',e)
        d[src]=txt
    miss=set(range(len(keys)))-seen
    if miss: print(code,'MISSING',sorted(miss)); ok=False
    json.dump(d,open(f'{out_dir}/{code}.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
    print(code,len(d))
print('OK' if ok else 'ERRORS')
