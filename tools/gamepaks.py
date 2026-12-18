#!/usr/bin/env python3
"""Per-game assets through each map's embedded pak.

The NX build mounts one unified search path (override > hl2_complete_misc > Ep2 > Ep1 > HL2 >
Lost Coast), but on PC each game mounts only its own paks:
    hl2        : hl2 paks
    episodic   : ep1 > hl2
    lostcoast  : lostcoast > hl2
    ep2        : ep2 > ep1 > hl2      (= unified order, nothing to do)
So assets the episodes changed (props, materials, character models, sounds) replaced HL2's originals
inside HL2 maps (e.g. the d1_canals_01 fence that blocks the path), and Ep2's replaced Ep1's.

The engine mounts a map's pak above everything while that map is loaded, so for every hl2 /
episodic / lostcoast map we put the game-correct version of each asset the map uses (and whose
effective NX version differs) into its pak. Used assets = static props, entity model/sound/material
keyvalues, brush materials, sky, detail sprites, NPC class models, plus model -> includemodel ->
material -> texture dependencies. Models with .ani anim blocks are embedded like the global fix.
"""
import os, re, struct, hashlib, sys
sys.path.insert(0, os.path.dirname(__file__))
import vpk as VPK
import bsppak, mdlembed

GAME_PAKS = {
    'hl2': ['hl2/hl2_sound_vo_english_dir.vpk', 'hl2/hl2_pak_dir.vpk', 'hl2/hl2_textures_dir.vpk',
            'hl2/hl2_sound_misc_dir.vpk', 'hl2/hl2_misc_dir.vpk'],
    'episodic': ['episodic/ep1_sound_vo_english_dir.vpk', 'episodic/ep1_pak_dir.vpk'],
    'ep2': ['ep2/ep2_sound_vo_english_dir.vpk', 'ep2/ep2_pak_dir.vpk'],
    'lostcoast': ['lostcoast/lostcoast_sound_vo_english_dir.vpk', 'lostcoast/lostcoast_pak_dir.vpk'],
}
GAME_ORDER = {'hl2': ['hl2'], 'episodic': ['episodic', 'hl2'], 'lostcoast': ['lostcoast', 'hl2']}
UNIFIED = ['portal/hl2_complete_misc_dir.vpk'] + GAME_PAKS['ep2'] + GAME_PAKS['episodic'] + GAME_PAKS['hl2'] + GAME_PAKS['lostcoast']

# models the game code loads by class name (not named in the map)
CLASS_MODELS = {
    'npc_alyx': ['models/alyx.mdl'], 'npc_barney': ['models/barney.mdl'], 'npc_kleiner': ['models/kleiner.mdl'],
    'npc_eli': ['models/eli.mdl'], 'npc_mossman': ['models/mossman.mdl'], 'npc_gman': ['models/gman.mdl'],
    'npc_breen': ['models/breen.mdl'], 'npc_dog': ['models/dog.mdl'], 'npc_vortigaunt': ['models/vortigaunt.mdl'],
    'npc_antlion': ['models/antlion.mdl'] + ['models/gibs/antlion_gib_%s_%d.mdl' % (s, i) for s in ('large', 'medium', 'small') for i in (1, 2, 3)],
    'npc_antlionguard': ['models/antlion_guard.mdl'],
    'npc_headcrab': ['models/headcrabclassic.mdl'], 'npc_headcrab_fast': ['models/headcrab.mdl'],
    'npc_headcrab_black': ['models/headcrabblack.mdl'], 'npc_headcrab_poison': ['models/headcrabblack.mdl'],
    'npc_zombie': ['models/zombie/classic.mdl', 'models/zombie/classic_torso.mdl'],
    'npc_zombie_torso': ['models/zombie/classic_torso.mdl'],
    'npc_fastzombie': ['models/zombie/fast.mdl'], 'npc_fastzombie_torso': ['models/zombie/fast_torso.mdl'],
    'npc_poisonzombie': ['models/zombie/poison.mdl'],
    'npc_zombine': ['models/zombie/zombie_soldier.mdl'],
    'npc_strider': ['models/combine_strider.mdl'],
    'npc_combinedropship': ['models/combine_dropship.mdl'],
    'npc_helicopter': ['models/combine_helicopter.mdl', 'models/combine_helicopter/helicopter_bomb01.mdl'] +
                      ['models/gibs/helicopter_brokenpiece_0%s.mdl' % s for s in ('1', '2', '4_cockpit')],
    'npc_stalker': ['models/stalker.mdl'], 'npc_rollermine': ['models/roller.mdl', 'models/roller_spikes.mdl'],
    'npc_turret_floor': ['models/combine_turrets/floor_turret.mdl'],
    'npc_turret_ceiling': ['models/combine_turrets/ceiling_turret.mdl'],
    'npc_advisor': ['models/advisor.mdl'], 'npc_cscanner': ['models/gibs/scanner_gib0%d.mdl' % i for i in (1, 2, 4, 5)],
    'weapon_frag': ['models/weapons/w_grenade.mdl'], 'npc_grenade_frag': ['models/weapons/w_grenade.mdl'],
    'weapon_alyxgun': ['models/weapons/w_alyx_gun.mdl'],
}
MODEL_EXTS = ('.mdl', '.vvd', '.dx80.vtx', '.dx90.vtx', '.sw.vtx', '.phy')

