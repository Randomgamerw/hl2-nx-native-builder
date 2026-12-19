#!/bin/sh
# Converts PC content mods for HL2 NX. Pass mod folders, .vpk or .zip files, or start it empty.
# Needs python3 with tkinter (Debian/Ubuntu: sudo apt install python3-tk), plus: pip install -r ../requirements.txt
exec python3 "$(dirname "$0")/modporter.pyw" "$@"
