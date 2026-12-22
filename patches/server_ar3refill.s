// ar3refill (server.nro, cave 0x814d20): MMod mounted-gun pickup gave no ammo when the player
//   already had an AR3. GiveNamedItem("weapon_ar3") makes nothing for a weapon the player already
//   owns, so its 400 rounds (default_clip) never came. Called instead of the GiveNamedItem
//   "blr x8" in server_newweapons.s detach (0x814b00; x0 = player, x1 = "weapon_ar3", w2 = 0,
//   x8 = GiveNamedItem): gives the weapon, then player->GiveAmmo(400, index of "ar3", false)
//   (CHL2_Player vtable +0x7f8, clamped to the type's max carry: a first pickup gains nothing extra).
//   Ammo index: same lookup as server_tankammo.s (entries 1..count-1, name at +0, stride 0x48).
.global _start
_start:
    stp  x29, x30, [sp, #-0x30]!
    stp  x19, x20, [sp, #0x10]
    stp  x21, x22, [sp, #0x20]
    mov  x19, x0
    blr  x8                         // displaced: GiveNamedItem(player, "weapon_ar3", 0)
    adrp x8, AMMOCOUNT
    ldrsw x20, [x8, #:lo12:AMMOCOUNT]
    mov  w21, #1
    adrp x22, AMMONAMES
    add  x22, x22, #:lo12:AMMONAMES
1:  cmp  x20, x21
    b.le 9f
    adr  x0, s_ar3ammo
    ldr  x1, [x22]
    bl   STRICMP
    cbz  w0, 2f
    add  x21, x21, #1
    add  x22, x22, #0x48
    b    1b
2:  ldr  x8, [x19]                  // GiveAmmo(400, index, false)
    ldr  x8, [x8, #0x7f8]
    mov  x0, x19
    mov  w1, #400
    mov  w2, w21
    mov  w3, #0
    blr  x8
9:  ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret
s_ar3ammo: .asciz "ar3"