class Paks:
    def __init__(self, manifest):
        self.m = manifest
        self.idx = {}
        for k in set(UNIFIED) | {p for v in GAME_PAKS.values() for p in v}:
            if k not in manifest: continue
            ents, _, end = VPK.read_dir(manifest[k])
            self.idx[k] = {e[0]: (manifest[k], e, end) for e in ents}
        self.cache = {}
    def get(self, pak, path):
        t = self.idx.get(pak, {}).get(path)
        if t is None: return None
        key = (pak, path)
        if key not in self.cache: self.cache[key] = VPK.file_data(*t)
        return self.cache[key]
    def find(self, paks, path):
        for p in paks:
            if path in self.idx.get(p, {}): return p
        return None

class Resolver:
    """Effective bytes of a path for one game, and on NX (unified)."""
    def __init__(self, paks, manifest):
        self.P, self.m = paks, manifest
    def game_paks(self, g):
        return [p for gg in GAME_ORDER[g] for p in GAME_PAKS[gg]]
    def game_bytes(self, g, path):
        pak = self.P.find(self.game_paks(g), path)
        if pak is None: return None
        data = self.P.get(pak, path)
        if path.endswith('.mdl'): data = self.embed(data, self.game_paks(g), pak)
        return data
    def nx_bytes(self, path):
        o = self.m.get('portal/override/' + path)
        if o: return open(o, 'rb').read()
        pak = self.P.find(UNIFIED, path)
        return self.P.get(pak, path) if pak else None
    def nx_source(self, path):
        if self.m.get('portal/override/' + path): return 'override'
        return self.P.find(UNIFIED, path)
    def embed(self, mdl, paks, pak):
        if len(mdl) < 0x164 or struct.unpack_from('<i', mdl, 0x160)[0] == 0: return mdl
        ni = struct.unpack_from('<i', mdl, 0x15C)[0]
        ani = mdl[ni:mdl.index(b'\0', ni)].decode().replace(chr(92), '/').lower()
        src = pak if ani in self.P.idx.get(pak, {}) else self.P.find(paks, ani)
        if src is None: return mdl
        return mdlembed.embed(mdl, self.P.get(src, ani))

def mdl_deps(mdl):
    """includemodels and material paths of a .mdl"""
    out = set()
    try:
        ninc, iinc = struct.unpack_from('<ii', mdl, 0x150)
        for i in range(ninc):
            o = iinc + i * 8
            no = struct.unpack_from('<i', mdl, o + 4)[0]
            out.add(cstr(mdl, o + no).lower().replace(chr(92), '/'))
        ntex, itex = struct.unpack_from('<ii', mdl, 0xCC)
        ncd, icd = struct.unpack_from('<ii', mdl, 0xD4)
        cds = [cstr(mdl, struct.unpack_from('<i', mdl, icd + i * 4)[0]) for i in range(ncd)]
        for i in range(ntex):
            o = itex + i * 64
            name = cstr(mdl, o + struct.unpack_from('<i', mdl, o)[0])
            for cd in cds:
                out.add(norm('materials/' + cd + name + '.vmt'))
    except (struct.error, ValueError):
        pass
    return out

