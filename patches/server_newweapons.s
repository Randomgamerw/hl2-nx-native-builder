// MMod weapons (server.nro), cave 0x8149c0.
// factory: hooked at the weapon_ar2 factory's InstallFactory call (0xcf0c8 "blr x8";
//   x0 = EntityFactoryDictionary, x1 = CEntityFactory<CWeaponAR2>, x2 = "weapon_ar2").
//   Extra classnames reuse existing weapon classes and load their own scripts/<classname>.txt.
// ammo: replaces the tail call "b AddAmmoType(int values)" (0x77c540) that ends the HL2 ammo
//   table; adds MMod's ammo types (skill_hl2mmod.cfg values).
.global _start
_start:
factory:
    stp  x29, x30, [sp, #-0x20]!
    stp  x0, x1, [sp, #0x10]
    blr  x8                         // displaced: install weapon_ar2
    ldp  x0, x1, [sp, #0x10]
    ldr  x8, [x0]
    ldr  x8, [x8]
    adr  x2, s_ar3
    blr  x8                         // weapon_ar3 -> CWeaponAR2
    ldp  x29, x30, [sp], #0x20
    ret

.global ammo
ammo:
    stp  x29, x30, [sp, #-0x20]!
    str  d8, [sp, #0x10]
    fmov s8, s0                     // physics force of the last stock type
    bl   ADDAMMO                    // displaced
    adr  x0, s_ar3ammo              // AR3: DMG_BULLET, TRACER_LINE_AND_WHIZ, 8 / 6, carry 400
    mov  w1, #2
    mov  w2, #4
    mov  w3, #8
    mov  w4, #6
    mov  w5, #400
    mov  w6, #0
    fmov s0, s8
    bl   ADDAMMO
    adr  x0, s_uranium              // Gauss: DMG_SHOCK, no tracer, 15 / 10, carry 250
    mov  w1, #0x100
    mov  w2, #0
    mov  w3, #15
    mov  w4, #10
    mov  w5, #250
    mov  w6, #0
    fmov s0, s8
    bl   ADDAMMO
    ldr  d8, [sp, #0x10]
    ldp  x29, x30, [sp], #0x20
    ret


// tankuse: CFuncTank::Use, "fire" path (USE_SET, 2.0; called every frame while manned),
//   hooked at 0x5288d0 ("ldr x8, [x19]"; x19 = tank, x20 = player). MMod-style pickup:
//   pressing reload on a mounted gun (when scripts/weapon_ar3.txt exists) releases it, gives weapon_ar3 and removes the gun
//   (func_tank and its parent model, e.g. prop_dynamic bunker_gun01).
.global tankuse
tankuse:
    ldr  w9, [x20, #0xd68]          // m_nButtons
    tbz  w9, #13, 0f                // IN_RELOAD
    adrp x8, FILESYS                // only when the AR3 is installed (MMod content):
    ldr  x0, [x8, #:lo12:FILESYS]   //   filesystem->FileExists("scripts/weapon_ar3.txt")
    ldr  x8, [x0, #8]!
    ldr  x8, [x8, #0x50]
    adr  x1, s_ar3txt
    mov  x2, #0
    blr  x8
    tbnz w0, #0, 1f
0:  ldr  x8, [x19]                  // displaced
    b    USE_RET
1:  mov  x0, x19                    // leave Use like its own epilogue, then detach(tank, player)
    mov  x1, x20
    ldp  x20, x19, [sp, #0x40]
    ldr  x25, [sp, #0x18]
    ldp  x22, x21, [sp, #0x30]
    ldp  x24, x23, [sp, #0x20]
    ldp  x29, x30, [sp, #8]
    ldr  d8, [sp], #0x50
detach:
    stp  x29, x30, [sp, #-0x30]!
    stp  x19, x20, [sp, #0x10]
    str  x21, [sp, #0x20]
    mov  x19, x0
    mov  x20, x1
    bl   STOPCONTROL                // x0 = tank
    mov  x21, #0                    // parent = m_hMoveParent (+0x1f8) resolved
    ldr  x8, [x19, #0x1f8]
    mov  w9, #-1
    cmp  x8, x9
    b.eq 2f
    and  x9, x8, #0xfff
    adrp x10, ENTLIST
    add  x10, x10, #:lo12:ENTLIST
    add  x9, x10, x9, lsl #5
    ldr  w10, [x9, #0x10]
    lsr  x8, x8, #12
    cmp  w10, w8
    b.ne 2f
    ldr  x21, [x9, #8]
2:  ldr  x8, [x20]                  // GiveNamedItem("weapon_ar3", 0)
    ldr  x8, [x8, #0xc98]
    mov  x0, x20
    adr  x1, s_ar3
    mov  w2, #0
    blr  x8
    mov  x0, x19
    mov  x1, #0
    bl   INPUTKILL
    cbz  x21, 3f
    mov  x0, x21
    mov  x1, #0
    bl   INPUTKILL
3:  ldr  x21, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret

// stuncanuse: CHL2_Player::Weapon_CanUse turns a weapon_stunstick into half a battery and removes
//   it. Hooked where that branch starts (0x545f2c "fmov s0, #0.5"; x0 = player, x19 = weapon):
//   in MMod mode (scripts/weapon_ar3.txt exists) it returns true instead, so the stick is picked up.
.global stuncanuse
stuncanuse:
    stp  x0, x1, [sp, #-0x10]!
    adrp x8, FILESYS
    ldr  x0, [x8, #:lo12:FILESYS]
    ldr  x8, [x0, #8]!
    ldr  x8, [x8, #0x50]
    adr  x1, s_ar3txt
    mov  x2, #0
    blr  x8
    and  w9, w0, #1
    ldp  x0, x1, [sp], #0x10
    cbz  w9, 4f
    mov  w0, #1
    b    CANUSE_RET
4:  fmov s0, #0.5                   // displaced
    b    STUN_RET
// sprintidle: MMod sprint animation. CBaseHLCombatWeapon::WeaponIdle (0x5125d0, used by every HL2
//   firearm and the stunstick) is hooked at its entry. While the owner sprints (CHL2_Player
//   m_fIsSprinting, +0x1504) and moves faster than 160 u/s, a weapon whose (view) model has a
//   "sprint" sequence (MMod models only) plays it; when sprinting stops the stock code raises the
//   weapon back to ACT_VM_IDLE (the sequence is played under ACT_VM_IDLE_LOWERED, 0xcb).
.global sprintidle
sprintidle:
    stp  x29, x30, [sp, #-0x30]!
    mov  x29, sp
    stp  x19, x20, [sp, #0x10]
    str  x21, [sp, #0x20]
    mov  x19, x0
    ldr  x8, [x19, #0x5f8]          // owner (m_hOwner)
    mov  w9, #-1
    cmp  x8, x9
    b.eq 7f
    and  x9, x8, #0xfff
    adrp x10, ENTLIST
    add  x10, x10, #:lo12:ENTLIST
    add  x9, x10, x9, lsl #5
    ldr  w10, [x9, #0x10]
    lsr  x8, x8, #12
    cmp  w10, w8
    b.ne 7f
    ldr  x20, [x9, #8]
    cbz  x20, 7f
    add  x9, x20, #0x1000
    ldrb w9, [x9, #0x504]           // m_fIsSprinting (+0x1504)
    cbz  w9, 7f
    ldr  s0, [x20, #0x390]          // m_vecVelocity x, y
    ldr  s1, [x20, #0x394]
    fmul s0, s0, s0
    fmadd s0, s1, s1, s0
    mov  w9, #25600                 // 160^2
    scvtf s1, w9
    fcmp s0, s1
    b.lt 7f
    ldr  x0, [x19, #0x5d0]          // CStudioHdr (weapon model = view model while held)
    cbz  x0, 7f
    ldr  x9, [x0]
    cbz  x9, 7f
    adr  x1, s_sprintseq
    bl   LOOKUPSEQ
    tbnz w0, #31, 7f
    mov  w21, w0
    ldr  w8, [x19, #0x624]          // already the ideal sequence and not finished: keep it
    cmp  w8, w21
    b.ne 6f
    ldr  x8, [x19]
    ldr  x8, [x8, #0x778]           // HasWeaponIdleTimeElapsed
    mov  x0, x19
    blr  x8
    tbz  w0, #0, 8f
6:  mov  x0, x19
    mov  w1, #0xcb
    mov  w2, w21
    bl   playseq
8:  ldr  x21, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret
7:  mov  x0, x19                    // not sprinting: stock WeaponIdle
    ldr  x21, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    stp  x29, x30, [sp, #-0x20]!    // displaced
    b    IDLE_RET
// playseq(weapon, activity, sequence): CBaseCombatWeapon::SetIdealActivity (0x2a552c) with the
//   sequence given instead of SelectWeightedSequence(activity); same frame, joins at 0x2a556c.
playseq:
    str  d8, [sp, #-0x40]!
    stp  x29, x30, [sp, #0x10]
    add  x29, sp, #0x10
    stp  x22, x21, [sp, #0x20]
    stp  x20, x19, [sp, #0x30]
    adrp x8, MDLCACHE
    ldr  x19, [x8, #:lo12:MDLCACHE]
    ldr  x8, [x19]
    ldr  x8, [x8, #0xc8]
    mov  x20, x0
    mov  x0, x19
    mov  w22, w1
    mov  w21, w2
    blr  x8
    mov  w0, w21
    b    PLAYSEQ_BODY
s_sprintseq: .asciz "sprint"
s_ar3:     .asciz "weapon_ar3"
s_ar3txt:  .asciz "scripts/weapon_ar3.txt"
s_ar3ammo: .asciz "ar3"
s_uranium: .asciz "Uranium"

// ammodrain: CHLMachineGun::PrimaryAttack (0x510d98) only takes ammo from the clip; a weapon with
//   no clip (clip_size -1: MMod's AR3, which has no reload) never ran dry. Hooked at 0x510f04
//   ("tbz w0, #0, ..." after UsesClipsForAmmo1(); x19 = weapon, x20 = player, w23 = bullets).
//   No clip: player->RemoveAmmo(min(bullets, ammo), m_iPrimaryAmmoType) and skip the clip code.
.balign 4
.global ammodrain
ammodrain:
    tbnz w0, #0, 1f
    ldr  x8, [x20]                  // GetAmmoCount(type)
    ldr  x8, [x8, #0x810]
    mov  x0, x20
    ldr  w1, [x19, #0x648]
    blr  x8
    cmp  w23, w0
    csel w1, w0, w23, gt
    ldr  x8, [x20]                  // RemoveAmmo(count, type)
    ldr  x8, [x8, #0x800]
    mov  x0, x20
    ldr  w2, [x19, #0x648]
    blr  x8
    b    DRAIN_SKIP
1:  b    DRAIN_CLIP
