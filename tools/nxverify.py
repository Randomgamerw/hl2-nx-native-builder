#!/usr/bin/env python3
"""Verify an NSP the way hardware/installers do (Eden checks none of this):
  - each NCA's SHA-256 == its file name and the cnmt content record (hash, id, size, type)
  - NCA header: magic, fs-header hashes, section ranges inside the NCA
  - PFS0 sections: hash table vs data blocks, master hash
  - RomFS sections: every IVFC level (level 6 = all data) and the master hash

  nxverify.py <nsp>
"""
import os, sys, struct, hashlib
sys.path.insert(0, os.path.dirname(__file__))
import nxextract as X, hostpaths

BAD = []
def check(ok, msg):
    print(('  ok   ' if ok else '  FAIL ') + msg)
    if not ok: BAD.append(msg)

def sha_range(f, off, size):
    h = hashlib.sha256(); f.seek(off); left = size
    while left:
        b = f.read(min(left, 64 << 20)); h.update(b); left -= len(b)
    return h.digest()

def verify_pfs0_section(nca, s):
    d = s['fsh'][0x8:0x100]
    master = d[:0x20]; bs, nl = struct.unpack_from('<II', d, 0x20)
    toff, tsz, poff, psz = struct.unpack_from('<QQQQ', d, 0x28)
    table = nca.read_sec(s, toff, tsz)
    check(hashlib.sha256(table).digest() == master, 'sec%d pfs0 master hash' % s['idx'])
    bad = 0
    for i in range(tsz // 0x20):
        blk = nca.read_sec(s, poff + i * bs, min(bs, psz - i * bs))
        if hashlib.sha256(blk).digest() != table[i * 0x20:(i + 1) * 0x20]: bad += 1
    check(bad == 0 and tsz // 0x20 == (psz + bs - 1) // bs, 'sec%d pfs0 blocks (%d blocks, %d bad)' % (s['idx'], tsz // 0x20, bad))

class VirtualSection:
    """A BKTR patch section as the console sees it: AesCtrEx-decrypted patch data + IndirectStorage
    relocation onto the base NCA's romfs section. Parsed from the tables, independently of nxupdate."""
    def __init__(self, nca, s, base_nca, base_sec):
        self.nca, self.s, self.base, self.bsec = nca, s, base_nca, base_sec
        fsh = s['fsh']
        ioff, isz, mag, ver, icnt = struct.unpack_from('<qq4sIi', fsh, 0x100)
        coff, csz, mag2, ver2, ccnt = struct.unpack_from('<qq4sIi', fsh, 0x120)
        check(mag == b'BKTR' and mag2 == b'BKTR' and ver == 1 and ver2 == 1, 'sec%d BKTR headers' % s['idx'])
        check(coff + csz <= s['end'] - s['start'], 'sec%d AesCtrEx table inside section' % s['idx'])
        self.ctr = self.parse_tree(nca.read_sec(s, coff, csz), ccnt, 0x10, '<qii')
        check(len(self.ctr) == ccnt and self.ctr[0][0] == 0 and all(e[2] == 0 for e in self.ctr)
              and self.ctr_end == coff, 'sec%d AesCtrEx entries (generation 0, cover [0, table))' % s['idx'])
        self.rel = self.parse_tree(nca.read_sec(s, ioff, isz), icnt, 0x14, '<qqi')
        self.size = self.ctr_end_i
        ok = len(self.rel) == icnt and self.rel[0][0] == 0 and all(a[0] < b[0] for a, b in zip(self.rel, self.rel[1:]))
        ok = ok and all(e[2] in (0, 1) for e in self.rel)
        check(ok, 'sec%d relocation table (%d entries, virtual size %#x)' % (s['idx'], len(self.rel), self.size))
    def parse_tree(self, t, cnt, esz, fmt):
        idx, nsets, end = struct.unpack_from('<iiq', t, 0)
        ents = []
        for i in range(nsets):
            es = t[0x4000 * (1 + i):]
            _, n, _ = struct.unpack_from('<iiq', es, 0)
            ents += [struct.unpack_from(fmt, es, 0x10 + j * esz) for j in range(n)]
        if esz == 0x10: self.ctr_end = end
        else: self.ctr_end_i = end
        return ents
    def read(self, off, size):
        out = bytearray()
        while size:
            i = max(j for j, e in enumerate(self.rel) if e[0] <= off)
            v, p, which = self.rel[i]
            nxt = self.rel[i + 1][0] if i + 1 < len(self.rel) else self.size
            n = min(size, nxt - off)
            if which == 0: out += self.base.read_sec(self.bsec, p + off - v, n)
            else: out += self.nca.read_sec(self.s, p + off - v, n)
            off += n; size -= n
        return bytes(out)

class VNCA:
    """Adapter so verify_ivfc_section can read a VirtualSection."""
    def __init__(self, vs): self.vs = vs
    def read_sec(self, s, off, size): return self.vs.read(off, size)

def verify_ivfc_section(nca, s, log=print):
    d = s['fsh'][0x8:0x100]
    assert d[:4] == b'IVFC'
    nl = struct.unpack_from('<I', d, 0xC)[0]
    levels = [struct.unpack_from('<QQI', d, 0x10 + i * 0x18) for i in range(nl - 1)]
    master = d[0xC0:0xE0]
    l1 = nca.read_sec(s, levels[0][0], levels[0][1])
    bs0 = 1 << levels[0][2]
    check(hashlib.sha256(l1.ljust((len(l1) + bs0 - 1) // bs0 * bs0, b'\0')[:bs0]).digest() == master, 'sec%d ivfc master hash' % s['idx'])
    for li in range(len(levels) - 1):
        hoff, hsz, _ = levels[li]; doff, dsz, lb = levels[li + 1]
        bs = 1 << lb
        hashes = nca.read_sec(s, hoff, hsz)
        nblk = (dsz + bs - 1) // bs
        ok = len(hashes) >= nblk * 0x20; bad = 0; done = 0
        step = bs * 2048
        for c in range(0, dsz, step):
            chunk = nca.read_sec(s, doff + c, min(step, dsz - c))
            for i in range(0, len(chunk), bs):
                blk = chunk[i:i + bs]
                if len(blk) < bs: blk = blk.ljust(bs, b'\0')
                j = (c + i) // bs
                if hashlib.sha256(blk).digest() != hashes[j * 0x20:(j + 1) * 0x20]: bad += 1
            done += len(chunk)
            if dsz > (1 << 30) and done % (1 << 31) < step: log('    level %d: %.1f / %.1f GB' % (li + 2, done / 2**30, dsz / 2**30))
        check(ok and bad == 0, 'sec%d ivfc level %d (%d blocks of %#x, %d bad)' % (s['idx'], li + 2, nblk, bs, bad))

BASE = None
SKIP_IVFC = False
CHANGES = None

def verify_romfs_tables(vs, s):
    d = s['fsh'][0x8:0x100]
    l6off, l6sz = struct.unpack_from('<QQ', d, 0x10 + 5 * 0x18)
    rd = lambda o, n: vs.read(l6off + o, n)
    hs, dho, dhs, dmo, dms, fho, fhs, fmo, fms, fdo = struct.unpack('<10Q', rd(0, 0x50))
    check(hs == 0x50 and fmo + fms <= l6sz, 'sec%d romfs header' % s['idx'])
    dmeta, fmeta, fhash = rd(dmo, dms), rd(fmo, fms), rd(fho, fhs)
    files = {}
    def wf(fo, path):
        while fo != 0xFFFFFFFF:
            _, sib, doff, dsz, _, nl = struct.unpack_from('<IIQQII', fmeta, fo)
            files[path + fmeta[fo + 0x20:fo + 0x20 + nl].decode()] = (fo, doff, dsz); fo = sib
    def wd(do, path):
        while do != 0xFFFFFFFF:
            _, sib, child, cf, _, nl = struct.unpack_from('<IIIIII', dmeta, do)
            p = path + dmeta[do + 0x18:do + 0x18 + nl].decode() + '/'
            wf(cf, p); wd(child, p); do = sib
    _, _, child, cf, _, _ = struct.unpack_from('<IIIIII', dmeta, 0)
    wf(cf, ''); wd(child, '')
    check(all(fdo + o + n <= fmo for _, o, n in files.values()), 'sec%d romfs: %d files, data inside image' % (s['idx'], len(files)))
    # every file reachable through the hash buckets (how the game opens files)
    import mkromfs
    nb = fhs // 4; bad = 0
    for path, (fo, _, _) in files.items():
        parent = struct.unpack_from('<I', fmeta, fo)[0]; name = path.rsplit('/', 1)[-1].encode()
        e = struct.unpack_from('<I', fhash, (mkromfs.path_hash(parent, name) % nb) * 4)[0]
        while e != 0xFFFFFFFF and e != fo: e = struct.unpack_from('<I', fmeta, e + 0x18)[0]
        bad += e != fo
    check(bad == 0, 'sec%d romfs hash buckets (%d unreachable)' % (s['idx'], bad))
    if CHANGES:
        for dp, _, fns in os.walk(CHANGES):
            for fn in fns:
                src = os.path.join(dp, fn); rel = os.path.relpath(src, CHANGES).replace(os.sep, '/').lower()
                e = files.get(rel)
                check(e is not None and rd(fdo + e[1], e[2]) == open(src, 'rb').read(), 'sec%d romfs file %s matches source' % (s['idx'], rel))

def main(path):
    keys = X.load_keys(hostpaths.default_keys())
    f = open(path, 'rb')
    def read(o, n): f.seek(o); return f.read(n)
    files = X.parse_pfs0(read)
    print('NSP: %d files' % len(files))
    end = max(o + s for _, o, s in files)
    check(end == os.path.getsize(path), 'NSP size matches PFS0 table (%d)' % end)
    records = {}
    for name, off, size in files:
        if name.endswith('.cnmt.nca'):
            nca = X.NCA(f, off, size, keys, {})
            s = nca.sections[0]
            doff, dsz = nca.data_region(s)
            pfs = nca.read_sec(s, doff, dsz)
            n, strsz = struct.unpack_from('<II', pfs, 4)
            eoff, esz = struct.unpack_from('<QQ', pfs, 0x10)
            cn = pfs[0x10 + n * 0x18 + strsz + eoff:][:esz]
            ext = struct.unpack_from('<H', cn, 0xE)[0]; cnt = struct.unpack_from('<H', cn, 0x10)[0]
            for i in range(cnt):
                r = cn[0x20 + ext + i * 0x38:][:0x38]
                records[r[0x20:0x30].hex()] = (r[:0x20], int.from_bytes(r[0x30:0x36], 'little'), r[0x36])
            print('cnmt: tid %016x, %d content records' % (struct.unpack_from('<Q', cn, 0)[0], cnt))
    for name, off, size in files:
        print(name, size)
        digest = sha_range(f, off, size)
        check(digest[:16].hex() == name.split('.')[0], 'sha256 matches file name')
        if not name.endswith('.cnmt.nca'):
            r = records.get(name.split('.')[0])
            check(r is not None and r[0] == digest and r[1] == size, 'cnmt record (hash/size/type %s)' % (r[2] if r else '-'))
        nca = X.NCA(f, off, size, keys, {})
        h = nca.hdr
        check(struct.unpack_from('<Q', h, 0x208)[0] == size, 'header size field')
        for s in nca.sections:
            check(hashlib.sha256(s['fsh']).digest() == h[0x280 + s['idx'] * 0x20:0x2A0 + s['idx'] * 0x20], 'sec%d fs header hash' % s['idx'])
            check(s['end'] <= size, 'sec%d range inside NCA' % s['idx'])
            if s['hashtype'] == 2: verify_pfs0_section(nca, s)
            elif s['hashtype'] == 3 and s['enctype'] == 4:
                if BASE is None:
                    check(False, 'sec%d is a patch romfs: pass --base BASE.nsp' % s['idx']); continue
                vs = VirtualSection(nca, s, *BASE)
                if not SKIP_IVFC: verify_ivfc_section(VNCA(vs), s)
                verify_romfs_tables(vs, s)
            elif s['hashtype'] == 3: verify_ivfc_section(nca, s)
    print('\nRESULT:', 'ALL OK' if not BAD else '%d problem(s)' % len(BAD))

if __name__ == '__main__':
    args = sys.argv[1:]
    if '--base' in args:
        i = args.index('--base'); bpath = args[i + 1]; del args[i:i + 2]
        keys = X.load_keys(hostpaths.default_keys())
        bf = open(bpath, 'rb')
        for name, off, size in X.parse_pfs0(lambda o, n: (bf.seek(o), bf.read(n))[1]):
            if name.endswith('.cnmt.nca'): continue
            bn = X.NCA(bf, off, size, keys, {})
            if bn.content_type == 0: BASE = (bn, [s for s in bn.sections if s['idx'] == 1][0])
    if '--tables-only' in args:
        args.remove('--tables-only'); SKIP_IVFC = True
    if '--changes' in args:
        i = args.index('--changes'); CHANGES = args[i + 1]; del args[i:i + 2]
    main(args[0])
