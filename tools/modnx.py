#!/usr/bin/env python3
"""Make PC Source model/texture mods NX-ready (output copies, originals untouched).

  modnx.py <mods dir> <out dir> [--max 1024]

Per mod (a folder, or a multi-part VPK set given by its _dir.vpk -> unpacked to a folder):
  * .mdl version 49 -> 48 (header int): the port's engine ships only v44-v48 models.
  * .mdl with external .ani anim blocks -> blocks embedded (tools/mdlembed.py); the NX build
    can't stream .ani (same fix as the stock models).
  * .vtf larger than --max on its longest side -> largest mip levels dropped (no re-encode: a VTF
    already stores every smaller mip). Envmaps / volume / unrecognised layouts are left as is.
  * .mp3 -> .ogg (Vorbis q5): the NX engine has no MP3 decoder and opens <name>.ogg instead.
  * every output path is lowercased (the NX engine lowercases paths before opening them, so
    mixed-case files are never found -> purple/black error material).
Everything else is copied unchanged. Writes <out>/modnx_report.json.
"""
import os, sys, struct, json, shutil
sys.path.insert(0, os.path.dirname(__file__))
import vpk as VPK, mdlembed

BLOCK = {13: 8, 14: 16, 15: 16, 20: 8}                       # DXT1, DXT3, DXT5, DXT1_ONEBITALPHA
BPP = {0: 4, 1: 4, 2: 3, 3: 3, 4: 2, 5: 1, 6: 2, 7: 2, 8: 1, 9: 3, 10: 3, 11: 4, 12: 4, 16: 4, 17: 2,
       18: 2, 19: 2, 21: 4, 22: 2, 23: 4, 24: 8, 25: 8, 26: 4}

def mip_bytes(fmt, w, h):
    if fmt in BLOCK: return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * BLOCK[fmt]
    return w * h * BPP[fmt]

def shrink_vtf(b, maxdim):
    """returns (new bytes, note) or (None, reason)"""
    if b[:4] != b'VTF\0': return None, 'not vtf'
    vmaj, vmin, hsz = struct.unpack_from('<III', b, 4)
    w, h, flags, frames, first = struct.unpack_from('<HHIHH', b, 16)
    fmt = struct.unpack_from('<i', b, 52)[0]; mips = b[56]
    lfmt = struct.unpack_from('<i', b, 57)[0]; lw, lh = b[61], b[62]
    depth = struct.unpack_from('<H', b, 63)[0] if vmin >= 2 else 1
    if max(w, h) <= maxdim: return None, 'small'
    if flags & 0x4000 or depth > 1: return None, 'envmap/volume'
    if fmt not in BLOCK and fmt not in BPP: return None, 'format %d' % fmt
    drop = 0
    while max(w >> drop, h >> drop) > maxdim and mips - drop > 1: drop += 1
    if not drop: return None, 'no mips'
    total = sum(mip_bytes(fmt, max(1, w >> i), max(1, h >> i)) for i in range(mips)) * frames
    keep = sum(mip_bytes(fmt, max(1, w >> i), max(1, h >> i)) for i in range(drop, mips)) * frames
    d = bytearray(b)
    if vmin >= 3:
        nres = struct.unpack_from('<I', b, 0x44)[0]
        hi = None
        for i in range(nres):
            tag, fl, off = struct.unpack_from('<3sBI', b, 0x50 + i * 8)
            if tag == b'\x30\0\0': hi = (i, off)
        if hi is None: return None, 'no hi-res resource'
        start = hi[1]
        later = [struct.unpack_from('<3sBI', b, 0x50 + i * 8) for i in range(nres)]
        if any(not (fl & 2) and off > start for tag, fl, off in later): return None, 'data after hi-res'
    else:
        lowsz = mip_bytes(lfmt, lw, lh) if lw and lh and (lfmt in BLOCK or lfmt in BPP) else 0
        start = hsz + lowsz
    if start + total != len(b): return None, 'size mismatch %d vs %d' % (start + total, len(b))
    d = d[:start + keep]                                    # mips are stored small -> large: cut the tail
    struct.pack_into('<HH', d, 16, max(1, w >> drop), max(1, h >> drop))
    d[56] = mips - drop
    return bytes(d), '%dx%d -> %dx%d' % (w, h, max(1, w >> drop), max(1, h >> drop))

