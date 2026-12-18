#!/usr/bin/env python3
"""Linux-readiness check, run on Windows: runs build_hl2nx (args passed through, e.g. --out X --skip-nsp),
records every input file it opens or tests, and reports paths whose letter case differs from the real
name on disk. Windows ignores case; Linux does not, so each reported path would fail there.

  casecheck.py --out F:/tmp_build --skip-nsp
"""
import os, sys, builtins, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

seen = set()
_open, _exists, _isfile, _isdir = builtins.open, os.path.exists, os.path.isfile, os.path.isdir

def note(p):
    if isinstance(p, (str, os.PathLike)): seen.add(os.path.abspath(os.fspath(p)))

def w_open(f, *a, **k): note(f); return _open(f, *a, **k)
def w_exists(p): note(p); return _exists(p)
def w_isfile(p): note(p); return _isfile(p)
def w_isdir(p): note(p); return _isdir(p)

builtins.open, os.path.exists, os.path.isfile, os.path.isdir = w_open, w_exists, w_isfile, w_isdir

_listing = {}
def real_case_ok(p):
    """True if every component of existing path p has exactly the on-disk case."""
    parts = []
    while True:
        h, t = os.path.split(p)
        if not t: break
        parts.append((h, t)); p = h
    for h, t in reversed(parts):
        if h not in _listing:
            try: _listing[h] = set(os.listdir(h))
            except OSError: return True
        if t not in _listing[h]: return False
    return True

if __name__ == '__main__':
    import build_hl2nx as B
    out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else None
    sys.argv = ['build_hl2nx.py'] + sys.argv[1:]
    try:
        B.main()
    finally:
        builtins.open, os.path.exists, os.path.isfile, os.path.isdir = _open, _exists, _isfile, _isdir
        skip = [os.path.abspath(out)] if out else []
        bad = sorted(p for p in seen if _exists(p) and not any(p.startswith(s) for s in skip) and not real_case_ok(p))
        print('checked %d input paths; wrong case: %d' % (len(seen), len(bad)))
        for p in bad[:200]: print('  CASE', p)
        if out: json.dump(bad, _open(os.path.join(out, 'casecheck.json'), 'w'), indent=0)
