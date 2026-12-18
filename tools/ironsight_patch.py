#!/usr/bin/env python3
"""Apply patches/client_ironsight.bin to an already-built client.nro (build_hl2nx patch_client output).

  ironsight_patch.py IN_client.nro OUT_client.nro

- code in the dead body of CStaticCollisionPolyhedronCache::LevelInitPreEntity (0x37d5c8..0x37dbf0;
  its entry is already "ret" and nothing branches into this range)
- FileWeaponInfo_t::Parse 0x2f0b70 "adrp x1" -> "bl parse"
- CalcViewModelView 0x1027f0 "b <vmoffset apply>" -> "b apply" (superset of client_vmoffset)
- C_BasePlayer::GetFOV 0x3143f8 "ret" -> "b fovhook" (iron-sight FOV narrowing)
- C_BaseCombatWeapon::Precache 0xf346c GetClassname -> clsname (MMod weapons on stock classes load own script)
- cl_mmod: vr_debug_remote_cam_pos_x renamed, default "1", archived, ctor call -> mmodinit
  (change callback writes portal/save/mmod.txt, read by the launcher at boot)
- hl2nx_game: vr_debug_remote_cam_target_x renamed, ctor call -> gameinit (callback writes
  portal/save/game.txt = selected game, read by the launcher; see docs/game_split.md)
- +zoom / -zoom ConCommand callbacks -> zoomdown / zoomup
- dead VR debug cvars renamed: vr_debug_remote_cam_pos_y -> cl_ironsight,
  vr_debug_remote_cam_pos_z -> cl_ironsight_r3 (FCVAR_ARCHIVE, Controller option)
- MOD0 bss_end extended over the iron-sight table (0xd1e580 .. 0xd1ed20; overlaps the debug-only watchdog bss)
"""
import sys, os, struct
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAVE, CAVE_END = 0x37d5c8, 0x37dbf0
APPLY, ZDOWN, ZUP, FOVHOOK, CLSNAME = 0x37d684, 0x37d940, 0x37d978, 0x37d928, 0x37d9d0
MMODINIT, GAMEINIT, S_ONE = 0x37daac, 0x37dab4, 0x37db78
IS_END = 0xd1ed20

def b(src, dst, link=False):
    return struct.pack('<I', (0x94000000 if link else 0x14000000) | (((dst - src) >> 2) & 0x3ffffff))

def adrp_add(at, reg, target):
    pg = (target >> 12) - (at >> 12)
    adrp = 0x90000000 | ((pg & 3) << 29) | (((pg >> 2) & 0x7ffff) << 5) | reg
    add = 0x91000000 | ((target & 0xfff) << 10) | (reg << 5) | reg
    return struct.pack('<II', adrp, add)

def patch(d):
    code = open(os.path.join(PROJ, 'patches', 'client_ironsight.bin'), 'rb').read()
    assert CAVE + len(code) <= CAVE_END
    assert struct.unpack_from('<I', d, CAVE - 4)[0] == 0xd65f03c0, 'LevelInitPreEntity not disabled'
    d[CAVE:CAVE + len(code)] = code
    assert struct.unpack_from('<I', d, 0x2f0b70)[0] == 0x900037e1          # adrp x1, 0x9ec000
    d[0x2f0b70:0x2f0b74] = b(0x2f0b70, CAVE, True)
    w = struct.unpack_from('<I', d, 0x1027f0)[0]
    assert w >> 26 == 0x05, hex(w)                                      # b <vmoffset apply>
    d[0x1027f0:0x1027f4] = b(0x1027f0, APPLY)
    assert d[0x3143f0:0x3143fc] == bytes.fromhex('4068201efd7bc2a8c0035fd6')  # fmaxnm; ldp; ret (GetFOV)
    d[0x3143f8:0x3143fc] = b(0x3143f8, FOVHOOK)
    assert d[0xf346c:0xf3470] == b(0xf346c, 0x143298, True)                   # bl GetClassname (weapon Precache)
    d[0xf346c:0xf3470] = b(0xf346c, CLSNAME, True)
    assert d[0x21c5c:0x21c64] == adrp_add(0x21c5c, 11, 0x235ee0)
    d[0x21c5c:0x21c64] = adrp_add(0x21c5c, 11, ZDOWN)
    assert d[0x21cc4:0x21ccc] == adrp_add(0x21cc4, 11, 0x235fb0)
    d[0x21cc4:0x21ccc] = adrp_add(0x21cc4, 11, ZUP)
    for at, old, new in ((0x9dad5e, b'vr_debug_remote_cam_pos_y', b'cl_ironsight'),
                         (0x9e01c5, b'vr_debug_remote_cam_pos_z', b'cl_ironsight_r3')):
        assert d[at:at + len(old) + 1] == old + b'\0'
        d[at:at + len(old) + 1] = new.ljust(len(old) + 1, b'\0')
    # cl_mmod (Options > MMod): registration at 0x17924..0x1793c
    assert d[0x9f3583:0x9f3583 + 26] == b'vr_debug_remote_cam_pos_x\0'
    d[0x9f3583:0x9f3583 + 26] = b'cl_mmod'.ljust(26, b'\0')
    assert d[0x1792c:0x17934] == adrp_add(0x1792c, 2, 0x9fda93)         # default "0.0"
    d[0x1792c:0x17934] = adrp_add(0x1792c, 2, S_ONE)
    assert struct.unpack_from('<I', d, 0x17938)[0] == 0x2a1f03e3              # mov w3, wzr
    struct.pack_into('<I', d, 0x17938, 0x52801003)                          # FCVAR_ARCHIVE
    assert d[0x1793c:0x17940] == b(0x1793c, 0x3d9328, True)
    d[0x1793c:0x17940] = b(0x1793c, MMODINIT, True)
    assert struct.unpack_from('<I', d, 0x179a0)[0] == 0x2a1f03e3              # mov w3, wzr
    struct.pack_into('<I', d, 0x179a0, 0x52801003)                          # mov w3, #0x80 (archive)
    # hl2nx_game (game selector): registration at 0x179c0..0x179d4
    assert d[0x9eac03:0x9eac03 + 29] == b'vr_debug_remote_cam_target_x\0'
    d[0x9eac03:0x9eac03 + 29] = b'hl2nx_game'.ljust(29, b'\0')
    assert d[0x179d4:0x179d8] == b(0x179d4, 0x3d9328, True)
    d[0x179d4:0x179d8] = b(0x179d4, GAMEINIT, True)
    mod0 = struct.unpack_from('<I', d, 4)[0]
    assert d[mod0:mod0 + 4] == b'MOD0'
    bss_end = mod0 + struct.unpack_from('<i', d, mod0 + 12)[0]
    toff, tsz = struct.unpack_from('<II', d, 0x20)
    bss_lim = toff + tsz + sum(struct.unpack_from('<4I', d, 0x28)[1::2]) + struct.unpack_from('<I', d, 0x38)[0]
    assert bss_end <= 0xd1e580 and IS_END <= bss_lim, (hex(bss_end), hex(bss_lim))
    struct.pack_into('<i', d, mod0 + 12, IS_END - mod0)
    return d

if __name__ == '__main__':
    d = patch(bytearray(open(sys.argv[1], 'rb').read()))
    open(sys.argv[2], 'wb').write(d)
    print('ok')
