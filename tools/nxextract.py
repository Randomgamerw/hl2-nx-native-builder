#!/usr/bin/env python3
"""Minimal NSP / NCA extractor (PFS0 + NCA3 + PFS0/RomFS sections, AES-CTR).

Usage:
  nxextract.py info  <file.nsp>
  nxextract.py extract <file.nsp> <outdir>      # extracts every NCA's sections
Keys: --keys, or the emulator/hactool default locations (see hostpaths.py).
"""
import sys as _s, os as _o; _s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
import hostpaths
import os, sys, struct, hashlib, argparse
from Crypto.Cipher import AES
from Crypto.Util import Counter

# ---------------------------------------------------------------- keys
def load_keys(path):
    keys = {}
    for line in open(path, encoding='utf-8', errors='ignore'):
        if '=' in line:
            k, v = line.split('=', 1)
            k = k.strip(); v = v.strip()
            try:
                keys[k] = bytes.fromhex(v)
            except ValueError:
                pass
    return keys

# ---------------------------------------------------------------- AES-XTS (Nintendo: big-endian sector tweak)
def _gf_mul_x(t):
    t = bytearray(t)
    carry = 0
    for i in range(16):
        nc = t[i] >> 7
        t[i] = ((t[i] << 1) | carry) & 0xFF
        carry = nc
    if carry:
        t[0] ^= 0x87
    return bytes(t)

def xts_crypt(key, data, sector, sector_size=0x200, encrypt=False):
    k1 = AES.new(key[:16], AES.MODE_ECB)
    k2 = AES.new(key[16:32], AES.MODE_ECB)
    out = bytearray()
    for off in range(0, len(data), sector_size):
        tweak = k2.encrypt(sector.to_bytes(16, 'big'))
        blk = data[off:off + sector_size]
        for b in range(0, len(blk), 16):
            x = bytes(a ^ c for a, c in zip(blk[b:b + 16], tweak))
            x = k1.encrypt(x) if encrypt else k1.decrypt(x)
            out += bytes(a ^ c for a, c in zip(x, tweak))
            tweak = _gf_mul_x(tweak)
        sector += 1
    return bytes(out)

# ---------------------------------------------------------------- PFS0
def parse_pfs0(read, base=0):
    hdr = read(base, 0x10)
    assert hdr[:4] == b'PFS0', hdr[:4]
    n, strsz = struct.unpack_from('<II', hdr, 4)
    ent = read(base + 0x10, n * 0x18)
    strtab = read(base + 0x10 + n * 0x18, strsz)
    data_off = base + 0x10 + n * 0x18 + strsz
    files = []
    for i in range(n):
        off, size, noff = struct.unpack_from('<QQI', ent, i * 0x18)
        name = strtab[noff:strtab.index(b'\0', noff)].decode()
        files.append((name, data_off + off, size))
    return files

# ---------------------------------------------------------------- NCA
class NCA:
    def __init__(self, f, base, size, keys, titlekeys):
        self.f, self.base, self.size, self.keys = f, base, size, keys
        f.seek(base)
        raw = f.read(0xC00)
        self.hdr = xts_crypt(keys['header_key'], raw, 0)
        h = self.hdr
        assert h[0x200:0x204] == b'NCA3', h[0x200:0x204]
        self.content_type = h[0x205]
        self.kaek_idx = h[0x207]
        self.program_id = struct.unpack_from('<Q', h, 0x210)[0]
        kg = max(h[0x206], h[0x220])
        self.keygen = kg - 1 if kg > 0 else 0
        self.rights_id = h[0x230:0x240]
        if any(self.rights_id):
            tk = titlekeys.get(self.rights_id.hex())
            if tk is None:
                raise KeyError('missing titlekey for ' + self.rights_id.hex())
            kek = keys['titlekek_%02x' % self.keygen]
            self.ctr_key = AES.new(kek, AES.MODE_ECB).decrypt(tk)
        else:
            kak = keys[['key_area_key_application_%02x', 'key_area_key_ocean_%02x',
                        'key_area_key_system_%02x'][self.kaek_idx] % self.keygen]
            ka = AES.new(kak, AES.MODE_ECB).decrypt(h[0x300:0x340])
            self.ctr_key = ka[0x20:0x30]
        self.sections = []
        for i in range(4):
            start, end = struct.unpack_from('<II', h, 0x240 + i * 0x10)
            if end == 0:
                continue
            fsh = h[0x400 + i * 0x200:0x600 + i * 0x200]
            self.sections.append(dict(idx=i, start=start * 0x200, end=end * 0x200,
                                      fstype=fsh[2], hashtype=fsh[3], enctype=fsh[4], fsh=fsh))

    def read_sec(self, s, off, size):
        """Read decrypted bytes at section-relative offset."""
        abs_off = s['start'] + off
        a0 = abs_off & ~0xF
        pad = abs_off - a0
        self.f.seek(self.base + a0)
        data = self.f.read((size + pad + 0xF) & ~0xF)
        if s['enctype'] == 1:
            return data[pad:pad + size]
        if s['enctype'] in (3, 4):
            upper = s['fsh'][0x140:0x148][::-1]
            ctr = Counter.new(64, prefix=upper, initial_value=a0 >> 4)
            return AES.new(self.ctr_key, AES.MODE_CTR, counter=ctr).decrypt(data)[pad:pad + size]
        raise NotImplementedError('enctype %d' % s['enctype'])

    def data_region(self, s):
        d = s['fsh'][0x8:0x100]
        if s['hashtype'] == 2:  # hierarchical sha256 (PFS0)
            off, size = struct.unpack_from('<QQ', d, 0x28 + 0x10)
            return off, size
        if s['hashtype'] == 3:  # IVFC (RomFS)
            off, size = struct.unpack_from('<QQ', d, 0x10 + 5 * 0x18)
            return off, size
        raise NotImplementedError('hashtype %d' % s['hashtype'])

