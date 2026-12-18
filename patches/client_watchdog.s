// DEBUG: hang watchdog for real hardware (client.nro).
// The lip-sync hook site (0x149b44) now calls wd_hook, which on its first call starts a
// background thread with raw Horizon SVCs, then tail-calls the lip-sync code (LIPSYNC).
// The thread wakes once per second and reads gpGlobals->framecount (CGlobalVarsBase +4).
// If it has not changed for LIMIT seconds it reads address 0xdead -> data abort ->
// Atmosphere writes a crash report with every thread's registers and call stack.
// State and stack live in bss past the lip-sync table (MOD0 bss_end extended to zero them).
//   STATE+0: started flag  +4: last framecount  +8: stalled seconds
.equ LIMIT, 120
.global _start
_start:
wd_hook:
    adrp x8, STATE
    add  x8, x8, #:lo12:STATE
    ldr  w9, [x8]
    cbnz w9, 9f
    mov  w9, #1
    str  w9, [x8]
    stp  x0, x1, [sp, #-48]!
    stp  x2, x3, [sp, #16]
    stp  x4, x5, [sp, #32]
    adr  x1, wd_thread            // entry
    mov  x2, xzr                  // arg
    adrp x3, STACK_TOP
    add  x3, x3, #:lo12:STACK_TOP // stack top (16-aligned)
    mov  w4, #44                  // priority (same as the main thread)
    mov  w5, #-2                  // default core
    svc  #0x08                    // svcCreateThread -> w0 result, w1 handle
    cbnz w0, 1f
    mov  w0, w1
    svc  #0x09                    // svcStartThread(handle)
1:  ldp  x4, x5, [sp, #32]
    ldp  x2, x3, [sp, #16]
    ldp  x0, x1, [sp], #48
9:  b    LIPSYNC                  // continue with the lip-sync hook (it returns to the caller)

wd_thread:
    adrp x19, STATE
    add  x19, x19, #:lo12:STATE
    adrp x20, GPGLOBALS
2:  movz x0, #0xca00              // 1,000,000,000 ns = 0x3b9aca00
    movk x0, #0x3b9a, lsl #16
    svc  #0x0b                    // svcSleepThread
    ldr  x8, [x20, #:lo12:GPGLOBALS]
    cbz  x8, 2b
    ldr  w9, [x8, #4]             // framecount
    ldr  w10, [x19, #4]
    cmp  w9, w10
    b.ne 3f
    ldr  w11, [x19, #8]
    add  w11, w11, #1
    str  w11, [x19, #8]
    cmp  w11, #LIMIT
    b.lt 2b
    movz x0, #0xdead
    ldr  x0, [x0]                 // deliberate crash -> crash report with all threads
    b    2b
3:  str  w9, [x19, #4]
    str  wzr, [x19, #8]
    b    2b
