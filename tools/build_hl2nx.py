#!/usr/bin/env python3
"""Assemble the HL2 (+Ep1/Ep2/Lost Coast) NX build on top of the Portal 1 Switch engine.

  build_hl2nx.py [--out build] [--skip-romfs] [--skip-nsp] [--maps-only-test]

Inputs (defaults match this machine):
  Portal 1 extraction : work/portal1  (exefs, romfs, control) and work/portal1/zip (selected game.zip files)
  PC HL2 install      : --hl2, env HL2NX_HL2, or found in the usual Steam folders (Windows/Linux)
Outputs (in --out): gen/ (generated + patched files), hl2nx.romfs, Half-Life 2 NX.nsp
"""
import os, sys, re, struct, hashlib, shutil, argparse, io, json
sys.path.insert(0, os.path.dirname(__file__))
import vpk as VPK
import mkromfs

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P1 = os.path.join(PROJ, 'work', 'portal1')
EXEFS = os.path.join(P1, 'program_01007bb017812000', 'sec0')
ROMFS = os.path.join(P1, 'program_01007bb017812000', 'sec1')
LOGO = os.path.join(P1, 'program_01007bb017812000', 'sec2')
CTRL = os.path.join(P1, 'control_01007bb017812000', 'sec0')
ZIP = os.path.join(P1, 'zip')
import hostpaths
HL2 = hostpaths.default_hl2()
VERSION = '1.0.36'   # shown in the Switch's software info; matches the last update release
PORTAL_TID = 0x01007BB017812000
TID = 0x0100B1F2E2000000
LANGS = ['english', 'spanish', 'latam', 'french', 'german', 'italian', 'portuguese', 'brazilian', 'russian',
         'japanese', 'koreana', 'schinese', 'tchinese', 'dutch', 'polish', 'czech', 'danish', 'finnish',
         'norwegian', 'swedish', 'hungarian', 'turkish', 'bulgarian', 'greek', 'romanian', 'thai', 'ukrainian']

def log(*a): print(*a, flush=True)
def progress(pct, label):
    """Machine-readable progress line for tools/builder_ui.pyw (0-100)."""
    print('@@PROGRESS %d %s' % (pct, label), flush=True)

# ------------------------------------------------------------------ manifest
class Manifest:
    def __init__(self): self.m = {}
    def add(self, dst, src): self.m[dst.replace('\\', '/').lower()] = src
    def add_tree(self, src_dir, dst_prefix, skip=None):
        n = 0
        for dp, dns, fns in os.walk(src_dir):
            rel_dir = os.path.relpath(dp, src_dir).replace('\\', '/')
            rel_dir = '' if rel_dir == '.' else rel_dir + '/'
            for fn in fns:
                rel = (rel_dir + fn)
                if skip and skip(rel.lower()): continue
                self.add(dst_prefix + rel, os.path.join(dp, fn)); n += 1
        return n
    def remove(self, pred):
        for k in [k for k in self.m if pred(k)]: del self.m[k]

# ------------------------------------------------------------------ binary patches
def fix_ptr_truncation(d, sites):
    """NVIDIA's 64-bit build iterates CUtlFixedLinkedList-style lists (whose indices are element
    pointers) with `int` loop variables: `lsl xT, xS, #32` (null test) / `asr xP, xT, #32`, then
    dereferences xP - a pointer cut to 32 bits. Turn each shift into a plain 64-bit `mov`.
    `sxtw xP, wS` is the same thing in one instruction.
    Sites found with tools/trunc_scan.py and trunc_scan2.py; all are only used as an address."""
    for off in sites:
        i = struct.unpack_from('<I', d, off)[0]
        assert (i & 0xfffffc00) in (0xd3607c00, 0x9360fc00, 0x93407c00), (hex(off), hex(i))
        rd, rn = i & 31, (i >> 5) & 31
        struct.pack_into('<I', d, off, 0xaa0003e0 | (rn << 16) | rd)   # mov xRd, xRn

# server: AI follow behaviour (citizens/cops following, escorting) and one more list walk
SERVER_TRUNC = [0x1e3fb0, 0x1e4044, 0x1e404c, 0x1e5de4, 0x1e5e18, 0x1e5e20, 0x1e60e4, 0x1e6104,
                0x1e610c, 0x1eb988, 0x1eb990, 0x1eb9d0, 0x41c4a8, 0x41c504, 0x41c50c,
                0x1e3b5c, 0x1e4110, 0x41d5a0, 0x41d5c4, 0x41d620]
# ...and the follow manager's stored handle (AI_FollowManagerInfoHandle_t: group +0, int follower +8,
# 4 bytes padding): AddFollower crashed the moment an NPC started following (Dog's roller mine in
# d1_eli_02). Keep the whole pointer when it is stored, reloaded and picked: (site, old, new)
SERVER_FOLLOW = [(0x1e3bf8, 0xb9000a76, 0xf9000676),   # AddFollower: str w22 -> str x22, [x19, #8]
                 (0x1e343c, 0xb9800808, 0xf9400408),   # RemoveFollower: ldrsw -> ldr x8, [x0, #8]
                 (0x1e3468, 0xb9800808, 0xf9400408),
                 (0x1ef4ec, 0xb9810278, 0xf9408278),   # follow goal: ldrsw -> ldr x24, [x19, #0x100]
                 (0x1e403c, 0x1a98b378, 0x9a98b378)]   # RedistributeSlots: csel w24 -> csel x24
# engine CCommandBuffer (0x2b5398.. 0x2b5a40) has the same truncation, but do NOT fix it alone: with
# valid pointers EndProcessingCommands (0x2b5898) can spin forever (Remove(i) then retries i).
# client: active point_camera lookup used when drawing monitors (Breencast)
CLIENT_TRUNC = [0x318ba4, 0x318bac, 0x318bc0]

# Thread-id truncation (tools/tid_scan.py): spin RW locks store the writer thread id in 32 bits
# (`and x1, xTid, #0xffffffff`) but the "do I already own it?" checks compare it against the full
# 64-bit ThreadGetCurrentId(). On hardware thread ids exceed 32 bits, so a thread that holds the
# write lock and re-enters (e.g. the client's deferred abs-position updates triggering a nested
# spatial-partition query) waits on itself forever: the d1_trainstation_01 freeze (main thread in
# CThreadSpinRWLock::LockForRead from client+0x1cc7f8, every other thread idle). Eden's ids fit in
# 32 bits, so it never froze there. Fix: make each compare 32-bit (cmp wA, wB).
TID_CMP32 = {
    'client.nro': [0x1cc7c8, 0x1cca7c],            # C_BaseEntity partition-query lock (OnPreQuery)
    'server.nro': [0x3072b4, 0x30774c],            # server twin of the same lock
    'engine.nro': [0x279808, 0x27a37c],            # inline SpinLockForWrite owner checks
    'filesystem_stdio.nro': [0x4418c],
    'tier0.nro': [0x5728, 0x577c, 0x57c8],         # CThreadSpinRWLock::SpinLockForWrite
}

def fix_tid_cmp(d, sites):
    for off in sites:
        i = struct.unpack_from('<I', d, off)[0]
        assert (i & 0xffe0fc1f) == 0xeb00001f, (hex(off), hex(i))   # cmp xN, xM
        struct.pack_into('<I', d, off, i & 0x7fffffff)                # cmp wN, wM

def patch_stock_nro(gen, name):
    """Stock Portal NRO + thread-id compare fixes (engine, filesystem_stdio, tier0)."""
    d = bytearray(open(os.path.join(ROMFS, 'nro', name), 'rb').read())
    fix_tid_cmp(d, TID_CMP32[name])
    if name == 'engine.nro':
        # Options > Menu background: cl_nobg 1 skips the 3D background map at startup (static image
        # instead, faster boot). cl_nobg is the dead SourceTV cvar tv_nochat (archived), renamed;
        # patches/engine_menubg.s (cave 0x3acbd0) is called instead of startupmenu's check 0xaed80.
        assert d[0x6b3a76:0x6b3a80] == b'tv_nochat\0'
        d[0x6b3a76:0x6b3a80] = b'cl_nobg'.ljust(10, b'\0')
        cave = open(os.path.join(PROJ, 'patches', 'engine_menubg.bin'), 'rb').read()
        assert d[0x3acbd0:0x3acbd0 + len(cave)] == bytes(len(cave))
        d[0x3acbd0:0x3acbd0 + len(cave)] = cave
        assert struct.unpack_from('<I', d, 0xae570)[0] == 0x94000000 | (((0xaed80 - 0xae570) >> 2) & 0x3ffffff)
        struct.pack_into('<I', d, 0xae570, 0x94000000 | (((0x3acbd0 - 0xae570) >> 2) & 0x3ffffff))
    if name == 'filesystem_stdio.nro':
        # gameinfo wildcard search paths (custom/*) never mounted anything: the NX FindFirst
        # emulation (0x1eec0..) opens the folder with nn::fs::OpenDirectory mode 2 (files only),
        # so mod subfolders are never listed. Mode 3 (dirs + files); the entry loop already
        # reports directories (d_type 4), so the engine mounts each custom/<mod> folder and .vpk.
        assert struct.unpack_from('<I', d, 0x1ef70)[0] == 0x52800042           # mov w2, #2
        struct.pack_into('<I', d, 0x1ef70, 0x52800062)                         # mov w2, #3
        # (patches/fs_campaign.s, a per-map search-path reorder, is superseded by the per-game
        #  gameinfo files of the game selector and no longer applied.)
    p = os.path.join(gen, 'nro', name); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(d)
    return p

