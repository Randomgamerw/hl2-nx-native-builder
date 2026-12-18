#!/usr/bin/env python3
"""Repack a many-chunk VPK (x_dir.vpk + x_000..x_0NN.vpk) into a small tree-only _dir.vpk plus
a FEW large archives (each <= 1 GB).

Why: Source keeps every VPK chunk open; the PC HL2+episodes ship ~60 chunks (+10 dir files),
which exhausts the Portal NX build's open-file budget so late opens fail (pink/black error
textures).  Constraints found on the Portal NX engine:
  * data embedded in _dir.vpk hangs boot (the whole dir file is read into RAM)
  * archives past 2 GB hang (32-bit signed offsets), so keep each archive <= 1 GB

  vpkrepack.py <in_dir.vpk> <out_dir.vpk>
"""
import sys, os, struct

CHUNK_CAP = 1 << 30  # 1 GB per archive

def read_tree(path):
    d = open(path, 'rb').read()
    sig, ver, tree = struct.unpack_from('<III', d, 0)
    assert sig == 0x55aa1234
    hdr = 12 if ver == 1 else 28
    pos = hdr
    def cstr():
        nonlocal pos
        e = d.index(b'\0', pos); s = d[pos:e]; pos = e + 1; return s
    out = []
    while True:
        ext = cstr()
        if not ext: break
        while True:
            dr = cstr()
            if not dr: break
            while True:
                nm = cstr()
                if not nm: break
                crc, pre, arc, off, ln, term = struct.unpack_from('<IHHIIH', d, pos); pos += 18
                predata = d[pos:pos + pre]; pos += pre
                out.append((ext, dr, nm, crc, arc, off, ln, predata))
    return out, hdr + tree

def repack(src, dst, log=print, replace=None, only_new=False):
    """replace: {lowercase path: bytes}. Those entries point at an extra archive holding the new
    bytes; the original data stays in place, so the normal archives are byte-identical to a plain
    repack (keeps update NSPs small). only_new: write just the _dir.vpk and the replacement
    archive (for testing against an existing install whose normal archives are unchanged)."""
    import zlib
    replace = replace or {}
    ents, data_start = read_tree(src)
    def full(e):
        ext, dr, nm = (x.decode('latin-1') for x in e[:3])
        return ((dr.strip() + '/') if dr.strip() not in ('', ' ') else '') .lower() + nm.lower() + '.' + ext.lower()
    tree = {}
    for e in ents:
        tree.setdefault(e[0], {}).setdefault(e[1], []).append(e)
    # number of normal archives (same walk as the layout below); replacements go in the next one
    narc, c = 0, 0
    for dirs in tree.values():
        for files in dirs.values():
            for e in files:
                ln = e[6]
                if ln and c + ln > CHUNK_CAP and c > 0: narc += 1; c = 0
                if ln: c += ln
    rarc, rcur, rblobs, done = narc + 1, 0, [], set()
    tb = bytearray()
    layout = []          # (new_arc, src_arc, src_off, ln)
    arc, cur = 0, 0
    for ext, dirs in tree.items():
        tb += ext + b'\0'
        for dr, files in dirs.items():
            tb += dr + b'\0'
            for (_, _, nm, crc, sarc, off, ln, pre) in files:
                if ln and cur + ln > CHUNK_CAP and cur > 0:
                    arc += 1; cur = 0
                tb += nm + b'\0'
                fp = full((ext, dr, nm))
                if fp in replace:
                    nb = replace[fp]; done.add(fp)
                    tb += struct.pack('<IHHIIH', zlib.crc32(nb), 0, rarc, rcur, len(nb), 0xffff)
                    rblobs.append(nb); rcur += len(nb)
                else:
                    tb += struct.pack('<IHHIIH', crc, len(pre), arc, cur if ln else 0, ln, 0xffff)
                    tb += pre
                if ln:
                    layout.append((arc, sarc, off, ln)); cur += ln
            tb += b'\0'
        tb += b'\0'
    tb += b'\0'
    os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
    # remove stale archives from earlier layouts
    base = dst.replace('_dir.vpk', '')
    for i in range(1000):
        p = '%s_%03d.vpk' % (base, i)
        if os.path.exists(p) and not only_new: os.remove(p)
    if only_new: layout = []
    handles = {}
    def src_file(sarc):
        key = src if sarc == 0x7fff else src.replace('_dir.vpk', '_%03d.vpk' % sarc)
        if key not in handles: handles[key] = open(key, 'rb')
        return handles[key], (data_start if sarc == 0x7fff else 0)
    outs = {}
    for narc, sarc, off, ln in layout:
        if narc not in outs: outs[narc] = open('%s_%03d.vpk' % (base, narc), 'wb')
        f, b0 = src_file(sarc); f.seek(b0 + off)
        left = ln
        while left:
            b = f.read(min(left, 16 << 20)); outs[narc].write(b); left -= len(b)
    for f in list(handles.values()) + list(outs.values()): f.close()
    assert done == set(replace), sorted(set(replace) - done)[:5]
    if rblobs:
        assert arc + 1 == rarc and rcur <= CHUNK_CAP, (arc, rarc, rcur)
        with open('%s_%03d.vpk' % (base, rarc), 'wb') as o:
            for b in rblobs: o.write(b)
    with open(dst, 'wb') as o:
        o.write(struct.pack('<III', 0x55aa1234, 1, len(tb)))
        o.write(tb)
    n = arc + 1 + (1 if rblobs else 0)
    log('%s -> %s (%d entries, %d replaced, %d archive(s))' % (os.path.basename(src), dst, len(ents), len(replace), n))
    return n

if __name__ == '__main__':
    repack(sys.argv[1], sys.argv[2])