def cstr(b, o): return b[o:b.index(b'\0', o)].decode('latin-1')
def norm(p): return re.sub('/+', '/', p.replace(chr(92), '/').lower())

def vmt_deps(text):
    out = set()
    for v in re.findall(r'"?\$?[\w%]+"?\s+"([^"]+)"', text) + re.findall(r'^\s*"?[\w$%]+"?\s+([\w/\\.-]+)\s*$', text, re.M):
        v = norm(v.strip())
        if v.endswith('.vmt'): out.add(v if v.startswith('materials/') else 'materials/' + v)
        else:
            base = v[:-4] if v.endswith('.vtf') else v
            out.add('materials/' + base + '.vtf'); out.add('materials/' + base + '.vmt')
    return out

def map_refs(d):
    """asset paths a BSP uses (before dependency expansion), lowercase"""
    out = set()
    off, ln = struct.unpack_from('<ii', d, 8)
    ents = d[off:off + ln].decode('latin-1')
    for blk in re.findall(r'\{([^{}]*)\}', ents):
        kv = re.findall(r'"([^"]*)"\s+"([^"]*)"', blk)
        for k, v in kv:
            lv = norm(v)
            if lv.endswith('.mdl'): out.add(lv)
            elif lv.endswith(('.wav', '.mp3')): out.add('sound/' + lv.lstrip('*#@><^)}$!?&~`+%'))
            elif lv.endswith(('.vmt', '.spr')): out.add(lv if lv.startswith('materials/') else 'materials/' + lv[:-4] + '.vmt')
            if k.lower() == 'classname': out.update(CLASS_MODELS.get(lv, []))
            if k.lower() == 'skyname':
                for s in ('bk', 'dn', 'ft', 'lf', 'rt', 'up'):
                    out.add('materials/skybox/%s%s.vmt' % (lv, s)); out.add('materials/skybox/%s_hdr%s.vmt' % (lv, s))
            if k.lower() == 'detailmaterial': out.add('materials/' + lv + '.vmt')
            if k.lower() == 'detailvbsp': out.add(lv)
    goff, glen = struct.unpack_from('<ii', d, 8 + 35 * 16)
    n = struct.unpack_from('<i', d, goff)[0] if glen else 0
    for i in range(n):
        if goff + 4 + (i + 1) * 16 > len(d): break
        gid, fl, ver, o, l = struct.unpack_from('<4sHHii', d, goff + 4 + i * 16)
        if gid == b'prps' and fl & 1:
            print('    note: compressed static prop lump skipped'); continue
        if gid == b'prps':
            nd = struct.unpack_from('<i', d, o)[0]
            for j in range(nd): out.add(norm(cstr(d, o + 4 + j * 128)))
    so, sl = struct.unpack_from('<ii', d, 8 + 43 * 16)
    for s in d[so:so + sl].split(b'\0'):
        if s: out.add(norm('materials/' + s.decode('latin-1') + '.vmt'))
    # patch materials inside the map's own pak point at the real ones through "include"
    po, pl = struct.unpack_from('<ii', d, 8 + 40 * 16)
    for m in re.finditer(rb'"include"\s+"([^"]+)"', d[po:po + pl]):
        out.add(norm(m.group(1).decode('latin-1')))
    return out

def expand(paths, res, g):
    """dependency closure, using the game's versions to follow references"""
    todo = list(paths); seen = set()
    while todo:
        p = todo.pop()
        if p in seen: continue
        seen.add(p)
        if p.endswith('.mdl'):
            base = p[:-4]
            for ext in MODEL_EXTS[1:]: seen.add(base + ext)
            for src in (res.game_bytes(g, p), res.nx_bytes(p)):
                if src: todo += [x for x in mdl_deps(src) if x not in seen]
        elif p.endswith('.vmt'):
            for src in (res.game_bytes(g, p), res.nx_bytes(p)):
                if src: todo += [x for x in vmt_deps(src.decode('latin-1', 'replace')) if x not in seen]
    return seen

NPC_GIB = ('antlion', 'zombie', 'combine', 'headcrab', 'strider', 'hunter', 'helicopter', 'gunship', 'scanner',
           'vort', 'manhack', 'police', 'soldier', 'dropship')

