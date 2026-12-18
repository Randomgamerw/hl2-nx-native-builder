// SD-card mods for the NX launcher (main), avoiding Atmosphère LayeredFS (which crashes the
// console with this 11 GB romfs). Cave in .text padding at 0x897e0 (nsopatch grows .text).
//  mount: hooked at 0x7a41c ("cbnz w0, 0x7a428" after nn::fs::MountRom("rom") ). On success also
//         nn::fs::MountSdCard("sdmc"), reached as MountRom (GOT 0xb6998) + 0xa460 in the sdk.
//         Then MMod mode: sd:/hl2nx/launch.txt (written by an MMod launcher NRO, one digit
//         1=HL2 2=Ep1 3=Ep2 4=Lost Coast) is read into MODE (0xb9ff0: mapped .bss page tail past MOD0 bss_end 0xb9708, unused) and deleted, so the
//         next normal launch is plain HL2 again.
//  route: hooked at the asset-path resolver entry 0x7c458 ("sub sp, sp, #0x40"; x1 = path):
//         paths "hl2nx/..." (leading '/' allowed, any case) resolve to the "sdmc:/" root, so
//         gameinfo's "/hl2nx/custom/*" = sd:/hl2nx/custom/<mod>/.
//         In MMod mode, ".../portal/gameinfo.txt" resolves to sd:/hl2nx/modes/mmod_<game>/, so
//         that mode's own gameinfo (MMod search paths, its own custom folder) replaces the romfs one.
// The mount part's size must not change: build_hl2nx hooks route at cave + 0x24.
.global _start
_start:
mount:
    cbnz w0, 1f
    adrp x9, GOT_MOUNTROM
    ldr  x9, [x9, #:lo12:GOT_MOUNTROM]
    mov  x10, #0xa460
    add  x9, x9, x10               // MountSdCard = MountRom + 0xa460
    adr  x0, s_sdmc
    blr  x9                        // result ignored (no card / no permission -> no SD mods)
    b    modeinit
1:  b    MOUNT_FAIL
route:
    cbz  x1, orig2
    mov  x9, x1
2:  ldrb w10, [x9]
    cmp  w10, #0x2f                // skip leading '/'
    b.ne 3f
    add  x9, x9, #1
    b    2b
3:  adr  x11, s_key                // "hl2nx/"
    mov  x12, #0
4:  ldrb w13, [x11, x12]
    cbz  w13, match
    ldrb w10, [x9, x12]
    cmp  w10, #0x41
    b.lo 5f
    cmp  w10, #0x5a
    b.hi 5f
    orr  w10, w10, #0x20           // lowercase A-Z
5:  cmp  w10, w13
    b.ne orig
    add  x12, x12, #1
    b    4b
match:                             // x9 + x12 = rest after "hl2nx/"
    add  x9, x9, x12
    adr  x11, s_mmdir              // "custom/hl2mmod[/...]": hidden when MMod is off
    mov  x12, #0
13: ldrb w13, [x11, x12]
    cbz  w13, 14f
    ldrb w10, [x9, x12]
    cmp  w10, #0x41
    b.lo 16f
    cmp  w10, #0x5a
    b.hi 16f
    orr  w10, w10, #0x20
16: cmp  w10, #0x5c                // '' -> '/'
    b.ne 17f
    mov  w10, #0x2f
17: cmp  w10, w13
    b.ne 15f
    add  x12, x12, #1
    b    13b
14: ldrb w10, [x9, x12]
    cbz  w10, 18f
    cmp  w10, #0x2f
    b.eq 18f
    cmp  w10, #0x5c
    b.ne 15f
18: adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    ldrb w10, [x14, #3]            // flag read yet?
    cbnz w10, 19f
    stp  x29, x30, [sp, #-0x60]!
    stp  x0, x1, [sp, #0x10]
    stp  x19, x20, [sp, #0x20]
    str  x21, [sp, #0x30]
    mov  w10, #1
    strb w10, [x14, #3]
    adr  x1, s_cfgmm               // R = save root ("portal/..." resolves into the save data)
    bl   orig2
    mov  x19, x0
    adrp x20, SAVEBUF
    add  x20, x20, #:lo12:SAVEBUF
    adr  x11, s_cfgmm
    bl   build                     // SAVEBUF = R + "portal/save/mmod.txt"
    add  x0, sp, #0x38
    mov  x1, x20
    mov  w2, #1
    bl   PLT_OPEN
    cbnz w0, 20f
    str  xzr, [sp, #0x48]
    add  x0, sp, #0x40
    ldr  x1, [sp, #0x38]
    mov  x2, #0
    add  x3, sp, #0x48
    mov  x4, #1
    bl   PLT_READ
    ldr  x0, [sp, #0x38]
    bl   PLT_CLOSE
    ldrb w10, [sp, #0x48]
    cmp  w10, #0x30                // '0' = MMod off (Options > MMod, client writes cl_mmod)
    cset w10, eq
    adrp x9, MODE
    add  x9, x9, #:lo12:MODE
    strb w10, [x9, #2]
20: ldr  x21, [sp, #0x30]
    ldp  x19, x20, [sp, #0x20]
    ldp  x0, x1, [sp, #0x10]
    ldp  x29, x30, [sp], #0x60
    adrp x14, MODE
    add  x14, x14, #:lo12:MODE
19: ldrb w10, [x14, #2]
    cbz  w10, 15f
    adr  x0, s_off
    ret
15: adr  x0, s_root
    ret
orig:                              // x9 = path without leading '/'
    adrp x14, MODE
    ldrb w14, [x14, #:lo12:MODE]
    cbz  w14, game
    adr  x11, s_save               // MMod mode: "portal/save" or "portal/save/..." -> own folder
    mov  x12, #0
10: ldrb w15, [x11, x12]
    cbz  w15, 11f
    ldrb w10, [x9, x12]
    cmp  w10, #0x41
    b.lo 12f
    cmp  w10, #0x5a
    b.hi 12f
    orr  w10, w10, #0x20
12: cmp  w10, w15
    b.ne gichk
    add  x12, x12, #1
    b    10b
11: ldrb w10, [x9, x12]
    cbz  w10, savepath
    cmp  w10, #0x2f
    b.eq savepath
gichk:
    mov  x12, x9                   // strlen
6:  ldrb w10, [x12], #1
    cbnz w10, 6b
    sub  x12, x12, #1              // -> NUL
    sub  x13, x12, x9
    cmp  x13, #19                  // strlen("portal/gameinfo.txt")
    b.lo orig2
    sub  x12, x12, #19
    adr  x11, s_gi
    mov  x13, #0
7:  ldrb w15, [x11, x13]
    cbz  w15, gi
    ldrb w10, [x12, x13]
    cmp  w10, #0x5c                // '\' -> '/'
    b.ne 8f
    mov  w10, #0x2f
8:  cmp  w10, #0x41
    b.lo 9f
    cmp  w10, #0x5a
    b.hi 9f
    orr  w10, w10, #0x20
9:  cmp  w10, w15
    b.ne orig2
    add  x13, x13, #1
    b    7b
gi: adr  x0, s_modes
    sub  w14, w14, #1
    add  x0, x0, x14, lsl #5       // 32-byte entries
    ret
orig2:
    sub  sp, sp, #0x40             // displaced
    b    ROUTE_RET

// MMod saves: root R = original resolver result (the save storage root); return R + "mmod/",
// so "portal/save/x.sav" lands in <save>:/mmod/portal/save/. The folders are created once.
savepath:
    stp  x29, x30, [sp, #-0x30]!
    stp  x19, x20, [sp, #0x10]
    stp  x21, x22, [sp, #0x20]
    bl   orig2                     // x0/x1 untouched -> x0 = R
    mov  x19, x0
    adrp x20, SAVEBUF
    add  x20, x20, #:lo12:SAVEBUF
    adrp x22, MODE
    add  x22, x22, #:lo12:MODE
    ldrb w10, [x22, #1]            // folders created?
    cbnz w10, 9f
    mov  w10, #1
    strb w10, [x22, #1]
    adr  x11, s_mm0
    bl   build
    mov  x0, x20
    bl   PLT_MKDIR
    adr  x11, s_mm1
    bl   build
    mov  x0, x20
    bl   PLT_MKDIR
    adr  x11, s_mm2
    bl   build
    mov  x0, x20
    bl   PLT_MKDIR
9:  adr  x11, s_mm3
    bl   build
    mov  x0, x20
    ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret
build:                             // SAVEBUF = R (x19) + suffix (x11); leaf
    mov  x21, x20
    mov  x12, x19
1:  ldrb w10, [x12], #1
    cbz  w10, 2f
    strb w10, [x21], #1
    b    1b
2:  ldrb w10, [x11], #1
    strb w10, [x21], #1
    cbnz w10, 2b
    ret

modeinit:
    sub  sp, sp, #0x40
    add  x0, sp, #0x10             // FileHandle
    adr  x1, s_launch
    mov  w2, #1                    // OpenMode_Read
    bl   PLT_OPEN
    cbnz w0, 1f
    str  xzr, [sp, #0x20]
    add  x0, sp, #0x18             // bytes read
    ldr  x1, [sp, #0x10]
    mov  x2, #0
    add  x3, sp, #0x20
    mov  x4, #1
    bl   PLT_READ
    ldr  x0, [sp, #0x10]
    bl   PLT_CLOSE
    ldrb w10, [sp, #0x20]
    sub  w10, w10, #0x31           // '1'..'4' -> 0..3
    cmp  w10, #3
    b.hi 2f
    add  w10, w10, #1
    adrp x9, MODE
    strb w10, [x9, #:lo12:MODE]
2:  adr  x0, s_launch
    bl   PLT_DELETE
1:  add  sp, sp, #0x40
    b    MOUNT_OK

// ---- Game selection (docs/game_split.md), when no MMod launcher mode is active.
// GAME (MODE+4): 0 selector, 1 HL2, 2 Ep1, 3 Ep2, 4 Lost Coast; process memory, so it survives
// the engine's in-process _restart. The client's hl2nx_game callback writes portal/save/game.txt;
// it is consumed (read + deleted) when gameinfo.txt is next opened. A fresh start = selector.
//  ".../portal/gameinfo.txt" -> rom:/nxgames/<game>/portal/gameinfo.txt
//  "portal/save[/...]" (Ep1/Ep2/LC; not game.txt/mmod.txt) -> <save>:/<game>/portal/save/...
game:
    stp  x29, x30, [sp, #-0x60]!
    stp  x0, x1, [sp, #0x10]
    stp  x19, x20, [sp, #0x20]
    stp  x21, x22, [sp, #0x30]
    mov  x22, x9
    adr  x11, s_save               // "portal/save" prefix?
    mov  x12, #0
1:  ldrb w15, [x11, x12]
    cbz  w15, 2f
    ldrb w10, [x9, x12]
    cmp  w10, #0x41
    b.lo 3f
    cmp  w10, #0x5a
    b.hi 3f
    orr  w10, w10, #0x20
3:  cmp  w10, w15
    b.ne ggichk
    add  x12, x12, #1
    b    1b
2:  add  x9, x9, x12
    ldrb w10, [x9]
    cbz  w10, gsave
    cmp  w10, #0x2f
    b.ne ggichk
    add  x9, x9, #1                // exempt: shared flag files
    adr  x11, s_gtxt
    bl   streq
    cbnz w0, gout
    adr  x11, s_mtxt
    bl   streq
    cbnz w0, gout
gsave:
    adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    ldrb w15, [x14, #4]
    sub  w15, w15, #2
    cmp  w15, #2
    b.hi gout                      // HL2 / selector keep portal/save
    ldp  x0, x1, [sp, #0x10]
    bl   orig2                     // x0 = R (save root)
    mov  x19, x0
    adrp x20, SAVEBUF
    add  x20, x20, #:lo12:SAVEBUF
    adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    ldrb w15, [x14, #4]
    sub  w15, w15, #2
    adr  x22, s_gdirs
    mov  w10, #24
    madd x11, x15, x10, x22        // "<game>/portal/save/"
    mov  w10, #1
    lsl  w22, w10, w15             // this game's "folders created" bit
    bl   build                     // SAVEBUF = R + "<game>/portal/save/"
    mov  x12, x19
    mov  x21, x20
7:  ldrb w10, [x12], #1            // x21 = start of the suffix in SAVEBUF
    cbz  w10, 8f
    add  x21, x21, #1
    b    7b
8:  adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    ldrb w12, [x14, #5]
    tst  w12, w22
    orr  w12, w12, w22
    strb w12, [x14, #5]
    mov  x22, x21
    b.ne 11f
9:  ldrb w10, [x21]                // mkdir each "/"-terminated prefix once
    cbz  w10, 11f
    cmp  w10, #0x2f
    b.ne 10f
    strb wzr, [x21]
    mov  x0, x20
    bl   PLT_MKDIR
    mov  w10, #0x2f
    strb w10, [x21]
10: add  x21, x21, #1
    b    9b
11: ldrb w10, [x22], #1            // root = R + "<game>/"
    cmp  w10, #0x2f
    b.ne 11b
    strb wzr, [x22]
    mov  x0, x20
    b    gret
ggichk:
    mov  x9, x22
    mov  x12, x9                   // ends with "portal/gameinfo.txt"?
5:  ldrb w10, [x12], #1
    cbnz w10, 5b
    sub  x12, x12, #1
    sub  x13, x12, x9
    cmp  x13, #19
    b.lo gout
    sub  x9, x12, #19
    adr  x11, s_gi
    bl   streq
    cbz  w0, gout
    ldp  x0, x1, [sp, #0x10]       // consume portal/save/game.txt
    adr  x1, s_gfile
    bl   orig2
    mov  x19, x0
    adrp x20, SAVEBUF
    add  x20, x20, #:lo12:SAVEBUF
    adr  x11, s_gfile
    bl   build
    add  x0, sp, #0x40
    mov  x1, x20
    mov  w2, #1
    bl   PLT_OPEN
    cbnz w0, 6f
    str  xzr, [sp, #0x50]
    add  x0, sp, #0x48
    ldr  x1, [sp, #0x40]
    mov  x2, #0
    add  x3, sp, #0x50
    mov  x4, #1
    bl   PLT_READ
    ldr  x0, [sp, #0x40]
    bl   PLT_CLOSE
    mov  x0, x20
    bl   PLT_DELETE
    ldrb w10, [sp, #0x50]
    sub  w10, w10, #0x30
    cmp  w10, #4
    csel w10, w10, wzr, ls
    adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    strb w10, [x14, #4]
6:  adrp x14, MODE
    add  x14, x14, #:lo12:MODE
    ldrb w10, [x14, #4]
    adr  x0, s_groots
    mov  w11, #24
    madd x0, x10, x11, x0
gret:
    ldp  x21, x22, [sp, #0x30]
    ldp  x19, x20, [sp, #0x20]
    ldp  x29, x30, [sp], #0x60
    ret
gout:
    ldp  x21, x22, [sp, #0x30]
    ldp  x19, x20, [sp, #0x20]
    ldp  x0, x1, [sp, #0x10]
    ldp  x29, x30, [sp], #0x60
    b    orig2
streq:                             // w0 = (x9 string == x11 string, ASCII case-insensitive, '\'=='/'); leaf
    mov  x12, #0
1:  ldrb w15, [x11, x12]
    ldrb w10, [x9, x12]
    cmp  w10, #0x5c
    b.ne 2f
    mov  w10, #0x2f
2:  cmp  w10, #0x41
    b.lo 3f
    cmp  w10, #0x5a
    b.hi 3f
    orr  w10, w10, #0x20
3:  cmp  w10, w15
    b.ne 4f
    add  x12, x12, #1
    cbnz w15, 1b
    mov  w0, #1
    ret
4:  mov  w0, #0
    ret

s_gtxt: .asciz "game.txt"
s_mtxt: .asciz "mmod.txt"
s_gfile: .asciz "portal/save/game.txt"
s_gdirs:                           // Ep1, Ep2, Lost Coast save folders (24 bytes each)
    .ascii "ep1/portal/save/"
    .space 8
    .ascii "ep2/portal/save/"
    .space 8
    .ascii "lostcoast/portal/save/"
    .space 2
s_groots:                          // gameinfo roots by GAME (24 bytes each)
    .ascii "rom:/nxgames/select/"
    .space 4
    .ascii "rom:/nxgames/hl2/"
    .space 7
    .ascii "rom:/nxgames/episodic/"
    .space 2
    .ascii "rom:/nxgames/ep2/"
    .space 7
    .ascii "rom:/nxgames/lostcoast/"
    .space 1
s_sdmc: .asciz "sdmc"
s_root: .asciz "sdmc:/"
s_key:  .asciz "hl2nx/"
s_gi:   .asciz "portal/gameinfo.txt"
s_cfgmm: .asciz "portal/save/mmod.txt"
s_mmdir: .asciz "custom/hl2mmod"
s_off:  .asciz "sdmc:/hl2nx/off/"
s_launch: .asciz "sdmc:/hl2nx/launch.txt"
s_save: .asciz "portal/save"
s_mm0:  .asciz "mmod"
s_mm1:  .asciz "mmod/portal"
s_mm2:  .asciz "mmod/portal/save"
s_mm3:  .asciz "mmod/"
    .p2align 5
s_modes:
    .asciz "sdmc:/hl2nx/modes/mmod_hl2/"
    .p2align 5
    .asciz "sdmc:/hl2nx/modes/mmod_ep1/"
    .p2align 5
    .asciz "sdmc:/hl2nx/modes/mmod_ep2/"
    .p2align 5
    .asciz "sdmc:/hl2nx/modes/mmod_lc/"
