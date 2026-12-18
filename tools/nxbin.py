#!/usr/bin/env python3
"""NSO/NRO helpers: decompress NSO to flat image, dump dynamic symbols, find strings.

  nxbin.py flat <in.nso|in.nro> <out.bin>     -> flat memory image (text|rodata|data at their vaddrs)
  nxbin.py syms <in> [filter]                 -> list dynsym (addr, size, name)
  nxbin.py info <in>
"""
import sys, struct, hashlib
import lz4.block

def load(path):
    d = open(path, 'rb').read()
    if d[:4] == b'NSO0':
        flags = struct.unpack_from('<I', d, 0xC)[0]
        segs = []
        for i in range(3):
            foff, moff, msz = struct.unpack_from('<III', d, 0x10 + i * 0x10)
            csz = struct.unpack_from('<I', d, 0x60 + i * 4)[0]
            raw = d[foff:foff + csz]
            if flags & (1 << i):
                raw = lz4.block.decompress(raw, uncompressed_size=msz)
            segs.append((moff, raw))
        bss = struct.unpack_from('<I', d, 0x3C)[0]
        build_id = d[0x40:0x60]
        img = bytearray(max(m + len(r) for m, r in segs))
        for m, r in segs:
            img[m:m + len(r)] = r
        return bytes(img), dict(kind='NSO', build_id=build_id.hex(), segs=[(m, len(r)) for m, r in segs])
    if d[0x10:0x14] == b'NRO0':
        size = struct.unpack_from('<I', d, 0x18)[0]
        segs = [struct.unpack_from('<II', d, 0x20 + i * 8) for i in range(3)]
        build_id = d[0x40:0x60]
        return d[:size], dict(kind='NRO', build_id=build_id.hex(), segs=segs)
    raise ValueError('unknown format')

def mod0(img):
    off = struct.unpack_from('<I', img, 4)[0]
    assert img[off:off + 4] == b'MOD0', 'no MOD0'
    dyn = off + struct.unpack_from('<i', img, off + 4)[0]
    return dyn

def dynamic(img):
    dyn = mod0(img)
    tags = {}
    i = dyn
    while True:
        t, v = struct.unpack_from('<qQ', img, i)
        if t == 0:
            break
        tags.setdefault(t, v)
        i += 16
    return tags

def symbols(img):
    tags = dynamic(img)
    symtab, strtab = tags[6], tags[5]
    # symtab ends where strtab starts (typical layout); fall back to hash nchain
    out = []
    n = (strtab - symtab) // 24 if strtab > symtab else 0
    if 4 in tags:
        n = struct.unpack_from('<I', img, tags[4] + 4)[0]
    for k in range(n):
        name_off, info, other, shndx, value, size = struct.unpack_from('<IBBHQQ', img, symtab + k * 24)
        e = img.index(b'\0', strtab + name_off)
        name = img[strtab + name_off:e].decode('utf-8', 'replace')
        out.append((value, size, shndx, info, name))
    return out

if __name__ == '__main__':
    cmd, path = sys.argv[1], sys.argv[2]
    img, info = load(path)
    if cmd == 'info':
        print(info, 'size', hex(len(img)))
    elif cmd == 'flat':
        open(sys.argv[3], 'wb').write(img)
    elif cmd == 'syms':
        flt = sys.argv[3] if len(sys.argv) > 3 else None
        for v, s, sh, inf, n in symbols(img):
            if flt and flt not in n:
                continue
            print('%08x %6x %s %s' % (v, s, 'D' if sh else 'U', n))

def relocs(img):
    """Return {got_addr: symname} for JUMP_SLOT/GLOB_DAT and list of RELATIVE relocs."""
    tags = dynamic(img)
    syms = symbols(img)
    out = {}
    for rtab, rsz in ((tags.get(23), tags.get(2)), (tags.get(7), tags.get(8))):
        if not rtab:
            continue
        for k in range(rsz // 24):
            off, info, add = struct.unpack_from('<QQq', img, rtab + k * 24)
            typ, si = info & 0xffffffff, info >> 32
            if si:
                out[off] = syms[si][4]
    return out

def plt_map(img):
    """Map PLT stub address -> symbol by decoding adrp/ldr pairs in text."""
    got = relocs(img)
    res = {}
    text_end = struct.unpack_from('<I', img, 0)[0]
    for a in range(0, len(img) - 16, 4):
        i0 = struct.unpack_from('<I', img, a)[0]
        if (i0 & 0x9f00001f) != 0x90000010:  # adrp x16
            continue
        i1 = struct.unpack_from('<I', img, a + 4)[0]
        if (i1 & 0xffc003ff) != 0xf9400211:  # ldr x17,[x16,#imm]
            continue
        immlo = (i0 >> 29) & 3; immhi = (i0 >> 5) & 0x7ffff
        imm = ((immhi << 2) | immlo) << 12
        if imm & (1 << 32): imm -= 1 << 33
        page = (a & ~0xfff) + imm
        tgt = page + ((i1 >> 10) & 0xfff) * 8
        if tgt in got:
            res[a] = got[tgt]
    return res
