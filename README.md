# Half-Life 2 NX builder

Builds a native Nintendo Switch version of **Half-Life 2, Episode One, Episode Two and Lost Coast**
from two things you own:

- your dump of **Portal: Companion Collection** (Portal 1, v0), whose engine is NVIDIA Lightspeed's
  64-bit Switch port of Source, and
- your **PC Half-Life 2** install from Steam (20th Anniversary update).

The result is an installable `.nsp` with its own title ID (`0100B1F2E2000000`), its own save data
and a game chooser, like the Orange Box. It runs on the Portal engine, not the Android port.

**This repository contains no Valve or Nintendo files, and no keys.** Everything game-related is read
from your own copies when you build. The `.nsp` you build contains Valve's game files, so it is for
your own use only: don't share it.

How the engine works, what broke when HL2 ran on it, and how each problem was fixed:
[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

## What you need

| | |
|---|---|
| Portal NX dump | `Portal [01007BB017812000][v0].nsp` (base game, no update) |
| Keys | `prod.keys` from your own Switch (Lockpick_RCM). Found automatically in the usual emulator folders or `~/.switch/prod.keys` |
| PC Half-Life 2 | Steam install with `hl2/hl2_pak_dir.vpk`. Found automatically in the usual Steam folders |
| Python | 3.10 or newer, with tkinter (Linux: `sudo apt install python3-tk`) |
| Disk space | about 30 GB free for the build folder |

Install the Python packages once:

```powershell
pip install -r requirements.txt
```

## Building

**With the window:** run `tools/builder.bat` (Windows) or `tools/builder.sh` (Linux). Pick the Portal
dump, `prod.keys`, the HL2 folder and an output folder, then press **Build**. A progress bar shows
each step. A full build takes roughly an hour.

**From the command line:**

```powershell
python tools/build_hl2nx.py --portal-nsp "Portal [01007BB017812000][v0].nsp" --keys prod.keys --hl2 "C:/Program Files (x86)/Steam/steamapps/common/Half-Life 2" --out build
```

The first run extracts the needed parts of the Portal dump into `work/portal1`; later runs reuse
them. The output is `build/Half-Life 2 NX [0100B1F2E2000000].nsp`. Check it before installing:

```powershell
python tools/nxverify.py "build/Half-Life 2 NX [0100B1F2E2000000].nsp"
```

The last line should be `RESULT: ALL OK`.

## Installing on a Switch

1. Atmosphère with signature patches (the NSP uses zeroed signatures, like all homebrew NSPs).
2. Install the NSP with DBI, Tinfoil or Goldleaf (about 12 GB). On a FAT32 card, install over
   USB/network or use a split NSP.
3. Launch **Half-Life 2** from the home menu, then pick a game.

Don't put files for this title under `atmosphere/contents/0100B1F2E2000000/romfs` (LayeredFS).
With this title, that crashes the whole console. Mods go in `sd:/hl2nx/` instead (see below).

## Playing

- **Game chooser:** at boot you pick Half-Life 2, Episode One, Episode Two or Lost Coast. Each has
  its own chapters, saves and menus. **Change game** in the main menu goes back to the chooser.
- **Weapon selection** (Options): Console "+" on the d-pad (default), PC list or carousel.
- Also in Options: gyro aiming, weapon field of view and position, colour correction, MMod on/off.

## Mods

Content mods (models, materials, sounds, scripts, maps) work like PC `custom/` folders:

```
sd:/hl2nx/custom/<modname>/...
```

PC mods need converting first (model versions, `.ani` files, texture sizes). Use the mod porter:
`tools/modporter.bat` or `python tools/modporter.pyw`. Drag a mod folder, `.vpk` or `.zip` onto it
and it writes the Switch version to your SD card. All file and folder names must be lowercase.

**HL2 MMod 1.3:** drop the MMod zip onto the mod porter. It ports MMod's content and turns on the
extra weapons (AR3 pickup from mounted guns, stunstick) and iron sights. Switch it with
Options → MMod (needs a restart). Mods that need their own `client.dll`/`server.dll` can't run.

## Known limits

- The first load of each map is slow, because shaders compile on the Switch's CPU. Later loads
  are fast.
- Bink videos don't play.
- Episode Two's Magnusson and the Advisor are stand-ins, since the Portal server lacks their code.

## Repository layout

| Path | What |
|---|---|
| `tools/build_hl2nx.py` | The builder (every step from the dumps to the NSP) |
| `tools/builder_ui.pyw` | The builder window |
| `tools/modporter.pyw`, `modnx.py`, `mmodnx.py` | Mod porter |
| `tools/nxextract.py`, `nxpack.py`, `mkromfs.py`, `nxupdate.py`, `nxverify.py` | Switch container tools (NSP/NCA/RomFS, updates, verifier) |
| `tools/vpk.py`, `vpkrepack.py`, `bsppak.py`, `mdlembed.py`, `gamepaks.py`, `talkersets.py` | Source content tools |
| `tools/nsopatch.py`, `nxdis.py`, `xref.py`, `tid_scan.py`, `trunc_scan.py` | Binary patching and analysis |
| `tools/portal_zip_files.txt` | Names of the Portal `game.zip` files the build uses (names only) |
| `patches/*.s` | AArch64 code caves patched into the engine modules (with their assembled `.bin`) |
| `docs/` | How it works, and design notes |

## License

The code and docs in this repository are under the [MIT License](LICENSE). That covers this
repository only. Half-Life 2, Portal and their files are Valve's, and the Switch system files and
keys are Nintendo's. None of them are included here, and you need your own legal copies to build.
