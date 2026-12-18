// client.nro lip-sync smoothing.
// C_BaseFlex's viseme code (0x149a70) reads each voice's elapsed time from CVoiceData
// (entity +2244), which the engine sets from the audio mixer's sample position. On the Switch
// the mixer advances in whole, irregularly timed audio buffers, so mouths moved in steps.
// The "ldr s1, [x20, #2244]" at 0x149b44 is replaced by "bl _start", which returns a steady
// per-voice clock:
//   target = engine value + game time since that value last changed (capped 0.25 s)  [in sync]
//   smooth = smooth + frame time, then pulled 15% toward target; re-synced if > 0.3 s off
// so mouths stay in sync with the dialogue but advance smoothly every frame.
//   x20 = &CVoiceData - 2244. Clobbers x8-x11, s2-s7 (written before read in the caller here).
// Table: 16 entries x 32 bytes {key, smooth, last curtime, last engine value, time it changed}
// in bss (zeroed by rtld: MOD0 bss_end extended).
.global _start
_start:
    ldr  s1, [x20, #2244]          // raw elapsed time from the engine
    adrp x8, GPGLOBALS
    ldr  x8, [x8, #:lo12:GPGLOBALS] // -> CGlobalVarsBase
    ldr  s2, [x8, #12]             // now = curtime
    adrp x9, TABLE
    add  x9, x9, #:lo12:TABLE
    ubfx x10, x20, #4, #4          // slot = (addr >> 4) & 15
    add  x9, x9, x10, lsl #5
    ldr  x11, [x9]
    cmp  x11, x20
    b.ne 2f                        // new voice in this slot: start from the engine value
    fmov s5, wzr                   // 0
    // target = raw + clamp(now - tchange, 0, 0.25)
    ldr  s3, [x9, #16]
    fcmp s3, s1
    b.eq 1f
    str  s1, [x9, #16]             // engine value moved: remember when
    str  s2, [x9, #20]
1:  ldr  s4, [x9, #20]
    fsub s4, s2, s4
    fmax s4, s4, s5
    movz w11, #0x3e80, lsl #16     // 0.25
    fmov s6, w11
    fmin s4, s4, s6
    fadd s7, s1, s4                // target
    // smooth += clamp(now - last, 0, 0.1)
    ldr  s3, [x9, #8]
    ldr  s4, [x9, #12]
    fsub s4, s2, s4
    fmax s4, s4, s5
    movz w11, #0x3dcc, lsl #16
    movk w11, #0xcccd              // 0.1
    fmov s6, w11
    fmin s4, s4, s6
    fadd s3, s3, s4
    // pull toward target; re-sync when far off
    fsub s4, s7, s3                // err
    fabs s6, s4
    movz w11, #0x3e99, lsl #16
    movk w11, #0x999a              // 0.3
    fmov s5, w11
    fcmp s6, s5
    b.gt 3f
    movz w11, #0x3e19, lsl #16
    movk w11, #0x999a              // 0.15
    fmov s5, w11
    fmadd s3, s4, s5, s3           // smooth += err * 0.15
    b    4f
3:  fmov s3, s7
4:  str  s3, [x9, #8]
    str  s2, [x9, #12]
    fmov s1, s3
    ret
2:  str  x20, [x9]
    str  s1, [x9, #8]
    str  s2, [x9, #12]
    str  s1, [x9, #16]
    str  s2, [x9, #20]
    ret
