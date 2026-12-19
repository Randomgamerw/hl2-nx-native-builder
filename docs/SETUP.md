# Setup guide: requirements and opening the tools

The builder and the mod porter are Python programs with a window. You install Python and a few
packages once, then open them with a double-click (Windows) or one command (Linux).

## 1. What you need

| | |
|---|---|
| Portal NX dump | `Portal [01007BB017812000][v0].nsp` (base game, no update) |
| Keys | `prod.keys` from your own Switch (Lockpick_RCM) |
| PC Half-Life 2 | The Steam version, installed |
| Python | 3.10 or newer, with tkinter |
| Disk space | About 30 GB free for the build folder |

## 2. Get the builder

On the repository page, click **Code → Download ZIP** and extract it anywhere (for example
`C:\HL2NX`). Or with git:

```powershell
git clone https://github.com/Randomgamerw/hl2-nx-native-builder
```

## 3. Install Python

### Windows

1. Download Python 3.12 (or any 3.10+) from [python.org/downloads](https://www.python.org/downloads/).
2. In the installer, tick **Add python.exe to PATH** on the first screen, then click **Install Now**.
   The default install includes tkinter, which the windows need.
3. Check it: open PowerShell and run

   ```powershell
   python --version
   ```

   It should print `Python 3.x.x`. If it opens the Microsoft Store instead, Python isn't on PATH:
   run the installer again, choose **Modify**, and tick **Add Python to environment variables**.

### Linux (Debian, Ubuntu and similar)

```bash
sudo apt install python3 python3-tk python3-venv
```

Other distros: install Python 3 and its Tk package (`python3-tkinter` on Fedora, `tk` on Arch).

## 4. Install the packages

Open a terminal **in the builder folder** (the one with `requirements.txt`).

### Windows

In File Explorer, open the folder, click the address bar, type `powershell` and press Enter. Then:

```powershell
python -m pip install -r requirements.txt
```

### Linux

Newer distros don't let pip install into the system Python, so use a virtual environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

Run `. .venv/bin/activate` again in each new terminal before opening the tools.

What gets installed: `pycryptodome` (reads the Switch dump), `pillow`, `numpy`, `lz4`,
`texture2ddecoder` and `etcpak` (textures), `imageio-ffmpeg` (sound conversion, with its own
ffmpeg), and `capstone` (only used by the analysis tools).

## 5. Open the builder

- **Windows:** double-click `tools\builder.bat`.
- **Linux:** run `tools/builder.sh`.

Pick the Portal dump, `prod.keys`, the Half-Life 2 folder and an output folder (keys and Half-Life 2
are usually found automatically). Optionally add your MMod download. Press **Build**. A full build
takes roughly an hour. Then follow [Installing on a Switch](../README.md#installing-on-a-switch).

## 6. Open the mod porter

- **Windows:** double-click `tools\modporter.bat`, or drag mod folders, `.vpk` or `.zip` files onto it.
- **Linux:** run `tools/modporter.sh`, optionally followed by mod folders or files.

How to use it: [Mods and the mod porter](../README.md#mods-and-the-mod-porter).

## Troubleshooting

| Problem | Fix |
|---|---|
| Double-clicking the `.bat` does nothing | Run `python tools\builder_ui.pyw` (or `modporter.pyw`) in PowerShell from the builder folder to see the error |
| `python` opens the Microsoft Store | Python isn't on PATH. See step 3 |
| `No module named 'Crypto'` (or `PIL`, `numpy`, `etcpak`...) | The packages aren't installed for this Python. Repeat step 4 |
| `No module named 'tkinter'` (Linux) | `sudo apt install python3-tk` |
| `externally-managed-environment` from pip (Linux) | Use the virtual environment in step 4 |
| Linux: `Permission denied` on the `.sh` files | `chmod +x tools/builder.sh tools/modporter.sh` |
| Keys or Half-Life 2 not found | Pick them by hand with **Browse...** |
