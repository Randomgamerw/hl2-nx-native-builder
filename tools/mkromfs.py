#!/usr/bin/env python3
"""Build a Switch RomFS image (Nintendo layout) from a directory.

  mkromfs.py <indir> <out.romfs> [--lower]

--lower lowercases every path (the Portal NX launcher lowercases all paths before opening).
Multiple input dirs can be layered: mkromfs.py a;b;c out  (later dirs override earlier ones).
"""
import os, sys, struct

def path_hash(parent, name):
    h = parent ^ 123456789
    for c in name:
        h = ((h >> 5) | (h << 27)) & 0xFFFFFFFF
        h ^= c
    return h

def bucket_count(n):
    if n < 3: return 3
    if n < 19: return n | 1
    while any(n % p == 0 for p in (2, 3, 5, 7, 11, 13, 17)): n += 1
    return n

EMPTY = 0xFFFFFFFF

class Dir:
    def __init__(self, name, parent):
        self.name, self.parent = name, parent
        self.dirs, self.files = {}, {}
        self.off = 0

def build_tree(roots, lower):
    root = Dir(b'', None)
    for r in roots:
        for dp, dns, fns in os.walk(r):
            rel = os.path.relpath(dp, r)
            parts = [] if rel == '.' else rel.replace('\\', '/').split('/')
            d = root
            for p in parts:
                k = (p.lower() if lower else p).encode()
                d = d.dirs.setdefault(k, Dir(k, d))
            for fn in fns:
                k = (fn.lower() if lower else fn).encode()
                d.files[k] = os.path.join(dp, fn)
            if lower:
                for dn in dns:
                    k = dn.lower().encode()
                    d.dirs.setdefault(k, Dir(k, d))
    return root

def tree_from_manifest(manifest):
    root = Dir(b'', None)
    for dst, src in manifest.items():
        parts = dst.split('/')
        d = root
        for p in parts[:-1]:
            k = p.encode()
            d = d.dirs.setdefault(k, Dir(k, d))
        d.files[parts[-1].encode()] = src
    return root

def build_manifest(manifest, out, log=print):
    """manifest: {romfs_path: source_file}"""
    return build(None, out, log=log, root=tree_from_manifest(manifest))

def build(roots, out, lower=False, log=print, root=None):
    if root is None:
        root = build_tree(roots, lower)
    # assign dir offsets (BFS order like Nintendo)
    dirs = []; q = [root]
    while q:
        d = q.pop(0); dirs.append(d)
        for k in sorted(d.dirs): q.append(d.dirs[k])
    off = 0
    for d in dirs:
        d.off = off; off += 0x18 + ((len(d.name) + 3) & ~3)
    dmeta_size = off
    # files
    files = []  # (dir, name, path)
    for d in dirs:
        for k in sorted(d.files): files.append((d, k, d.files[k]))
    foff = 0; data_off = 0
    finfo = []
    for d, k, p in files:
        sz = os.path.getsize(p)
        data_off = (data_off + 0xF) & ~0xF
        finfo.append([d, k, p, foff, data_off, sz])
        foff += 0x20 + ((len(k) + 3) & ~3)
        data_off += sz
    fmeta_size = foff
    data_size = data_off
    # dir meta
    dmeta = bytearray(dmeta_size)
    dbuckets = [EMPTY] * bucket_count(len(dirs))
    first_file = {}
    for i, (d, k, p, fo, do, sz) in enumerate(finfo):
        first_file.setdefault(id(d), fo)
    for d in dirs:
        parent = d.parent.off if d.parent else 0
        sibs = sorted(d.parent.dirs) if d.parent else []
        sib = EMPTY
        if d.parent:
            idx = sibs.index(d.name)
            if idx + 1 < len(sibs): sib = d.parent.dirs[sibs[idx + 1]].off
        child = d.dirs[sorted(d.dirs)[0]].off if d.dirs else EMPTY
        cfile = first_file.get(id(d), EMPTY)
        h = path_hash(parent, d.name) % len(dbuckets)
        nxt = dbuckets[h]; dbuckets[h] = d.off
        struct.pack_into('<IIIIII', dmeta, d.off, parent, sib, child, cfile, nxt, len(d.name))
        dmeta[d.off + 0x18:d.off + 0x18 + len(d.name)] = d.name
    # file meta
    fmeta = bytearray(fmeta_size)
    fbuckets = [EMPTY] * bucket_count(len(files))
    for i, (d, k, p, fo, do, sz) in enumerate(finfo):
        sib = finfo[i + 1][3] if i + 1 < len(finfo) and finfo[i + 1][0] is d else EMPTY
        h = path_hash(d.off, k) % len(fbuckets)
        nxt = fbuckets[h]; fbuckets[h] = fo
        struct.pack_into('<IIQQII', fmeta, fo, d.off, sib, do, sz, nxt, len(k))
        fmeta[fo + 0x20:fo + 0x20 + len(k)] = k
    dhash = struct.pack('<%dI' % len(dbuckets), *dbuckets)
    fhash = struct.pack('<%dI' % len(fbuckets), *fbuckets)
    DATA = 0x200
    meta_start = (DATA + data_size + 3) & ~3
    o_dh = meta_start; o_dm = o_dh + len(dhash); o_fh = o_dm + len(dmeta); o_fm = o_fh + len(fhash)
    hdr = struct.pack('<10Q', 0x50, o_dh, len(dhash), o_dm, len(dmeta), o_fh, len(fhash), o_fm, len(fmeta), DATA)
    with open(out, 'wb') as o:
        o.write(hdr.ljust(DATA, b'\0'))
        pos = 0; n = 0
        for d, k, p, fo, do, sz in finfo:
            if do > pos: o.write(b'\0' * (do - pos)); pos = do
            with open(p, 'rb') as f:
                while True:
                    b = f.read(32 << 20)
                    if not b: break
                    o.write(b); pos += len(b)
            n += 1
            if n % 5000 == 0: log('  %d/%d files' % (n, len(finfo)))
        o.write(b'\0' * (meta_start - DATA - pos))
        o.write(dhash); o.write(dmeta); o.write(fhash); o.write(fmeta)
    log('romfs: %d dirs, %d files, %.2f GB' % (len(dirs), len(files), (o_fm + len(fmeta)) / 2**30))

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    build(args[0].split(';'), args[1], lower='--lower' in sys.argv)
