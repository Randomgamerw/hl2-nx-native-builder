#!/usr/bin/env python3
"""Second pointer-truncation scan (see trunc_scan.py): a value sign-extended from 32 bits
(`sxtw xP, wS`, `ldrsw xP, [..]`, `asr xP, xT, #32`) and then used directly as a load/store base.
An index is never a base by itself, so each hit is an `int` holding a pointer.
    trunc_scan2.py <file.nro> [text_end_hex]"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nxbin, capstone
from capstone import arm64_const as A
img, info = nxbin.load(sys.argv[1])
end = int(sys.argv[2], 16) if len(sys.argv) > 2 else info['segs'][0][1]
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM); md.detail = True
def xname(r):
    n = md.reg_name(r); return 'x' + n[1:] if n and n[0] == 'w' else n
def dec(a):
    for i in md.disasm(bytes(img[a:a + 4]), a): return i
hits = []
for a in range(0, end - 4, 4):
    w = struct.unpack_from('<I', img, a)[0]
    if (w & 0xfffffc00) == 0x93407c00: kind = 'sxtw'
    elif (w & 0xffc00000) == 0xb9800000 or (w & 0xffe00c00) in (0xb8800000, 0xb8800400, 0xb8800c00): kind = 'ldrsw'
    elif (w & 0xfffffc00) == 0x9360fc00: kind = 'asr'
    else: continue
    if (w & 31) == 31: continue
    alias = {'x%d' % (w & 31)}
    todo, seen = [(a + 4, frozenset(alias))], set()
    found = None; steps = 0
    while todo and not found and steps < 400:
        p, al = todo.pop()
        while al and p < end and (p, al) not in seen and steps < 400:
            seen.add((p, al)); steps += 1
            i = dec(p)
            if i is None: break
            ops = i.operands
            for o in ops:
                if o.type == A.ARM64_OP_MEM and o.mem.base and xname(o.mem.base) in al and not o.mem.index: found = p
            if found: break
            m = i.mnemonic
            if m in ('ret', 'br'): break
            if m == 'b': p = ops[0].imm; continue
            if m in ('bl', 'blr'):
                al = frozenset(r for r in al if r in {'x%d' % n for n in range(19, 29)}); p += 4; continue
            if m.startswith('b.') or m in ('cbz', 'cbnz', 'tbz', 'tbnz'):
                todo.append((ops[-1].imm, al)); p += 4; continue
            _, wr = i.regs_access(); wr = {xname(r) for r in wr}
            if m == 'mov' and len(ops) == 2 and ops[1].type == A.ARM64_OP_REG and i.op_str[0] == 'x' and xname(ops[1].reg) in al:
                al = al | {xname(ops[0].reg)}
            else: al = frozenset(al - wr)
            p += 4
    if found: hits.append((a, found, kind))
for a, f, k in hits:
    i, j = dec(a), dec(f); print('%x %s %s   ->  %x %s %s' % (a, i.mnemonic, i.op_str, f, j.mnemonic, j.op_str))
print(len(hits), 'hits in', os.path.basename(sys.argv[1]), file=sys.stderr)
