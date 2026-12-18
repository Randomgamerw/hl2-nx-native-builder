#!/usr/bin/env python3
"""Add files to a BSP's embedded pak (lump 40). The engine mounts that pak above all game content
while the map is loaded, so it gives a single map its own version of any asset.

Only works when the pak lump is the last thing in the file (true for VBSP output): the existing zip
bytes are kept, new entries are appended and the central directory rewritten, so everything before
the old central directory stays byte-identical (keeps update NSPs small).
"""
import struct, zipfile, io

def add_files(bsp, files):
    """bsp: bytes; files: {zip path: bytes}. Returns new bsp bytes (files already present are replaced
    in the directory, i.e. the new copy wins)."""
    d = bytearray(bsp)
    o, l = struct.unpack_from('<ii', d, 8 + 40 * 16)
    if o + l != len(d):
        # pak is not the last lump (e.g. the entity lump was re-appended): copy it to the end
        pos = (len(d) + 3) & ~3
        d += b'\0' * (pos - len(d)) + d[o:o + l]
        o = pos
    buf = io.BytesIO(bytes(d[o:o + l]))
    z = zipfile.ZipFile(buf)
    keep = [i for i in z.infolist() if i.filename.lower() not in {k.lower() for k in files}]
    if len(keep) != len(z.infolist()):
        # rebuild cleanly when replacing (rare): rewrite the whole zip
        out = io.BytesIO(); nz = zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED)
        for i in keep: nz.writestr(i, z.read(i))
        z.close()
    else:
        z.close(); out = buf; nz = zipfile.ZipFile(out, 'a', zipfile.ZIP_STORED)
    for name, data in sorted(files.items()):
        zi = zipfile.ZipInfo(name, date_time=(2024, 11, 16, 0, 0, 0)); zi.compress_type = zipfile.ZIP_STORED
        nz.writestr(zi, data)
    nz.close()
    blob = out.getvalue()
    d = d[:o] + blob
    struct.pack_into('<ii', d, 8 + 40 * 16, o, len(blob))
    return bytes(d)
