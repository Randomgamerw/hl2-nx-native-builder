#!/usr/bin/env python3
"""Half-Life 2 / Episode One / Episode Two achievements for the Portal NX server.nro.

Portal NX ships Source's achievement manager working on the console (menu entry, unlock popup,
progress saved to save/GameState.txt), but its server only registers Portal's 15 achievements.
This generates patches/server_achievements.s: a replacement creator list for the manager's init
loop (CAchievementMgr init, 0xf6434) that registers the HL2/EP1/EP2 achievements instead.

Each achievement is a 0xc8-byte CBaseAchievement (layout = Source SDK 2013's: name +0x18,
id +0x28, flags +0x2c, goal +0x30, points +0x3c, hidden +0x40, inflictor class +0x48,
inflictor name +0x50, victim class +0x58, attacker class +0x60, component names +0x78,
count +0x80, prefix +0x88, prefix length +0x90) plus a pointer to its table record at +0xc0.
  - map events: Portal's CMapAchievement vtable as is (its Init: flags 0x82, goal 1)
  - others: a heap copy of that vtable with Init replaced by achinit, which sets flags / goal /
    filters / components from the record (the base class does the rest: kill-event filtering,
    component bits, counting, saving, unlocking)
Game-dir filters ("episodic", "ep2") are left off: this port runs every game in one game dir.
The table below is taken from the Source SDK 2013 achievement sources (names, points, hidden).
Achievements that need custom C++ logic in the SDK are not included yet.

Code + records go in the Portal achievement code (dead once the Portal list is replaced):
0x755424..0x756d60, strings in 0x754860..0x7552c4 (Portal's create functions).
"""
import os

KILL, MAP, COMPEV, HASCOMP, SAVEGAME, SAVEGLOBAL, ATKPLAYER, VICENEMY = 1, 2, 4, 0x20, 0x40, 0x80, 0x100, 0x200
PLAYER_KILL_ENEMY = KILL | ATKPLAYER | VICENEMY
KILL_ENEMY = KILL | VICENEMY

# (name, points, hidden)
MAP_EVENTS = [
    ('HL2_HIT_CANCOP_WITHCAN', 5, 1), ('HL2_PUT_CANINTRASH', 5, 1), ('HL2_ESCAPE_APARTMENTRAID', 5, 0),
    ('HL2_BREAK_MINITELEPORTER', 5, 0), ('HL2_GET_CROWBAR', 5, 0), ('HL2_GET_AIRBOAT', 5, 0),
    ('HL2_GET_AIRBOATGUN', 5, 0), ('HL2_FIND_VORTIGAUNTCAVE', 13, 0), ('HL2_KILL_CHOPPER', 10, 0),
    ('HL2_FIND_HEVFACEPLATE', 10, 0), ('HL2_GET_GRAVITYGUN', 5, 0), ('HL2_MAKEABASKET', 2, 0),
    ('HL2_BEAT_CEMETERY', 5, 1), ('HL2_KILL_ENEMIES_WITHCRANE', 5, 0), ('HL2_PIN_SOLDIER_TOBILLBOARD', 5, 0),
    ('HL2_KILL_ODESSAGUNSHIP', 5, 1), ('HL2_BEAT_DONTTOUCHSAND', 20, 0), ('HL2_BEAT_TURRETSTANDOFF2', 10, 0),
    ('HL2_FOLLOWFREEMAN', 10, 0), ('HL2_BEAT_TOXICTUNNEL', 5, 0), ('HL2_BEAT_PLAZASTANDOFF', 10, 0),
    ('HL2_KILL_ALLC1709SNIPERS', 5, 0), ('HL2_BEAT_SUPRESSIONDEVICE', 10, 0),
    ('HL2_BEAT_C1713STRIDERSTANDOFF', 10, 0), ('HL2_BEAT_GAME', 25, 1),
    ('EP1_BEAT_MAINELEVATOR', 5, 0), ('EP1_BEAT_CITADELCORE', 5, 0), ('EP1_BEAT_CITADELCORE_NOSTALKERKILLS', 10, 0),
    ('EP1_BEAT_GARAGEELEVATORSTANDOFF', 10, 0), ('EP1_BEAT_HOSPITALATTICGUNSHIP', 5, 0), ('EP1_BEAT_GAME', 20, 0),
    ('EP2_BEAT_ANTLIONINVASION', 5, 0), ('EP2_BEAT_ANTLIONGUARDS', 5, 1), ('EP2_BEAT_HUNTERAMBUSH', 10, 1),
    ('EP2_KILL_COMBINECANNON', 5, 1), ('EP2_BEAT_RACEWITHDOG', 5, 0), ('EP2_BEAT_ROCKETCACHEPUZZLE', 5, 0),
    ('EP2_BEAT_WHITEFORESTINN', 10, 1), ('EP2_PUT_ITEMINROCKET', 30, 0), ('EP2_BEAT_MISSILESILO2', 5, 1),
    ('EP2_BEAT_OUTLAND12_NOBUILDINGSDESTROYED', 35, 0), ('EP2_BEAT_GAME', 20, 1),
]

