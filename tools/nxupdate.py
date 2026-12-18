#!/usr/bin/env python3
"""Build an UPDATE (patch) NSP for an application NSP made by nxpack.py.

The update's program NCA carries a full exefs plus a BKTR "patch romfs": a virtual romfs that is the
base romfs with some files replaced/added. Unchanged data is mapped back to the base NCA through an
IndirectStorage relocation table, so the update only contains the changed files, the new romfs tables
and the new IVFC hash levels.

  nxupdate.py --base BASE.nsp --changes DIR --exefs DIR --logo DIR --control DIR --out UPDATE.nsp
              [--version 65536]

DIR given to --changes is laid out like the romfs (e.g. nro/server.nro, .nrr/launcher_main.nrr).
Paths are lowercased (the NX launcher lowercases every path).

Layout of the virtual section (= the IVFC section the game sees):
  [IVFC levels 1-5 (new)] [romfs block 0 (new header)] [base romfs blocks 1..k] [tail: new data + tables]
Only the first, second and last part live in the update; the middle maps to the base NCA.
"""
import sys as _s, os as _o; _s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
import hostpaths
import os, sys, struct, hashlib, argparse, mmap
sys.path.insert(0, os.path.dirname(__file__))
import nxextract as X
import nxpack as P
from mkromfs import path_hash, bucket_count, EMPTY

BS = 0x4000            # IVFC block size (level 6 = romfs data)
NODE = 0x4000          # BucketTree node size

def align(x, a): return (x + a - 1) & ~(a - 1)

# ------------------------------------------------------------------ base NSP access
class Base:
    def __init__(self, path, keys):
        self.f = open(path, 'rb')
        def read(o, n): self.f.seek(o); return self.f.read(n)
        self.files = X.parse_pfs0(read)
        for name, off, size in self.files:
            if name.endswith('.cnmt.nca'): continue
            nca = X.NCA(self.f, off, size, keys, {})
            if nca.content_type == 0:
                self.nca = nca
        self.sec = [s for s in self.nca.sections if s['idx'] == 1][0]
        d = self.sec['fsh'][0x8:0x100]
        assert d[:4] == b'IVFC' and struct.unpack_from('<I', d, 0xC)[0] == 7
        self.levels = [struct.unpack_from('<QQI', d, 0x10 + i * 0x18) for i in range(6)]
        assert all(l[2] == 14 for l in self.levels)
        self.l6off, self.romfs_len = self.levels[5][:2]
        self.program_id = self.nca.program_id
        self.keygen_byte = max(self.nca.hdr[0x206], self.nca.hdr[0x220])
        self.sdk = struct.unpack_from('<I', self.nca.hdr, 0x21C)[0]
    def sec_read(self, off, size):          # decrypted base romfs SECTION bytes
        return self.nca.read_sec(self.sec, off, size)
    def romfs_read(self, off, size):
        return self.sec_read(self.l6off + off, size)
    def l6_hashes(self):
        off, size, _ = self.levels[4]
        return self.sec_read(off, size)

# ------------------------------------------------------------------ romfs tables
class Dir:
    def __init__(self, name, parent):
        self.name, self.parent, self.dirs, self.files, self.off = name, parent, {}, {}, 0

def read_base_tree(base):
    h = base.romfs_read(0, 0x50)
    (hs, dho, dhs, dmo, dms, fho, fhs, fmo, fms, fdo) = struct.unpack('<10Q', h)
    assert hs == 0x50 and fdo == 0x200
    dmeta = base.romfs_read(dmo, dms); fmeta = base.romfs_read(fmo, fms)
    root = Dir(b'', None)
    def walk_files(foff, d):
        while foff != EMPTY:
            parent, sib, doff, dsz, hnext, nlen = struct.unpack_from('<IIQQII', fmeta, foff)
            d.files[bytes(fmeta[foff + 0x20:foff + 0x20 + nlen])] = ('base', doff, dsz)
            foff = sib
    def walk_dir(doff, parent):
        while doff != EMPTY:
            _, sib, child, cfile, _, nlen = struct.unpack_from('<IIIIII', dmeta, doff)
            name = bytes(dmeta[doff + 0x18:doff + 0x18 + nlen])
            d = parent.dirs.setdefault(name, Dir(name, parent))
            walk_files(cfile, d); walk_dir(child, d)
            doff = sib
    _, _, child, cfile, _, _ = struct.unpack_from('<IIIIII', dmeta, 0)
    walk_files(cfile, root); walk_dir(child, root)
    return root

