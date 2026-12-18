// First-person stunstick lightning (MMod), client.nro at 0x38abb8: body of ~C_WeaponPortalgun
// (0x38abb0, made "ret"; no portal gun ever exists in HL2).
// HL2's client only draws the stunstick effects on the world model (metrocops), so a player-held
// stick had none. C_WeaponStunStick's ViewModelDrawn slot (vtable 0xb8c878 + 0xc58, was the empty
// base) -> vmdrawn(weapon, viewmodel), called by C_BaseViewModel::DrawModel right after rendering:
//   - while m_bActive (+0xcd0, set by the server's Deploy): two "effects/stunstick" halos at the
//     view model's attachment 1 (same as the world-model glow, 0x330260)
//   - the stock random lightning beam routine (0x3304e0) run on the view model instead of the weapon
.global _start
_start:
vmdrawn:
    ldrb w8, [x0, #0xcd0]           // m_bActive
    cbz  w8, 9f
    stp  x29, x30, [sp, #-0x70]!
    mov  x29, sp
    stp  x19, x20, [sp, #0x10]
    stp  x21, x22, [sp, #0x20]
    str  x23, [sp, #0x30]
    mov  x19, x1                    // view model
    ldr  x8, [x19]                  // GetAttachment(1, origin, angles)
    ldr  x8, [x8, #0x380]
    mov  x0, x19
    mov  w1, #1
    add  x2, sp, #0x38              // origin
    add  x3, sp, #0x48              // angles
    blr  x8
    tbz  w0, #0, 8f
    add  x0, sp, #0x38              // view-model attachments are moved to world-FOV space for
    mov  w1, #1                     //   world effects; this draws in the view-model pass, so undo
    bl   FORMATVMATT                //   it (::FormatViewModelAttachment(origin, inverse = true))
    adrp x21, MATSYS
    ldr  x0, [x21, #:lo12:MATSYS]   // materials->FindMaterial("effects/stunstick", NULL, false, NULL)
    ldr  x8, [x0]
    ldr  x8, [x8, #0x238]
    adr  x1, s_stun
    mov  x2, #0
    mov  w3, #0
    mov  x4, #0
    blr  x8
    mov  x22, x0
    ldr  x0, [x21, #:lo12:MATSYS]   // CMatRenderContextPtr
    ldr  x8, [x0]
    ldr  x8, [x8, #0x310]
    blr  x8
    mov  x23, x0
    ldr  x8, [x23]
    ldr  x8, [x8, #0x10]
    blr  x8
    ldr  x8, [x23]                  // Bind(material, NULL)
    ldr  x8, [x8, #0x48]
    mov  x0, x23
    mov  x1, x22
    mov  x2, #0
    blr  x8
    fmov s0, #1.0                   // halo colour (white)
    str  s0, [sp, #0x54]
    str  s0, [sp, #0x58]
    str  s0, [sp, #0x5c]
    adrp x20, RANDOM
    ldr  x0, [x20, #:lo12:RANDOM]   // DrawHalo(mat, origin, RandomFloat(2, 3), colour, 1)
    ldr  x8, [x0]
    ldr  x8, [x8, #8]
    fmov s0, #2.0
    fmov s1, #3.0
    blr  x8
    fmov s1, #1.0
    mov  x0, x22
    add  x1, sp, #0x38
    add  x2, sp, #0x54
    bl   DRAWHALO
    ldr  x0, [x20, #:lo12:RANDOM]   // DrawHalo(mat, origin, RandomFloat(1, 1.5), colour, 1)
    ldr  x8, [x0]
    ldr  x8, [x8, #8]
    fmov s0, #1.0
    fmov s1, #1.5
    blr  x8
    fmov s1, #1.0
    mov  x0, x22
    add  x1, sp, #0x38
    add  x2, sp, #0x54
    bl   DRAWHALO
    ldr  x8, [x23]                  // ~CMatRenderContextPtr: EndRender, Release
    ldr  x8, [x8, #0x18]
    mov  x0, x23
    blr  x8
    ldr  x8, [x23]
    ldr  x8, [x8, #8]
    mov  x0, x23
    blr  x8
    mov  x0, x19                    // random lightning from the view model's attachment 1
    bl   beams
8:  ldr  x23, [sp, #0x30]
    ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x70
9:  ret
beams:                              // C_WeaponStunStick beam routine 0x3304e0 past its m_bActive
    sub  sp, sp, #0x120             //   check, with x0 = view model (same frame as the original)
    stp  d11, d10, [sp, #0xd0]
    stp  d9, d8, [sp, #0xe0]
    stp  x29, x30, [sp, #0xf0]
    add  x29, sp, #0xf0
    stp  x28, x21, [sp, #0x100]
    stp  x20, x19, [sp, #0x110]
    b    BEAMS_BODY
s_stun: .asciz "effects/stunstick"