def resample_vtf(b, maxdim):
    """single-mip VTF larger than maxdim (shrink_vtf can't drop levels): decode, box-downscale to
    fit, rebuild the full mip chain, re-encode in the same format (DXT1/DXT5/BGRA8888/I8)."""
    import numpy as np, texture2ddecoder as t2d, etcpak
    from PIL import Image
    vmin, hsz = struct.unpack_from('<II', b, 8)
    w, h, flags, frames = struct.unpack_from('<HHIH', b, 16)
    fmt = struct.unpack_from('<i', b, 52)[0]; mips = b[56]
    lfmt = struct.unpack_from('<i', b, 57)[0]; lw, lh = b[61], b[62]
    if mips != 1 or frames != 1 or flags & 0x4000 or fmt not in (5, 12, 13, 15): return None
    if vmin >= 3:
        nres = struct.unpack_from('<I', b, 0x44)[0]; start = None
        for i in range(nres):
            tag, fl, off = struct.unpack_from('<3sBI', b, 0x50 + i * 8)
            if tag == b'\x30\0\0': start = off
            elif not (fl & 2) and start is not None: return None
        if start is None: return None
    else:
        start = hsz + (mip_bytes(lfmt, lw, lh) if lw and lh and (lfmt in BLOCK or lfmt in BPP) else 0)
    src = b[start:]
    if len(src) != mip_bytes(fmt, w, h): return None
    if fmt == 13: px = np.frombuffer(t2d.decode_bc1(src, w, h), np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]]
    elif fmt == 15: px = np.frombuffer(t2d.decode_bc3(src, w, h), np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]]
    elif fmt == 12: px = np.frombuffer(src, np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]]
    else: px = np.repeat(np.frombuffer(src, np.uint8).reshape(h, w, 1), 4, 2)
    im = Image.fromarray(np.ascontiguousarray(px), 'RGBA')
    s = 1
    while max(w // s, h // s) > maxdim: s *= 2
    nw, nh = max(1, w // s), max(1, h // s)
    levels = []
    lw_, lh_ = nw, nh
    while True:
        levels.append((lw_, lh_));
        if lw_ == 1 and lh_ == 1: break
        lw_, lh_ = max(1, lw_ // 2), max(1, lh_ // 2)
    out = b''
    for mw, mh in reversed(levels):                        # stored smallest -> largest
        a = np.asarray(im.resize((mw, mh), Image.BOX))
        if fmt in (13, 15):
            pw, ph = max(4, (mw + 3) // 4 * 4), max(4, (mh + 3) // 4 * 4)
            p = np.zeros((ph, pw, 4), np.uint8); p[:mh, :mw] = a
            if mw < pw: p[:mh, mw:] = a[:, -1:]
            if mh < ph: p[mh:, :] = p[mh - 1:mh, :]
            out += (etcpak.compress_bc1 if fmt == 13 else etcpak.compress_bc3)(p.tobytes(), pw, ph)
        elif fmt == 12: out += np.ascontiguousarray(a[..., [2, 1, 0, 3]]).tobytes()
        else: out += np.ascontiguousarray(a[..., 0]).tobytes()
    d = bytearray(b[:start]) + out
    struct.pack_into('<HH', d, 16, nw, nh); d[56] = len(levels)
    return bytes(d)

def recolor_vtf(b):
    """ABGR8888 (1) / BGR888 (3) -> BGRA8888 (12): formats no stock texture uses and that the NX
    texture upload doesn't take (purple/black error texture on the model). Lossless byte reorder.
    Only the high-res data (the file tail) changes; the low-res thumbnail keeps its own format."""
    if b[:4] != b'VTF\0': return None
    vmin = struct.unpack_from('<I', b, 8)[0]; hsz = struct.unpack_from('<I', b, 12)[0]
    w, h, flags, frames = struct.unpack_from('<HHIH', b, 16)
    fmt = struct.unpack_from('<i', b, 52)[0]; mips = b[56]
    lfmt = struct.unpack_from('<i', b, 57)[0]; lw, lh = b[61], b[62]
    if fmt not in (1, 3) or flags & 0x4000: return None
    if vmin >= 3:
        nres = struct.unpack_from('<I', b, 0x44)[0]; start = None
        for i in range(nres):
            tag, fl, off = struct.unpack_from('<3sBI', b, 0x50 + i * 8)
            if tag == b'\x30\0\0': start = off
        if start is None: return None
    else:
        start = hsz + (mip_bytes(lfmt, lw, lh) if lw and lh and (lfmt in BLOCK or lfmt in BPP) else 0)
    src = b[start:]
    n = sum(max(1, w >> i) * max(1, h >> i) for i in range(mips)) * frames
    if len(src) != n * BPP[fmt]: return None
    if fmt == 1:                                   # A B G R -> B G R A
        out = bytearray(len(src))
        out[0::4] = src[1::4]; out[1::4] = src[2::4]; out[2::4] = src[3::4]; out[3::4] = src[0::4]
    else:                                          # B G R -> B G R 255
        out = bytearray(b'\xff') * (n * 4)
        out[0::4] = src[0::3]; out[1::4] = src[1::3]; out[2::4] = src[2::3]
    d = bytearray(b[:start]) + out
    struct.pack_into('<i', d, 52, 12)
    return bytes(d)

def iter_mod(path):
    if os.path.isdir(path):
        for dp, _, fns in os.walk(path):
            for fn in fns:
                p = os.path.join(dp, fn)
                yield os.path.relpath(p, path).replace(chr(92), '/'), (lambda p=p: open(p, 'rb').read())
    else:
        ents, _, end = VPK.read_dir(path)
        for e in ents: yield e[0], (lambda e=e: VPK.file_data(path, e, end))

def mp3_to_ogg(data):
    """The NX engine has no MP3 decoder and opens <name>.ogg when a sound asks for <name>.mp3
    (same conversion the build does for the stock music). Returns None if ffmpeg is unavailable."""
    import subprocess, tempfile
    try:
        import imageio_ffmpeg; ff = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None
    fd, src = tempfile.mkstemp(suffix='.mp3'); os.close(fd); dst = src[:-4] + '.ogg'
    try:
        open(src, 'wb').write(data)
        r = subprocess.run([ff, '-v', 'error', '-y', '-i', src, '-c:a', 'libvorbis', '-q:a', '5', dst], capture_output=True)
        return open(dst, 'rb').read() if r.returncode == 0 and os.path.exists(dst) else None
    finally:
        for f in (src, dst):
            if os.path.exists(f): os.remove(f)

def convert(path, out, maxdim, rep):
    files = dict(iter_mod(path))
    lower = {k.lower(): k for k in files}
    st = rep.setdefault('stats', {}); notes = rep.setdefault('notes', [])
    bin_in = bin_out = 0
    for rel, get in sorted(files.items()):
        data = get(); bin_in += len(data); low = rel.lower()
        if low.endswith('.ani'):                            # embedded into its .mdl below; kept anyway
            pass
        if low.endswith('.mdl') and data[:4] == b'IDST':
            ver = struct.unpack_from('<i', data, 4)[0]
            d = bytearray(data)
            if ver == 49:
                struct.pack_into('<i', d, 4, 48); st['mdl_v49_to_48'] = st.get('mdl_v49_to_48', 0) + 1
            if len(d) > 0x168 and struct.unpack_from('<i', d, 0x160)[0]:
                ni = struct.unpack_from('<i', d, 0x15C)[0]
                ani = d[ni:d.index(b'\0', ni)].decode('latin-1').replace(chr(92), '/').lower()
                src = lower.get(ani)
                if src:
                    e = mdlembed.embed(bytes(d), files[src]())
                    if e: d = bytearray(e); st['ani_embedded'] = st.get('ani_embedded', 0) + 1
                else: notes.append('%s: .ani %s not in mod' % (rel, ani))
            data = bytes(d)
        elif low.endswith('.vtf'):
            nb, why = shrink_vtf(data, maxdim)
            if not nb and why == 'no mips':
                nb = resample_vtf(data, maxdim)
                if nb: why = 'resampled'
            if nb: data = nb; st['vtf_shrunk'] = st.get('vtf_shrunk', 0) + 1
            elif why not in ('small',): notes.append('%s: kept (%s)' % (rel, why))
            rb = recolor_vtf(data)
            if rb: data = rb; st['vtf_to_bgra8888'] = st.get('vtf_to_bgra8888', 0) + 1
        elif low.endswith('.mp3'):
            og = mp3_to_ogg(data)
            if og is None:
                notes.append('%s: mp3 not converted (ffmpeg missing or failed); the Switch cannot play mp3' % rel)
            else:
                data = og; rel = rel[:-4] + '.ogg'; st['mp3_to_ogg'] = st.get('mp3_to_ogg', 0) + 1
        elif low.endswith('sound.cache'):
            continue                                          # PC sound cache, lists the .mp3 names
        dst = os.path.join(out, rel.lower())          # NX build lowercases every path it opens
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'wb').write(data); bin_out += len(data)
    rep['mb_in'] = round(bin_in / 2**20, 1); rep['mb_out'] = round(bin_out / 2**20, 1)

def main():
    src, out = sys.argv[1], sys.argv[2]
    maxdim = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 1024
    report = {}
    for name in sorted(os.listdir(src)):
        p = os.path.join(src, name)
        if os.path.isfile(p):
            if not name.lower().endswith('_dir.vpk'): continue
            modname = name[:-8]
        else: modname = name
        modname = modname.lstrip('!').strip().replace('&', 'and').replace(' ', '_').lower()
        print('==', name, '->', modname, flush=True)
        rep = report[modname] = {}
        convert(p, os.path.join(out, modname), maxdim, rep)
        print('  ', {k: v for k, v in rep.items() if k != 'notes'}, 'notes:', len(rep.get('notes', [])), flush=True)
    json.dump(report, open(os.path.join(out, 'modnx_report.json'), 'w'), indent=1)

if __name__ == '__main__':
    main()
