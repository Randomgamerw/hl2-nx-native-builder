#!/usr/bin/env python3
"""HL2 MMod 1.3 -> Half-Life 2 NX content mod (sd:/hl2nx/custom/hl2mmod/).

  mmodnx.py <extracted "PUT THESE INTO SOURCEMODS DIRECTORY" folder> <out dir> [--max 1024]

MMod's gameplay lives in its PC client/server DLLs, which can't run on the Switch. This keeps the
content that the stock HL2 code uses by file name: weapon/NPC models + animations, materials,
sounds, weapon scripts and weapon/physics sound scripts. Left out on purpose: DLLs, PC shaders
and shader-editor content, menus/HUD/fonts (resource/, hudlayout, hudanimations: would replace
the port's console UI), cfgs, particles (only MMod's own code names its effects), materials
using shaders the NX engine doesn't have, and scripts for weapons HL2 doesn't have.
Weapon scripts keep MMod's values but take the TextureData block (HUD icons + crosshair) from the
stock script, since MMod's "HL2MModCrosshairs" font comes from its replaced clientscheme.
Output then goes through modnx.convert (mdl v49->48, .ani embedded, textures capped, lowercase).
"""
import os, sys, re, shutil, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vpk as V, modnx, hostpaths

HL2_SCRIPTS = os.path.join(hostpaths.default_hl2() or '', 'hl2', 'scripts')   # stock weapon scripts (loose)
NX_SHADERS = {'unlitgeneric', 'vertexlitgeneric', 'spritecard', 'sprite', 'refract', 'decalmodulate',
              'unlittwotexture', 'lightmappedgeneric', 'patch', 'water', 'eyerefract', 'eyes', 'teeth',
              'wireframe', 'modulate', 'worldvertextransition', 'cable', 'splinerope'}
SOUND_SCRIPTS = {'scripts/game_sounds_weapons.txt', 'scripts/game_sounds_physics.txt'}
EXTRA_WEAPONS = {'scripts/weapon_ar3.txt': 'scripts/weapon_ar2.txt'}   # MMod weapon -> stock script for TextureData
# Console "+" weapon HUD slots (bucket_360, bucket_position_360): one weapon per slot+position, or the
# HUD lookup only ever finds the first. MMod's AR3 took the RPG's (3,1); the stunstick had none (its PC
# slot 0,2 is the crossbow's). AR3 joins the rifles on the right arm, the stunstick the melee on the bottom.
BUCKET_360 = {'scripts/weapon_ar3.txt': (1, 3), 'scripts/weapon_stunstick.txt': (2, 2)}


def set_bucket360(t, slot, pos):
    """Set or add bucket_360 / bucket_position_360 next to the PC bucket_position line."""
    for key, val in (('bucket_360', slot), ('bucket_position_360', pos)):
        t2 = re.sub(r'("%s"\s*)"-?\d+"' % key, r'\g<1>"%d"' % val, t)
        if t2 == t:
            m = re.search(r'\n([ \t]*)"bucket_position"[^\n]*', t)
            assert m, 'no bucket_position'
            t2 = t[:m.end()] + '\n%s"%s"\t"%d"' % (m.group(1), key, val) + t[m.end():]
        t = t2
    return t
MMOD_SOUND_SCRIPTS = ('scripts/game_sounds_weapons_hl2mmod.txt', 'scripts/game_sounds_misc_hl2mmod.txt')


def vpk_files(p):
    ents, _, end = V.read_dir(p)
    return {e[0].lower(): (lambda e=e: V.file_data(p, e, end)) for e in ents}


def shader_of(vmt):
    m = re.match(rb'\s*(?://[^\n]*\n\s*)*"?([A-Za-z0-9_]+)', vmt.lstrip(b'\xef\xbb\xbf'))
    return m.group(1).decode().lower() if m else '?'


def block(txt, name):
    """(start, end) of a top-level-ish `name { ... }` block in a KeyValues text."""
    m = re.search(r'(?im)^\s*"?%s"?\s*\{' % name, txt)
    if not m: return None
    i, depth = txt.index('{', m.start()), 0
    for j in range(i, len(txt)):
        if txt[j] == '{': depth += 1
        elif txt[j] == '}':
            depth -= 1
            if depth == 0: return m.start(), j + 1