# Characters, enemies, weapons and items (what user mods replace). Matched against the first path
# component under models/ or materials/models/ (folder name or file name prefix).
CHARACTER_PREFIXES = (
    'weapons', 'items', 'humans', 'zombie', 'combine_s', 'combine_super', 'combine_strider',
    'combine_gunship', 'combine_helicopter', 'combine_dropship', 'combine_turrets', 'combine_apc',
    'combine_scanner', 'police', 'antlion', 'headcrab', 'alyx', 'barney', 'kleiner', 'eli', 'mossman',
    'breen', 'gman', 'vortigaunt', 'dog', 'monk', 'odessa', 'stalker', 'manhack', 'scanner',
    'shield_scanner', 'roller', 'crow', 'pigeon', 'seagull', 'hunter', 'advisor', 'lamarr', 'fisherman',
    'magnusson', 'griggs', 'sheckley', 'zombie_classic', 'fast', 'poison', 'player', 'soldier',
    'combine_soldier', 'charple', 'corpse', 'citizen', 'synth')

def pack_allowed(p):
    """A map's pak is mounted above everything, custom/ mods included. Characters, enemies,
    weapons and items (and their materials) stay out so user mods in custom/ apply on every map;
    everything else (props, scripted-scene rigs like models/blackout.mdl, map materials) goes in,
    which is what the per-game fix is for (d1_canals_01 gate, d1_trainstation_04 knockout camera)."""
    if p.startswith('materials/models/'): rest = p[len('materials/models/'):]
    elif p.startswith('models/'): rest = p[len('models/'):]
    else: return True
    first = rest.split('/')[0]
    if first == 'gibs': return not any(k in rest for k in NPC_GIB)
    return not any(first == c or first.startswith(c) for c in CHARACTER_PREFIXES)

def build_map_paks(M, gen, log=print, only=None, progress=None):
    """M: Manifest-like with .m {romfs path: source}. Rewrites hl2/episodic/lostcoast maps into
    gen/mappak and points M at them. Returns {romfs map path: [added files]}."""
    P = Paks(M.m); res = Resolver(P, M.m)
    report = {}
    digest = lambda b: hashlib.md5(b).digest() if b is not None else None
    keys = [k for k in sorted(M.m) if len(k.split('/')) == 3 and k.split('/')[1] == 'maps' and k.endswith('.bsp')
            and k.split('/')[0] in GAME_ORDER and not (only and k.split('/')[2] not in only)]
    for i, key in enumerate(keys):
        if progress: progress(i, len(keys))
        parts = key.split('/')
        g = parts[0]; src = M.m[key]
        d = open(src, 'rb').read()
        if len(d) < 1024: continue
        used = expand(map_refs(d), res, g)
        add = {}
        for p in sorted(used):
            gb = res.game_bytes(g, p)
            if gb is None: continue
            if res.nx_source(p) == 'portal/hl2_complete_misc_dir.vpk': continue   # anniversary-wide files
            if not pack_allowed(p): continue
            if digest(gb) != digest(res.nx_bytes(p)):
                add[p] = gb
        if not add: continue
        dst = os.path.join(gen, 'mappak', g, parts[2])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            out = bsppak.add_files(d, add)
        except Exception as e:   # ep1_citadel_00_demo: pak lump isn't a zip (malformed demo map)
            log('  %s: SKIPPED (%s: %s)' % (key, type(e).__name__, e)); continue
        open(dst, 'wb').write(out)
        M.add(key, dst)
        report[key] = sorted(add)
        log('  %s: +%d files (%.1f MB)' % (key, len(add), sum(len(v) for v in add.values()) / 2**20))
    return report

if __name__ == '__main__':
    import json, argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default='build/manifest.json')
    ap.add_argument('--gen', default='build/gen')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--report', default='build/mappak_report.json')
    a = ap.parse_args()
    class _M:
        def __init__(self, m): self.m = m
        def add(self, k, v): self.m[k] = v
    raw = json.load(open(a.manifest)); M = _M(raw.get('m', raw))
    rep = build_map_paks(M, a.gen, only=a.only)
    json.dump(rep, open(a.report, 'w'), indent=0)
    print('maps changed: %d, files added: %d' % (len(rep), sum(len(v) for v in rep.values())))
