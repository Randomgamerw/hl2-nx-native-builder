#!/usr/bin/env python3
"""Inspect PC Source mods (loose folders or VPKs) for NX readiness: model/vvd/vtx versions,
external .ani anim blocks, texture formats/sizes, material shaders. Reads files as data only.
  modinspect.py <mods dir> [--json out.json]
"""
import os, sys, struct, re, json, collections
sys.path.insert(0, os.path.dirname(__file__))
import vpk as VPK

VTF_FMT = {0:'RGBA8888',2:'RGB888',3:'BGR888',4:'RGB565',5:'I8',6:'IA88',8:'A8',12:'BGRA8888',13:'DXT1',14:'DXT3',15:'DXT5',
           16:'BGRX8888',17:'BGR565',20:'DXT1_ONEBITALPHA',21:'UVWQ8888',22:'UV88',24:'RGBA16161616F',25:'RGBA16161616',26:'UVLX8888'}

def mdl_info(b):
    if b[:4] != b'IDST': return {'bad': b[:4].hex()}
    ver = struct.unpack_from('<i', b, 4)[0]
    numseq = struct.unpack_from('<i', b, 0xBC)[0]
    ntex, itex = struct.unpack_from('<ii', b, 0xCC)
    ncd, icd = struct.unpack_from('<ii', b, 0xD4)
    def cs(o):
        e = b.index(b'\0', o); return b[o:e].decode('latin-1')
    tex = []
    for i in range(min(ntex, 64)):
        o = itex + i * 64; tex.append(cs(o + struct.unpack_from('<i', b, o)[0]))
    cds = [cs(struct.unpack_from('<i', b, icd + i * 4)[0]) for i in range(min(ncd, 16))]
    ani = None
    if len(b) > 0x164 and struct.unpack_from('<i', b, 0x160)[0]:
        ani = cs(struct.unpack_from('<i', b, 0x15C)[0])
    ninc = struct.unpack_from('<i', b, 0x150)[0]
    return {'ver': ver, 'seq': numseq, 'tex': tex, 'cd': cds, 'ani': ani, 'includemodels': ninc, 'name': cs(12)}

def vtf_info(b):
    if b[:4] != b'VTF\0': return {'bad': True}
    vmaj, vmin, hdr = struct.unpack_from('<III', b, 4)
    w, h, flags, frames = struct.unpack_from('<HHIH', b, 16)
    fmt = struct.unpack_from('<i', b, 52)[0]
    mips = b[56]
    return {'ver': '%d.%d' % (vmaj, vmin), 'w': w, 'h': h, 'fmt': VTF_FMT.get(fmt, fmt), 'mips': mips, 'frames': frames}

def walk(root):
    """yield (relpath, getbytes, size)"""
    for dp, _, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            if fn.lower().endswith('_dir.vpk'):
                ents, _, end = VPK.read_dir(p)
                for e in ents:
                    yield ('[%s] %s' % (fn, e[0]), (lambda e=e, p=p, end=end: VPK.file_data(p, e, end)), None)
            elif fn.lower().endswith('.vpk') and re.search(r'_\d{3}\.vpk$', fn.lower()):
                continue
            else:
                yield (os.path.relpath(p, root).replace(chr(92), '/'), (lambda p=p: open(p, 'rb').read()), os.path.getsize(p))

def main():
    root = sys.argv[1]
    mods = sorted(os.listdir(root))
    report = {}
    for m in mods:
        mp = os.path.join(root, m)
        r = report[m] = {'mdl': {}, 'vtf': {}, 'vmt': {}, 'other': collections.Counter(), 'bytes': 0}
        it = walk(mp) if os.path.isdir(mp) else (walk(root) if m.lower().endswith('_dir.vpk') else [])
        if os.path.isfile(mp) and not m.lower().endswith('_dir.vpk'): continue
        if os.path.isfile(mp):
            ents, _, end = VPK.read_dir(mp)
            it = [(e[0], (lambda e=e: VPK.file_data(mp, e, end)), None) for e in ents]
        for rel, get, sz in it:
            low = rel.lower()
            ext = os.path.splitext(low)[1]
            if ext == '.mdl': r['mdl'][rel] = mdl_info(get())
            elif ext == '.vtf':
                b = get(); i = vtf_info(b[:80]); i['size'] = len(b); r['vtf'][rel] = i; r['bytes'] += len(b)
            elif ext == '.vmt':
                t = get().decode('latin-1', 'replace')
                sh = re.match(r'\s*"?([\w\-]+)"?', re.sub(r'//[^\n]*', '', t))
                params = sorted(set(k.lower() for k in re.findall(r'"?(\$[\w]+)"?', t)))
                r['vmt'][rel] = {'shader': sh.group(1) if sh else '?', 'params': params}
            else:
                r['other'][ext] += 1
    if '--json' in sys.argv:
        json.dump(report, open(sys.argv[sys.argv.index('--json') + 1], 'w'), indent=1, default=str)
    for m, r in report.items():
        if not (r['mdl'] or r['vtf'] or r['vmt']): continue
        print('==', m)
        vers = collections.Counter(v.get('ver') for v in r['mdl'].values())
        print('  models: %d  versions %s  with .ani: %d  includemodels>0: %d' % (len(r['mdl']), dict(vers),
              sum(1 for v in r['mdl'].values() if v.get('ani')), sum(1 for v in r['mdl'].values() if v.get('includemodels'))))
        tv = collections.Counter(v.get('ver') for v in r['vtf'].values())
        tf = collections.Counter(v.get('fmt') for v in r['vtf'].values())
        big = sorted(r['vtf'].items(), key=lambda kv: -kv[1].get('size', 0))[:3]
        res = collections.Counter('%dx%d' % (v.get('w', 0), v.get('h', 0)) for v in r['vtf'].values())
        print('  textures: %d  %.0f MB  vtf versions %s  formats %s' % (len(r['vtf']), r['bytes'] / 2**20, dict(tv), dict(tf)))
        print('  resolutions', dict(res.most_common(6)))
        sh = collections.Counter(v['shader'].lower() for v in r['vmt'].values())
        print('  materials: %d shaders %s' % (len(r['vmt']), dict(sh)))
        allp = collections.Counter(p for v in r['vmt'].values() for p in v['params'])
        print('  params', dict(allp.most_common(25)))
        if r['other']: print('  other', dict(r['other']))

if __name__ == '__main__':
    main()
