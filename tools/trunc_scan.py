#!/usr/bin/env python3
"""Find 64-bit pointer truncation: `lsl xT, xS, #32` ... `asr xP, xT, #32` (sign-extend low 32 bits)
then xP used as a load/store base -> an `int` holding a pointer (e.g. CUtlFixedLinkedList index)."""
import sys, struct
sys.path.insert(0, __import__('os').path.dirname(__file__))
import nxbin
img, info = nxbin.load(sys.argv[1])
end = int(sys.argv[2], 16) if len(sys.argv) > 2 else len(img)
hits = []
for a in range(0, end - 32, 4):
    i = struct.unpack_from('<I', img, a)[0]
    if (i & 0xfffffc00) != 0xd3607c00: continue          # lsl xD, xN, #32 == ubfm xD,xN,#32,#31
    t = i & 31
    for k in range(1, 8):
        j = struct.unpack_from('<I', img, a + 4 * k)[0]
        if (j & 0xfffffc00) == 0x9360fc00 and ((j >> 5) & 31) == t:   # asr xP, xT, #32
            p = j & 31
            for m in range(1, 6):
                x = struct.unpack_from('<I', img, a + 4 * (k + m))[0]
                is_mem = (x & 0x3b000000) == 0x39000000 or (x & 0x3b200c00) == 0x38000000   # ldr/str imm/unscaled
                if is_mem and ((x >> 5) & 31) == p:
                    hits.append((a, a + 4 * k, a + 4 * (k + m))); break
            break
for h in hits: print('%x lsl  %x asr  %x deref' % h)
print(len(hits), 'hits', file=sys.stderr)
