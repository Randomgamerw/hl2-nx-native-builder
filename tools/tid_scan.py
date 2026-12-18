#!/usr/bin/env python3
"""Find 64-bit compares between a full thread id and a 32-bit stored copy.

On the Switch, ThreadGetCurrentId() returns a 64-bit value (an nn::os thread object address), but
some Source code stores it in a 32-bit field. Later "is this the owner thread?" checks then do a
64-bit compare against the zero-extended 32-bit copy, which never matches on hardware (on Eden the
addresses happen to fit in 32 bits). Example (client.nro, partition-query lock): self-deadlock.

Heuristic: after a call to ThreadGetCurrentId (x0 result, followed through plain register moves),
a 64-bit cmp/subs within 16 instructions whose other operand was last written by a 32-bit load
(ldr/ldur wN) or a 32-bit mov. Prints candidates; patching is: make the cmp 32-bit.

  tid_scan.py <module.nro> [...]
"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(__file__))
import nxbin

def is_cmp64(i):        # subs xzr, xn, xm (shifted register, shift 0)
    return (i & 0xffe0fc1f) == 0xeb00001f
def is_cmp32(i):
    return (i & 0xffe0fc1f) == 0x6b00001f
def ldr_w_dest(i):      # ldr wt,[xn,#imm] / ldur wt,[xn,#simm] / ldr wt,[xn,xm]
    if (i & 0xffc00000) == 0xb9400000 or (i & 0xffe00c00) == 0xb8400000 or (i & 0xffe00c00) == 0xb8600800:
        return i & 31
    return None
def mov64(i):           # mov xd, xm (orr xd, xzr, xm)
    if (i & 0xffe0ffe0) == 0xaa0003e0: return i & 31, (i >> 16) & 31
    return None
def writes(i):
    """destination register, or None for branches / compares / stores"""
    top = i >> 24
    if top & 0x7e in (0x34, 0x36) or top == 0x54 or i >> 26 in (0x05, 0x25): return None   # cbz/cbnz/tbz/tbnz/b.cond/b/bl
    if (i & 0x3b000000) == 0x39000000 and not (i >> 22) & 1: return None                   # str (imm)
    if (i & 0x3be00c00) == 0x38000000 and not (i >> 22) & 1: return None                   # stur
    if (i & 0x7fc00000) in (0x29000000, 0x29800000, 0x28800000) : return None              # stp
    if i & 31 == 31: return None                                                           # cmp/tst/...
    return i & 31

def scan(path):
    img, info = nxbin.load(path)
    plt = nxbin.plt_map(img)
    syms = {v: n for v, s, sh, idx, n in nxbin.symbols(img) if sh and v}
    tgt = {a for a, n in plt.items() if n == 'ThreadGetCurrentId'} | {a for a, n in syms.items() if n == 'ThreadGetCurrentId'}
    text_end = info['segs'][0][1]
    out = []
    for a in range(0, text_end, 4):
        i = struct.unpack_from('<I', img, a)[0]
        if i >> 26 != 0x25: continue
        imm = i & 0x3ffffff
        if imm & 0x2000000: imm -= 1 << 26
        if a + imm * 4 not in tgt: continue
        tid = {0}; w32 = {}
        for k in range(16, 0, -1):          # 32-bit loads into callee-saved regs before the call
            j = struct.unpack_from('<I', img, a - 4 * k)[0]
            d = ldr_w_dest(j)
            if d is not None and 19 <= d <= 28: w32[d] = a - 4 * k
            elif d is None and writes(j) is not None: w32.pop(writes(j), None)
        for k in range(1, 17):
            b = a + 4 * k
            j = struct.unpack_from('<I', img, b)[0]
            if j >> 26 in (0x25, 0x05) or j == 0xd65f03c0 or (j & 0xfffffc1f) == 0xd63f0000: break   # call/b/ret/blr
            if is_cmp64(j):
                rn, rm = (j >> 5) & 31, (j >> 16) & 31
                for r, o in ((rn, rm), (rm, rn)):
                    if r in tid and o in w32:
                        out.append((b, r, o, w32[o]))
                continue
            mv = mov64(j)
            if mv and mv[1] in tid: tid.add(mv[0]); continue
            d = ldr_w_dest(j)
            if d is not None: w32[d] = b; tid.discard(d); continue
            if (j & 0x7f800000) == 0x52800000 and not j >> 31:  # movz w
                w32[j & 31] = b; tid.discard(j & 31); continue
            rd = writes(j)
            if rd is not None: tid.discard(rd); w32.pop(rd, None)
    return out

if __name__ == '__main__':
    for p in sys.argv[1:]:
        for b, r, o, ld in scan(p):
            print('%s: cmp64 at %#x (tid x%d vs x%d from 32-bit load at %#x)' % (os.path.basename(p), b, r, o, ld))
