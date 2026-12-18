#!/usr/bin/env python3
"""VPK v1/v2 reader.  vpk.py list <x_dir.vpk> [prefix] | extract <x_dir.vpk> <outdir> [prefix,...]"""
import sys, os, struct
def read_dir(path):
    f = open(path, 'rb'); d = f.read()
    sig, ver, tree = struct.unpack_from('<III', d, 0)
    assert sig == 0x55aa1234, 'not vpk'
    hdr = 12 if ver == 1 else 28
    pos = hdr; end = hdr + tree
    def cstr():
        nonlocal pos
        e = d.index(b'\0', pos); s = d[pos:e].decode('latin-1'); pos = e + 1; return s
    ents = []
    while True:
        ext = cstr()
        if not ext: break
        while True:
            dr = cstr()
            if not dr: break
            while True:
                nm = cstr()
                if not nm: break
                crc, pre, arc, off, ln, term = struct.unpack_from('<IHHIIH', d, pos); pos += 18
                predata = d[pos:pos + pre]; pos += pre
                p = (dr.strip() + '/' if dr.strip() not in ('', ' ') else '') + nm + '.' + ext
                ents.append((p.lower(), arc, off, ln, predata))
    return ents, ver, end
def file_data(path, ent, end):
    p, arc, off, ln, pre = ent
    if arc == 0x7fff:
        f = open(path, 'rb'); f.seek(end + off); return pre + f.read(ln)
    a = path.replace('_dir.vpk', '_%03d.vpk' % arc)
    with open(a, 'rb') as f:
        f.seek(off); return pre + f.read(ln)
if __name__ == '__main__':
    cmd, path = sys.argv[1], sys.argv[2]
    ents, ver, end = read_dir(path)
    if cmd == 'list':
        pf = sys.argv[3] if len(sys.argv) > 3 else ''
        print('version', ver, 'entries', len(ents))
        for e in ents:
            if e[0].startswith(pf): print(e[0], e[3] + len(e[4]))
    elif cmd == 'extract':
        out = sys.argv[3]; pfs = sys.argv[4].split(',') if len(sys.argv) > 4 else ['']
        n = 0
        for e in ents:
            if any(e[0].startswith(x) for x in pfs):
                dst = os.path.join(out, e[0]); os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
                open(dst, 'wb').write(file_data(path, e, end)); n += 1
        print('extracted', n)
