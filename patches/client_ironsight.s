// client.nro iron sights (MMod-style "IronSight" weapon-script block), in the dead body of the
// disabled CStaticCollisionPolyhedronCache::LevelInitPreEntity (0x37d5c8..0x37dbf0).
//
// parse: "bl parse" replaces "adrp x1, 0x9ec000" at 0x2f0b70 in FileWeaponInfo_t::Parse
//   (x19 = FileWeaponInfo_t*, x20 = weapon script KeyValues*). If the script has an IronSight
//   block (FindKey is case-insensitive), its forward/right/up/pitch/yaw/roll/fov/time values are
//   stored in a table keyed by the info pointer.
// apply: replaces client_vmoffset's apply (0x1027f0 "b apply" in CalcViewModelView; x19 = view
//   model, x20 = active weapon or 0, [sp+0..8] vmorigin, [sp+0x10..0x18] vmangles). Blends
//   P 0->1 over "time" seconds while cl_ironsight is set and the weapon has an IronSight block,
//   then adds viewmodel_offset_x/y/z + P*offsets along right/forward/up and P*angles.
//   Switching weapons drops iron sights.
// fovhook: GetFOV's return adds P * "fov" (MMod narrows the view while aiming).
// zoomdown/zoomup: the +zoom/-zoom ConCommand callbacks. With cl_ironsight_r3 set (Controller
//   option), +zoom toggles cl_ironsight instead of the suit zoom.
.global _start
_start:
parse:
    stp  x29, x30, [sp, #-0x40]!
    stp  x21, x22, [sp, #0x10]
    stp  x23, x24, [sp, #0x20]
    mov  x0, x20
    adr  x1, s_iron
    mov  w2, #0
    bl   FINDKEY
    cbz  x0, 9f
    mov  x21, x0                   // IronSight sub-key
    adrp x22, IS
    add  x22, x22, #:lo12:IS
    ldr  w9, [x22]                 // entry count
    add  x23, x22, #0x20
    mov  w10, #0
1:  cmp  w10, w9
    b.hs 2f
    ldr  x11, [x23]
    cmp  x11, x19
    b.eq 3f
    add  x23, x23, #40
    add  w10, w10, #1
    b    1b
2:  cmp  w9, #48
    b.hs 9f
    add  w9, w9, #1
    str  w9, [x22]
    str  x19, [x23]
3:  mov  x24, #0
    adr  x22, s_keys
4:  mov  x0, x21
    mov  x1, x22
    adr  x2, s_zero
    bl   GETSTRING
    bl   ATOF
    fcvt s0, d0
    add  x9, x23, #8
    str  s0, [x9, x24, lsl #2]
5:  ldrb w10, [x22], #1            // next key string
    cbnz w10, 5b
    add  x24, x24, #1
    cmp  x24, #8
    b.lo 4b
9:  ldp  x23, x24, [sp, #0x20]
    ldp  x21, x22, [sp, #0x10]
    ldp  x29, x30, [sp], #0x40
    adrp x1, PARSE_X1              // displaced "adrp x1, 0x9ec000"
    ret

.global apply
apply:
    adrp x12, IS
    add  x12, x12, #:lo12:IS
    mov  x21, #0                   // entry
    mov  x10, #0                   // weapon info
    cbz  x20, 2f
    ldrh w8, [x20, #0xc92]         // m_hWeaponFileInfo (GetWpnData inlined)
    adrp x9, WINFO
    ldrh w9, [x9, #:lo12:WINFO+0x12]
    cmp  w9, w8
    b.ls 2f
    adrp x9, WINFO
    ldr  x9, [x9, #:lo12:WINFO]
    mov  w11, #0x18
    madd x8, x8, x11, x9
    ldr  x10, [x8, #0x10]
    ldr  w9, [x12]
    add  x13, x12, #0x20
1:  cbz  w9, 2f
    ldr  x11, [x13]
    cmp  x11, x10
    b.ne 6f
    mov  x21, x13
    b    2f
6:  add  x13, x13, #40
    sub  w9, w9, #1
    b    1b
2:  ldr  x11, [x12, #8]            // weapon changed -> iron sights off
    cmp  x11, x10
    b.eq 3f
    str  x10, [x12, #8]
    str  wzr, [x12, #4]
    adrp x8, CVI
    ldr  x8, [x8, #:lo12:CVI+0x38]
    str  wzr, [x8, #0x58]
    str  wzr, [x8, #0x54]
3:  fmov s4, wzr                   // "fov" of the current entry -> IS+0x10 (read by fovhook)
    cbz  x21, 30f
    ldr  s4, [x21, #32]
30: str  s4, [x12, #0x10]
    adrp x8, CVI
    ldr  x8, [x8, #:lo12:CVI+0x38]
    ldr  w9, [x8, #0x58]
    fmov s0, wzr                   // target
    cbz  x21, 4f
    cbz  w9, 4f
    fmov s0, #1.0
4:  ldr  s1, [x12, #4]             // P
    adrp x8, GPG
    ldr  x8, [x8, #:lo12:GPG]
    ldr  s2, [x8, #0x10]           // frametime
    ldr  w9, deftime
    fmov s3, w9
    cbz  x21, 5f
    ldr  s4, [x21, #36]            // "time"
    fcmp s4, #0.0
    b.le 5f
    fmov s3, s4
5:  fdiv s2, s2, s3
    fcmp s1, s0
    b.lt 7f
    b.gt 8f
    b    10f
7:  fadd s1, s1, s2
    fmin s1, s1, s0
    b    10f
8:  fsub s1, s1, s2
    fmax s1, s1, s0
10: str  s1, [x12, #4]
    adrp x8, CVX
    ldr  x8, [x8, #:lo12:CVX+0x38]
    ldr  s8, [x8, #0x54]            // X (right)
    adrp x8, CVY
    ldr  x8, [x8, #:lo12:CVY+0x38]
    ldr  s9, [x8, #0x54]            // Y (forward)
    adrp x8, CVZ
    ldr  x8, [x8, #:lo12:CVZ+0x38]
    ldr  s10, [x8, #0x54]           // Z (up)
    cbz  x21, 11f
    ldr  s4, [x21, #12]
    fmadd s8, s1, s4, s8
    ldr  s4, [x21, #8]
    fmadd s9, s1, s4, s9
    ldr  s4, [x21, #16]
    fmadd s10, s1, s4, s10
11: fcmp s8, #0.0
    b.ne 12f
    fcmp s9, #0.0
    b.ne 12f
    fcmp s10, #0.0
    b.ne 12f
    b    RET
12:
    sub  sp, sp, #0x40              // vmorigin now [sp+0x40], vmangles [sp+0x50]
    ldr  w8, deg2rad
    fmov s11, w8
    ldr  s0, [sp, #0x50]            // pitch
    fmul s0, s0, s11
    str  s0, [sp, #0x20]
    bl   SINF
    str  s0, [sp, #0]
    ldr  s0, [sp, #0x20]
    bl   COSF
    str  s0, [sp, #4]
    ldr  s0, [sp, #0x54]            // yaw
    fmul s0, s0, s11
    str  s0, [sp, #0x20]
    bl   SINF
    str  s0, [sp, #8]
    ldr  s0, [sp, #0x20]
    bl   COSF
    str  s0, [sp, #12]
    ldr  s0, [sp, #0x58]            // roll
    fmul s0, s0, s11
    str  s0, [sp, #0x20]
    bl   SINF
    str  s0, [sp, #16]
    ldr  s0, [sp, #0x20]
    bl   COSF
    str  s0, [sp, #20]
    ldp  s16, s17, [sp, #0]         // sp, cp
    ldp  s18, s19, [sp, #8]         // sy, cy
    ldp  s20, s21, [sp, #16]        // sr, cr
    fmul s22, s20, s16              // t1 = sr*sp
    fmul s23, s21, s16              // t2 = cr*sp
    fmul  s0, s21, s18
    fmsub s0, s22, s19, s0          // rx
    fmul  s1, s17, s19              // fx
    fmul  s2, s23, s19
    fmadd s2, s20, s18, s2          // ux
    ldr   s3, [sp, #0x40]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x40]
    fnmul s0, s22, s18
    fmsub s0, s21, s19, s0          // ry
    fmul  s1, s17, s18              // fy
    fmul  s2, s23, s18
    fmsub s2, s20, s19, s2          // uy
    ldr   s3, [sp, #0x44]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x44]
    fnmul s0, s20, s17              // rz
    fneg  s1, s16                   // fz
    fmul  s2, s21, s17              // uz
    ldr   s3, [sp, #0x48]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x48]
    add  sp, sp, #0x40
    cbz  x21, 13f                   // angles += P * (pitch, yaw, roll)
    adrp x12, IS
    add  x12, x12, #:lo12:IS
    ldr  s1, [x12, #4]
    ldr  s4, [x21, #20]
    ldr  s5, [sp, #0x10]
    fmadd s5, s1, s4, s5
    str  s5, [sp, #0x10]
    ldr  s4, [x21, #24]
    ldr  s5, [sp, #0x14]
    fmadd s5, s1, s4, s5
    str  s5, [sp, #0x14]
    ldr  s4, [x21, #28]
    ldr  s5, [sp, #0x18]
    fmadd s5, s1, s4, s5
    str  s5, [sp, #0x18]
13: b    RET

.global fovhook
fovhook:                            // replaces the "ret" of C_BasePlayer::GetFOV (0x3143f8): fov += P * "fov"
    adrp x8, IS
    add  x8, x8, #:lo12:IS
    ldr  s1, [x8, #4]
    ldr  s2, [x8, #0x10]
    fmadd s0, s1, s2, s0
    ret

.global zoomdown
zoomdown:
    adrp x8, CVR3
    ldr  x8, [x8, #:lo12:CVR3+0x38]
    ldr  w9, [x8, #0x58]
    cbz  w9, 1f
    adrp x8, CVI
    ldr  x8, [x8, #:lo12:CVI+0x38]
    ldr  w9, [x8, #0x58]
    cmp  w9, #0
    cset w9, eq
    str  w9, [x8, #0x58]
    scvtf s0, w9
    str  s0, [x8, #0x54]
    ret
1:  b    ZOOMDOWN

.global zoomup
zoomup:
    adrp x8, CVR3
    ldr  x8, [x8, #:lo12:CVR3+0x38]
    ldr  w9, [x8, #0x58]
    cbz  w9, 1f
    ret
1:  b    ZOOMUP

    .p2align 2
deg2rad: .word 0x3c8efa35
deftime: .word 0x3e19999a          // 0.15 s
s_iron:  .asciz "IronSight"
s_zero:  .asciz "0"
s_keys:  .asciz "forward"
         .asciz "right"
         .asciz "up"
         .asciz "pitch"
         .asciz "yaw"
         .asciz "roll"
         .asciz "fov"
         .asciz "time"

// clsname: replaces "bl GetClassname" in C_BaseCombatWeapon::Precache (0xf346c). The client maps
//   a class to one script name (C_WeaponAR2 -> weapon_ar2), so MMod weapons that reuse a stock
//   class (server_newweapons.s) would load the stock script. If the networked world model
//   (m_iWorldModelIndex, +0xc20) is a remapped weapon's model, return its own classname.
    .p2align 2
.global clsname
clsname:
    stp  x29, x30, [sp, #-0x30]!
    stp  x19, x20, [sp, #0x10]
    stp  x21, x22, [sp, #0x20]
    mov  x19, x0
    bl   GETCLASSNAME
    mov  x20, x0
    adr  x21, remap
    mov  x22, x21                   // offsets are relative to remap
1:  ldr  w9, [x21]                  // entry: base name off, world model off, new name off (from remap)
    cbz  w9, 9f
    add  x1, x22, x9                // strcmp(base, name)
    mov  x2, x20
2:  ldrb w10, [x1], #1
    ldrb w11, [x2], #1
    cmp  w10, w11
    b.ne 8f
    cbnz w10, 2b
    adrp x8, MODELINFO
    ldr  x0, [x8, #:lo12:MODELINFO]
    ldr  w9, [x21, #4]
    add  x1, x22, x9
    ldr  x8, [x0]
    ldr  x8, [x8, #0x18]            // GetModelIndex(name)
    blr  x8
    ldr  w9, [x19, #0xc20]
    cmp  w0, #0
    b.lt 8f
    cmp  w9, w0
    b.ne 8f
    ldr  w9, [x21, #8]
    add  x20, x22, x9
    b    9f
8:  add  x21, x21, #12
    b    1b
9:  mov  x0, x20
    ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret

    .p2align 2
remap:
    .word r_ar2 - remap, r_ar3w - remap, r_ar3 - remap
    .word 0
r_ar2:  .asciz "weapon_ar2"
r_ar3w: .asciz "models/weapons/w_ar3.mdl"
r_ar3:  .asciz "weapon_ar3"

// cl_mmod (renamed dead cvar vr_debug_remote_cam_pos_x, default "1", archived; Options > MMod).
// mmodinit replaces its ConVar constructor call and sets a change callback that mirrors the value
// to the save data (portal/save/mmod.txt, next to the saves) ('0'/'1'); the launcher (main_sdmods) reads it at boot and hides
// sd:/hl2nx/custom/hl2mmod when it is '0'. Takes effect on the next start.
    .p2align 2
.global mmodinit
mmodinit:
    adr  x9, mmodcb
    b    cvinit
// hl2nx_game (renamed dead cvar vr_debug_remote_cam_target_x, not archived): the game selector
// menu runs "hl2nx_game 9; hl2nx_game <n>; _restart"; the callback writes '<n>' to
// portal/save/game.txt (0 = selector, 1 HL2, 2 Ep1, 3 Ep2, 4 Lost Coast), which the launcher
// (main_sdmods) reads whenever gameinfo.txt is opened, picking that game's gameinfo + saves.
.global gameinit
gameinit:
    adr  x9, gamecb
cvinit:
    stp  x29, x30, [sp, #-0x20]!
    stp  x19, x9, [sp, #0x10]
    mov  x19, x0
    bl   CVCTOR
    ldr  x8, [sp, #0x18]
    str  x8, [x19, #0x70]           // m_fnChangeCallback
    ldr  x19, [sp, #0x10]
    ldp  x29, x30, [sp], #0x20
    ret
gamecb:
    adr  x1, s_gametxt
    b    wrcb
mmodcb:                             // (IConVar *var, const char *old, float old)
    adr  x1, s_mmodtxt
wrcb:                               // writes '0' + m_nValue to x1 (save path)
    stp  x29, x30, [sp, #-0x30]!
    stp  x19, x20, [sp, #0x10]
    str  x21, [sp, #0x28]
    mov  x21, x1
    ldr  x8, [x0, #8]               // m_pParent
    ldr  w9, [x8, #0x58]            // m_nValue
    add  w9, w9, #0x30
    strb w9, [sp, #0x20]
    adrp x8, FS
    ldr  x19, [x8, #:lo12:FS]
    add  x19, x19, #8               // IBaseFileSystem
    ldr  x8, [x19]
    ldr  x8, [x8, #0x10]            // Open(name, mode, pathID)
    mov  x0, x19
    mov  x1, x21
    adr  x2, s_wb
    adr  x3, s_modpath
    blr  x8
    cbz  x0, 1f
    mov  x20, x0
    ldr  x8, [x19]
    ldr  x8, [x8, #8]               // Write(buf, size, handle)
    mov  x0, x19
    add  x1, sp, #0x20
    mov  w2, #1
    mov  x3, x20
    blr  x8
    ldr  x8, [x19]
    ldr  x8, [x8, #0x18]            // Close(handle)
    mov  x0, x19
    mov  x1, x20
    blr  x8
1:  ldr  x21, [sp, #0x28]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret
.global s_one
s_one:     .asciz "1"
s_mmodtxt: .asciz "save/mmod.txt"
s_gametxt: .asciz "save/game.txt"
s_modpath: .asciz "DEFAULT_WRITE_PATH"
s_wb:      .asciz "wb"