LAMBDAS = ('KLEINERSLAB CANALSSTATION VENTCRAWL CANALSTUNNEL SEWERGRATE STEAMPIPE CURVEDROOM SHANTYTOWN '
           'TUNNELLADDER REDBARN ZOMBIEAMBUSH BELOWAPCS COUNTERWEIGHT RAILWAYBRIDGE TUNNELPLATFORMS BANKEDCANAL '
           'CANALWALL CHANNELSPLIT BMEDOCK GENERATORS CARCRUSHERARENA RAVENHOLMATTIC MINETUNNELEXIT COASTSHACK '
           'POISONSHACK GUNSHIPVAN SUICIDECITIZEN RAILROADSHACK COASTABOVEBATTERY SANDSHACK GMANCACHE CELLCACHE '
           'POISONLAUNDRY SODAMACHINE STREETWARDOGWALL STREETWARSHACK STREETWARFENCE FREEWAYTUNNEL DRAWBRIDGE '
           'PLAZAFENCE SEWERSCATWALKS POISONZOMBIEALCOVE PIPEHOPTUNNEL ENDOFC1712B EXITCATWALK').split()

# name, points, hidden, flags, goal, dict(infl=, inflent=, victim=, attacker=, prefix=, comps=)
CUSTOM = [
    ('HL2_FIND_ALLLAMBDAS', 15, 0, HASCOMP | COMPEV | SAVEGLOBAL, len(LAMBDAS),
     dict(prefix='HL2_LAMDACACHE', comps=['HL2_LAMDACACHE_' + c for c in LAMBDAS])),
    ('HL2_KILL_THREEGUNSHIPS', 5, 0, PLAYER_KILL_ENEMY | SAVEGAME, 6, dict(victim='npc_combinegunship')),
    ('EP1_KILL_ENEMIES_WITHSNIPERALYX', 10, 0, KILL_ENEMY | SAVEGAME, 30, dict(inflent='sniper_alyx')),
    ('EP2_KILL_ALLGRUBS', 20, 0, KILL | SAVEGAME, 333, dict(victim='npc_antlion_grub')),
    ('EP2_KILL_HUNTER_WITHFLECHETTES', 10, 0, KILL | SAVEGAME, 1, dict(victim='npc_hunter', infl='hunter_flechette')),
    ('EP2_BREAK_ALLWEBS', 5, 0, HASCOMP | COMPEV | SAVEGLOBAL, 9,
     dict(prefix='EP2_WEBCACHE', comps=['EP2_WEBCACHE_%02d' % i for i in range(1, 10)])),
    ('EP2_FIND_ALLRADARCACHES', 10, 0, HASCOMP | COMPEV | SAVEGLOBAL, 5,
     dict(prefix='EP2_RADARCACHE', comps=['EP2_RADARCACHE_' + c for c in ('VAN', 'SHACK', 'RPG', 'CAVE', 'HANGING')])),
]

ORDER = ['HL2', 'EP1', 'EP2']   # list order (and ids) by game

def table():
    rows = [dict(name=n, pts=p, hide=h, kind=0, flags=0, goal=0, f={}) for n, p, h in MAP_EVENTS]
    rows += [dict(name=n, pts=p, hide=h, kind=1, flags=fl, goal=g, f=f) for n, p, h, fl, g, f in CUSTOM]
    rows.sort(key=lambda r: ORDER.index(r['name'][:3]))
    for i, r in enumerate(rows): r['id'] = i + 1
    return rows

