#!/usr/bin/env python3
"""Rewrite an NSO (e.g. exefs 'main') uncompressed, with byte patches applied at module-image
offsets (same offsets as nxbin.load / the disassembler). Segment hashes are recomputed and the
hash-check flags kept, so the result loads on hardware (via exefs replacement) and in emulators.

  nsopatch.py <in_nso> <out_nso> OFF=HEXBYTES [OFF=HEXBYTES ...]
      e.g. 0x81fa4=1f2003d5  (bytes are written as given, little-endian order is yours to supply)
"""
import sys, os, struct, hashlib
sys.path.insert(0, os.path.dirname(__file__))
import nxbin

def patch_nso(raw, patches, bss_extra=0):
    """bss_extra: grow .bss by this many bytes (fresh zero pages for cave variables)."""
    assert raw[:4] == b'NSO0'
    img, info = nxbin.load_bytes(raw) if hasattr(nxbin, 'load_bytes') else (None, None)
    if img is None:
        import tempfile
        t = os.path.join(tempfile.gettempdir(), 'nsopatch_in.nso'); open(t, 'wb').write(raw)
        img, info = nxbin.load(t)
    img = bytearray(img)
    hdr = bytearray(raw[:0x100])
    segs = []
    for i in range(3):
        foff, moff, size = struct.unpack_from('<III', hdr, 0x10 + i * 0x10)
        segs.append([moff, size])
    for off, data in patches:
        if len(img) < off + len(data): img += bytes(off + len(data) - len(img))
        img[off:off + len(data)] = data
        # code placed in the page padding after .text grows the text segment (up to .rodata)
        tm, ts = segs[0]
        if tm <= off < segs[1][0] and off + len(data) > tm + ts:
            assert off + len(data) <= segs[1][0], 'cave overflows into rodata'
            segs[0][1] = max(ts, off + len(data) - tm)
    struct.pack_into('<I', hdr, 0x18, segs[0][1])                  # text memory size
    if bss_extra: struct.pack_into('<I', hdr, 0x3C, struct.unpack_from('<I', hdr, 0x3C)[0] + bss_extra)
    out = bytearray(hdr)
    pos = 0x100
    flags = struct.unpack_from('<I', hdr, 0xC)[0]
    flags &= ~0x7                                  # uncompressed
    struct.pack_into('<I', out, 0xC, flags)
    for i, (moff, size) in enumerate(segs):
        data = bytes(img[moff:moff + size])
        struct.pack_into('<I', out, 0x10 + i * 0x10, pos)          # file offset
        struct.pack_into('<I', out, 0x60 + i * 4, len(data))       # file size
        out[0xA0 + i * 0x20:0xC0 + i * 0x20] = hashlib.sha256(data).digest()
        out += data
        pos += len(data)
    return bytes(out)

if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    ps = []
    for a in sys.argv[3:]:
        o, h = a.split('=')
        ps.append((int(o, 16), bytes.fromhex(h)))
    open(dst, 'wb').write(patch_nso(open(src, 'rb').read(), ps))
    print('wrote', dst)
