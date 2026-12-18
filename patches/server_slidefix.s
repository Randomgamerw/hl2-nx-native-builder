// Loading d1_canals saves crashed (data abort, server 0x3c171c): CPhysSlideConstraint::Activate
// (0x3c158c) reads the constraint's reference object (x20) and attached object (x0), both from
// the restored physics constraint, without null checks; after a load the reference object is
// null on this 64-bit port (same as CPhysHinge, server_hingefix.s). Hooked at 0x3c171c
// ("ldr x8, [x20]"): if either is null, use a zero offset (positions 0) and continue at 0x3c1750.
.global _start
_start:
    cbz  x20, 1f
    cbz  x0, 1f
    ldr  x8, [x20]                 // displaced
    b    CONT
1:  mov  x21, x0
    stur xzr, [x29, #-0x10]
    stur wzr, [x29, #-8]
    str  xzr, [sp, #0x10]
    str  wzr, [sp, #0x18]
    b    SKIP
