#!/usr/bin/env python3
"""Build a standard-crypto (no ticket) application NSP from an exefs dir, a romfs image and control files.

  nxpack.py --tid 0100B1F2E2000000 --exefs DIR --romfs ROMFS.bin --logo DIR --control DIR \
            --template-cnmt Application_x.cnmt --out out.nsp [--keygen 13] [--sdk 0xd030500]

ROMFS.bin is a raw romfs image (e.g. from devkitPro build_romfs).  Signatures are left zero, so on
hardware the NSP needs signature patches (standard for homebrew NSPs); emulators ignore them.
"""
import sys as _s, os as _o; _s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
import hostpaths
import os, sys, struct, hashlib, argparse, secrets
from Crypto.Cipher import AES
from Crypto.Util import Counter
sys.path.insert(0, os.path.dirname(__file__))
import nxextract as X

def align(x, a): return (x + a - 1) & ~(a - 1)

def build_pfs0(files):
    """files: list of (name, bytes). Returns pfs0 bytes."""
    names = b''; offs = []
    for n, _ in files:
        offs.append(len(names)); names += n.encode() + b'\0'
    hdr_len = 0x10 + 0x18 * len(files) + len(names)
    strsz = len(names) + (align(hdr_len, 0x20) - hdr_len)
    out = bytearray(b'PFS0' + struct.pack('<III', len(files), strsz, 0))
    pos = 0
    for (n, d), no in zip(files, offs):
        out += struct.pack('<QQII', pos, len(d), no, 0); pos += len(d)
    out += names.ljust(strsz, b'\0')
    for _, d in files: out += d
    return bytes(out)

class Section:
    """A section as a list of (offset, source) regions plus an fs header."""
    def __init__(self, fstype, hashtype, enc, fsh_hashdata, size, writer, secure):
        self.fstype, self.hashtype, self.enc = fstype, hashtype, enc
        self.hashdata, self.size, self.writer, self.secure = fsh_hashdata, size, writer, secure
    def fs_header(self):
        h = bytearray(0x200)
        struct.pack_into('<HBBBB', h, 0, 2, self.fstype, self.hashtype, self.enc, 0)
        h[8:8 + len(self.hashdata)] = self.hashdata
        struct.pack_into('<II', h, 0x140, 0, self.secure)
        return bytes(h)

def pfs0_section(data, bs, enc, secure):
    nb = (len(data) + bs - 1) // bs
    table = b''.join(hashlib.sha256(data[i * bs:(i + 1) * bs]).digest() for i in range(nb))
    poff = align(len(table), 0x200)
    hd = hashlib.sha256(table).digest() + struct.pack('<II', bs, 2) + struct.pack('<QQQQ', 0, len(table), poff, len(data))
    blob = table.ljust(poff, b'\0') + data
    size = align(len(blob), 0x200)
    blob = blob.ljust(size, b'\0')
    return Section(1, 2, enc, hd, size, lambda w: w(blob), secure)

def romfs_section(path, secure, log=print):
    """IVFC over a romfs image file (streamed)."""
    BS = 0x4000
    total = os.path.getsize(path)
    # level 6 hashes (stream)
    h6 = bytearray()
    with open(path, 'rb') as f:
        done = 0
        while True:
            b = f.read(BS * 2048)
            if not b: break
            for i in range(0, len(b), BS):
                blk = b[i:i + BS]
                if len(blk) < BS: blk = blk.ljust(BS, b'\0')
                h6 += hashlib.sha256(blk).digest()
            done += len(b)
            if done % (BS * 2048 * 64) == 0: log('  hashed %.1f GB' % (done / 2**30))
    levels = [bytes(h6)]          # level 5 = hashes of level 6 blocks
    for _ in range(4):            # levels 4..1
        prev = levels[-1].ljust(align(max(len(levels[-1]), 1), BS), b'\0')
        levels.append(b''.join(hashlib.sha256(prev[i:i + BS]).digest() for i in range(0, len(prev), BS)))
    assert len(levels[-1]) <= BS, 'romfs too large for 7-level ivfc'
    levels = levels[::-1]        # level1..level5
    padded = [l.ljust(align(max(len(l), 1), BS), b'\0') for l in levels]
    assert len(padded[0]) == BS
    master = hashlib.sha256(padded[0]).digest()
    hd = bytearray(b'IVFC' + struct.pack('<III', 0x20000, 0x20, 7))
    off = 0
    for p in padded:
        hd += struct.pack('<QQII', off, len(p), 14, 0); off += len(p)
    l6off = off
    hd += struct.pack('<QQII', l6off, total, 14, 0)
    hd = hd.ljust(0xC0, b'\0') + master    # master hash at IntegrityMetaInfo+0xC0 (after the 0x20 salt)
    hd = bytes(hd)
    size = align(l6off + total, 0x200)
    def writer(w):
        for p in padded: w(p)
        with open(path, 'rb') as f:
            while True:
                b = f.read(64 << 20)
                if not b: break
                w(b)
        pad = size - (l6off + total)
        if pad: w(b'\0' * pad)
    return Section(0, 3, 3, hd, size, writer, secure)

