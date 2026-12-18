#!/usr/bin/env python3
"""Per-game AI response rules (NPC speech).

The unified NX search path (Ep2 > Ep1 > HL2) makes HL2 and Ep1 maps load Ep2's
scripts/talker/response_rules.txt (+ its npc_citizen.txt etc.), so HL2 citizens speak episode lines
or find no matching response on +use. We ship each game's PC-correct set under its own folder
(includes rewritten to stay inside it); the server picks the root file by map prefix
(patches/server_talker.s):  hl2 -> talker_hl2, ep1 -> talker_ep1, d2_lostcoast -> talker_lc,
everything else (Ep2) -> the stock scripts/talker.
"""
import os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import gamepaks as G

SETS = {'talker_hl2': [], 'talker_ep1': ['episodic/ep1_pak_dir.vpk'], 'talker_lc': ['lostcoast/lostcoast_pak_dir.vpk']}
INC = re.compile(r'(#include\s+")talker/([^"]+)"', re.I)
# HL2 writes "match but say nothing" as an empty group: response "X" { }. In Eden, every rule
# after the first empty group in a file never got registered (npc_citizen_terminal.txt starts
# with one -> plaza/food line/... rules lost). Give each empty group a silent print response.
EMPTY = re.compile(r'(response\s+"([^"]+)"\s*\{)(?:\s|//[^\n]*)*\}')

def build(manifest, out_root):
    P = G.Paks(manifest)
    hl2 = {k[len('hl2/scripts/talker/'):].lower(): open(manifest[k], 'rb').read()
           for k in manifest if k.startswith('hl2/scripts/talker/')}
    written = {}
    for name, paks in SETS.items():
        files = dict(hl2)
        for pk in paks:
            for p in P.idx.get(pk, {}):
                if p.startswith('scripts/talker/'):
                    files[p[len('scripts/talker/'):].lower()] = P.get(pk, p)
        d = os.path.join(out_root, 'hl2', 'scripts', name); os.makedirs(d, exist_ok=True)
        for fn, data in files.items():
            t = data.decode('latin1')
            t = INC.sub(lambda m: '%s%s/%s"' % (m.group(1), name, m.group(2).lower()), t)
            t = EMPTY.sub(lambda m: '%s\n\tprint "%s"\n}' % (m.group(1), m.group(2)), t)
            open(os.path.join(d, fn), 'wb').write(t.encode('latin1'))
        written[name] = sorted(files)
    return written

if __name__ == '__main__':
    import json
    M = json.load(open(sys.argv[1] if len(sys.argv) > 1 else 'build/manifest.json'))
    for k, v in build(M, sys.argv[2] if len(sys.argv) > 2 else 'build/talker_out').items():
        print(k, len(v), v)
