#!/usr/bin/env python3
"""Embed a model's .ani animation blocks into its .mdl (MDL v44-v49), so the engine never
streams anim blocks.

Why: the Portal NX build's async file reads for .ani blocks always fail
("MDLCache: Failed load anim block ..."), so NPCs only play the sparse zero-frame cache
(frozen walkers, choppy G-Man). An animation stored in block 0 lives inside the .mdl and is
read straight from memory.

How: the whole .ani is appended to the .mdl (16-byte aligned). Every mstudioanimdesc_t /
section / IK-rule reference to block b at offset x becomes block 0 at
(ani_base + blocks[b].datastart + x) - animdesc_offset, which is how Source resolves block-0
data (relative to the animdesc). numanimblocks is set to 0 and the header length updated.

  mdlembed.py <in.mdl> <in.ani> <out.mdl>
"""
import struct, sys

ANIMDESC_SIZE = 0x64

def embed(mdl, ani):
    d = bytearray(mdl)
    ver = struct.unpack_from('<i', d, 4)[0]
    assert d[:4] == b'IDST' and 44 <= ver <= 49, (d[:4], ver)
    nanim, animidx = struct.unpack_from('<ii', d, 0xB4)
    nameidx, nblk, blkidx = struct.unpack_from('<iii', d, 0x15C)
    if nblk == 0:
        return None
    blocks = [struct.unpack_from('<ii', d, blkidx + i * 8) for i in range(nblk)]
    base = (len(d) + 15) & ~15
    def target(blk, idx):
        assert 0 < blk < nblk, blk
        return base + blocks[blk][0] + idx
    checks = []   # (new_abs_offset, original ani offset) to verify afterwards
    for i in range(nanim):
        o = animidx + i * ANIMDESC_SIZE
        assert struct.unpack_from('<i', d, o)[0] == -o, 'bad animdesc %d' % i
        nframes = struct.unpack_from('<i', d, o + 0x10)[0]
        blk, aidx, nik, ikidx, blkik = struct.unpack_from('<iiiii', d, o + 0x34)
        secidx, secframes = struct.unpack_from('<ii', d, o + 0x50)
        if secframes:
            nsec = nframes // secframes + 2
            for s in range(nsec):
                so = o + secidx + s * 8
                sblk, sidx = struct.unpack_from('<ii', d, so)
                if sblk > 0:
                    t = target(sblk, sidx)
                    struct.pack_into('<ii', d, so, 0, t - o)
                    checks.append((t, blocks[sblk][0] + sidx))
        if blk > 0:
            if not secframes:
                t = target(blk, aidx)
                struct.pack_into('<i', d, o + 0x38, t - o)
                checks.append((t, blocks[blk][0] + aidx))
            if ikidx == 0 and blkik:
                t = target(blk, blkik)
                struct.pack_into('<i', d, o + 0x44, t - o)
                checks.append((t, blocks[blk][0] + blkik))
            struct.pack_into('<i', d, o + 0x34, 0)
    d += b'\0' * (base - len(d))
    d += ani
    struct.pack_into('<i', d, 0x160, 0)          # numanimblocks = 0: nothing left to stream
    struct.pack_into('<i', d, 0x4C, len(d))       # header length
    for t, src in checks:
        assert d[t:t + 16] == ani[src:src + 16]
    return bytes(d)

if __name__ == '__main__':
    out = embed(open(sys.argv[1], 'rb').read(), open(sys.argv[2], 'rb').read())
    if out is None:
        print('no anim blocks')
    else:
        open(sys.argv[3], 'wb').write(out); print('ok', len(out))
