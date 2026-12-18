#!/usr/bin/env python3
"""xref.py <nro> <string> : find adrp+add references to a C string in text."""
import sys, struct, os
sys.path.insert(0, os.path.dirname(__file__))
import nxbin, capstone
img, info = nxbin.load(sys.argv[1])
tx = info['segs'][0]
def refs(target):
    out = []
    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    for off in range(tx[0], tx[0] + tx[1] - 8, 4):
        w = struct.unpack_from('<I', img, off)[0]
        if (w & 0x9f000000) != 0x90000000: continue
        rd = w & 31
        imm = ((w >> 29) & 3) | (((w >> 5) & 0x7ffff) << 2)
        if imm & (1 << 20): imm -= 1 << 21
        page = (off & ~0xfff) + (imm << 12)
        if page != target & ~0xfff: continue
        for j in range(1, 12):
            w2 = struct.unpack_from('<I', img, off + 4 * j)[0]
            if (w2 & 0xffc00000) == 0x91000000 and ((w2 >> 5) & 31) == rd and ((w2 >> 10) & 0xfff) == (target & 0xfff):
                out.append(off); break
    return out
if __name__ == '__main__':
    s = sys.argv[2].encode() + b'\0'
    p = 0
    while True:
        p = img.find(s, p)
        if p < 0: break
        if img[p - 1] == 0:
            print('string %#x' % p, [hex(r) for r in refs(p)])
        p += 1
