# How Half-Life 2 NX works

Half-Life 2 NX runs Half-Life 2, Episode One, Episode Two and Lost Coast on the Switch engine from
**Portal: Companion Collection** (NVIDIA Lightspeed's native 64-bit Switch port of Source). It isn't
an Android port, and no PC engine code is involved: the engine, renderer and game code are Portal's
Switch binaries. The builder adds the PC Half-Life 2 game files you own, plus a set of binary
patches that make HL2 run correctly on that engine.

This document explains how the NX engine is put together, what broke when HL2 content was run on
it unmodified, and how each problem was fixed. Addresses are offsets in Portal NX's v0 modules (the
build the builder checks for).

---

## 1. The NX Source engine

### Title layout

A Switch title has an **ExeFS** (code) and a **RomFS** (read-only files).

| Where | What |
|---|---|
| `exefs/main` | The **launcher**: a small NSO that sets up the filesystems, reads boot parameters and loads the engine. It also contains NVIDIA's file-API wrappers (`fopen_nx`, `stat_nx`, `scandir_nx`, ...) used by everything else. |
| `exefs/main.npdm` | Permissions: title ID, filesystem access, main thread stack size. |
| `exefs/rtld, sdk, subsdk*` | Nintendo runtime and SDK; unchanged. |
| `romfs/nro/*.nro` | The engine itself as dynamically loaded modules: `engine`, `client`, `server`, `materialsystem`, `filesystem_stdio`, `vphysics`, `GameUI`, `tier0`, and so on. They're 64-bit ARM builds of Valve's DLLs. |
| `romfs/.nrr/launcher_main.nrr` | The NRO whitelist. The loader refuses any NRO whose SHA-256 isn't listed, so every patched NRO needs a regenerated NRR. |
| `romfs/game.zip` | Portal's game files in one zip (Portal content, plus HL2 files NVIDIA left in from their Shield port). |
| `romfs/nxcontent/` | Switch-only data: `nvsb/` precompiled NVN shader binaries, `fs_cache_list/` per-map RAM preload lists, `i18n/` localisation. |
| `romfs/platform/` | Switch versions of the shared VGUI/platform files. |

### Filesystem rules the launcher enforces

- **Game folder is hard-coded to `portal/`.** Saves go to `portal/save/` and settings to
  `portal/cfg/config.cfg`, both on the save-data filesystem. So HL2 also lives in `portal/`, with its
  own `gameinfo.txt` search paths pointing at `hl2/`, `episodic/`, `ep2/` and `lostcoast/`.
- **Without `game.zip`, the file wrappers read loose `rom:/` files.** HL2's VPKs and loose files are
  therefore shipped straight in the RomFS, with no 4 GB zip limit.
- **Save data needs an explicit commit.** The launcher keeps an "open write files" counter on the
  save FS and calls `nn::fs::Commit` when it reaches zero. Without a commit, nothing written survives
  a restart.
- **Only some paths are writable.** `portal/save/`, `portal/cfg/config.cfg` and the shader cache
  map to save data; every other write fails.
- **The SD card isn't mounted** for the game. HL2 NX's launcher patch mounts it itself (see 3.6).

### Rendering and shaders

Shaders are Valve's HLSL compiled for NVN. Portal ships compiled binaries (`nxcontent/nvsb/*.nvsb`
plus `shadermap.csv`) for Portal's combos only. Any combo not in that set is compiled at runtime by
`glslc`, running on the Switch CPU. HL2 uses different combos, so its first load of each map is slow
while shaders compile, and later loads are fast. The materialsystem still has Valve's generator
switches (`-genshaderbinaries`), which can produce `.nvsb` files on an emulator.

The final screen pass uses NVIDIA's NVN post-process materials (`dev/engine_post_nvn_*`). These
exist only in Portal's files, not in the PC game. Without them the whole 3D view renders as the
pink/black error texture, so the build ships Portal's NX-only assets as a lowest-priority
`portalnx/` search path.

### Platform conditionals

Valve's `.res`/`.txt` files use conditions like `[$WIN32]`, `[$X360]` and `[$DECK]`. On the Switch:

- The **scheme parser** (fonts, `clientscheme.res`) treats both `[$WIN32]` and `[$X360]` as false;
  only `[$NX]` and unconditional lines apply.
- The **HUD animation parser** rejects `[$DECK]` outright and drops the whole sequence.
- NVIDIA's own HL2 files (left in Portal's `game.zip`) already use `[$NX]` for the fonts they touched.

