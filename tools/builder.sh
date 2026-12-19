#!/bin/sh
# Builds your own Half-Life 2 NX .nsp from your Portal NX dump and PC Half-Life 2.
# Needs python3 with tkinter (Debian/Ubuntu: sudo apt install python3-tk), plus: pip install -r ../requirements.txt
cd "$(dirname "$0")" && exec python3 builder_ui.pyw "$@"
