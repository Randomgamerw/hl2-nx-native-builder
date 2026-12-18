// Per-game NPC response rules (see tools/talkersets.py).
// pick:   replaces CDefaultResponseSystem::GetScriptFile (0x252ab0): root rules file by map prefix
//         (gpGlobals = *GPG, mapname at +0x48).
// reload: entry of its LevelInitPreEntity (0x252cdc, x0 = this + 0x580): Clear() + Init() so the
//         rules match the map being loaded, then the displaced instruction and back.
.global _start
_start:
pick:
    adrp x9, GPG
    ldr  x9, [x9, #:lo12:GPG]
    ldr  x9, [x9, #0x48]           // mapname (const char*)
    cbz  x9, dflt
    ldr  w10, [x9]
    movz w11, #0x7065              // "ep1_"
    movk w11, #0x5f31, lsl #16
    cmp  w10, w11
    b.eq ep1
    movz w11, #0x3264              // "d2_l" (d2_lostcoast)
    movk w11, #0x6c5f, lsl #16
    cmp  w10, w11
    b.eq lc
    and  w10, w10, #0xffffff
    movz w11, #0x3164              // "d1_"
    movk w11, #0x5f, lsl #16
    cmp  w10, w11
    b.eq hl2
    add  w11, w11, #0x100          // "d2_"
    cmp  w10, w11
    b.eq hl2
    add  w11, w11, #0x100          // "d3_"
    cmp  w10, w11
    b.eq hl2
dflt:
    adrp x0, DEFAULT
    add  x0, x0, #:lo12:DEFAULT
    ret
hl2: adr x0, s_hl2
    ret
ep1: adr x0, s_ep1
    ret
lc:  adr x0, s_lc
    ret
reload:
    stp  x29, x30, [sp, #-32]!
    stp  x0, x19, [sp, #16]
    sub  x19, x0, #0x580
    mov  x0, x19
    bl   CLEAR
    ldr  x8, [x19]
    ldr  x8, [x8, #0x48]           // Init -> LoadRuleSet(GetScriptFile())
    mov  x0, x19
    blr  x8
    ldp  x0, x19, [sp, #16]
    ldp  x29, x30, [sp], #32
    stp  x29, x30, [sp, #-0x20]!   // displaced
    b    RET
s_hl2: .asciz "scripts/talker_hl2/response_rules.txt"
s_ep1: .asciz "scripts/talker_ep1/response_rules.txt"
s_lc:  .asciz "scripts/talker_lc/response_rules.txt"