---

## 2. Building HL2 on top of it

1. **Engine modules:** Portal's NROs, patched (section 3) and listed in a regenerated NRR.
2. **Launcher:** Portal's `main` plus our patches (save commits, SD card mods, game chooser
   relaunch), and `main.npdm` with SD-card access and an 8 MB main stack.
3. **Content:** the PC VPKs, repacked (3.3), and the loose files.
4. **Switch UI:** NVIDIA's HL2 HUD, menu, controller and options files from Portal's `game.zip`.
   They came from the Shield port, so they're console-style and controller-ready.
5. **Per-game layout:** HL2, Ep1, Ep2 and Lost Coast are separate games, as in the Orange Box
   (3.5). A small chooser appears at boot, and "Change game" relaunches the title.
6. **Packaging:** our own RomFS writer and NCA/NSP packer, plus an update (BKTR patch) builder.

---

## 3. Problems with the straight Portal rip, and the fixes

### 3.1 64-bit bugs

Portal NX is a 64-bit build of code written for 32-bit PCs, and HL2 exercises paths Portal never
does. These bugs only show up on real hardware, because emulator addresses usually fit in 32 bits.

| Symptom | Cause | Fix |
|---|---|---|
| Freeze in the train station when the main hall comes into view | Spin read-write locks store the writer's thread ID in 32 bits but compare it against the 64-bit current ID, so the main thread deadlocks on its own lock | 10 compare sites widened across client, server, engine, filesystem and tier0 (`TID_CMP32`, found with `tools/tid_scan.py`) |
| Breen's monitors hang or corrupt Point Insertion | `PointCameraSetupVisibility` uses an `int` loop index that truncates a linked-list pointer | Three instructions in the server keep the full 64-bit value |
| AI follow behaviour crashes; `point_camera` lookups fail | Pointer truncation (`lsl #32` / `asr #32` before a dereference) | 15 server and 3 client sites rewritten as 64-bit moves (`tools/trunc_scan.py`) |
| A door opening crashes the game | Depth bucket sort computes `INT_MAX` for an extreme distance and writes far out of range | The index is clamped (`patches/client_sortclamp.s`) |

### 3.2 Saves and the save filesystem

| Symptom | Cause | Fix |
|---|---|---|
| Saves and settings lost on restart (real hardware only) | The commit counter counts every opened file. HL2's VPKs stay open all session, so it never reaches 0, and an engine save lock is unbalanced on HL2's save paths | 5 launcher edits make writes commit immediately (`MAIN_EDITS`) |
| Crash 2002-6457 on boot after playing | A failed open called `Commit` while another thread had a file open for writing | The failed-open path no longer commits; `fclose` still does |
| Physics objects crash when a save loads (trainstation, canals) | Hinge and slide constraints come back from a save with a null reference object | Null guards in the server (`server_hingefix.s`, `server_slidefix.s`) |
| NPCs stand still after loading some saves | Valve ships 6 node graphs (`.ain`) whose map revision is older than the BSP. A fresh load rebuilds them, a save load disables AI | The header revision is corrected (node lists are identical) |

### 3.3 Filesystem limits

| Symptom | Cause | Fix |
|---|---|---|
| Late file opens fail | Source keeps every VPK chunk open, and HL2's ~70 chunks exhaust the Switch's handle budget | `tools/vpkrepack.py` repacks each VPK set as a `_dir` plus a few archives of 1 GB or less (2 GB+ archives hang) |
| NPCs T-pose or slide; scripted scenes break | Async reads of `.ani` animation blocks always fail on the NX filesystem | `tools/mdlembed.py` embeds the animation data in the `.mdl` |
| `custom/` mod folders never mount | The NX directory listing opens folders in "files only" mode | `filesystem_stdio` opens them with files and folders |
| An SD-card LayeredFS overlay for this title crashes the whole console | Atmosphère LayeredFS with this 11 GB RomFS | No LayeredFS at all: the launcher mounts the SD card and routes `/hl2nx/...` paths to it (`patches/main_sdmods.s`), so mods go in `sd:/hl2nx/custom/<mod>/` |
| Train station level 2 overflows the stack while loading | A server loop allocates stack space per hull edge for one complex prop | Main thread stack raised from 1 MB to 8 MB |

### 3.4 Portal game code acting on HL2

Portal's client and server are built from HL2's code with Portal on top, and some of the Portal
parts misbehave in HL2.

