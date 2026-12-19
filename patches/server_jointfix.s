// Repair physics joints that a save restored without their world link.
// Saves made before 1.0.32 stored the world physics object's address as 32 bits (see
// build_hl2nx.py, PhysBlockHeader_t), so every world-attached constraint came back from vphysics
// with a NULL reference object. Saving again keeps it broken (the joint is written with no
// reference), so new saves made from an old one stay broken too (d1_canals_07 ram: the beam's
// ball socket no longer holds it, it drops and drags along the floor).
// A constraint never has a NULL reference object when it is created (world joints use the world
// object), so NULL here can only mean the world link was lost.
// Hooked at 0x3bf29c in CPhysConstraint::ActivateConstraint (0x3bf254), "str x0, [sp, #0x18]",
// right after m_pConstraint->GetReferenceObject() (x0; x19 = this). If it is NULL: destroy the
// restored constraint (physenv->DestroyConstraint, vtable +0xf8, as the server's own constraint
// teardown at 0x3bd778 does), clear m_pConstraint (+0x490) and continue in the create path
// (0x3bf2d0), which rebuilds the joint from the entity's keyvalues like a fresh map load.
.global _start
_start:
    cbz  x0, 1f
    str  x0, [sp, #0x18]           // displaced
    b    CONT
1:  adrp x8, PHYSENV
    ldr  x0, [x8, #:lo12:PHYSENV]
    ldr  x1, [x19, #0x490]
    ldr  x8, [x0]
    ldr  x8, [x8, #0xf8]
    blr  x8
    str  xzr, [x19, #0x490]
    b    CREATE
