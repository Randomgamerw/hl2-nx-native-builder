// client.nro viewmodel position offsets (CS:GO-style viewmodel_offset_x/y/z, FCVAR_ARCHIVE).
//
// _start (init): replaces "bl ConVar::ConVar" for viewmodel_fov in the client's static init
//   (0x2dab0). Runs that constructor (x0..w3 untouched), then constructs three new ConVars in
//   extended bss: viewmodel_offset_x/y/z, default "0", flags 0x80 (archive).
//
// apply: replaces the VR viewmodel-override block of C_BaseViewModel::CalcViewModelView
//   (0x1027f0 "adrp x8,..." -> "b apply"; VR is never active on the Switch). At that point
//   [sp+0..8] = vmorigin, [sp+0x10..0x18] = vmangles (pitch, yaw, roll). Adds
//   right*X + forward*Y + up*Z to vmorigin, then continues at RET (0x1028bc, SetLocalOrigin).
//   The skipped VR block overwrote x0-x18, x21, s0-s11, so those are free here; s8-s11 are
//   callee-saved across sinf/cosf.
.global _start
_start:
    stp  x29, x30, [sp, #-16]!
    mov  x29, sp
    bl   CTOR                       // viewmodel_fov (original call)
    adrp x0, CVX
    add  x0, x0, #:lo12:CVX
    adr  x1, name_x
    adr  x2, zero
    mov  w3, #0x80
    bl   CTOR
    adrp x0, CVY
    add  x0, x0, #:lo12:CVY
    adr  x1, name_y
    adr  x2, zero
    mov  w3, #0x80
    bl   CTOR
    adrp x0, CVZ
    add  x0, x0, #:lo12:CVZ
    adr  x1, name_z
    adr  x2, zero
    mov  w3, #0x80
    bl   CTOR
    ldp  x29, x30, [sp], #16
    ret

.global apply
apply:
    adrp x8, CVX
    ldr  x8, [x8, #:lo12:CVX+0x38]  // m_pParent
    ldr  s8, [x8, #0x54]            // X (right)
    adrp x8, CVY
    ldr  x8, [x8, #:lo12:CVY+0x38]
    ldr  s9, [x8, #0x54]            // Y (forward)
    adrp x8, CVZ
    ldr  x8, [x8, #:lo12:CVZ+0x38]
    ldr  s10, [x8, #0x54]           // Z (up)
    fcmp s8, #0.0
    b.ne 1f
    fcmp s9, #0.0
    b.ne 1f
    fcmp s10, #0.0
    b.ne 1f
    b    RET
1:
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
    // x
    fmul  s0, s21, s18
    fmsub s0, s22, s19, s0          // rx = cr*sy - t1*cy
    fmul  s1, s17, s19              // fx = cp*cy
    fmul  s2, s23, s19
    fmadd s2, s20, s18, s2          // ux = t2*cy + sr*sy
    ldr   s3, [sp, #0x40]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x40]
    // y
    fnmul s0, s22, s18
    fmsub s0, s21, s19, s0          // ry = -t1*sy - cr*cy
    fmul  s1, s17, s18              // fy = cp*sy
    fmul  s2, s23, s18
    fmsub s2, s20, s19, s2          // uy = t2*sy - sr*cy
    ldr   s3, [sp, #0x44]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x44]
    // z
    fnmul s0, s20, s17              // rz = -sr*cp
    fneg  s1, s16                   // fz = -sp
    fmul  s2, s21, s17              // uz = cr*cp
    ldr   s3, [sp, #0x48]
    fmadd s3, s8, s0, s3
    fmadd s3, s9, s1, s3
    fmadd s3, s10, s2, s3
    str   s3, [sp, #0x48]
    add  sp, sp, #0x40
    b    RET

    .p2align 2
deg2rad: .word 0x3c8efa35
name_x: .asciz "viewmodel_offset_x"
name_y: .asciz "viewmodel_offset_y"
name_z: .asciz "viewmodel_offset_z"
zero:   .asciz "0"