def patch_server(gen):
    d = bytearray(open(os.path.join(ROMFS, 'nro', 'server.nro'), 'rb').read())
    # PointCameraSetupVisibility (0x3969e0) walks g_InfoCameraLinkList (a CUtlFixedLinkedList, whose
    # indices are element pointers) with an `int` loop index: on 64-bit the pointer is truncated
    # to 32 bits and then dereferenced, corrupting memory on any map with an info_camera_link
    # (Breencast monitors; maps hang with props falling out of the world). The HL2ForSwitch fix
    # NOPs the whole call, which also disables point_camera monitors. Instead keep the full pointer.
    for off, old, new in ((0x396a74, 'd3607d08', None),        # lsl x8, x8, #32   -> nop
                          (0x396a94, 'd3607f88', 'aa1c03e8'),  # lsl x8, x28, #32  -> mov x8, x28
                          (0x396a9c, '9360fd17', 'aa0803f7')): # asr x23, x8, #32  -> mov x23, x8
        cur = struct.unpack_from('<I', d, off)[0]
        assert cur == int(old, 16), (hex(off), hex(cur))
        struct.pack_into('<I', d, off, int(new or 'd503201f', 16))
    assert struct.unpack_from('<I', d, 0x5465D8)[0] >> 26 == 0x25, 'PointCameraSetupVisibility call must stay'
    # CPortal_Player::Spawn (0x7860a8) ends with SetFlashlightEnabled(false) (Portal has no
    # flashlight), so impulse 100 never worked. Enable it instead (HL2 maps can still disable it
    # with the player's DisableFlashlight input).
    assert struct.unpack_from('<I', d, 0x7865e8)[0] == 0xf9458d08          # ldr x8, [x8, #2840] (SetFlashlightEnabled)
    assert struct.unpack_from('<I', d, 0x7865e4)[0] == 0x2a1f03e1          # mov w1, wzr
    struct.pack_into('<I', d, 0x7865e4, 0x52800021)                       # mov w1, #1
    fix_ptr_truncation(d, SERVER_TRUNC)
    for off, old, new in SERVER_FOLLOW:
        assert struct.unpack_from('<I', d, off)[0] == old, hex(off)
        struct.pack_into('<I', d, off, new)
    fix_tid_cmp(d, TID_CMP32['server.nro'])
    # NPCs don't shoot (casings but no bullets/damage/sound): CBaseCombatWeapon::SetActivity has
    # the HL2MP/PORTAL "SetModel(GetViewModel())" hack, so NPC guns carry the v_ model, which has
    # no NPC fire events. Code cave at 0x814120 picks the view model only for player owners.
    cave = open(os.path.join(PROJ, 'patches', 'server_npcwpnmodel.bin'), 'rb').read()
    assert d[0x814120:0x814120 + len(cave)] == bytes(len(cave))
    d[0x814120:0x814120 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0x2a8304)[0] == 0xf944d108          # ldr x8, [x8, #0x9a0]
    struct.pack_into('<I', d, 0x2a8304, 0x94000000 | (((0x814120 - 0x2a8304) >> 2) & 0x3ffffff))  # bl cave
    # d1_trainstation_02 crashes on load (stack overflow, any stack size): Portal's
    # CStaticCollisionPolyhedronCache::LevelInitPreEntity (0x7abc34) turns every static prop's
    # collision into polyhedrons for portal clipping, and GeneratePolyhedronFromPlanes loops
    # forever (alloca per edge) on one HL2 prop. Only portals use the cache -> skip it (ret).
    assert struct.unpack_from('<I', d, 0x7abc34)[0] == 0xfc190fe8           # str d8, [sp, #-0x70]!
    struct.pack_into('<I', d, 0x7abc34, 0xd65f03c0)
    # NPC speech: HL2/Ep1 maps got Ep2's response rules (unified search path). Cave 0x814200
    # (patches/server_talker.s) picks scripts/talker_{hl2,ep1,lc}/response_rules.txt by map
    # prefix (files from tools/talkersets.py) and reloads the rules at every level init.
    cave = open(os.path.join(PROJ, 'patches', 'server_talker.bin'), 'rb').read()
    assert d[0x814200:0x814200 + len(cave)] == bytes(len(cave))
    d[0x814200:0x814200 + len(cave)] = cave
    def b(src, dst): return 0x14000000 | (((dst - src) >> 2) & 0x3ffffff)
    assert struct.unpack_from('<I', d, 0x252ab0)[0] == 0xd0005600           # adrp x0 (GetScriptFile)
    struct.pack_into('<I', d, 0x252ab0, b(0x252ab0, 0x814200))
    assert struct.unpack_from('<I', d, 0x252cdc)[0] == 0xa9be7bfd           # stp x29, x30, [sp, #-0x20]!
    struct.pack_into('<I', d, 0x252cdc, b(0x252cdc, 0x814284))
    # Loading d1_trainstation_02 from a save crashed (data abort, server 0x3c2d34): on restore
    # CPhysHinge::Activate (0x3c2c38) dereferences the constraint's reference object, which is
    # null there. Cave 0x814340 (patches/server_hingefix.s) skips the hinge-sound offset instead.
    cave = open(os.path.join(PROJ, 'patches', 'server_hingefix.bin'), 'rb').read()
    assert d[0x814340:0x814340 + len(cave)] == bytes(len(cave))
    d[0x814340:0x814340 + len(cave)] = cave
    for site, stub in ((0x3c2d34, 0x814340), (0x3c2ca8, 0x81435c)):
        assert struct.unpack_from('<I', d, site)[0] == 0xf9400288           # ldr x8, [x20]
        struct.pack_into('<I', d, site, b(site, stub))
    # Same restore bug in CPhysSlideConstraint::Activate (0x3c158c): loading d1_canals saves
    # crashed at 0x3c171c. Cave 0x814380 (patches/server_slidefix.s): zero offset when null.
    cave = open(os.path.join(PROJ, 'patches', 'server_slidefix.bin'), 'rb').read()
    assert d[0x814380:0x814380 + len(cave)] == bytes(len(cave))
    d[0x814380:0x814380 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0x3c171c)[0] == 0xf9400288               # ldr x8, [x20]
    struct.pack_into('<I', d, 0x3c171c, b(0x3c171c, 0x814380))
    # ROOT CAUSE of the two crashes above, and of world-attached physics joints breaking after a
    # save loads (d1_canals_07 ram swinging low and sticking in the floor): the physics save block
    # header PhysBlockHeader_t stores the world physics object's address as FIELD_INTEGER, count 1
    # (as in the Source SDK), i.e. only its low 32 bits. CPhysSaveRestoreBlockHandler::Restore
    # (0x3f1f24) hands vphysics {old world pointer -> new world object} so every constraint that
    # saved the world as its reference object is re-attached. On the Switch the heap sits above
    # 4 GB, so the truncated old pointer never matches and those constraints come back with no
    # world reference. Count 2 = all 8 bytes.
    # typedescription_t at 0xe8da68: fieldType @0, name @8, offset @0x10, fieldSize @0x18.
    # (the name pointer @8 is filled by a relocation at load time; the name is at 0xd151ba)
    TD = 0xe8da68
    assert struct.unpack_from('<i', d, TD)[0] == 5                             # FIELD_INTEGER
    assert struct.unpack_from('<i', d, TD + 0x10)[0] == 8                      # offset of pWorldObject
    assert struct.unpack_from('<hh', d, TD + 0x18) == (1, 2)                   # count 1, FTYPEDESC_SAVE
    assert d[0xd151ba:0xd151c7] == b'pWorldObject\0'
    struct.pack_into('<h', d, TD + 0x18, 2)
    # Saves made before that fix still restore world joints with a NULL reference object, and
    # saving again keeps them broken. CPhysConstraint::ActivateConstraint (0x3bf254) keeps any
    # restored constraint as-is; cave 0x8143c0 (patches/server_jointfix.s) destroys one whose
    # reference object is NULL and rebuilds it from the entity like a fresh map load.
    cave = open(os.path.join(PROJ, 'patches', 'server_jointfix.bin'), 'rb').read()
    assert d[0x8143c0:0x8143c0 + len(cave)] == bytes(len(cave))
    d[0x8143c0:0x8143c0 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0x3bf29c)[0] == 0xf9000fe0               # str x0, [sp, #0x18]
    struct.pack_into('<I', d, 0x3bf29c, b(0x3bf29c, 0x8143c0))
    # Mounted guns (func_tank) couldn't be grabbed: Portal's player use code asks its own
    # CPortal_Player::FindUseEntity (0x78d74c), which never picks a func_tank. Call HL2's
    # CBasePlayer::FindUseEntity (0x2deffc) there instead (0x78aebc "blr x8" -> bl).
    # Red damage tint: CPortal_Player's think sends a red ScreenFade every tick while health <
    # max and the regeneration delay hasn't passed. HL2 mode sets sv_regeneration_wait_time
    # 999999, so the tint stayed until healed to 100. Drop the fade (0x7896c4 bl -> nop).
    assert struct.unpack_from('<I', d, 0x7896c4)[0] == 0x97f49b6b                # bl ScreenFade
    struct.pack_into('<I', d, 0x7896c4, 0xd503201f)
    assert struct.unpack_from('<I', d, 0x78aebc)[0] == 0xd63f0100                # blr x8
    struct.pack_into('<I', d, 0x78aebc, 0x94000000 | (((0x2deffc - 0x78aebc) >> 2) & 0x3ffffff))
    # ...and fired no bullets: m_iAmmoType comes only from "ammotype"; HL2 maps use "bullet".
    cave = open(os.path.join(PROJ, 'patches', 'server_tankammo.bin'), 'rb').read()
    assert d[0x814900:0x814900 + len(cave)] == bytes(len(cave))
    d[0x814900:0x814900 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0x52c3fc)[0] == 0xb904ba75                # str w21, [x19, #0x4b8]
    struct.pack_into('<I', d, 0x52c3fc, b(0x52c3fc, 0x814900))
    patch_newweapons(d)
    p = os.path.join(gen, 'nro', 'server.nro'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(d)
    return p

def patch_newweapons(d):
    # MMod weapons: extra entity factories (patches/server_newweapons.s, cave 0x8149c0) hooked at
    # the weapon_ar2 InstallFactory call; weapon_ar3 reuses CWeaponAR2 with its own script.
    cave = open(os.path.join(PROJ, 'patches', 'server_newweapons.bin'), 'rb').read()
    assert 0x8149c0 + len(cave) <= 0x815000 and d[0x8149c0:0x8149c0 + len(cave)] == bytes(len(cave))
    d[0x8149c0:0x8149c0 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0xcf0c8)[0] == 0xd63f0100                  # blr x8 (InstallFactory)
    struct.pack_into('<I', d, 0xcf0c8, 0x94000000 | (((0x8149c0 - 0xcf0c8) >> 2) & 0x3ffffff))
    # ...and MMod's ammo types ("ar3", "Uranium") after HL2's last one (tail call at 0x77c540).
    assert struct.unpack_from('<I', d, 0x77c540)[0] == 0x14000000 | (((0x279590 - 0x77c540) >> 2) & 0x3ffffff)
    struct.pack_into('<I', d, 0x77c540, 0x14000000 | (((0x8149e8 - 0x77c540) >> 2) & 0x3ffffff))
    # ...and MMod's mounted-gun pickup: reload while manning a func_tank gives weapon_ar3 and
    # removes the gun (hook in CFuncTank::Use's per-frame USE_SET path, 0x5288d0).
    assert struct.unpack_from('<I', d, 0x5288d0)[0] == 0xf9400268                  # ldr x8, [x19]
    struct.pack_into('<I', d, 0x5288d0, 0x14000000 | (((0x814a4c - 0x5288d0) >> 2) & 0x3ffffff))
    # ...and the stunstick: CHL2_Player::Weapon_CanUse turns it into half a battery; in MMod mode
    # it is picked up as a weapon instead (hook at that branch, 0x545f2c).
    assert struct.unpack_from('<I', d, 0x545f2c)[0] == 0x1e2c1000                  # fmov s0, #0.5
    struct.pack_into('<I', d, 0x545f2c, 0x14000000 | (((0x814b30 - 0x545f2c) >> 2) & 0x3ffffff))
    # ...and MMod's sprint animation (models with a "sprint" sequence): CBaseHLCombatWeapon::WeaponIdle.
    assert struct.unpack_from('<I', d, 0x5125d0)[0] == 0xa9be7bfd                  # stp x29, x30, [sp, #-0x20]!
    struct.pack_into('<I', d, 0x5125d0, 0x14000000 | (((0x814b6c - 0x5125d0) >> 2) & 0x3ffffff))
    # ...and ammo use for clipless machine guns (MMod AR3): CHLMachineGun::PrimaryAttack's
    # "not UsesClipsForAmmo1 -> skip clip code" branch -> ammodrain (0x814cd4).
    assert struct.unpack_from('<I', d, 0x510f04)[0] == 0x36000240                  # tbz w0, #0, 0x510f4c
    struct.pack_into('<I', d, 0x510f04, 0x14000000 | (((0x814cd4 - 0x510f04) >> 2) & 0x3ffffff))
    # ...and grabbing a mounted gun when the AR3 is already owned refills its ammo (GiveNamedItem
    # gives nothing for an owned weapon): detach's GiveNamedItem call -> ar3refill (0x814d20).
    cave = open(os.path.join(PROJ, 'patches', 'server_ar3refill.bin'), 'rb').read()
    assert d[0x814d20:0x814d20 + len(cave)] == bytes(len(cave)) and 0x814d20 + len(cave) <= 0x815000
    d[0x814d20:0x814d20 + len(cave)] = cave
    assert struct.unpack_from('<I', d, 0x814b00)[0] == 0xd63f0100                  # blr x8 (GiveNamedItem)
    struct.pack_into('<I', d, 0x814b00, 0x94000000 | (((0x814d20 - 0x814b00) >> 2) & 0x3ffffff))
    # HL2 / EP1 / EP2 achievements (tools/achievements_gen.py -> patches/server_achievements.s):
    # the achievement manager's init loop takes its creator list from achlist instead of Portal's.
    # Code goes over Portal's achievement classes (unused once that list is dropped), strings over
    # Portal's achievement create functions; the generic CMapAchievement (0x7552c4..0x755424) stays.
    import hashlib
    assert hashlib.sha1(d[0x754860:0x7552c4]).hexdigest() == '7e9b6c29f5bf1fc29b9f70bd9871bbcd4f86a91d'
    assert hashlib.sha1(d[0x755424:0x756d60]).hexdigest() == '876d691039b66f5afbb93eb6ae77966f54232881'
    code = open(os.path.join(PROJ, 'patches', 'server_achievements.bin'), 'rb').read()
    strs = open(os.path.join(PROJ, 'patches', 'server_achievements_str.bin'), 'rb').read()
    assert len(code) <= 0x756d60 - 0x755424 and len(strs) <= 0x7552c4 - 0x754860
    d[0x755424:0x755424 + len(code)] = code
    d[0x754860:0x754860 + len(strs)] = strs
    assert struct.unpack_from('<I', d, 0xf6438)[0] == 0xf9442914                  # ldr x20, [x8, #0x850]
    struct.pack_into('<I', d, 0xf6438, 0x94000000 | (((0x755424 - 0xf6438) >> 2) & 0x3ffffff))

def scheme_x360_to_nx(cs):
    """Console font values for the Switch's scheme parser (it treats [$WIN32] and [$X360] as false).
    Blocks where NVIDIA already wrote [$NX] entries (crosshairs, hint text) keep only theirs."""
    assert '[$X360]' in cs
    blocks = list(re.finditer(r'\n\t\t(\w+)([^\n{]*)\n\t\t\{.*?\n\t\t\}', cs, re.S))
    nx_named = {m.group(1) for m in blocks if '[$NX]' in m.group(2)}
    out, pos = [], 0
    for m in blocks:
        b = m.group(0)
        if '[$X360]' in m.group(2) and m.group(1) in nx_named: pass        # NVIDIA has an NX block
        elif '[$NX]' not in b: b = b.replace('[$X360]', '[$NX]').replace('[!$X360]', '[!$NX]')
        out.append(cs[pos:m.start()] + b); pos = m.end()
    return ''.join(out) + cs[pos:]

def patch_client(gen):
    """Lip-sync smoothing (patches/client_lipsync.s): C_BaseFlex reads each voice's elapsed time,
    which the engine only advances once per audio-mixer buffer on the Switch, so every mouth moved
    at ~10 fps. The read at 0x149b44 now calls a hook that extrapolates it with gpGlobals->curtime."""
    d = bytearray(open(os.path.join(ROMFS, 'nro', 'client.nro'), 'rb').read())
    CAVE, HOOK, TABLE, TABLE_END = 0x583bb0, 0x149b44, 0xd1e1e0, 0xd1e3e0
    code = open(os.path.join(PROJ, 'patches', 'client_lipsync.bin'), 'rb').read()
    toff, tsz = struct.unpack_from('<II', d, 0x20)
    assert CAVE + len(code) <= toff + tsz and d[CAVE:toff + tsz] == bytes(toff + tsz - CAVE), 'cave not free'
    assert struct.unpack_from('<I', d, HOOK)[0] == 0xbd48c681          # ldr s1, [x20, #2244]
    d[CAVE:CAVE + len(code)] = code
    struct.pack_into('<I', d, HOOK, 0x94000000 | (((CAVE - HOOK) >> 2) & 0x3ffffff))   # bl cave
    if os.environ.get('HL2NX_WATCHDOG'):
        # DEBUG (patches/client_watchdog.s): a thread that crashes the game when the main loop's
        # framecount stops for 120 s, so Atmosphere writes a crash report with every thread's stack.
        WD, WD_BSS_END = 0x583c90, 0xd1ed00
        wd = open(os.path.join(PROJ, 'patches', 'client_watchdog.bin'), 'rb').read()
        assert WD >= CAVE + len(code) and WD + len(wd) <= toff + tsz and d[WD:WD + len(wd)] == bytes(len(wd))
        d[WD:WD + len(wd)] = wd
        struct.pack_into('<I', d, HOOK, 0x94000000 | (((WD - HOOK) >> 2) & 0x3ffffff))   # bl watchdog hook
        TABLE_END = WD_BSS_END
    fix_ptr_truncation(d, CLIENT_TRUNC)
    fix_tid_cmp(d, TID_CMP32['client.nro'])
    # Same 32-bit world pointer as the server's PhysBlockHeader_t (see patch_server): the client's
    # physics save block (client-side physics objects) saves pWorldObject as FIELD_INTEGER x1.
    TD = 0xb37910
    assert struct.unpack_from('<i', d, TD)[0] == 5 and struct.unpack_from('<i', d, TD + 0x10)[0] == 8
    assert struct.unpack_from('<hh', d, TD + 0x18) == (1, 2) and struct.unpack_from('<i', d, TD + 0x48)[0] == 8
    struct.pack_into('<h', d, TD + 0x18, 2)
    # Red damage tint that only fades when healed (Portal's health-weighted cc_death colour
    # correction; HL2 has none). The neutral override file wasn't the one read, so instead the
    # player never keeps the cc handle (0x353998 str x0 -> str xzr): every use null-checks it.
    assert struct.unpack_from('<I', d, 0x353998)[0] == 0xf90e6660               # str x0, [x19, #0x1cc8]
    struct.pack_into('<I', d, 0x353998, 0xf90e667f)                             # str xzr, [x19, #0x1cc8]
    # Options-menu convars (WEAPON_MENU_OPTION): viewmodel_fov loses FCVAR_CHEAT and both it and
    # mat_colorcorrection become FCVAR_ARCHIVE so the menu values persist in config.cfg.
    assert struct.unpack_from('<I', d, 0x2daac)[0] == 0x52880003               # mov w3, #0x4000 (viewmodel_fov)
    struct.pack_into('<I', d, 0x2daac, 0x52801003)                              # mov w3, #0x80
    assert struct.unpack_from('<I', d, 0x2f3d8)[0] == 0x2a1f03e3               # mov w3, wzr (mat_colorcorrection)
    struct.pack_into('<I', d, 0x2f3d8, 0x52801003)                              # mov w3, #0x80
    # Viewmodel position offsets (patches/client_vmoffset.s, CS:GO-style viewmodel_offset_x/y/z):
    # init hook on viewmodel_fov's constructor call registers the 3 ConVars (objects in bss past
    # the lip-sync table); CalcViewModelView's VR-override block (never active here) becomes
    # "b apply", which moves vmorigin along right/forward/up.
    VM, VM_APPLY, VM_BSS_END = 0x583d50, 0x583dac, 0xd1e580
    vm = open(os.path.join(PROJ, 'patches', 'client_vmoffset.bin'), 'rb').read()
    assert VM >= 0x583d48 and VM + len(vm) <= toff + tsz and d[VM:VM + len(vm)] == bytes(len(vm))
    d[VM:VM + len(vm)] = vm
    assert struct.unpack_from('<I', d, 0x2dab0)[0] == 0x94000000 | (((0x3d9328 - 0x2dab0) >> 2) & 0x3ffffff)
    struct.pack_into('<I', d, 0x2dab0, 0x94000000 | (((VM - 0x2dab0) >> 2) & 0x3ffffff))      # bl init
    assert struct.unpack_from('<I', d, 0x1027f0)[0] & 0x9f00001f == 0x90000008             # adrp x8 (VR check)
    struct.pack_into('<I', d, 0x1027f0, 0x14000000 | (((VM_APPLY - 0x1027f0) >> 2) & 0x3ffffff))  # b apply
    TABLE_END = max(TABLE_END, VM_BSS_END)
    # Depth bucket-sort index clamp (patches/client_sortclamp.s): an extreme entity distance made
    # the bucket index INT_MAX -> stack write far out of range (crash after opening a door).
    SC = 0x583f28
    sc = open(os.path.join(PROJ, 'patches', 'client_sortclamp.bin'), 'rb').read()
    assert SC >= VM + len(vm) and SC + len(sc) <= toff + tsz and d[SC:SC + len(sc)] == bytes(len(sc))
    d[SC:SC + len(sc)] = sc
    assert struct.unpack_from('<3I', d, 0x2565d4) == (0x1e380052, 0x4b1201d2, 0x9b2f4252)
    struct.pack_into('<I', d, 0x2565d4, 0x14000000 | (((SC - 0x2565d4) >> 2) & 0x3ffffff))   # b clamp
    # Client copy of CStaticCollisionPolyhedronCache::LevelInitPreEntity (0x37d5c4): same
    # endless GeneratePolyhedronFromPlanes loop as the server's on d1_trainstation_02 -> ret.
    assert struct.unpack_from('<I', d, 0x37d5c4)[0] == 0xfc190fe8           # str d8, [sp, #-0x70]!
    struct.pack_into('<I', d, 0x37d5c4, 0xd65f03c0)
    # Console "+" weapon HUD (hud_fastswitch 1/2): CHudWeaponSelection::Paint wraps those modes in
    # surface PushFullscreenViewport/PopFullscreenViewport when a render target is bound (always on
    # Switch). Everything drawn inside was lost; only the last buffered icon glyph, flushed after the
    # pop, showed. Never push (cbz x0 -> b): w23 stays 0 so the pop is skipped too.
    assert struct.unpack_from('<I', d, 0x348258)[0] == 0xb4000140           # cbz x0, 0x348280
    struct.pack_into('<I', d, 0x348258, 0x1400000a)                         # b 0x348280
    # Weapon slots: the weapon-script parser (0x2f0cd0) reads bucket_360/bucket_position_360 only if
    # hud_fastswitch is 2 at parse time, but scripts load at client init, before config.cfg -> always
    # PC slots, so the "+" put grenades/RPG (slot 4) and bug bait (5) in its unreachable centre.
    # Always use the console slots (4 arms) when a script has them; others keep their PC slot.
    assert struct.unpack_from('<I', d, 0x2f0cd4)[0] == 0x54000861           # b.ne 0x2f0de0
    struct.pack_into('<I', d, 0x2f0cd4, 0xd503201f)                         # nop
    # hook table lives just past the old bss end; extend MOD0 bss_end so rtld zeroes it
    mod0 = struct.unpack_from('<I', d, 4)[0]
    assert d[mod0:mod0 + 4] == b'MOD0'
    bss_end = mod0 + struct.unpack_from('<i', d, mod0 + 12)[0]
    bss_lim = toff + tsz + sum(struct.unpack_from('<4I', d, 0x28)[1::2]) + struct.unpack_from('<I', d, 0x38)[0]
    assert bss_end <= TABLE and TABLE_END <= bss_lim, (hex(bss_end), hex(bss_lim))
    struct.pack_into('<i', d, mod0 + 12, TABLE_END - mod0)
    import ironsight_patch
    d = ironsight_patch.patch(d)
    # First-person stunstick lightning (patches/client_stunfx.s): C_WeaponPortalgun's destructor
    # (never runs in HL2) becomes "ret" + the effect code; C_WeaponStunStick's ViewModelDrawn
    # vtable slot (filled by a relative reloc) points at it.
    SFX = 0x38abb8
    sfx = open(os.path.join(PROJ, 'patches', 'client_stunfx.bin'), 'rb').read()
    assert d[0x38abb0:0x38abb8] == bytes.fromhex('fd7bbda9f50b00f9') and SFX + len(sfx) <= 0x38b288
    struct.pack_into('<I', d, 0x38abb0, 0xd65f03c0)                                # ret
    d[SFX:SFX + len(sfx)] = sfx
    import nxbin
    tags = nxbin.dynamic(d)
    rtab, rsz = tags[7], tags[8]
    for k in range(rsz // 24):
        off, inf, add = struct.unpack_from('<QQq', d, rtab + k * 24)
        if off == 0xb8c878 + 0xc58:
            assert inf & 0xffffffff == 0x403 and add == 0x1351e4, (hex(inf), hex(add))   # empty base
            struct.pack_into('<q', d, rtab + k * 24 + 16, SFX)
            break
    else:
        raise AssertionError('stunstick ViewModelDrawn reloc not found')
    p = os.path.join(gen, 'nro', 'client.nro'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(d)
    return p

def anim_embeds(dirs, log=print):
    """{romfs _dir.vpk path: source path} -> {romfs _dir.vpk path: {model path: embedded .mdl bytes}}.
    Every .mdl with anim blocks gets its .ani embedded (tools/mdlembed.py; the NX build's async .ani
    reads fail), using the .ani of the same game (same VPK first, then the game's other VPKs)."""
    import mdlembed
    games = {}
    for k, src in dirs.items():
        games.setdefault(k.split('/')[0], []).append((k, src))
    out = {}
    for g, items in sorted(games.items()):
        idx = {}
        for k, src in sorted(items):
            ents, _, end = VPK.read_dir(src)
            for e in ents: idx.setdefault(e[0], []).append((k, src, e, end))
        n = 0
        for path, cands in idx.items():
            if not path.endswith('.mdl'): continue
            for k, src, e, end in cands:
                mdl = VPK.file_data(src, e, end)
                if len(mdl) < 0x170 or mdl[:4] != b'IDST' or struct.unpack_from('<i', mdl, 0x160)[0] == 0: continue
                ni = struct.unpack_from('<i', mdl, 0x15C)[0]
                ani = mdl[ni:mdl.index(b'\0', ni)].decode().replace(chr(92), '/').lower()
                ac = [c for c in idx.get(ani, []) if c[0] == k] or idx.get(ani, [])
                if not ac:
                    log('  WARNING: no .ani %s for %s (%s)' % (ani, path, g)); continue
                _, asrc, ae, aend = ac[0]
                out.setdefault(k, {})[path] = mdlembed.embed(mdl, VPK.file_data(asrc, ae, aend)); n += 1
        log('  %s: %d models with embedded animation blocks' % (g, n))
    return out

def patch_nrr(gen, nro_dir_map):
    d = bytearray(open(os.path.join(ROMFS, '.nrr', 'launcher_main.nrr'), 'rb').read())
    assert struct.unpack_from('<Q', d, 0x330)[0] == PORTAL_TID
    struct.pack_into('<Q', d, 0x330, TID)
    off, cnt = struct.unpack_from('<II', d, 0x340)
    hashes = sorted(hashlib.sha256(open(p, 'rb').read()).digest() for p in nro_dir_map.values())
    assert len(hashes) == cnt, (len(hashes), cnt)
    for i, h in enumerate(hashes): d[off + i * 32:off + i * 32 + 32] = h
    p = os.path.join(gen, '.nrr', 'launcher_main.nrr'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(d)
    return p

# --- SD-card mods (sd:/hl2nx/custom/<mod>/), without Atmosphère LayeredFS ----------------------
# An SD romfs overlay for this title crashes the whole console (bug #11/#18), so the launcher
# mounts the SD card itself and routes "/hl2nx/..." game paths to it (patches/main_sdmods.s);
# gameinfo mounts /hl2nx/custom/* first; main.npdm gets the SdCard FS permission.
FS_SDCARD = 1 << 21

def sdmods_main(main_nso):
    """main NSO bytes -> patched NSO bytes (cave at 0x897e0, hooks 0x7a41c / 0x7c458)."""
    import nsopatch
    cave = open(os.path.join(PROJ, 'patches', 'main_sdmods.bin'), 'rb').read()
    def b(src, dst): return struct.pack('<I', 0x14000000 | (((dst - src) >> 2) & 0x3ffffff))
    # MMod mode byte lives at 0xb9ff0 (unused tail of the last .bss page, see main_sdmods.s)
    return nsopatch.patch_nso(main_nso, [(0x897e0, cave), (0x7a41c, b(0x7a41c, 0x897e0)),
                                         (0x7c458, b(0x7c458, 0x89804))])

def sdmods_npdm(npdm):
    d = bytearray(npdm)
    aci = struct.unpack_from('<I', d, 0x70)[0]; acid = struct.unpack_from('<I', d, 0x78)[0]
    fo = struct.unpack_from('<I', d, aci + 0x20)[0]
    struct.pack_into('<Q', d, aci + fo + 4, struct.unpack_from('<Q', d, aci + fo + 4)[0] | FS_SDCARD)
    fo = struct.unpack_from('<I', d, acid + 0x220)[0]
    struct.pack_into('<Q', d, acid + fo + 4, struct.unpack_from('<Q', d, acid + fo + 4)[0] | FS_SDCARD)
    return bytes(d)

def sdmods_gameinfo(text):
    line = '\t\t\t// SD-card mods: sd:/hl2nx/custom/<mod>/ (lowercase names), highest priority\n' \
           '\t\t\tgame+mod\t/hl2nx/custom/*\n'
    key = '\t\t\tgame+mod\t|gameinfo_path|custom/*'
    assert key in text
    return text.replace(key, line + key, 1)

# Launcher (main) edits, each (offset, stock bytes, new bytes):
MAIN_EDITS = [
    # Save FS commits: [savefs+60] counted every open file (VPKs stay open) plus an unbalanced engine
    # lock, so saves never committed. Counter becomes constant 0 (every write commits at once).
    (0x81fa4, '08050011', '1f2003d5'), (0x81fe4, '08050051', '1f2003d5'),
    (0x8232c, '08050011', '1f2003d5'), (0x82e88, '08050051', '1f2003d5'),
    (0x825b8, '08050071', '08010071'),
    # 1.0.26: a failed fopen must not commit (nn::fs::Commit aborted 2002-6457 with another thread's
    # write file open) and keeps the dirty flag; fclose still commits.
    (0x825dc, '191b00949fe60039', '1f2003d51f2003d5'),
    # CHANGE GAME relaunch: the SetResumeNotificationEnabled import becomes nn::oe::RestartProgram
    # (same dynstr slot); its old call is dropped and the quit path calls it with (nullptr, 0).
    (0x4a2c8, '36fa0094', '1f2003d5'),
    (0x87514, '607e43f9e10318aac4e4ff97', '000080d2010080d2a1050094'),
]
MAIN_DYNSTR = (0x96e9b, b'_ZN2nn2oe28SetResumeNotificationEnabledEb\0', b'_ZN2nn2oe14RestartProgramEPKvm\0')

def make_main(main_nso):
    """User's Portal NX main -> HL2 NX launcher: SD mods cave (hooks 0x7a41c/0x7c458) + MAIN_EDITS."""
    import nsopatch, nxbin, tempfile
    t = os.path.join(tempfile.gettempdir(), 'hl2nx_main_in.nso'); open(t, 'wb').write(main_nso)
    img = bytes(nxbin.load(t)[0])
    ps = []
    for off, old, new in MAIN_EDITS:
        old, new = bytes.fromhex(old), bytes.fromhex(new)
        assert img[off:off + len(old)] == old, 'main at %#x is not the expected Portal NX build' % off
        ps.append((off, new))
    off, old, new = MAIN_DYNSTR
    assert img[off:off + len(old)] == old
    ps.append((off, new.ljust(len(old), b'\0')))
    d = sdmods_main(main_nso)
    return nsopatch.patch_nso(d, ps)

def fix_node_graphs(M, gen):
    import gamepaks
    P = gamepaks.Paks(M.m); n = 0
    for pk, files in P.idx.items():
        for f in files:
            if not (f.startswith('maps/graphs/') and f.endswith('.ain')): continue
            bsp = M.m.get('%s/maps/%s.bsp' % (pk.split('/')[0], f.split('/')[-1][:-4]))
            if not bsp: continue
            rev = struct.unpack_from('<i', open(bsp, 'rb').read(0x40c), 0x408)[0]
            ain = bytearray(P.get(pk, f))
            if struct.unpack_from('<i', ain, 4)[0] == rev: continue
            struct.pack_into('<i', ain, 4, rev)
            p = os.path.join(gen, 'override', f); os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').write(ain); M.add('portal/override/' + f, p); n += 1
    log('  node graphs fixed: %d' % n)

def make_exefs(gen):
    out = os.path.join(gen, 'exefs'); os.makedirs(out, exist_ok=True)
    for n in os.listdir(EXEFS):
        shutil.copy(os.path.join(EXEFS, n), os.path.join(out, n))
    open(os.path.join(out, 'main'), 'wb').write(make_main(open(os.path.join(EXEFS, 'main'), 'rb').read()))
    npdm = sdmods_npdm(open(os.path.join(out, 'main.npdm'), 'rb').read())
    open(os.path.join(out, 'main.npdm'), 'wb').write(npdm)
    d = bytearray(open(os.path.join(out, 'main.npdm'), 'rb').read())
    aci = struct.unpack_from('<I', d, 0x70)[0]
    assert struct.unpack_from('<Q', d, aci + 0x10)[0] == PORTAL_TID
    struct.pack_into('<Q', d, aci + 0x10, TID)
    acid = struct.unpack_from('<I', d, 0x78)[0]
    lo, hi = struct.unpack_from('<QQ', d, acid + 0x210)
    assert lo <= TID <= hi, 'TID outside ACID range'
    # Main thread stack 1 MB -> 8 MB: the server's convex hull builder (0x802ed0, physics
    # collision from verts) allocas 0x30 bytes per hull edge in a loop; a complex shape in
    # d1_trainstation_02 overflows 1 MB (data abort at stack bottom while loading the map).
    assert struct.unpack_from('<I', d, 0x1c)[0] == 0x100000
    struct.pack_into('<I', d, 0x1c, 0x800000)
    open(os.path.join(out, 'main.npdm'), 'wb').write(d)
    return out

def make_control(gen):
    out = os.path.join(gen, 'control'); os.makedirs(out, exist_ok=True)
    n = bytearray(open(os.path.join(CTRL, 'control.nacp'), 'rb').read())
    for i in range(16):
        base = i * 0x300
        if any(n[base:base + 0x200]):
            n[base:base + 0x200] = b'Half-Life 2'.ljust(0x200, b'\0')
            n[base + 0x200:base + 0x300] = b'Valve (Portal NX engine port)'.ljust(0x100, b'\0')
    raw = bytes(n)
    for old, new in ((PORTAL_TID + 0x1000, TID + 0x1000), (PORTAL_TID, TID)):
        raw = raw.replace(struct.pack('<Q', old), struct.pack('<Q', new))
    n = bytearray(raw)
    struct.pack_into('<QQ', n, 0x3080, 0x10000000, 0x4000000)  # user save 256MB, journal 64MB
    n[0x3060:0x3070] = VERSION.encode().ljust(0x10, b'\0')
    open(os.path.join(out, 'control.nacp'), 'wb').write(n)
    # icon
    from PIL import Image
    src = os.path.join(hostpaths.steam_librarycache(), '220')
    cand = [os.path.join(dp, f) for dp, _, fs in os.walk(src) for f in fs if f == 'library_600x900.jpg']
    langs = [f for f in os.listdir(CTRL) if f.startswith('icon_')]
    custom = os.path.join(PROJ, 'assets', 'icon.png')
    if os.path.exists(custom):
        im = Image.open(custom).convert('RGB').resize((256, 256), Image.LANCZOS)
        for l in langs: im.save(os.path.join(out, l), 'JPEG', quality=95)
    elif cand:
        im = Image.open(cand[0]).convert('RGB')
        w, h = im.size; s = min(w, h)
        im = im.crop(((w - s) // 2, int((h - s) * 0.35), (w - s) // 2 + s, int((h - s) * 0.35) + s)).resize((256, 256), Image.LANCZOS)
        for l in langs: im.save(os.path.join(out, l), 'JPEG', quality=92)
    else:
        for l in langs: shutil.copy(os.path.join(CTRL, l), os.path.join(out, l))
    return out

# ------------------------------------------------------------------ text helpers
def read_text(path):
    b = open(path, 'rb').read()
    if b[:2] in (b'\xff\xfe', b'\xfe\xff'): return b.decode('utf-16')
    if b[:3] == b'\xef\xbb\xbf': return b[3:].decode('utf-8', 'replace')
    try: return b.decode('utf-8')
    except UnicodeDecodeError: return b.decode('latin-1')

TOKEN_RE = re.compile(r'^\s*"([^"]+)"\s+"((?:[^"\\]|\\.)*)"\s*(\[[^\]]*\])?', re.M)

def lang_tokens(path):
    if not os.path.exists(path): return {}
    t = read_text(path)
    i = t.lower().find('"tokens"')
    body = t[i:] if i >= 0 else t
    out = {}
    for m in TOKEN_RE.finditer(body):
        k, v, cond = m.group(1), m.group(2), m.group(3)
        if cond and ('$X360' in cond and '!$X360' not in cond): continue
        out.setdefault(k.lower(), (k, v)) if False else out.__setitem__(k.lower(), (k, v))
    return out

def write_lang(path, language, tokens):
    lines = ['"lang"', '{', '"Language" "%s"' % language.capitalize(), '"Tokens"', '{']
    for k, v in tokens.values(): lines.append('"%s"\t"%s"' % (k, v))
    lines += ['}', '}', '']
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(b'\xff\xfe' + '\r\n'.join(lines).encode('utf-16-le'))

def parse_titles(text):
    """Return ordered list of (name, state_lines, body_lines)."""
    state = {}; blocks = []; lines = text.splitlines(); i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith('$'):
            state[s.split()[0].lower()] = s
        elif s and not s.startswith('//') and i + 1 < len(lines) and lines[i + 1].strip() == '{':
            j = i + 2; body = []
            while j < len(lines) and lines[j].strip() != '}': body.append(lines[j]); j += 1
            blocks.append((s, dict(state), body)); i = j
        i += 1
    return blocks

# ------------------------------------------------------------------ BSP entity patch
EP2_SUBS = {
    'npc_magnusson': ('generic_actor', 'models/magnusson.mdl'),
    'npc_advisor': ('npc_furniture', 'models/advisor.mdl'),
    'npc_antlion_grub': ('prop_dynamic', 'models/antlion_grub.mdl'),
    'prop_scalable': ('prop_dynamic', None),
    'npc_puppet': ('prop_dynamic', None),
    'prop_coreball': ('prop_dynamic', None),
}

def patch_bsp(src, dst):
    d = bytearray(open(src, 'rb').read())
    off, ln = struct.unpack_from('<ii', d, 8)
    ents = d[off:off + ln].rstrip(b'\0').decode('latin-1')
    changed = []
    def fix_block(m):
        blk = m.group(0)
        cm = re.search(r'"classname"\s+"([^"]+)"', blk)
        if not cm or cm.group(1) not in EP2_SUBS: return blk
        old = cm.group(1); new, model = EP2_SUBS[old]
        blk = blk.replace(cm.group(0), '"classname" "%s"' % new)
        if model and not re.search(r'"model"\s+"', blk):
            blk = blk.rstrip()[:-1].rstrip() + '\n"model" "%s"\n}' % model
        if new == 'prop_dynamic':
            blk = re.sub(r'"solid"\s+"[^"]*"', '', blk)
            blk = blk.rstrip()[:-1].rstrip() + '\n"solid" "0"\n"DisableBoneFollowers" "1"\n}'
        changed.append(old)
        return blk
    new = re.sub(r'\{[^{}]*\}', fix_block, ents)
    if not changed: return None
    # also retarget class-based references (filters / relationships)
    for old, (sub, _) in EP2_SUBS.items():
        new = new.replace('"%s"' % old, '"%s"' % sub)
    blob = new.encode('latin-1') + b'\0'
    pos = (len(d) + 3) & ~3
    d += b'\0' * (pos - len(d)) + blob
    struct.pack_into('<ii', d, 8, pos, len(blob))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, 'wb').write(d)
    return changed

# ------------------------------------------------------------------ main assembly

# --- Separate games (docs/game_split.md): one gameinfo per game, like PC's -game and the Orange
# Box's per-game gameinfo.xtx. The launcher (patches/main_sdmods.s) maps portal/gameinfo.txt to
# nxgames/<game>/portal/gameinfo.txt from the menu choice (hl2nx_game), and Ep1/Ep2/LC saves to
# their own folders. "select" is the boot-time game selector (HL2 content for the background).
GAMES = ('hl2', 'episodic', 'ep2', 'lostcoast')
CHAIN = {'select': ['hl2'], 'hl2': ['hl2'], 'episodic': ['episodic', 'hl2'],
         'ep2': ['ep2', 'episodic', 'hl2'], 'lostcoast': ['lostcoast', 'hl2']}
GAME_VPKS = {'hl2': ['hl2_sound_vo_english', 'hl2_pak', 'hl2_textures', 'hl2_sound_misc', 'hl2_misc'],
             'episodic': ['ep1_sound_vo_english', 'ep1_pak'], 'ep2': ['ep2_sound_vo_english', 'ep2_pak'],
             'lostcoast': ['lostcoast_sound_vo_english', 'lostcoast_pak']}
GAME_TITLE = {'select': ('HALF-LIFE 2', 'HALF-LIFE\'', ''), 'hl2': ('HALF-LIFE 2', 'HALF-LIFE\'', ''),
              'episodic': ('HALF-LIFE 2: EPISODE ONE', 'HALF-LIFE\'', '== episode one=='),
              'ep2': ('HALF-LIFE 2: EPISODE TWO', 'HALF-LIFE\'', '== episode two =='),
              'lostcoast': ('Half-Life 2: Lost Coast', 'HALF-LIFE\'', 'lost coasT')}
# game-specific SD mod folders (sd:/hl2nx/<folder>/<mod>/), mounted above the universal hl2nx/custom
MOD_FOLDER = {'hl2': 'custom_hl2', 'lostcoast': 'custom_hl2', 'episodic': 'custom_episodes', 'ep2': 'custom_episodes'}
GAME_NUM = {'select': 0, 'hl2': 1, 'episodic': 2, 'ep2': 3, 'lostcoast': 4}

def gameinfo_for(game, have):
    """have(romfs_key) -> bool. Search paths: Switch shaders, SD + romfs mods, this game's own
    generated data (nxgames/<game>), NVIDIA's shared Switch UI, then the game's PC content chain."""
    chain = CHAIN[game]
    name, title, title2 = GAME_TITLE[game]
    L = ['\t\t\t// Switch-compiled shaders must win over the PC VPK shaders',
         '\t\t\tgame+platform\t|all_source_engine_paths|nxshaders',
         '\t\t\t// SD-card mods (lowercase names), highest priority: this game\'s own mod folder',
         '\t\t\t// (sd:/hl2nx/custom_hl2 for HL2 + Lost Coast, custom_episodes for Ep1 + Ep2), then',
         '\t\t\t// sd:/hl2nx/custom for mods that work in every game']
    if game in MOD_FOLDER: L.append('\t\t\tgame+mod\t/hl2nx/%s/*' % MOD_FOLDER[game])
    L += ['\t\t\tgame+mod\t/hl2nx/custom/*',
          '\t\t\tgame+mod\t|gameinfo_path|custom/*']
    L += ['\t\t\tgame+mod\t|all_source_engine_paths|%s/custom/*' % g for g in chain]
    L += ['\t\t\t// this game\'s chapters, menu, localization, captions, titles, autoexec',
          '\t\t\tgame+mod\t|all_source_engine_paths|nxgames/%s' % game,
          '\t\t\t// NVIDIA Switch HUD/menu overrides (shared)',
          '\t\t\tgame\t\t|gameinfo_path|override',
          '\t\t\tgame+mod\t|gameinfo_path|hl2_complete_misc.vpk']
    for i, g in enumerate(chain):
        for v in GAME_VPKS[g]:
            if have('%s/%s_dir.vpk' % (g, v)):
                L.append('\t\t\t%s\t|all_source_engine_paths|%s/%s.vpk' % ('game+mod' if i == 0 else 'game\t', g, v))
    L += ['', '\t\t\tmod+mod_write+default_write_path\t|gameinfo_path|.',
          '\t\t\tgame+game_write\tportal', '\t\t\tgamebin\t\tportal/bin', '']
    L += ['\t\t\tgame\t\t|all_source_engine_paths|%s' % g for g in chain]
    L += ['\t\t\t// Portal NX engine assets that the PC game lacks (NVN post-process materials,',
          '\t\t\t// portal render-fix models...), lowest priority so they never shadow HL2 files',
          '\t\t\tgame\t\t|all_source_engine_paths|portalnx',
          '\t\t\tplatform\t|all_source_engine_paths|platform']
    t2 = '\ttitle2\t\t"%s"\n' % title2 if title2 else ''
    return ('"GameInfo"\n{\n\tgame\t\t"%s"\n\ttitle\t\t"%s"\n%s\ttype\t\tsingleplayer_only\n\tgamelogo\t0\n\n'
            '\tFileSystem\n\t{\n\t\tSteamAppId\t220\n\t\tSearchPaths\n\t\t{\n%s\n\t\t}\n\t}\n}\n') % (
            name, title, t2, '\n'.join(L))

# Selector menu (game "select") and the per-game menu, whose Quit returns to the selector
# (on Switch the app is closed from the HOME menu, as with Portal NX).
def select_cmd(n): return 'engine hl2nx_game 9;hl2nx_game %d;quit' % n
SELECT_MENU = """"GameMenu"
{
	"1" { "label" "HALF-LIFE 2"            "command" "%s" }
	"2" { "label" "HALF-LIFE 2: EPISODE ONE" "command" "%s" }
	"3" { "label" "HALF-LIFE 2: EPISODE TWO" "command" "%s" }
	"4" { "label" "HALF-LIFE 2: LOST COAST"  "command" "%s" }
	"5" { "label" "#GameUI_GameMenu_Achievements" "command" "OpenAchievementsDialog" }
	"6" { "label" "#GameUI_Controller" "command" "OpenControllerDialog" }
	"7" { "label" "#GameUI_GameMenu_Options" "command" "OpenOptionsDialog" }
}
""" % tuple(select_cmd(i) for i in (1, 2, 3, 4))

BOOT = ['dummyExeName', '-game', 'portal', '-novid', '-glshadersSaveFS', '-nodev', '-nosteam',
        '+mat_queue_mode', '2', '+mat_picmip', '0', '-ignoredxsupportcfg', '-dxlevel', '90',
        '+mat_forceaniso', '4', '+cl_showfps', '0', '+sv_unlockedchapters', '99',
        # from Portal's own boot params: flashlight shadow depth texture, NVIDIA's software AA
        '+r_flashlightdepthtexture', '1', '+mat_software_aa_strength', '2',
        # -ignoredxsupportcfg leaves flashlight support on auto; force it (verified: beam renders)
        '+mat_supportflashlight', '1']

# Options > "Weapon selection": the hud_fastswitch styles that work in Portal's client (the default
# comes from the controller cfg). The console plus-layout (2) works since the viewport-push patch.
WEAPON_MENU_OPTION = '''
	"Weapon Selection"
	{
		"name"		"Weapon selection"
		"convar"	"hud_fastswitch"
		"priority"	"0360"
		"type"		"choice"
		"choices"
		{
			"Classic (PC)"		"0"
			"Console (D-pad +)"	"2"
			"Carousel"		"3"
			"Instant (no menu)"	"1"
		}
	}
	"Weapon FOV"
	{
		"name"		"Weapon field of view"
		"convar"	"viewmodel_fov"
		"priority"	"0361"
		"type"		"slider"
		"minvalue"	"40"
		"maxvalue"	"90"
	}
	"Weapon Offset X"
	{
		"name"		"Weapon position: left / right"
		"convar"	"viewmodel_offset_x"
		"priority"	"0363"
		"type"		"slider"
		"minvalue"	"-5"
		"maxvalue"	"5"
	}
	"Weapon Offset Y"
	{
		"name"		"Weapon position: back / forward"
		"convar"	"viewmodel_offset_y"
		"priority"	"0364"
		"type"		"slider"
		"minvalue"	"-5"
		"maxvalue"	"5"
	}
	"Weapon Offset Z"
	{
		"name"		"Weapon position: down / up"
		"convar"	"viewmodel_offset_z"
		"priority"	"0365"
		"type"		"slider"
		"minvalue"	"-5"
		"maxvalue"	"5"
	}
	"Iron Sights Button"
	{
		"name"		"Right stick click: suit zoom / iron sights"
		"convar"	"cl_ironsight_r3"
		"priority"	"0366"
		"type"		"choice"
		"choices"
		{
			"Suit zoom"	"0"
			"Iron sights"	"1"
		}
	}
	"MMod"
	{
		"name"		"MMod (sd:/hl2nx/custom/hl2mmod, applies after restart)"
		"convar"	"cl_mmod"
		"priority"	"0367"
		"type"		"choice"
		"choices"
		{
			"On"	"1"
			"Off"	"0"
		}
	}
	"Menu Background"
	{
		"name"		"Menu background (applies after restart)"
		"convar"	"cl_nobg"
		"priority"	"0368"
		"type"		"choice"
		"choices"
		{
			"3D map"	"0"
			"Static image (loads faster)"	"1"
		}
	}
	"Color Correction"
	{
		"name"		"Color correction"
		"convar"	"mat_colorcorrection"
		"priority"	"0362"
		"type"		"choice"
		"choices"
		{
			"On"	"1"
			"Off"	"0"
		}
	}'''

AUTOEXEC = '''// hl2nx: undo Portal-specific gameplay defaults
// Portal regenerates health 1s after damage; HL2 never does
sv_regeneration_wait_time 999999
hud_quickinfo_swap 0
// no software mouse cursor (the menus are controller-driven)
cl_software_cursor 0
// iron sights toggle for custom binds (MMod-style IronSight weapon scripts)
alias toggle_ironsight "incrementvar cl_ironsight 0 1 1"
'''

def chapter_list():
    """Returns [(new_index_str, map_command, title_key_src, lang_prefix, source_game, src_chapter_str)]"""
    out = []
    def cfgs(game):
        d = os.path.join(HL2, game, 'cfg'); res = []
        for f in os.listdir(d):
            m = re.fullmatch(r'chapter(\d+)(a?)\.cfg', f.lower())
            if m: res.append((int(m.group(1)), m.group(2), read_text(os.path.join(d, f)).strip()))
        return sorted(res)
    n = 0
    for game, prefix, label in (('hl2', 'HL2', ''), ('episodic', 'EPISODIC', 'EPISODE ONE: '), ('ep2', 'EP2', 'EPISODE TWO: '), ('lostcoast', 'LOSTCOAST', 'LOST COAST: ')):
        for num, suf, cmd in cfgs(game):
            src = '%d%s' % (num, suf)
            if game == 'hl2' and suf:  # chapter9a keeps HL2 numbering
                idx = '%d%s' % (n, suf)
            else:
                n += 1; idx = str(n)
            cmd = re.sub(r'playvideo_exitcommand\s+\S+\s+', '', cmd)
            out.append((idx, cmd, prefix, label, game, src))
    return out

def vpk_for(game):
    return {'hl2': ['hl2_misc', 'hl2_pak', 'hl2_textures'], 'episodic': ['ep1_pak'], 'ep2': ['ep2_pak'], 'lostcoast': ['lostcoast_pak']}[game]

def vpk_get(game, path):
    for v in vpk_for(game):
        p = os.path.join(HL2, game, v + '_dir.vpk')
        if not os.path.exists(p): continue
        ents, ver, end = VPK.read_dir(p)
        for e in ents:
            if e[0] == path: return VPK.file_data(p, e, end)
    lp = os.path.join(HL2, game, path)
    return open(lp, 'rb').read() if os.path.exists(lp) else None

def build(a):
    gen = os.path.join(a.out, 'gen'); os.makedirs(gen, exist_ok=True)
    M = Manifest()
    progress(5, 'Engine modules')
    # 1. engine modules
    nros = {}
    for f in os.listdir(os.path.join(ROMFS, 'nro')): nros[f] = os.path.join(ROMFS, 'nro', f)
    nros['server.nro'] = patch_server(gen)
    nros['client.nro'] = patch_client(gen)
    for f in ('engine.nro', 'filesystem_stdio.nro', 'tier0.nro'): nros[f] = patch_stock_nro(gen, f)
    for f, p in nros.items(): M.add('nro/' + f, p)
    M.m['.nrr/launcher_main.nrr'] = patch_nrr(gen, nros)
    # keep original-case NRO names (ro loads them by name)
    for f, p in nros.items():
        M.m.pop(('nro/' + f).lower(), None); M.m['nro/' + f] = p
    progress(8, 'Switch content')
    # 2. nxcontent
    nx = os.path.join(ZIP, 'nxcontent')
    for sub in ('fonts', 'nvsb', 'platform'):
        M.add_tree(os.path.join(nx, sub), 'nxcontent/%s/' % sub)
    M.add_tree(os.path.join(nx, 'hl2'), 'nxcontent/portal/')
    M.add('nxcontent/portal/gl_shader_blob.cache', os.path.join(nx, 'portal', 'gl_shader_blob.cache'))
    boot = os.path.join(gen, 'rom_boot_params.txt'); open(boot, 'w', newline='\n').write('\n'.join(BOOT) + '\n')
    M.add('nxcontent/rom_boot_params.txt', boot)
    # 3. platform (Switch versions) + Switch shaders
    M.add_tree(os.path.join(ZIP, 'platform'), 'platform/')
    M.add_tree(os.path.join(ZIP, 'hl2', 'shaders'), 'nxshaders/shaders/')
    progress(10, 'Half-Life 2 game files')
    # 4. PC game content
    TOP_SKIP = ('bin/', 'save/', 'custom/', 'downloadlists/', 'temp_font/', 'gamepadui/', 'media/', 'steam_input/', 'sourcevr')
    def pc_skip(rel):
        return (rel.startswith(TOP_SKIP) or rel in ('cfg/config.cfg',) or re.fullmatch(r'cfg/chapter\d+a?\.cfg', rel)
                or rel.endswith(('.log', '.dmp')) or rel == 'gameinfo.txt' or rel.startswith('cfg/sourcevr'))
    for g in ('hl2', 'episodic', 'ep2', 'lostcoast'):
        n = M.add_tree(os.path.join(HL2, g), g + '/', pc_skip); log('  %s: %d files' % (g, n))
    # 5. portal gamedir (hl2_complete + Portal NX engine configs)
    hc = os.path.join(HL2, 'hl2_complete')
    for f in os.listdir(hc):
        if f.endswith('.vpk'): M.add('portal/' + f, os.path.join(hc, f))
    # The anniversary's sourcescheme.res is a full PC-sized scheme (menu font 12px) and its
    # sourceschemebase.res is empty: both would replace NVIDIA's Switch scheme (32px console menu).
    M.add_tree(os.path.join(hc, 'resource'), 'portal/resource/',
               lambda r: r in ('sourcescheme.res', 'sourceschemebase.res'))
    M.add('portal/cfg/config_default.cfg', os.path.join(hc, 'cfg', 'config_default.cfg'))
    for f in ('dxsupport_override.cfg', 'glbaseshaders.cfg', 'shader_cache.cfg'):
        M.add('portal/' + f, os.path.join(ZIP, 'portal', f))
    M.add_tree(os.path.join(ZIP, 'portal', 'media'), 'portal/media/')
    M.add('portal/cfg/valve.rc', os.path.join(ZIP, 'portal', 'cfg', 'valve.rc'))
    def have(k): return k in M.m
    for game in ('select',) + GAMES:
        gi = os.path.join(gen, 'nxgames', game, 'portal', 'gameinfo.txt'); os.makedirs(os.path.dirname(gi), exist_ok=True)
        open(gi, 'w', newline='\r\n').write(gameinfo_for(game, have))
        M.add('nxgames/%s/portal/gameinfo.txt' % game, gi)
    # without the launcher's game selection (older main), portal/gameinfo.txt is plain HL2
    gi = os.path.join(gen, 'gameinfo.txt'); open(gi, 'w', newline='\r\n').write(gameinfo_for('hl2', have)); M.add('portal/gameinfo.txt', gi)
    ae = os.path.join(gen, 'autoexec.cfg'); open(ae, 'w').write(AUTOEXEC); M.add('portal/cfg/autoexec.cfg', ae)
    progress(14, 'Repacking VPK archives')
    # 5b. two-file VPKs: Source keeps every VPK chunk open, and ~70 open handles exhausts the
    #     Switch build's file budget (late opens fail -> pink/black error textures). Rewrite each
    #     pak as a small tree-only _dir.vpk + one _000.vpk archive.
    import vpkrepack
    vdir = os.path.join(a.out, 'vpk')
    for k in [k for k in M.m if re.search(r'_\d{3}\.vpk$', k)]: del M.m[k]
    # Each game's animated models (.mdl + .ani anim blocks) are embedded per game (see
    # anim_embeds) and stored in that game's own VPK, so the campaign search-path order
    # (patches/fs_campaign.s) gives every campaign its own characters and animations.
    embeds = anim_embeds({k: M.m[k] for k in M.m if k.endswith('_dir.vpk')}, log)
    for k in [k for k in M.m if k.endswith('_dir.vpk')]:
        src = M.m[k]
        dst = os.path.join(vdir, k.replace('portal/', 'hl2_complete/'))
        arc0 = dst.replace('_dir.vpk', '_000.vpk')
        rep = embeds.get(k, {})
        stamp = dst + '.embeds'
        sig = hashlib.md5(b''.join(p.encode() + hashlib.md5(b).digest() for p, b in sorted(rep.items()))).hexdigest()
        old_sig = open(stamp).read() if os.path.exists(stamp) else None
        if not os.path.exists(arc0) or not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(src) or old_sig != sig:
            for i in range(1, 1000):   # drop a stale replacement archive from an earlier layout
                q = dst.replace('_dir.vpk', '_%03d.vpk' % i)
                if os.path.exists(q): os.remove(q)
            vpkrepack.repack(src, dst, log=log, replace=rep)
            open(stamp, 'w').write(sig)
        M.m[k] = dst
        i = 0
        while os.path.exists(dst.replace('_dir.vpk', '_%03d.vpk' % i)):
            M.m[k.replace('_dir.vpk', '_%03d.vpk' % i)] = dst.replace('_dir.vpk', '_%03d.vpk' % i); i += 1
    progress(30, 'Switch UI files')
    # 6. override dir: NVIDIA's Switch HL2 UI files (not config.cfg, which lives in the save FS)
    M.add_tree(os.path.join(nx, 'hl2'), 'portal/override/', lambda r: r == 'cfg/config.cfg')
    # NVIDIA's HL2 controller cfg comes from their Android/Shield port, whose right stick Y axis is
    # reversed vs the Switch: joy_pitchsensitivity -1 inverts look. Portal NX uses +1.
    cc = read_text(os.path.join(nx, 'hl2', 'cfg', '360controller-android.cfg'))
    assert 'joy_pitchsensitivity -1.0' in cc
    p = os.path.join(gen, 'cfg', '360controller-android.cfg'); os.makedirs(os.path.dirname(p), exist_ok=True)
    # hud_fastswitch 2 (console "+" layout) stays NVIDIA's default; the cfg only runs for a new config.
    assert 'hud_fastswitch 2' in cc
    open(p, 'w', newline='\n').write(cc.replace('joy_pitchsensitivity -1.0', 'joy_pitchsensitivity 1.0'))
    M.add('portal/override/cfg/360controller-android.cfg', p)
    M.add('nxcontent/portal/cfg/360controller-android.cfg', p)
    # Portal's client also has HudPortalCrosshair, which Portal's own hudlayout hides. NVIDIA's HL2
    # hudlayout doesn't list it, so it drew as a white square below the crosshair.
    hl = read_text(os.path.join(nx, 'hl2', 'scripts', 'hudlayout.res')).replace('\r\n', '\n')
    assert 'HudPortalCrosshair' not in hl
    i = hl.rindex('}')
    hl = hl[:i] + ('\tHudPortalCrosshair\n\t{\n\t\t"fieldName" "HudPortalCrosshair"\n\t\t"visible" "0"\n'
                   '\t\t"enabled" "1"\n\t\t"wide"\t "640"\n\t\t"tall"\t "480"\n\t}\n') + hl[i:]
    p = os.path.join(gen, 'override', 'scripts', 'hudlayout.res'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w', newline='\r\n').write(hl)
    M.add('portal/override/scripts/hudlayout.res', p)
    # Gyro aiming: the shared inputsystem supports it (joy_gyro_*, off by default), but only Portal's
    # Controller options list it. Copy Portal's "Motion ..." entries into the HL2 options file
    # (their #PNX_Gyro* labels are already in NVIDIA's hl2 gameui_nn_*.txt).
    po = read_text(os.path.join(nx, 'portal', 'scripts', 'options.android.txt')).replace('\r\n', '\n')
    gyro = re.findall(r'\n\t"Motion[^"\n]*"[ \t]*\n\t\{.*?\n\t\}', po, re.S)
    assert len(gyro) >= 5 and all('joy_gyro_' in g for g in gyro), len(gyro)
    ho = read_text(os.path.join(nx, 'hl2', 'scripts', 'options.android.txt')).replace('\r\n', '\n')
    assert 'joy_gyro' not in ho
    i = ho.rindex('}')
    ho = ho[:i] + '\n\t// gyro aiming (from Portal NX)' + ''.join(gyro) + WEAPON_MENU_OPTION + '\n' + ho[i:]
    p = os.path.join(gen, 'override', 'scripts', 'options.android.txt')
    open(p, 'w', encoding='utf-8', newline='\r\n').write(ho)
    M.add('portal/override/scripts/options.android.txt', p)
    # NVIDIA's menu hides Achievements on the Switch ([!$NX]); the server registers HL2/EP1/EP2 ones
    # (patches/server_achievements.s), so show it.
    gm = read_text(os.path.join(nx, 'hl2', 'resource', 'gamemenu.res'))
    assert gm.count('"8" [!$NX]') == 1 and gm.count('"command" "Quit"') == 1
    gm = gm.replace('"8" [!$NX]', '"8"')
    # Quit -> back to the game selector
    gm = gm.replace('"label" "#GameUI_GameMenu_Quit"\n\t\t"command" "Quit"'.replace('\n', '\r\n') if '\r\n' in gm else
                    '"label" "#GameUI_GameMenu_Quit"\n\t\t"command" "Quit"',
                    '"label" "CHANGE GAME"\n\t\t"command" "%s"' % select_cmd(0))
    assert select_cmd(0) in gm
    for game in ('select',) + GAMES:
        p = os.path.join(gen, 'nxgames', game, 'resource', 'gamemenu.res'); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w', newline='').write(SELECT_MENU if game == 'select' else gm)
        M.add('nxgames/%s/resource/gamemenu.res' % game, p)
    # Menu title font per game, like the original games: the anniversary scheme names "HL2EP2" but never
    # loads hl2ep2.ttf, so the title fell back to HalfLife2, whose lowercase glyphs are weapon icons
    # (EP1's "== episode one==" showed as guns). Each game loads its own title font file.
    # Based on the scheme the game actually used before the split: Portal NX's console scheme in override
    # (TV-sized fonts, captions). The PC anniversary scheme made subtitles tiny.
    cs = read_text(M.m['portal/override/resource/clientscheme.res'])
    # The Switch's scheme parser treats both [$WIN32] and [$X360] as false (NVIDIA added [$NX] lines for the
    # fonts they touched). Fonts sized only on [$WIN32]/[$X360] lines got no height and didn't draw (HUD
    # health/ammo numbers vanished). Use the console values on NX.
    cs = scheme_x360_to_nx(cs)
    tf = re.search(r'(ClientTitleFont\s*\{\s*"1"\s*\{\s*"name"\s*)"[^"]*"', cs)
    FONT_ANCHOR = 'resource/HL2crosshairs.ttf"'
    assert tf and FONT_ANCHOR in cs
    TITLE_FONT = {'select': ('HalfLife2', None), 'hl2': ('HalfLife2', None),
                  'episodic': ('HL2EP1', 'resource/hl2ep1.ttf'), 'ep2': ('HL2EP2', 'resource/hl2ep2.ttf'),
                  'lostcoast': ('LostCoast', 'resource/lostcoast.ttf')}
    for game, (font, ttf) in TITLE_FONT.items():
        s = cs[:tf.start()] + tf.group(1) + '"%s"' % font + cs[tf.end():]
        if ttf:
            i = s.index(FONT_ANCHOR) + len(FONT_ANCHOR)
            s = s[:i] + '\n\t\t"3"\t\t"%s"' % ttf + s[i:]
        p = os.path.join(gen, 'nxgames', game, 'resource', 'clientscheme.res')
        open(p, 'w', newline='').write(s)
        M.add('nxgames/%s/resource/clientscheme.res' % game, p)
    # Achievement unlock popup: Portal NX's client shows it on "achievement_earned_single", which
    # NVIDIA declared in their gameevents.res; the anniversary one we ship lacks it, so the event
    # never fires. Insert their declaration.
    ge = read_text(M.m['hl2/resource/gameevents.res'])
    assert 'achievement_earned_single' not in ge and '"achievement_increment"' in ge
    i = ge.rindex('\n', 0, ge.index('"achievement_increment"')) + 1
    ge = ge[:i] + ('\t"achievement_earned_single"\n\t{\n\t\t"achievement_name"\t"string"\t'
                   '// non-localized name of achievement\n\t}\n\t\n') + ge[i:]
    p = os.path.join(gen, 'hl2', 'resource', 'gameevents.res'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w', newline='').write(ge)
    M.m['hl2/resource/gameevents.res'] = p
    # The anniversary hudanimations.txt uses [$DECK]/[!$DECK] conditions that this engine's HUD
    # animation parser rejects ("Couldn't parse script sequence"), dropping HUD animations
    # (weapon selection etc.). Portal's Switch build ships the console ([$WIN32]/[$X360]) version,
    # which matches NVIDIA's hudlayout.
    M.add('portal/override/scripts/hudanimations.txt', os.path.join(ZIP, 'hl2', 'scripts', 'hudanimations.txt'))
    # Portal's client blends materials/correction/cc_death.raw in by missing health (it fades as
    # Portal regenerates). HL2 doesn't regenerate, so the tint stuck until healed. Neutral table =
    # no effect; HL2's own damage flashes (HudDamageIndicator) and death fade are unaffected.
    p = os.path.join(gen, 'override', 'materials', 'correction', 'cc_death.raw'); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(bytes(round(c * 255 / 31) for b in range(32) for g in range(32) for r in range(32) for c in (r, g, b)))
    M.add('portal/override/materials/correction/cc_death.raw', p)
    # 7-9. Per-game chapters, localization, captions and titles in nxgames/<game>/ (each game
    #      shows only its own chapters and uses its own strings, like PC -game / the Orange Box).
    import ccmerge
    for game in GAMES:
        chain = CHAIN[game]
        root = os.path.join(gen, 'nxgames', game)
        def put(rel, data=None, src=None, mode='wb'):
            q = os.path.join(root, rel); os.makedirs(os.path.dirname(q), exist_ok=True)
            if src: shutil.copyfile(src, q)
            else: open(q, mode).write(data)
            M.add('nxgames/%s/%s' % (game, rel), q)
        prefix = {'hl2': 'HL2', 'episodic': 'EPISODIC', 'ep2': 'EP2', 'lostcoast': 'LOSTCOAST'}[game]
        chap = [c for c in chapter_list() if c[4] == game]
        for _, cmd, _, _, _, src in chap:
            put('cfg/chapter%s.cfg' % src, (cmd + '\n').encode())
            vtf = vpk_get(game, 'materials/vgui/chapters/chapter%s.vtf' % src)
            if vtf:
                put('materials/vgui/chapters/chapter%s.vtf' % src, vtf)
                put('materials/vgui/chapters/chapter%s.vmt' % src, ('"UnlitGeneric"\n{\n\t"$basetexture" "vgui/chapters/chapter%s"\n\t"$vertexcolor" 1\n\t"$vertexalpha" 1\n\t"$ignorez" 1\n\t"$no_fullbright" 1\n\t"$nolod" 1\n}\n' % src).encode())
        log('  %s chapters: %s' % (game, ', '.join('%s=%s' % (c[5], c[1].split()[-1]) for c in chap)))
        put('cfg/autoexec.cfg', (AUTOEXEC + 'hl2_episodic %d\n' % (game in ('episodic', 'ep2'))).encode())
        # localization: the chain from lowest priority up, then this game's chapter titles
        for lang in LANGS:
            if not os.path.exists(os.path.join(HL2, 'hl2', 'resource', 'hl2_%s.txt' % lang)): continue
            toks = {}
            for g in reversed(chain):
                for t in (lang_tokens(os.path.join(HL2, g, 'resource', '%s_english.txt' % g)),
                          lang_tokens(os.path.join(HL2, g, 'resource', '%s_%s.txt' % (g, lang)))):
                    toks.update(t)
            for _, _, _, _, _, src in chap:
                key = ('%s_chapter%s_title' % (prefix, src)).lower()
                if key in toks: toks['portal_chapter%s_title' % src.lower()] = ('PORTAL_Chapter%s_Title' % src, toks[key][1])
            q = os.path.join(root, 'resource', 'portal_%s.txt' % lang); write_lang(q, lang, toks)
            M.add('nxgames/%s/resource/portal_%s.txt' % (game, lang), q)
        # closed captions: the chain merged, this game's lines winning
        for lang in LANGS:
            ins = [os.path.join(HL2, g, 'resource', 'closecaption_%s.dat' % lang) for g in reversed(chain)]
            ins = [x for x in ins if os.path.exists(x)]
            if not ins: continue
            q = os.path.join(root, 'resource', 'closecaption_%s.dat' % lang); os.makedirs(os.path.dirname(q), exist_ok=True)
            if len(ins) == 1: shutil.copyfile(ins[0], q)
            else: ccmerge.merge(q, ins)
            M.add('nxgames/%s/resource/closecaption_%s.dat' % (game, lang), q)
        # scripts/titles.txt: first definition in chain order wins
        blocks = {}; order = []
        for g in chain:
            t = vpk_get(g, 'scripts/titles.txt')
            if not t: continue
            for name, st, body in parse_titles(t.decode('latin-1')):
                if name.lower() not in blocks: blocks[name.lower()] = (name, st, body); order.append(name.lower())
        out = []
        for k in order:
            name, st, body = blocks[k]
            out += list(st.values()) + [name, '{'] + body + ['}', '']
        put('scripts/titles.txt', '\r\n'.join(out).encode('latin-1'))
    # selector: shared autoexec only
    q = os.path.join(gen, 'nxgames', 'select', 'cfg', 'autoexec.cfg'); os.makedirs(os.path.dirname(q), exist_ok=True)
    open(q, 'w').write(AUTOEXEC); M.add('nxgames/select/cfg/autoexec.cfg', q)
    progress(36, 'Patching maps')
    # 10. map entity substitutions (Ep2/Ep1 entities missing from the Portal server, script_intro)
    for g in ('hl2', 'episodic', 'ep2'):
        md = os.path.join(HL2, g, 'maps')
        for f in sorted(os.listdir(md)):
            if not f.endswith('.bsp') or os.path.getsize(os.path.join(md, f)) < 1024: continue
            dst = os.path.join(gen, 'maps', g, f)
            ch = patch_bsp(os.path.join(md, f), dst)
            if ch:
                M.add('%s/maps/%s' % (g, f), dst); log('  patched %s/%s: %s' % (g, f, sorted(set(ch))))
    progress(40, 'Embedding model animations')
    # 10a. The NX build's async reads of .ani animation blocks always fail ("MDLCache: Failed load
    #      anim block"), so NPCs only play the sparse zero-frame cache (frozen walkers, choppy G-Man).
    #      Embed each model's .ani into its .mdl (tools/mdlembed.py) and ship it loose in override/,
    #      taking .mdl and .ani from the same (highest-priority) pak.
    #      Now done per game inside each game's VPK (anim_embeds + vpkrepack replace, step 5b):
    #      the old single copy in override/ came from the highest-priority pak (Episode Two) and
    #      gave every campaign Episode Two's characters (EP1 Dog intro / HL2 scene animations missing).
    # 10a2. The NX engine has no MP3 decoder and swaps ".mp3" for ".ogg" when opening sounds (Portal's
    #       music ships as .ogg). Convert every MP3 (music, episode music, commentary) to Ogg Vorbis.
    import subprocess, tempfile, concurrent.futures, imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    snd = {}   # every pak in gameinfo search order, then loose files
    for k in ('portal/hl2_complete_misc_dir.vpk', 'ep2/ep2_pak_dir.vpk', 'episodic/ep1_pak_dir.vpk',
              'hl2/hl2_sound_vo_english_dir.vpk', 'hl2/hl2_pak_dir.vpk', 'hl2/hl2_textures_dir.vpk',
              'hl2/hl2_sound_misc_dir.vpk', 'hl2/hl2_misc_dir.vpk', 'lostcoast/lostcoast_pak_dir.vpk'):
        if k not in M.m: continue
        vp = M.m[k]; ents, _, end = VPK.read_dir(vp)
        for e in ents:
            if e[0].endswith('.mp3'): snd.setdefault(e[0], ('vpk', vp, e, end))
    for k, v in list(M.m.items()):
        if k.endswith('.mp3') and '/' in k:
            snd.setdefault(k.split('/', 1)[1], ('file', v, None, None))
    jobs = [(path, src, os.path.join(gen, 'ogg', path[:-4] + '.ogg')) for path, src in snd.items()]
    def conv(job):
        path, (kind, vp, e, end), dst = job
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as t:
                t.write(VPK.file_data(vp, e, end) if kind == 'vpk' else open(vp, 'rb').read()); tmp = t.name
            try:
                subprocess.run([ff, '-v', 'error', '-y', '-i', tmp, '-c:a', 'libvorbis', '-q:a', '5', dst + '.tmp.ogg'],
                               check=True, capture_output=True)
                os.replace(dst + '.tmp.ogg', dst)
            finally:
                os.remove(tmp)
        return path
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for path in ex.map(conv, jobs):
            M.add('portal/override/' + path[:-4] + '.ogg', os.path.join(gen, 'ogg', path[:-4] + '.ogg'))
    log('  mp3 -> ogg converted: %d' % len(jobs))
    # 10b. Portal NX engine assets missing from the PC game. The Switch renderer's final pass uses
    #      dev/engine_post_nvn_maincolortarget (and other *_nvn materials) and the Portal client draws
    #      models/portals/*renderfix*; without them the whole 3D view is the error texture.
    import zipfile
    pc = set(k.split('/', 1)[1] for k in M.m if '/' in k)
    for k in M.m:
        if k.endswith('_dir.vpk'):
            ents, _, _ = VPK.read_dir(M.m[k]); pc.update(e[0] for e in ents)
    z = zipfile.ZipFile(os.path.join(ROMFS, 'game.zip'))
    keep = {'hl2': ('materials/', 'models/', 'scenes/', 'shaders/'), 'portal': ('materials/', 'models/', 'particles/')}
    pnx = os.path.join(gen, 'portalnx'); n = 0
    for i in z.infolist():
        name = i.filename.lower()
        if name.endswith('/') or '/' not in name: continue
        top, rest = name.split('/', 1)
        if top not in keep or not rest.startswith(keep[top]) or rest in pc: continue
        dst = os.path.join(pnx, rest)
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True); open(dst, 'wb').write(z.read(i))
        M.add('portalnx/' + rest, dst); n += 1
    log('  portalnx fallback: %d files' % n)
    progress(46, 'NPC response rules')
    # 10b. per-game NPC response rules (talker sets, read by patches/server_talker.s by map prefix)
    import talkersets
    for name, files in talkersets.build(M.m, gen).items():
        for fn in files:
            M.add('hl2/scripts/%s/%s' % (name, fn), os.path.join(gen, 'hl2', 'scripts', name, fn))
    log('  talker sets: %s' % {k: len(v) for k, v in talkersets.SETS.items()})
    # 10c. stale node graphs: Valve's .ain for these maps carry an older map revision than the BSP, so
    # a save load finds "no node graph" and disables AI. Node lists match; fix the header revision.
    fix_node_graphs(M, gen)
    progress(48, 'Per-map asset packs')
    # 10d. per-map packs: each HL2/Ep1/LC map gets its own game's version of assets the episodes
    # changed (broken grass/props/models in HL2 maps otherwise). Runs on the final map files.
    import gamepaks
    rep = gamepaks.build_map_paks(M, gen, log=log, progress=lambda i, n: progress(48 + 22 * i // n, 'Per-map asset packs (%d/%d)' % (i, n)))
    log('  map packs: %d maps, %d files' % (len(rep), sum(len(v) for v in rep.values())))
    progress(70, 'Launcher and title info')
    # 11. exefs / control
    exefs = make_exefs(gen); ctl = make_control(gen)
    json.dump(M.m, open(os.path.join(a.out, 'manifest.json'), 'w'), indent=0)
    total = sum(os.path.getsize(p) for p in M.m.values())
    log('manifest: %d files, %.2f GB' % (len(M.m), total / 2**30))
    return M, exefs, ctl

ENGINE_GEN = ('rom_boot_params.txt', 'gameinfo.txt', 'autoexec.cfg', 'server.nro', 'launcher_main.nrr',
              '360controller-android.cfg')

def is_engine(romfs_path, src, gen):
    """Engine side = Portal's Switch files + generated engine config. Everything else is HL2 content."""
    src_n = os.path.normcase(os.path.abspath(src))
    if src_n.startswith(os.path.normcase(os.path.abspath(P1))):
        return True
    gen_n = os.path.normcase(os.path.abspath(gen))
    if src_n.startswith(os.path.join(gen_n, 'portalnx')):
        return True
    return src_n.startswith(gen_n) and os.path.basename(src_n) in ENGINE_GEN

def write_content_tree(content, root, log=print):
    """Lay out the HL2 content as a LayeredFS romfs folder (hard links on the same drive)."""
    import shutil
    if os.path.exists(root):
        shutil.rmtree(root)
    linked = copied = 0
    for dst, src in content.items():
        p = os.path.join(root, dst)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        try:
            os.link(src, p); linked += 1
        except OSError:
            shutil.copy2(src, p); copied += 1
    log('content folder: %s (%d hard links, %d copies)' % (root, linked, copied))

def link_eden(target, name):
    """Point an Eden mod folder (load/<TID>/<name>) at target via a directory junction."""
    import _winapi
    d = os.path.expandvars(r'%%APPDATA%%\eden\load\%016X' % TID)
    os.makedirs(d, exist_ok=True)
    link = os.path.join(d, name)
    if os.path.lexists(link):
        os.rmdir(link)  # removes an old junction (refuses a real, non-empty folder)
    _winapi.CreateJunction(os.path.abspath(target), link)
    log('Eden mod folder:', link, '->', target)

def pack_nsp(a, romfs_manifest, exefs, ctl, img, out):
    import subprocess
    progress(72, 'Building the RomFS image (long)')
    log('building romfs image...')
    mkromfs.build_manifest(romfs_manifest, img)
    progress(88, 'Packing the NSP')
    cnmt = os.path.join(P1, 'meta_01007bb017812000', 'sec0', 'Application_01007bb017812000.cnmt')
    subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), 'nxpack.py'), '--tid', '%016X' % TID,
                    '--exefs', exefs, '--romfs', img, '--logo', LOGO, '--control', ctl, '--template-cnmt', cnmt,
                    '--out', out], check=True)
    log('NSP:', out)
    progress(100, 'Done')

def prepare_portal(nsp, keys):
    """Inputs from the user's own Portal NX dump: NSP -> work/portal1 (nxextract, user's keys), then
    the game.zip entries listed in tools/portal_zip_files.txt -> work/portal1/zip."""
    import zipfile, subprocess
    if not os.path.exists(os.path.join(EXEFS, 'main')):
        if not nsp:
            sys.exit('work/portal1 is missing: pass --portal-nsp <your Portal NX .nsp> (and --keys <prod.keys>)')
        subprocess.check_call([sys.executable, os.path.join(PROJ, 'tools', 'nxextract.py'), 'extract', nsp, P1,
                               '--keys', keys])
    names = [l.strip() for l in open(os.path.join(PROJ, 'tools', 'portal_zip_files.txt')) if l.strip() and not l.startswith('#')]
    todo = [n for n in names if not os.path.exists(os.path.join(ZIP, n))]
    if todo:
        z = zipfile.ZipFile(os.path.join(ROMFS, 'game.zip'))
        for n in todo:
            dst = os.path.join(ZIP, n); os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'wb').write(z.read(n))
        log('  game.zip: extracted %d files' % len(todo))

def build_mmod(src, out):
    """Optional: HL2 MMod 1.3 (zip or folder) -> <out>/sd_card/hl2nx/custom/hl2mmod. MMod stays an SD
    mod (not in the NSP): the game's MMod code only acts while that folder exists, and Options -> MMod
    switches it on/off."""
    import mmodnx, zipfile, tempfile
    progress(86, 'HL2 MMod (optional)')
    mmodnx.HL2_SCRIPTS = os.path.join(HL2, 'hl2', 'scripts')
    tmp = None
    if os.path.isfile(src) and src.lower().endswith('.zip'):
        tmp = tempfile.mkdtemp(prefix='mmod_', dir=out)
        log('MMod: extracting %s' % src)
        with zipfile.ZipFile(src) as z: z.extractall(tmp)
        src = tmp
    root = mmodnx.find_root(src)
    if not root:
        raise SystemExit('--mmod: no HL2MMod/VPKs/Art_dir.vpk found in %s (need HL2 MMod 1.3)' % src)
    sd = os.path.join(out, 'sd_card')
    dst = os.path.join(sd, 'hl2nx', 'custom', 'hl2mmod')
    if os.path.exists(dst): shutil.rmtree(dst)
    log('MMod: porting %s' % root)
    rep = mmodnx.install(root, sd)
    log('MMod: %s files kept, %s PC-only files left out -> %s' % (rep.get('kept'), rep.get('skipped'), dst))
    log('MMod: copy the "hl2nx" folder from %s to the root of your SD card' % sd)
    if tmp: shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(PROJ, 'build'))
    ap.add_argument('--skip-romfs', action='store_true')
    ap.add_argument('--skip-nsp', action='store_true')
    ap.add_argument('--split', action='store_true',
                    help='testing layout: small engine-only NSP + HL2 content as a LayeredFS mod folder')
    ap.add_argument('--portal-nsp', help="your own Portal NX dump (.nsp); extracted to work/portal1 if not there yet")
    ap.add_argument('--keys', default=hostpaths.default_keys(),
                    help='your prod.keys (for --portal-nsp)')
    ap.add_argument('--hl2', help='PC Half-Life 2 install folder (default: env HL2NX_HL2 or the Steam path)')
    ap.add_argument('--mmod', help='optional: your HL2 MMod 1.3 zip or extracted folder; ported to '
                    '<out>/sd_card/hl2nx/custom/hl2mmod (copy sd_card/hl2nx to the SD card root)')
    a = ap.parse_args()
    if a.hl2:
        global HL2
        HL2 = a.hl2
    progress(0, 'Preparing Portal NX files')
    prepare_portal(a.portal_nsp, a.keys)
    os.makedirs(a.out, exist_ok=True)
    M, exefs, ctl = build(a)
    if a.mmod:
        build_mmod(a.mmod, a.out)
    gen = os.path.join(a.out, 'gen')
    if a.split:
        engine = {k: v for k, v in M.m.items() if is_engine(k, v, gen)}
        content = {k: v for k, v in M.m.items() if k not in engine}
        log('split: engine %d files (%.2f GB), content %d files (%.2f GB)' % (
            len(engine), sum(os.path.getsize(p) for p in engine.values()) / 2**30,
            len(content), sum(os.path.getsize(p) for p in content.values()) / 2**30))
        croot = os.path.join(a.out, 'content')
        write_content_tree(content, os.path.join(croot, 'romfs'))
        link_eden(croot, 'hl2content')
        if not a.skip_nsp:
            pack_nsp(a, engine, exefs, ctl, os.path.join(a.out, 'hl2nx_engine.romfs'),
                     os.path.join(a.out, 'Half-Life 2 NX [%016X] (engine only).nsp' % TID))
        return
    if not a.skip_nsp:
        pack_nsp(a, M.m, exefs, ctl, os.path.join(a.out, 'hl2nx.romfs'),
                 os.path.join(a.out, 'Half-Life 2 NX [%016X].nsp' % TID))
    else:
        progress(100, 'Done (no NSP)')

if __name__ == '__main__':
    main()
