// Mounted guns never shot bullets (sound + muzzle flash only): CFuncTank::Spawn (0x52c358) sets
// m_iAmmoType (+0x4b8) only from the "ammotype" keyvalue (+0x4b0). HL2 maps mostly set the old
// "bullet" keyvalue (+0x4a0: 1 small, 2 medium, 3 large) instead, which HL2 maps to Pistol/SMG1/AR2;
// Portal's build lost that, so m_iAmmoType = -1 and CFuncTankGun::Fire (0x52aa78) skips
// FireBullets. Hooked at 0x52c3fc ("str w21, [x19, #0x4b8]"): if -1, resolve from "bullet".
.global _start
_start:
    cmn  w21, #1
    b.ne store
    stp  x29, x30, [sp, #-48]!
    stp  x20, x22, [sp, #16]
    stp  x23, x24, [sp, #32]
    ldr  w9, [x19, #0x4a0]         // m_bulletType
    adr  x20, s_pistol
    cmp  w9, #1
    b.eq look
    adr  x20, s_smg1
    cmp  w9, #2
    b.eq look
    adr  x20, s_ar2
    cmp  w9, #3
    b.ne done
look:                              // same loop as Spawn: entries 1..count-1, name at +0 stride 0x48
    adrp x8, AMMOCOUNT
    ldrsw x22, [x8, #:lo12:AMMOCOUNT]
    mov  w23, #1
    adrp x24, AMMONAMES
    add  x24, x24, :lo12:AMMONAMES
1:  cmp  x22, x23
    b.le done
    ldr  x1, [x24]
    mov  x0, x20
    bl   STRICMP
    cbz  w0, 2f
    add  x23, x23, #1
    add  x24, x24, #0x48
    b    1b
2:  mov  w21, w23
done:
    ldp  x23, x24, [sp, #32]
    ldp  x20, x22, [sp, #16]
    ldp  x29, x30, [sp], #48
store:
    mov  x0, x19                   // displaced sequence: x0 = this, then the original store
    mov  w1, #7
    str  w21, [x19, #0x4b8]
    b    RET
s_pistol: .asciz "Pistol"
s_smg1:   .asciz "SMG1"
s_ar2:    .asciz "AR2"
