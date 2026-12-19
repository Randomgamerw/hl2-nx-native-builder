# Half-Life 2 NX builder

Builds a native Nintendo Switch version of **Half-Life 2, Episode One, Episode Two and Lost Coast**
from two things you own:

- your dump of **Portal: Companion Collection** (Portal 1, v0), whose engine is NVIDIA Lightspeed's
  64-bit Switch port of Source, and
- your **PC Half-Life 2** install from Steam (20th Anniversary update).

The result is an installable `.nsp` with its own title ID (`0100B1F2E2000000`), its own save data
and a game chooser, like the 20th Anniversary update. It runs on the Portal engine, not the Android port.

**This repository contains no Valve or Nintendo files, and no keys.** Everything game-related is read
from your own copies when you build. The `.nsp` you build contains Valve's game files, so it is for
your own use only: don't share it.

How the engine works, what broke when HL2 ran on it, and how each problem was fixed:
[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

## What you need

New to Python? The **[setup guide](docs/SETUP.md)** walks through installing it, the packages, and
opening the builder and the mod porter, with fixes for common problems.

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
dump, `prod.keys`, the HL2 folder and an output folder. Optionally point the **HL2 MMod (optional)**
section at your MMod download (see [HL2 MMod](#hl2-mmod-optional)). Then press **Build**. A progress bar shows
each step. A full build takes roughly an hour.

![The builder window](docs/img/builder.png)

**From the command line:**

```powershell
python tools/build_hl2nx.py --portal-nsp "Portal [01007BB017812000][v0].nsp" --keys prod.keys --hl2 "C:/Program Files (x86)/Steam/steamapps/common/Half-Life 2" --out build
```

Add `--mmod "HL2MMod_1.3_Fixed.1.zip"` (the zip or its extracted folder) to port MMod too.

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

## Mods and the mod porter

Content mods (models, materials, sounds, scripts, maps) load from the SD card, like PC `custom/`
folders. There are three mod folders, so mods that ship separate HL2 and episode versions can each
go where they belong:

| Folder | Loaded by |
|---|---|
| `sd:/hl2nx/custom/<mod>/` | every game |
| `sd:/hl2nx/custom_hl2/<mod>/` | Half-Life 2 and Lost Coast only |
| `sd:/hl2nx/custom_episodes/<mod>/` | Episode One and Episode Two only |

A game's own folder ranks above `custom`, so if a mod is in both, the game-specific version wins.

PC mods can't be copied over as they are. Their models use a newer format, their animations sit in
separate `.ani` files the Switch can't stream, their MP3 sounds won't play, and their textures
are often too big for the Switch's memory. The **mod porter** converts them for you:

![The mod porter window](docs/img/modporter.png)

1. Start it: `tools/modporter.bat` (Windows) or `tools/modporter.sh` (Linux).
2. Drag mod folders, `.vpk` or `.zip` files onto the window, or use **Add folder...** /
   **Add .vpk / .zip...**.
3. In **Load in**, pick which games load the mod: **All games** (the default), **Half-Life 2 +
   Lost Coast**, or **Episode One + Episode Two**.
4. Put the Switch's SD card in your PC (or mount it over USB from Hekate) and pick its drive.
   You can also convert to a folder and copy it over yourself.
5. Press **Convert**. Each mod is converted and installed into the folder for the games you picked.
6. The **Mods on SD card** list shows every installed mod and which games load it. **Enable /
   Disable** moves a mod to the matching `_disabled` folder (for example `custom_hl2_disabled`)
   and back, without deleting it.

### Picking the mod folder (Load in)

**Load in** decides which SD folder the porter installs a mod into, and so which games load it:

| Load in | Installs to | Loaded by |
|---|---|---|
| All games | `hl2nx/custom/<mod>/` | HL2, Lost Coast, Episode One, Episode Two and the game chooser menu |
| Half-Life 2 + Lost Coast | `hl2nx/custom_hl2/<mod>/` | HL2 and Lost Coast |
| Episode One + Episode Two | `hl2nx/custom_episodes/<mod>/` | Episode One and Episode Two |

- Each game searches its own folder first, then `custom`, then its built-in files. So a mod in a
  game's folder overrides the same file in `custom`, and both override the game.
- Use **All games** for mods that only change shared things (weapon or NPC models, textures,
  sounds). Use a game folder when a mod comes in separate HL2 and episode versions (install each
  version into its own folder), or when it changes things that only exist in one game, such as
  HL2's chapter 1 or one game's maps.
- Disabled mods go in the matching `_disabled` folder (`custom_disabled`, `custom_hl2_disabled`,
  `custom_episodes_disabled`). No game loads these, and **Enable** moves them back.
- HL2 MMod always goes in `custom`, whatever **Load in** says: the in-game MMod switch looks for
  it there.
- Copying a mod over by hand works the same way: put its folder (the one with `models/`,
  `materials/`, `sound/`... inside) into the folder for the games you want.

What the porter does to each mod:

**Textures** (the **Max texture size** setting, 1024 by default, picks the limit):
- A texture larger than the limit on its longest side is shrunk. Most textures store smaller
  copies of themselves (mipmaps), so the porter drops the largest ones until it fits. Nothing is
  re-compressed, so the only loss is resolution. High-resolution packs (2048 / 4096, such as RTX
  texture mods) come out Switch-sized this way.
- A texture saved at only one size is decoded, scaled down, given new smaller copies and saved
  again in its own format (DXT1, DXT5, BGRA8888 or I8).
- RGBA / RGB textures are converted to BGRA8888, the colour order the Switch engine expects.

**Models**
- Version 49 models are converted to version 48, the newest the Switch engine loads.
- Animations kept in separate `.ani` files are embedded into the model (the Switch can't stream
  them).

**Sound**
- MP3 sound and music is converted to OGG (the Switch engine can't play MP3 and loads the `.ogg`
  of the same name instead).

**Files**
- VPKs are unpacked, and every file and folder name is made lowercase (the Switch is
  case-sensitive).
- PC code (`client.dll`, `server.dll`) and a mod's `gameinfo.txt` are left out with a warning:
  x86 PC code can't run on the Switch.

**Kept at full size** (listed in the porter's report):
- animated textures saved at only one size;
- environment maps (cubemaps) and volume textures;
- texture formats or layouts the porter doesn't recognise.

**Not done:** the porter doesn't reduce the polygon count of heavy models, and doesn't compress
uncompressed textures to DXT (they are still shrunk to the size limit). If a mod is still too heavy
on the Switch after porting, convert it again with **Max texture size** set to 512.

## HL2 MMod (optional)

HL2 MMod 1.3 works as an add-on. Its gameplay code is PC-only,
but the game has its key features built in, and they switch on when MMod's content is installed:
MMod's weapon and NPC models, textures and sounds, the AR3 you can pick up from mounted guns, the stunstick
as a weapon, and iron sights.

You can add it in two ways:

- **In the builder:** point **HL2 MMod (optional)** at the MMod 1.3 zip or its extracted folder
  (or pass `--mmod`). After the build, copy the `hl2nx` folder from `<output>/sd_card/` to the root
  of your SD card.
- **With the mod porter:** drop the MMod zip onto it. It detects MMod and installs it to
  `sd:/hl2nx/custom/hl2mmod` directly (MMod always goes in `custom`, whatever **Load in** says).

Either way, MMod isn't part of the `.nsp`: it lives on the SD card, so you can add or remove it any
time without rebuilding. In game, turn it on or off with **Options -> MMod** (takes effect after a
restart).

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
| `docs/` | Setup guide, how it works, and design notes |

## License

The code and docs in this repository are under the [MIT License](LICENSE). That covers this
repository only. Half-Life 2, Portal and their files are Valve's, and the Switch system files and
keys are Nintendo's. None of them are included here, and you need your own legal copies to build.