def asm():
    rows = table()
    o = ['// generated by tools/achievements_gen.py - do not edit', '.global _start', '.text', '_start:']
    o += ['''
// achlist: replaces "ldr x20, [x8, #0x850]" (creator list head) at 0xf6438 in the manager's init
//   loop: x20 = a new list of our creators (Portal's list is dropped).
achlist:
    stp  x29, x30, [sp, #-0x60]!
    mov  x29, sp
    stp  x0, x1, [sp, #0x10]
    stp  x2, x3, [sp, #0x20]
    stp  x4, x5, [sp, #0x30]
    stp  x6, x7, [sp, #0x40]
    stp  x21, x22, [sp, #0x50]
    mov  x0, #(NUM * 16)
    bl   NEW
    mov  x20, x0
    adr  x21, thunks
    mov  x22, #0
1:  add  x9, x20, x22, lsl #4           // node i = { create, next }
    add  x10, x21, x22, lsl #3
    add  x22, x22, #1
    add  x11, x9, #16
    cmp  x22, #NUM
    csel x11, xzr, x11, eq
    stp  x10, x11, [x9]
    b.ne 1b
    ldp  x21, x22, [sp, #0x50]
    ldp  x6, x7, [sp, #0x40]
    ldp  x4, x5, [sp, #0x30]
    ldp  x2, x3, [sp, #0x20]
    ldp  x0, x1, [sp, #0x10]
    ldp  x29, x30, [sp], #0x60
    ret

// achcreate(x0 = record) -> new achievement
achcreate:
    stp  x29, x30, [sp, #-0x30]!
    mov  x29, sp
    stp  x19, x20, [sp, #0x10]
    str  x21, [sp, #0x20]
    mov  x19, x0
    mov  x0, #0xc8
    bl   NEW
    mov  x20, x0
    mov  x9, #0
1:  str  xzr, [x20, x9]
    add  x9, x9, #8
    cmp  x9, #0xc8
    b.lt 1b
    adrp x21, MAPVT
    add  x21, x21, #:lo12:MAPVT
    ldrb w9, [x19, #17]                 // kind
    cbz  w9, 3f
    mov  x0, #0x138                     // custom: copy the vtable (with its RTTI header), new Init
    bl   NEW
    sub  x9, x21, #0x10
    mov  x10, #0
2:  ldr  x11, [x9, x10]
    str  x11, [x0, x10]
    add  x10, x10, #8
    cmp  x10, #0x138
    b.lt 2b
    add  x9, x0, #0x10
    adr  x10, achinit
    str  x10, [x9, #0x18]
    b    4f
3:  mov  x9, x21
4:  str  x9, [x20]                      // vtables
    add  x9, x21, #0x138
    str  x9, [x20, #0x10]
    ldrsw x9, [x19, #20]                // name
    add  x9, x19, x9
    str  x9, [x20, #0x18]
    ldr  w9, [x19]                      // id
    str  w9, [x20, #0x28]
    ldr  w9, [x19, #4]                  // points
    str  w9, [x20, #0x3c]
    ldrb w9, [x19, #16]                 // hidden
    strb w9, [x20, #0x40]
    str  x19, [x20, #0xc0]
    mov  x0, x20
    ldr  x21, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret

// achinit(this): Init for non-map achievements, from the record at +0xc0
achinit:
    stp  x29, x30, [sp, #-0x30]!
    mov  x29, sp
    stp  x19, x20, [sp, #0x10]
    stp  x21, x22, [sp, #0x20]
    mov  x19, x0
    ldr  x20, [x19, #0xc0]
    ldr  w9, [x20, #8]                  // flags, goal
    str  w9, [x19, #0x2c]
    ldr  w9, [x20, #12]
    str  w9, [x19, #0x30]
    mov  x10, #0                        // filters: inflictor class, inflictor name, victim, attacker
1:  add  x11, x20, #24
    ldrsw x9, [x11, x10, lsl #2]
    cbz  x9, 2f
    add  x9, x20, x9
    add  x11, x19, #0x48
    str  x9, [x11, x10, lsl #3]
2:  add  x10, x10, #1
    cmp  x10, #4
    b.lt 1b
    ldrb w21, [x20, #18]                // components
    cbz  w21, 9f
    ldrsw x9, [x20, #40]
    add  x9, x20, x9
    str  x9, [x19, #0x88]               // prefix, prefix length
    ldrb w9, [x20, #19]
    str  w9, [x19, #0x90]
    lsl  x0, x21, #3
    bl   NEW
    str  x0, [x19, #0x78]
    str  w21, [x19, #0x80]
    ldrsw x9, [x20, #44]                // NUL-separated names -> pointer array
    add  x9, x20, x9
    mov  x10, #0
3:  str  x9, [x0, x10, lsl #3]
4:  ldrb w11, [x9], #1
    cbnz w11, 4b
    add  x10, x10, #1
    cmp  x10, x21
    b.lt 3b
9:  ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret
''']
    o.append('.equ NUM, %d' % len(rows))
    o.append('thunks:')
    for i, _ in enumerate(rows):
        o += ['    adr  x0, rec%d' % i, '    b    achcreate']
    o.append('.balign 4')
    for i, r in enumerate(rows):
        f = r['f']
        def off(k): return ('s%d_%s - rec%d' % (i, k, i)) if f.get(k) else '0'
        comps = f.get('comps', [])
        o += ['rec%d:' % i,
              '    .word %d, %d, %d, %d' % (r['id'], r['pts'], r['flags'], r['goal']),
              '    .byte %d, %d, %d, %d' % (r['hide'], r['kind'], len(comps), len(f.get('prefix', ''))),
              '    .word s%d_name - rec%d, %s, %s, %s, %s, %s, %s' % (i, i, off('infl'), off('inflent'), off('victim'),
                                                               off('attacker'), off('prefix'), off('comps'))]
    o.append('.section .astr, "ax"')
    for i, r in enumerate(rows):
        f = r['f']
        o.append('s%d_name: .asciz "%s"' % (i, r['name']))
        for k in ('infl', 'inflent', 'victim', 'attacker', 'prefix'):
            if f.get(k): o.append('s%d_%s: .asciz "%s"' % (i, k, f[k]))
    o.append('.text')                    # component name lists go with the code (more room there)
    for i, r in enumerate(rows):
        if r['f'].get('comps'):
            o.append('s%d_comps:' % i)
            o += ['    .asciz "%s"' % c for c in r['f']['comps']]
    return '\n'.join(o) + '\n'

if __name__ == '__main__':
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(here, '..', 'patches', 'server_achievements.s')
    open(p, 'w', newline='\n').write(asm())
    print('wrote', p, len(table()), 'achievements')