def write_nca(out_path, keys, content_type, tid, sections, keygen, sdk, log=print):
    """sections: dict idx->Section. Writes NCA, returns (sha256 digest, size)."""
    kg_raw = keygen
    kak = keys['key_area_key_application_%02x' % max(kg_raw - 1, 0)]
    ctr_key = secrets.token_bytes(16)
    key_area = bytes(0x20) + ctr_key + bytes(0x10)
    enc_key_area = AES.new(kak, AES.MODE_ECB).encrypt(key_area)
    # layout
    pos = 0xC00
    layout = {}
    for idx in sorted(sections):
        s = sections[idx]
        layout[idx] = pos
        pos += s.size
    total = pos
    hdr = bytearray(0xC00)
    struct.pack_into('<4sBBBBQQIIBB', hdr, 0x200, b'NCA3', 0, content_type, 2 if kg_raw > 2 else kg_raw, 0, total, tid, 0, sdk, kg_raw if kg_raw > 2 else 0, 0)
    for idx, s in sections.items():
        struct.pack_into('<IIII', hdr, 0x240 + idx * 0x10, layout[idx] // 0x200, (layout[idx] + s.size) // 0x200, 1, 0)
        fsh = s.fs_header()
        hdr[0x400 + idx * 0x200:0x600 + idx * 0x200] = fsh
        hdr[0x280 + idx * 0x20:0x2A0 + idx * 0x20] = hashlib.sha256(fsh).digest()
    hdr[0x300:0x340] = enc_key_area
    enc_hdr = X.xts_crypt(keys['header_key'], bytes(hdr), 0, encrypt=True)
    sha = hashlib.sha256()
    with open(out_path, 'wb') as o:
        o.write(enc_hdr); sha.update(enc_hdr)
        for idx in sorted(sections):
            s = sections[idx]
            base = layout[idx]
            state = {'off': base}
            upper = struct.pack('<II', 0, s.secure)[::-1]
            def w(b, s=s, state=state, upper=upper):
                if s.enc in (3, 4):   # AesCtr / AesCtrEx (nxupdate uses one counter generation)
                    off = state['off']
                    assert off % 16 == 0 or True
                    ctr = Counter.new(64, prefix=upper, initial_value=off >> 4)
                    # handle unaligned starts by prefix padding
                    pad = off & 0xF
                    data = AES.new(ctr_key, AES.MODE_CTR, counter=ctr).encrypt(bytes(pad) + b)[pad:] if pad else AES.new(ctr_key, AES.MODE_CTR, counter=ctr).encrypt(b)
                else:
                    data = b
                o.write(data); sha.update(data); state['off'] += len(b)
            s.writer(w)
            assert state['off'] == base + s.size, (idx, hex(state['off']), hex(base + s.size))
    return sha.digest(), total

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tid', required=True)
    ap.add_argument('--exefs', required=True)
    ap.add_argument('--romfs', required=True)
    ap.add_argument('--logo')
    ap.add_argument('--control', required=True, help='dir with control.nacp and icon_*.dat')
    ap.add_argument('--template-cnmt', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--keygen', type=int, default=13)
    ap.add_argument('--sdk', type=lambda x: int(x, 0), default=0xd030500)
    ap.add_argument('--version', type=int, default=0)
    ap.add_argument('--keys', default=hostpaths.default_keys())
    a = ap.parse_args()
    keys = X.load_keys(a.keys)
    tid = int(a.tid, 16)
    tmp = a.out + '.parts'; os.makedirs(tmp, exist_ok=True)
    # program
    order = ['main', 'main.npdm', 'rtld', 'sdk', 'subsdk0', 'subsdk1', 'subsdk2', 'subsdk3', 'subsdk4']
    ex = [n for n in os.listdir(a.exefs)]
    ex.sort(key=lambda n: (order.index(n) if n in order else 99, n))
    exefs = build_pfs0([(n, open(os.path.join(a.exefs, n), 'rb').read()) for n in ex])
    secs = {0: pfs0_section(exefs, 0x8000, 3, 1)}
    print('hashing romfs...')
    secs[1] = romfs_section(a.romfs, 2)
    if a.logo:
        logo = build_pfs0([(n, open(os.path.join(a.logo, n), 'rb').read()) for n in sorted(os.listdir(a.logo))])
        secs[2] = pfs0_section(logo, 0x1000, 1, 0)
    print('writing program nca...')
    prog_path = os.path.join(tmp, 'program.nca')
    prog_hash, prog_size = write_nca(prog_path, keys, 0, tid, secs, a.keygen, a.sdk)
    # control (romfs built in-memory with build_romfs-compatible simple writer)
    import subprocess
    ctl_img = os.path.join(tmp, 'control.romfs')
    import mkromfs
    mkromfs.build([a.control], ctl_img, log=lambda *x: None)   # devkitPro build_romfs writes corrupt tables on Windows
    ctl_path = os.path.join(tmp, 'control.nca')
    ctl_hash, ctl_size = write_nca(ctl_path, keys, 2, tid, {0: romfs_section(ctl_img, 0)}, a.keygen, a.sdk)
    # cnmt
    t = bytearray(open(a.template_cnmt, 'rb').read())
    struct.pack_into('<QI', t, 0, tid, a.version)
    ext_sz = struct.unpack_from('<H', t, 0xE)[0]
    struct.pack_into('<Q', t, 0x20, tid + 0x800)  # patch id
    recs = [(prog_hash, prog_size, 1), (ctl_hash, ctl_size, 3)]
    body = bytes(t[:0x20 + ext_sz])
    body = bytearray(body)
    struct.pack_into('<HH', body, 0x10, len(recs), 0)
    for h, sz, typ in recs:
        body += h + h[:16] + sz.to_bytes(6, 'little') + bytes([typ, 0])
    body += bytes(0x20)  # digest
    cnmt_name = 'Application_%016x.cnmt' % tid
    meta_pfs = build_pfs0([(cnmt_name, bytes(body))])
    meta_path = os.path.join(tmp, 'meta.nca')
    meta_hash, meta_size = write_nca(meta_path, keys, 1, tid, {0: pfs0_section(meta_pfs, 0x1000, 3, 0)}, a.keygen, a.sdk)
    # nsp
    parts = [(prog_hash[:16].hex() + '.nca', prog_path), (ctl_hash[:16].hex() + '.nca', ctl_path), (meta_hash[:16].hex() + '.cnmt.nca', meta_path)]
    names = b''; ents = []
    pos = 0
    for n, p in parts:
        sz = os.path.getsize(p); ents.append((pos, sz, len(names))); names += n.encode() + b'\0'; pos += sz
    hdr_len = 0x10 + 0x18 * len(parts) + len(names)
    strsz = len(names) + (align(hdr_len, 0x20) - hdr_len)
    with open(a.out, 'wb') as o:
        o.write(b'PFS0' + struct.pack('<III', len(parts), strsz, 0))
        for off, sz, no in ents: o.write(struct.pack('<QQII', off, sz, no, 0))
        o.write(names.ljust(strsz, b'\0'))
        for n, p in parts:
            with open(p, 'rb') as f:
                while True:
                    b = f.read(64 << 20)
                    if not b: break
                    o.write(b)
    for _, p in parts: os.remove(p)
    os.remove(ctl_img); os.rmdir(tmp)
    print('wrote', a.out, [n for n, _ in parts])

if __name__ == '__main__':
    main()