def build_tables(root, data_end):
    """Romfs header + tables (mkromfs layout) for a tree whose files already carry data offsets.
    Returns (header bytes (0x50), tables bytes, tables offset in romfs)."""
    dirs = []; q = [root]
    while q:
        d = q.pop(0); dirs.append(d)
        for k in sorted(d.dirs): q.append(d.dirs[k])
    off = 0
    for d in dirs:
        d.off = off; off += 0x18 + ((len(d.name) + 3) & ~3)
    dmeta_size = off
    files = []
    for d in dirs:
        for k in sorted(d.files): files.append((d, k, d.files[k]))
    finfo = []; foff = 0
    for d, k, (_, doff, sz) in files:
        finfo.append((d, k, foff, doff, sz)); foff += 0x20 + ((len(k) + 3) & ~3)
    dmeta = bytearray(dmeta_size); dbuckets = [EMPTY] * bucket_count(len(dirs))
    first_file = {}
    for d, k, fo, do, sz in finfo: first_file.setdefault(id(d), fo)
    for d in dirs:
        parent = d.parent.off if d.parent else 0
        sib = EMPTY
        if d.parent:
            sibs = sorted(d.parent.dirs); i = sibs.index(d.name)
            if i + 1 < len(sibs): sib = d.parent.dirs[sibs[i + 1]].off
        child = d.dirs[sorted(d.dirs)[0]].off if d.dirs else EMPTY
        h = path_hash(parent, d.name) % len(dbuckets)
        nxt = dbuckets[h]; dbuckets[h] = d.off
        struct.pack_into('<IIIIII', dmeta, d.off, parent, sib, child, first_file.get(id(d), EMPTY), nxt, len(d.name))
        dmeta[d.off + 0x18:d.off + 0x18 + len(d.name)] = d.name
    fmeta = bytearray(foff); fbuckets = [EMPTY] * bucket_count(len(finfo))
    for i, (d, k, fo, do, sz) in enumerate(finfo):
        sib = finfo[i + 1][2] if i + 1 < len(finfo) and finfo[i + 1][0] is d else EMPTY
        h = path_hash(d.off, k) % len(fbuckets)
        nxt = fbuckets[h]; fbuckets[h] = fo
        struct.pack_into('<IIQQII', fmeta, fo, d.off, sib, do, sz, nxt, len(k))
        fmeta[fo + 0x20:fo + 0x20 + len(k)] = k
    dhash = struct.pack('<%dI' % len(dbuckets), *dbuckets)
    fhash = struct.pack('<%dI' % len(fbuckets), *fbuckets)
    ms = align(data_end, 0x10)
    o_dh = ms; o_dm = o_dh + len(dhash); o_fh = o_dm + len(dmeta); o_fm = o_fh + len(fhash)
    hdr = struct.pack('<10Q', 0x50, o_dh, len(dhash), o_dm, len(dmeta), o_fh, len(fhash), o_fm, len(fmeta), 0x200)
    return hdr, dhash + bytes(dmeta) + fhash + bytes(fmeta), ms, len(finfo)

# ------------------------------------------------------------------ bucket trees
def bucket_tree(entries, entry_size, end_offset, pack):
    """BucketTree without L2 nodes: L1 node (begin offset of each entry set) + entry sets."""
    per_set = (NODE - 0x10) // entry_size
    sets = [entries[i:i + per_set] for i in range(0, len(entries), per_set)]
    assert len(sets) <= (NODE - 0x10) // 8, 'too many entry sets (L2 nodes not implemented)'
    l1 = bytearray(NODE)
    struct.pack_into('<iiq', l1, 0, 0, len(sets), end_offset)
    out = bytearray()
    for si, es_entries in enumerate(sets):
        struct.pack_into('<q', l1, 0x10 + si * 8, es_entries[0][0])
        es = bytearray(NODE)
        end = sets[si + 1][0][0] if si + 1 < len(sets) else end_offset
        struct.pack_into('<iiq', es, 0, si, len(es_entries), end)
        for i, e in enumerate(es_entries):
            es[0x10 + i * entry_size:0x10 + (i + 1) * entry_size] = pack(e)
        out += es
    return bytes(l1 + out)

# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True)
    ap.add_argument('--changes', required=True)
    ap.add_argument('--exefs', required=True)
    ap.add_argument('--logo')
    ap.add_argument('--control', required=True)
    ap.add_argument('--template-cnmt', required=True, help="the base application's cnmt (for header fields)")
    ap.add_argument('--out', required=True)
    ap.add_argument('--version', type=int, default=1 << 16)
    ap.add_argument('--delete', help='text file: base romfs paths (one per line) to drop from the tree')
    ap.add_argument('--keys', default=hostpaths.default_keys())
    a = ap.parse_args()
    keys = X.load_keys(a.keys)
    base = Base(a.base, keys)
    tid = base.program_id
    print('base: tid %016x, romfs %d bytes at section +%#x' % (tid, base.romfs_len, base.l6off))

    # --- new romfs tree: base files keep their data offsets, changed/new files go to the tail
    root = read_base_tree(base)
    N0 = base.romfs_len
    T0 = (N0 // BS) * BS                 # first romfs offset served from the update (block aligned)
    tail_start = align(N0, BS)           # new file data starts here (romfs offset)
    changes = []
    for dp, _, fns in os.walk(a.changes):
        for fn in fns:
            rel = os.path.relpath(os.path.join(dp, fn), a.changes).replace('\\', '/').lower()
            changes.append((rel, os.path.join(dp, fn)))
    changes.sort()
    if a.delete:
        nd = 0
        for line in open(a.delete):
            rel = line.strip().replace('\\', '/').lower()
            if not rel: continue
            parts = rel.encode().split(b'/'); d = root
            for q in parts[:-1]: d = d.dirs.get(q) if d else None
            if d and d.files.pop(parts[-1], None) is not None: nd += 1
        print('deleted from tree: %d files' % nd)
    pos = tail_start
    newdata = []
    for rel, src in changes:
        parts = rel.encode().split(b'/')
        d = root
        for p in parts[:-1]: d = d.dirs.setdefault(p, Dir(p, d))
        old = d.files.get(parts[-1])
        sz = os.path.getsize(src)
        pos = align(pos, 0x10)
        d.files[parts[-1]] = ('new', pos - 0x200, sz)
        newdata.append((pos, src, sz, old))
        print('  %s %s (%d bytes)' % ('replace' if old else 'add    ', rel, sz))
        pos += sz
    hdr, tables, tables_off, nfiles = build_tables(root, pos)
    N = tables_off + len(tables)
    print('new romfs: %d files, %d bytes (+%d)' % (nfiles, N, N - N0))

    # tail = romfs[T0:N] ; block0 = romfs[0:BS]
    # Big updates (map paks: GBs of changed files) don't fit in RAM: the tail and the patch section
    # live in temp files next to the output, memory-mapped / streamed.
    tmp = a.out + '.parts'; os.makedirs(tmp, exist_ok=True)
    TL = N - T0
    tail_path = os.path.join(tmp, 'tail.bin')
    with open(tail_path, 'wb') as f: f.truncate(TL)
    tail_f = open(tail_path, 'r+b'); tail = mmap.mmap(tail_f.fileno(), TL)
    tail[0:N0 - T0] = base.romfs_read(T0, N0 - T0)
    reuse = []                           # (new romfs offset, length, base romfs offset)
    for p0, src, sz, old in newdata:
        data = open(src, 'rb').read()
        tail[p0 - T0:p0 - T0 + sz] = data
        if old and old[0] == 'base':
            # Reuse every 1 MB chunk identical to the base copy at the same offset (not just the
            # common prefix: a map with a rewritten pak differs in its lump table near the start,
            # but the GBs of lump data after it are unchanged).
            bo = 0x200 + old[1]; n = min(sz, old[2]); step = 1 << 20
            run = None
            for c0 in range(0, n, step):
                c = min(step, n - c0)
                same = base.romfs_read(bo + c0, c) == data[c0:c0 + c]
                if same and c == step:
                    run = c0 if run is None else run
                    continue
                if run is not None and c0 - run >= 0x10000:
                    reuse.append((p0 + run, c0 - run, bo + run))
                run = None
            if run is not None:
                end = (n // step) * step
                if end - run >= 0x10000: reuse.append((p0 + run, end - run, bo + run))
    tail[tables_off - T0:] = tables
    block0 = bytearray(base.romfs_read(0, BS))
    block0[0:0x50] = hdr

    # --- IVFC over the virtual romfs
    nblk = (N + BS - 1) // BS
    base_h6 = base.l6_hashes()
    h6 = bytearray(base_h6[:min(len(base_h6), nblk * 32)].ljust(nblk * 32, b'\0'))
    def blk_hash(b): return hashlib.sha256(bytes(b).ljust(BS, b'\0')).digest()
    h6[0:32] = blk_hash(block0)
    for i in range(T0 // BS, nblk):
        o = i * BS - T0
        h6[i * 32:(i + 1) * 32] = blk_hash(tail[o:o + BS])
    levels = [bytes(h6)]
    for _ in range(4):
        prev = levels[-1].ljust(align(len(levels[-1]), BS), b'\0')
        levels.append(b''.join(hashlib.sha256(prev[i:i + BS]).digest() for i in range(0, len(prev), BS)))
    levels = levels[::-1]
    padded = [l.ljust(align(len(l), BS), b'\0') for l in levels]
    assert len(padded[0]) == BS
    master = hashlib.sha256(padded[0]).digest()
    ivfc = bytearray(b'IVFC' + struct.pack('<III', 0x20000, 0x20, 7))
    off = 0
    for p in padded:
        ivfc += struct.pack('<QQII', off, len(p), 14, 0); off += len(p)
    L6 = off
    ivfc += struct.pack('<QQII', L6, N, 14, 0)
    ivfc = bytes(ivfc.ljust(0xC0, b'\0') + master)
    vsize = align(L6 + N, 0x200)

    # --- patch data + relocation table
    hashblob = b''.join(padded)
    sec_path = os.path.join(tmp, 'section.bin')
    patch = open(sec_path, 'w+b')
    patch.write(hashblob + block0)                         # virt [0, L6+BS)
    rel = [(0, 0, 1), (L6 + BS, base.l6off + BS, 0)]
    assert BS < T0
    TV = TL + (vsize - (L6 + N))                           # virt [L6+T0, vsize): tail + zero pad
    def tail_copy(a0, a1):                                 # append tailv[a0:a1] to the patch file
        e = min(a1, TL)
        for i in range(a0, e, 1 << 24): patch.write(tail[i:min(i + (1 << 24), e)])
        if a1 > max(a0, TL): patch.write(bytes(a1 - max(a0, TL)))
    cur = 0; reused = 0
    for p0, ln, bo in sorted(reuse):
        t0 = p0 - T0
        if t0 > cur:
            rel.append((L6 + T0 + cur, patch.tell(), 1)); tail_copy(cur, t0)
        rel.append((L6 + T0 + t0, base.l6off + bo, 0)); cur = t0 + ln; reused += ln
    if cur < TV:
        rel.append((L6 + T0 + cur, patch.tell(), 1)); tail_copy(cur, TV)
    print('reused from base: %.1f MB of changed files' % (reused / 2**20), flush=True)
    plen = patch.tell()
    ind_off = align(plen, NODE)
    ind = bucket_tree(rel, 0x14, vsize, lambda e: struct.pack('<qqi', *e))
    ctr_off = align(ind_off + len(ind), NODE)
    ctrx = bucket_tree([(0,)], 0x10, ctr_off, lambda e: struct.pack('<qii', e[0], 0, 0))
    patch.write(bytes(ind_off - plen)); patch.write(ind)
    patch.write(bytes(ctr_off - patch.tell())); patch.write(ctrx)
    patch.write(bytes(align(patch.tell(), 0x200) - patch.tell()))
    sec_len = patch.tell(); patch.flush()
    tail.close(); tail_f.close(); os.remove(tail_path)
    print('patch section: %d bytes (relocation: %d entries)' % (sec_len, len(rel)), flush=True)
    def write_sec(w):
        patch.seek(0)
        while True:
            b = patch.read(1 << 24)
            if not b: break
            w(b)

    hd = bytearray(0xF8); hd[0:len(ivfc)] = ivfc
    class PatchSection(P.Section):
        def fs_header(self):
            h = bytearray(super().fs_header())
            struct.pack_into('<qq4sIiI', h, 0x100, ind_off, len(ind), b'BKTR', 1, len(rel), 0)
            struct.pack_into('<qq4sIiI', h, 0x120, ctr_off, len(ctrx), b'BKTR', 1, 1, 0)
            return bytes(h)
    psec = PatchSection(0, 3, 4, bytes(hd), sec_len, write_sec, 2)

    # --- NCAs
    order = ['main', 'main.npdm', 'rtld', 'sdk', 'subsdk0', 'subsdk1', 'subsdk2', 'subsdk3', 'subsdk4']
    ex = sorted(os.listdir(a.exefs), key=lambda n: (order.index(n) if n in order else 99, n))
    exefs = P.build_pfs0([(n, open(os.path.join(a.exefs, n), 'rb').read()) for n in ex])
    secs = {0: P.pfs0_section(exefs, 0x8000, 3, 1), 1: psec}
    if a.logo:
        logo = P.build_pfs0([(n, open(os.path.join(a.logo, n), 'rb').read()) for n in sorted(os.listdir(a.logo))])
        secs[2] = P.pfs0_section(logo, 0x1000, 1, 0)
    kg = base.keygen_byte
    prog_path = os.path.join(tmp, 'program.nca')
    prog_hash, prog_size = P.write_nca(prog_path, keys, 0, tid, secs, kg, base.sdk)
    import mkromfs
    ctl_img = os.path.join(tmp, 'control.romfs')
    mkromfs.build([a.control], ctl_img, log=lambda *x: None)
    ctl_path = os.path.join(tmp, 'control.nca')
    ctl_hash, ctl_size = P.write_nca(ctl_path, keys, 2, tid, {0: P.romfs_section(ctl_img, 0, log=lambda *x: None)}, kg, base.sdk)
    # --- Patch cnmt
    t = open(a.template_cnmt, 'rb').read()
    ptid = tid + 0x800
    body = bytearray(t[:0x20])
    struct.pack_into('<QI', body, 0, ptid, a.version)
    body[0xC] = 0x81                                           # ContentMetaType::Patch
    struct.pack_into('<HHH', body, 0xE, 0x10, 2, 0)            # ext header size, content count, meta count
    req_sys = struct.unpack_from('<I', t, 0x20 + 8)[0]
    body += struct.pack('<QII', tid, req_sys, 0)               # application id, required system version, ext data size
    for h, sz, typ in ((prog_hash, prog_size, 1), (ctl_hash, ctl_size, 3)):
        body += h + h[:16] + sz.to_bytes(6, 'little') + bytes([typ, 0])
    body += bytes(0x20)
    meta_pfs = P.build_pfs0([('Patch_%016x.cnmt' % ptid, bytes(body))])
    meta_path = os.path.join(tmp, 'meta.nca')
    meta_hash, meta_size = P.write_nca(meta_path, keys, 1, tid, {0: P.pfs0_section(meta_pfs, 0x1000, 3, 0)}, kg, base.sdk)
    parts = [(prog_hash[:16].hex() + '.nca', prog_path), (ctl_hash[:16].hex() + '.nca', ctl_path),
             (meta_hash[:16].hex() + '.cnmt.nca', meta_path)]
    patch.close(); os.remove(sec_path)
    # PFS0 written streaming (same layout as nxpack.build_pfs0)
    names = b''; noffs = []
    for n, _ in parts: noffs.append(len(names)); names += n.encode() + b'\0'
    hdr_len = 0x10 + 0x18 * len(parts) + len(names)
    strsz = len(names) + (align(hdr_len, 0x20) - hdr_len)
    head = bytearray(b'PFS0' + struct.pack('<III', len(parts), strsz, 0)); fpos = 0
    for (n, p), no in zip(parts, noffs):
        sz = os.path.getsize(p); head += struct.pack('<QQII', fpos, sz, no, 0); fpos += sz
    head += names.ljust(strsz, b'\0')
    with open(a.out, 'wb') as o:
        o.write(head)
        for _, p in parts:
            with open(p, 'rb') as f:
                while True:
                    b = f.read(1 << 24)
                    if not b: break
                    o.write(b)
    total = os.path.getsize(a.out)
    for _, p in parts: os.remove(p)
    os.remove(ctl_img); os.rmdir(tmp)
    print('wrote', a.out, '(%d bytes)' % total, [n for n, _ in parts])

if __name__ == '__main__':
    main()
