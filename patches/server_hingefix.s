// CPhysHinge::Activate (0x3c2c38) on save restore: with no attached object it reads the
// reference object (x20) - null after loading d1_trainstation_02 from a save -> data abort at
// 0x3c2d34 ("ldr x8, [x20]"). Branch here instead: null -> zero offset, continue at 0x3c2d6c.
.global _start
_start:
    cbz  x20, 1f
    ldr  x8, [x20]                 // displaced
    b    CONT
1:  movi d0, #0
    movi d1, #0
    movi d2, #0
    b    SKIP
entry2:                            // 0x3c2ca8 "ldr x8, [x20]" (attached object present)
    cbz  x20, 1b
    ldr  x8, [x20]
    b    CONT2
