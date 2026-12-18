#!/usr/bin/env python3
"""Merge Valve compiled closed-caption files (VCCD v1). Later inputs override earlier ones.
  ccmerge.py out.dat in1.dat in2.dat ...
"""
import struct, sys

def read_vccd(path):
    d = open(path, 'rb').read()
    magic, ver, nblocks, bsize, dsize, doff = struct.unpack_from('<4siiiii', d, 0)
    assert magic == b'VCCD' and ver == 1, (path, magic, ver)
    out = {}
    for i in range(dsize):
        crc, block, off, ln = struct.unpack_from('<IiHH', d, 24 + i * 12)
        s = doff + block * bsize + off
        out[crc] = d[s:s + ln]
    return out, bsize

def write_vccd(path, entries, bsize=8192):
    blocks = [bytearray()]
    dirents = []
    for crc in sorted(entries):
        data = entries[crc]
        assert len(data) <= bsize
        if len(blocks[-1]) + len(data) > bsize:
            blocks.append(bytearray())
        dirents.append((crc, len(blocks) - 1, len(blocks[-1]), len(data)))
        blocks[-1] += data
    hdr_len = 24 + 12 * len(dirents)
    doff = (hdr_len + 511) & ~511
    out = bytearray(struct.pack('<4siiiii', b'VCCD', 1, len(blocks), bsize, len(dirents), doff))
    for e in dirents:
        out += struct.pack('<IiHH', *e)
    out += b'\0' * (doff - len(out))
    for b in blocks:
        out += b + b'\0' * (bsize - len(b))
    open(path, 'wb').write(out)
    return len(dirents)

def merge(out, inputs):
    ents = {}
    for p in inputs:
        e, _ = read_vccd(p)
        ents.update(e)
    return write_vccd(out, ents)

if __name__ == '__main__':
    print(merge(sys.argv[1], sys.argv[2:]))