def find_root(path):
    """folder that holds HL2MMod/VPKs/Art_dir.vpk (the sourcemods folder), or None"""
    for dp, dns, _ in os.walk(path):
        if os.path.exists(os.path.join(dp, 'HL2MMod', 'VPKs', 'Art_dir.vpk')): return dp
        if dp[len(path):].count(os.sep) + dp[len(path):].count('/') >= 4: dns[:] = []
    return None


def main():
    src, out = sys.argv[1], sys.argv[2]
    maxdim = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 1024
    print({k: v for k, v in build(src, os.path.join(out, 'hl2mmod'), maxdim).items() if k not in ('skipped_files', 'notes')})


def build(src, dst, maxdim=1024):
    """MMod sourcemods folder -> converted mod folder `dst`; returns the report dict"""
    base = os.path.join(src, 'HL2MMod', 'VPKs')
    files = {}
    for v in ('Misc_dir.vpk', 'Audio_dir.vpk', 'Art_dir.vpk'):
        files.update(vpk_files(os.path.join(base, v)))
    stock = {'scripts/' + f.lower(): (lambda f=f: open(os.path.join(HL2_SCRIPTS, f), 'rb').read())
             for f in os.listdir(HL2_SCRIPTS) if f.lower().startswith('weapon_')}
    keep, skipped = {}, {}
    stock_w = stock_world_models()
    for rel, get in files.items():
        top = rel.split('/')[0]
        why = None
        if is_stock_world_model(rel, stock_w): why = 'world model kept vanilla'
        elif top in ('models', 'sound'): pass
        elif top == 'materials':
            if rel.startswith(('materials/shadereditor/', 'materials/vgui/', 'materials/logo/', 'materials/console/')):
                why = 'menu/HUD/shader-editor material'
            elif rel.endswith('.vmt'):
                sh = shader_of(get())
                if sh not in NX_SHADERS and sh != '?': why = 'shader %s not on NX' % sh
                elif sh == 'subrect': why = 'subrect decal'
        elif rel in SOUND_SCRIPTS: pass
        elif re.match(r'scripts/weapon_[a-z0-9_]+\.txt$', rel) and rel != 'scripts/weapon_manifest.txt':
            if rel not in stock and rel not in EXTRA_WEAPONS: why = 'weapon not in HL2'
        else: why = 'menus/HUD/cfg/particles/PC-only'
        if why: skipped[rel] = why
        else: keep[rel] = get
    # materials whose vmt was dropped: drop the matching vtfs only if nothing else references them (keep simple: keep)
    tmp = tempfile.mkdtemp(prefix='mmodnx_')
    try:
        fixed = 0
        for rel, get in keep.items():
            data = get()
            data = plain_text(rel, data)
            if rel == 'scripts/game_sounds_weapons.txt':
                # MMod's own sound scripts (weapon Draw/AR3/Gauss/iron-sight sounds) are listed in
                # its game_sounds_manifest, which this game doesn't use: append them here.
                for extra in MMOD_SOUND_SCRIPTS:
                    if extra in files: data = data + b'\n' + files[extra]()
                # mounted gun (func_tank) was silent: its MMod waves are new files used as "^"
                # (distance-stereo) sounds; play them as plain sounds
                data = data.replace(b'"^weapons/ar3/npc_ar3', b'"weapons/ar3/npc_ar3')
            if rel.startswith('scripts/weapon_'):
                t, s = data.decode('latin-1'), stock[EXTRA_WEAPONS.get(rel, rel)]().decode('latin-1')
                a, b = block(t, 'TextureData'), block(s, 'TextureData')
                if a and b: t = t[:a[0]] + s[b[0]:b[1]] + t[a[1]:]; fixed += 1
                if rel == 'scripts/weapon_ar3.txt':     # MMod ammo name -> the "ar3" type server_newweapons adds
                    t = re.sub(r'("primary_ammo"\s*)"[^"]*"', r'\1"ar3"', t)
                if rel in BUCKET_360:
                    t = set_bucket360(t, *BUCKET_360[rel])
                data = t.encode('latin-1')
            p = os.path.join(tmp, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').write(data)
        # MMod's v_shotgun.mdl uses an "HEV_hands" material it never ships (broken arm texture):
        # give it the HEV sleeve material the other view models use (v_hand/MKV_D)
        hev = 'materials/models/weapons/v_hand/hev_hands.vmt'
        if hev not in keep and 'materials/models/weapons/v_hand/mkv_d.vmt' in keep:
            p = os.path.join(tmp, hev); os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').write(keep['materials/models/weapons/v_hand/mkv_d.vmt']())
        rep = {'kept': len(keep), 'skipped': len(skipped), 'weapon_scripts_fixed': fixed}
        if os.path.exists(dst): shutil.rmtree(dst)
        modnx.convert(tmp, dst, maxdim, rep)
        cnt = {}
        for w in skipped.values(): cnt[w.split(' not')[0] if w.startswith('shader') else w] = cnt.get(w, 0) + 1
        rep['skip_reasons'] = cnt
        rep['skipped_files'] = sorted(skipped.items())
        json.dump(rep, open(dst + '_report.json', 'w'), indent=1)
        return rep
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()


# --- MMod as a normal SD mod ----------------------------------------------------------------------
#   <root>/hl2nx/custom/hl2mmod/   converted MMod content (this module's build()) with any overlay
#   folders (e.g. a converted Project HL2) copied over it, so their files win. Drop the folder in
#   or take it out of hl2nx/custom to turn MMod on/off. The game's MMod code (iron sights, AR3,
#   mounted-gun pickup, stunstick pickup) is in the regular update and only acts while
#   scripts/weapon_ar3.txt (shipped only by this folder) exists. Saves use the normal save path.
HERE = os.path.dirname(os.path.abspath(__file__))


def plain_text(rel, data):
    """MMod ships some text files as UTF-16 (scripts/weapon_357.txt). The engine's KeyValues reader
    only takes 8-bit text: the weapon script failed to load, so in MMod mode the revolver vanished
    from saves. Convert UTF-16 (and drop a UTF-8 BOM) for text files."""
    if not rel.lower().endswith(('.txt', '.vmt', '.res', '.cfg', '.vdf', '.lst')): return data
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'): return data.decode('utf-16').encode('utf-8')
    if data[:3] == b'\xef\xbb\xbf': return data[3:]
    return data


def stock_world_models():
    """names of HL2's own weapon world models (models/weapons/w_*), from the PC install's hl2_misc VPK"""
    p = os.path.join(hostpaths.default_hl2() or '', 'hl2', 'hl2_misc_dir.vpk')
    if not os.path.exists(p): return set()
    return {e[0].rsplit('.', 1)[0].split('.')[0] for e in V.read_dir(p)[0] if e[0].startswith('models/weapons/w_')}


def is_stock_world_model(rel, stock_w):
    """Weapon world models (what lies on the ground / NPCs hold) stay HL2's own, with MMod on or off:
    MMod's replacements are skipped when HL2 has a model of that name. MMod-only ones (AR3) are kept."""
    rel = rel.replace('\\', '/').lower()
    return rel.startswith('models/weapons/w_') and rel.rsplit('.', 1)[0].split('.')[0] in stock_w


def overlay(src, dst):
    """copy folder src over dst (lowercase relative paths, like modnx output)"""
    n = 0
    stock_w = stock_world_models()
    for dp, _, fns in os.walk(src):
        rel = os.path.relpath(dp, src).lower()
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in fns:
            if is_stock_world_model(os.path.join(rel, f.lower()), stock_w): continue
            shutil.copyfile(os.path.join(dp, f), os.path.join(dst, rel, f.lower())); n += 1
    return n


def install(src, root, maxdim=1024, overlays=(), log=print):
    """Convert MMod from `src` into <root>/hl2nx/custom/hl2mmod (an SD card root or any folder)."""
    dst = os.path.join(root, 'hl2nx', 'custom', 'hl2mmod')
    rep = build(src, dst, maxdim)
    for o in overlays: rep['overlay_' + os.path.basename(o)] = overlay(o, dst)
    return rep
