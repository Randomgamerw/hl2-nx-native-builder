// menubg (engine.nro, cave 0x3acbd0): Options > "Menu background" toggle. The startupmenu command
//   (handler 0xae560, run from valve.rc after config.cfg) loads the 3D background map when
//   0xaed80 returns true; with cl_nobg 1 it returns false, so the menu keeps the static
//   materials/console/background01 image and the game reaches the menu without loading a map.
//   cl_nobg is the dead SourceTV cvar tv_nochat (ConVar 0x8e4b08, FCVAR_ARCHIVE | FCVAR_USERINFO,
//   default "0"), renamed. ConVar value: parent (+0x38) -> m_nValue (+0x58).
//   Hooked at 0xae570 ("bl 0xaed80"; x0 is passed through).
.global _start
_start:
    adrp x8, CVAR
    add  x8, x8, #:lo12:CVAR
    ldr  x8, [x8, #0x38]
    ldr  w8, [x8, #0x58]
    cbnz w8, 1f
    b    CHECK
1:  mov  w0, #0
    ret