| Symptom | Cause | Fix |
|---|---|---|
| Enemies' guns eject casings but fire no bullets | A Portal/HL2MP hack in `SetActivity` gives NPC weapons the first-person model, which has no NPC fire events | Only players get the view model (`server_npcwpnmodel.s`) |
| Map load hangs on train station level 2 | Portal's static-prop polyhedron cache, used for portal clipping, loops forever on one HL2 prop | The cache build is skipped (only portals use it) |
| Can't grab mounted guns, and they shoot no bullets | Portal's use code ignores `func_tank`; HL2 maps name the ammo type differently | HL2's use search is restored and the ammo names are mapped (`server_tankammo.s`) |
| Red screen tint until healed | Portal's health-regeneration think sends a red fade every tick while hurt | That call is removed |
| Flashlight doesn't work | Portal's player spawn disables the flashlight | Enabled |
| White square under the crosshair | Portal's own crosshair HUD element | Hidden in the HUD layout |
| Lip sync runs at about 10 fps | Voice time only advances once per audio-mixer buffer | A client hook extrapolates it with the game clock (`client_lipsync.s`) |

### 3.5 One search path for four games

The first version mounted all four games in one Episode Two-style search path. On PC, though, each
game mounts only its own content, so assets the episodes changed replaced HL2's originals.

| Symptom | Cause | Fix |
|---|---|---|
| Wrong props and broken foliage in HL2 maps (the canals gate stands upright) | Episode versions of props, materials and detail sprites won over HL2's | Each HL2/Ep1/LC map gets its own game's assets in its embedded pak (`tools/gamepaks.py`) |
| NPCs don't talk when you press use, or say episode lines | Every map loaded Ep2's response rules | Per-game rule sets (`tools/talkersets.py`), chosen by map prefix in the server (`server_talker.s`) |
| Cutscene body animations fail, the vortigaunts are the wrong colour | All campaigns used Ep2's character animations and materials | **Game split**: separate per-game search paths, menus, chapters, captions, title fonts and saves, with a chooser that relaunches the title via `nn::oe::RestartProgram` (the engine's own `_restart` aborts on NX) |

### 3.6 UI and menus

| Symptom | Cause | Fix |
|---|---|---|
| Console "+" weapon HUD draws only one icon | In fast-switch modes the HUD draws inside `PushFullscreenViewport` whenever a render target is bound (always on NX). That pass is lost; only the last buffered glyph, flushed after the pop, survives | The push is skipped (a 1-instruction client patch). Verified against NVIDIA's Shield client, which has identical code |
| HUD animations missing (white square, weapon menu) | The anniversary `hudanimations.txt` uses `[$DECK]`, which the parser rejects | NVIDIA's console version is used |
| Menu titles drawn as weapon icons | The anniversary scheme names each episode's title font but never loads its `.ttf`, so it falls back to the HL2 font (whose lowercase letters are weapon icons) | Each game's scheme loads its own title font |
| Subtitles tiny | The PC scheme was in use | Portal NX's console scheme is the base |
| Achievements hidden, no unlock popup | NVIDIA's menu hides them on NX; the anniversary `gameevents.res` lacks NVIDIA's popup event | Menu entry shown, event declared, HL2/Ep1/Ep2 achievements registered |

### 3.7 Tooling bugs found on the way

- The NCA packer wrote the RomFS IVFC master hash 8 bytes too early. Eden doesn't check it, but a
  real Switch reports the data as corrupted. Always run `tools/nxverify.py` on a built NSP.
- devkitPro's `build_romfs` produces corrupt images on Windows, so the build uses `tools/mkromfs.py`.

---

## 4. Debugging methods that worked

- **Hang watchdog** (`patches/client_watchdog.s`): a thread that crashes the game after 120 s with
  no frames, so Atmosphère writes a crash report with every thread's stack.
- **Crash-report recorders:** a deliberate bad read with the values of interest in registers. This
  is the most reliable way to log on hardware, since file writes from the engine fail.
- **Engine log in Eden** (`tools/devpatch.py spewlog`): redirects tier0 output to
  `svcOutputDebugString`, which Eden logs.
- **Comparing with NVIDIA's other ports:** the Shield client (`libclient.so`, 32-bit ARM, no symbols)
  draws the same HUD code, which separated engine bugs from client bugs.

---

## 5. Known limits

- First load of each map compiles shaders on the Switch CPU (slow); later loads are fast.
- Mods that ship their own `client.dll`/`server.dll` can't run; only content mods (models,
  materials, sounds, scripts, maps) work.
- All mod file and folder names must be lowercase.
