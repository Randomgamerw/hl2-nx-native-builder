// CBaseCombatWeapon::SetActivity (server 0x2a8290) carries the HL2MP/PORTAL hack
//     SetModel(GetWorldModel()); seq = SelectWeightedSequence(act); SetModel(GetViewModel());
// so NPC-held weapons end up with the VIEW model (v_pistol...), whose sequences have no NPC
// fire events (3014/3002...) -> no bullets/damage/sound. Only switch back to the view model
// when the owner is a player. Called from 0x2a8304 in place of "ldr x8, [x8, #0x9a0]":
// x8 = weapon vtable, x19 = weapon; returns the getter in x8 (x0 = weapon, w1 = 0).
.global _start
_start:
    ldr  x9, [x19, #0x5f8]         // m_hOwner
    mov  w10, #-1
    cmp  x9, x10
    b.eq world
    and  x10, x9, #0xfff
    adrp x11, ENTLIST
    add  x11, x11, :lo12:ENTLIST
    add  x10, x11, x10, lsl #5
    ldr  w11, [x10, #0x10]         // serial
    lsr  x9, x9, #12
    cmp  w11, w9
    b.ne world
    ldr  x9, [x10, #8]             // owner entity
    cbz  x9, world
    stp  x29, x30, [sp, #-32]!
    stp  x0, x8, [sp, #16]
    mov  x0, x9
    ldr  x9, [x9]
    ldr  x9, [x9, #0x288]          // IsPlayer
    blr  x9
    mov  w9, w0
    ldp  x0, x8, [sp, #16]
    ldp  x29, x30, [sp], #32
    mov  w1, wzr
    tbz  w9, #0, world
    ldr  x8, [x8, #0x9a0]          // GetViewModel
    ret
world:
    mov  w1, wzr
    ldr  x8, [x8, #0x9a8]          // GetWorldModel
    ret