ROMFS_FILTER = None  # optional path prefix (relative, forward slashes) to limit extraction

def extract_romfs(read, outdir, log=print):
    h = read(0, 0x50)
    (hs, dho, dhs, dmo, dms, fho, fhs, fmo, fms, fdo) = struct.unpack('<10Q', h)
    dmeta = read(dmo, dms)
    fmeta = read(fmo, fms)
    count = 0
    def walk_files(foff, path):
        nonlocal count
        while foff != 0xFFFFFFFF:
            parent, sib, doff, dsz, hnext, nlen = struct.unpack_from('<IIQQII', fmeta, foff)
            name = fmeta[foff + 0x20:foff + 0x20 + nlen].decode('utf-8')
            p = os.path.join(path, name)
            rel = os.path.relpath(p, outdir).replace(os.sep, '/')
            if ROMFS_FILTER and not any(rel.startswith(x) for x in ROMFS_FILTER):
                foff = sib
                continue
            with open(p, 'wb') as o:
                pos = 0
                while pos < dsz:
                    n = min(16 << 20, dsz - pos)
                    o.write(read(fdo + doff + pos, n))
                    pos += n
            count += 1
            if count % 500 == 0:
                log('  %d files...' % count)
            foff = sib
    def walk_dir(doff, path):
        while doff != 0xFFFFFFFF:
            parent, sib, child, cfile, hnext, nlen = struct.unpack_from('<IIIIII', dmeta, doff)
            name = dmeta[doff + 0x18:doff + 0x18 + nlen].decode('utf-8')
            p = os.path.join(path, name)
            os.makedirs(p, exist_ok=True)
            walk_files(cfile, p)
            walk_dir(child, p)
            doff = sib
    os.makedirs(outdir, exist_ok=True)
    _, _, child, cfile, _, _ = struct.unpack_from('<IIIIII', dmeta, 0)
    walk_files(cfile, outdir)
    walk_dir(child, outdir)
    return count

TYPES = {0: 'program', 1: 'meta', 2: 'control', 3: 'manual', 4: 'data', 5: 'publicdata'}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['info', 'extract'])
    ap.add_argument('nsp')
    ap.add_argument('out', nargs='?')
    ap.add_argument('--keys', default=hostpaths.default_keys())
    ap.add_argument('--only', default=None, help='only extract this content type (program/control/...)')
    ap.add_argument('--filter', default=None, help='comma-separated romfs path prefixes to extract')
    a = ap.parse_args()
    global ROMFS_FILTER
    if a.filter:
        ROMFS_FILTER = a.filter.split(',')
    keys = load_keys(a.keys)
    f = open(a.nsp, 'rb')
    def fread(off, n):
        f.seek(off); return f.read(n)
    files = parse_pfs0(fread)
    titlekeys = {}
    for name, off, size in files:
        if name.endswith('.tik'):
            t = fread(off, size)
            titlekeys[t[0x2A0:0x2B0].hex()] = t[0x180:0x190]
    for name, off, size in files:
        print('%-60s %12d' % (name, size))
        if not name.endswith('.nca'):
            if a.cmd == 'extract':
                os.makedirs(a.out, exist_ok=True)
                open(os.path.join(a.out, name), 'wb').write(fread(off, size))
            continue
        nca = NCA(f, off, size, keys, titlekeys)
        t = TYPES.get(nca.content_type, str(nca.content_type))
        print('   type=%s tid=%016x keygen=%d rights=%s' % (t, nca.program_id, nca.keygen, nca.rights_id.hex()))
        for s in nca.sections:
            print('   sec%d fstype=%d hash=%d enc=%d range=%x-%x' % (s['idx'], s['fstype'], s['hashtype'], s['enctype'], s['start'], s['end']))
        if a.cmd != 'extract' or (a.only and a.only != t):
            continue
        for s in nca.sections:
            if s['enctype'] == 4:
                print('   (BKTR patch section skipped)'); continue
            doff, dsz = nca.data_region(s)
            rd = lambda o, n, s=s, doff=doff: nca.read_sec(s, doff + o, n)
            dst = os.path.join(a.out, '%s_%016x' % (t, nca.program_id), 'sec%d' % s['idx'])
            if s['fstype'] == 1:
                os.makedirs(dst, exist_ok=True)
                for fn, fo, fs in parse_pfs0(rd):
                    open(os.path.join(dst, fn), 'wb').write(rd(fo, fs))
                    print('     ', fn, fs)
            else:
                n = extract_romfs(rd, dst)
                print('      romfs: %d files -> %s' % (n, dst))

if __name__ == '__main__':
    main()
