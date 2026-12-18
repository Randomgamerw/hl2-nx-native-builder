#!/usr/bin/env python3
"""HL2 NX Mod Porter: drag-and-drop PC Source mods -> Switch-ready mods for Half-Life 2 NX.

Drop a mod folder, a .vpk (single or *_dir.vpk set) or a .zip onto the window (or onto this
file / modporter.bat). Each mod is converted with modnx.convert (model v49->48, .ani embedded,
textures capped, lowercase paths) and written to an output folder, or installed straight to the
SD card at <drive>:/hl2nx/<folder>/<mod>/, where <folder> picks the games that load it:
custom (all games), custom_hl2 (Half-Life 2 + Lost Coast) or custom_episodes (Episode One + Two).
The "On SD card" list toggles mods on/off by moving them to <folder>_disabled and back.
"""
import os, sys, re, json, shutil, zipfile, tempfile, threading, queue, ctypes, string
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modnx, mmodnx

CONTENT_DIRS = {'models', 'materials', 'sound', 'scripts', 'particles', 'resource', 'maps', 'media', 'cfg'}
CODE_EXT = ('.dll', '.so', '.dylib', '.exe')
# (label, SD folder under hl2nx/): which games load the mod
TARGETS = [('All games', 'custom'), ('Half-Life 2 + Lost Coast', 'custom_hl2'),
           ('Episode One + Episode Two', 'custom_episodes')]
TARGET_LABEL = {f: l for l, f in TARGETS}
DEFAULT_OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'mods_nx')


def mod_name(raw):
    n = os.path.basename(raw.rstrip('/\\'))
    for suf in ('_dir.vpk', '.vpk', '.zip'):
        if n.lower().endswith(suf): n = n[:-len(suf)]
    n = n.lstrip('!').strip().replace('&', 'and').lower()
    n = re.sub(r'[^a-z0-9_.-]+', '_', n).strip('_')
    return n or 'mod'


def find_roots(top):
    """Folders inside `top` that look like a mod root (contain models/, materials/, ...)."""
    roots = []
    for dp, dns, fns in os.walk(top):
        if {d.lower() for d in dns} & CONTENT_DIRS or any(f.lower().endswith('.vpk') for f in fns):
            if {d.lower() for d in dns} & CONTENT_DIRS: roots.append(dp)
            vpks = [os.path.join(dp, f) for f in fns
                    if f.lower().endswith('_dir.vpk') or (f.lower().endswith('.vpk') and not re.search(r'_\d{3}\.vpk$', f.lower()))]
            roots += vpks
            dns[:] = [d for d in dns if d.lower() not in CONTENT_DIRS]   # don't descend into content
    return roots


def expand(path, tmp):
    """input path -> list of (name, source) where source is a folder or vpk path."""
    low = path.lower()
    if os.path.isfile(path) and low.endswith('.zip'):
        dst = tempfile.mkdtemp(dir=tmp)
        with zipfile.ZipFile(path) as z: z.extractall(dst)
        mm = mmodnx.find_root(dst)
        if mm: return [('hl2mmod', 'MMOD:' + mm)]
        roots = find_roots(dst)
        if len(roots) == 1: return [(mod_name(path), roots[0])]
        return [(mod_name(r if r != dst else path), r) for r in roots]
    if os.path.isfile(path) and low.endswith('.vpk'):
        if re.search(r'_\d{3}\.vpk$', low):                       # archive part -> its _dir.vpk
            path = re.sub(r'_\d{3}\.vpk$', '_dir.vpk', path, flags=re.I)
            if not os.path.exists(path): return []
        return [(mod_name(path), path)]
    if os.path.isdir(path):
        mm = mmodnx.find_root(path)
        if mm: return [('hl2mmod', 'MMOD:' + mm)]
        if {d.lower() for d in os.listdir(path) if os.path.isdir(os.path.join(path, d))} & CONTENT_DIRS:
            return [(mod_name(path), path)]
        roots = find_roots(path)
        if len(roots) == 1 and os.path.isdir(roots[0]): return [(mod_name(path), roots[0])]
        return [(mod_name(r), r) for r in roots]
    return []


def scan_warnings(src):
    w = []
    if os.path.isdir(src):
        for dp, _, fns in os.walk(src):
            for f in fns:
                fl = f.lower(); rel = os.path.relpath(os.path.join(dp, f), src)
                if fl.endswith(CODE_EXT): w.append('%s: PC code, cannot run on Switch (skipped)' % rel)
                elif fl == 'gameinfo.txt': w.append('gameinfo.txt ignored: this is a standalone mod, only its assets are used')
    return w


def sd_drives():
    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i, L in enumerate(string.ascii_uppercase):
        if mask >> i & 1 and L not in 'AB':
            root = L + ':\\'
            t = ctypes.windll.kernel32.GetDriveTypeW(root)
            if t == 2 or os.path.isdir(root + 'atmosphere') or os.path.isdir(root + 'hl2nx'):
                out.append(root)
    return out


class DropTarget:
    """Native Windows file drop (WM_DROPFILES) on a Tk window, no extra packages."""
    WM_DROPFILES, GWLP_WNDPROC = 0x233, -4

    def __init__(self, widget, callback):
        self.cb = callback
        u32, sh = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        self.PROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
        u32.CallWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        u32.CallWindowProcW.restype = LRESULT
        u32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        u32.SetWindowLongPtrW.restype = ctypes.c_void_p
        sh.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
        sh.DragFinish.argtypes = [ctypes.c_void_p]
        sh.DragAcceptFiles.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        hwnd = u32.GetParent(widget.winfo_id()) or widget.winfo_id()
        self.hwnd = hwnd

        def proc(h, msg, wp, lp):
            if msg == self.WM_DROPFILES:
                n = sh.DragQueryFileW(wp, 0xFFFFFFFF, None, 0); files = []
                for i in range(n):
                    buf = ctypes.create_unicode_buffer(1024); sh.DragQueryFileW(wp, i, buf, 1024); files.append(buf.value)
                sh.DragFinish(wp); widget.after(0, self.cb, files); return 0
            return u32.CallWindowProcW(self.old, h, msg, wp, lp)
        self.proc = self.PROC(proc)
        sh.DragAcceptFiles(hwnd, True)
        self.old = u32.SetWindowLongPtrW(hwnd, self.GWLP_WNDPROC, ctypes.cast(self.proc, ctypes.c_void_p))


class App:
    def __init__(self, root, initial):
        self.root = root; self.q = queue.Queue(); self.items = []; self.busy = False
        root.title('HL2 NX Mod Porter'); root.geometry('760x600')
        f = ttk.Frame(root, padding=8); f.pack(fill='both', expand=True)

        drop = tk.Label(f, text='Drop mod folders, .vpk or .zip files here', relief='groove', height=3,
                        font=('Segoe UI', 12)); drop.pack(fill='x')
        b = ttk.Frame(f); b.pack(fill='x', pady=4)
        ttk.Button(b, text='Add folder...', command=self.add_folder).pack(side='left')
        ttk.Button(b, text='Add .vpk / .zip...', command=self.add_files).pack(side='left', padx=4)
        ttk.Button(b, text='Remove selected', command=self.remove_sel).pack(side='left')
        self.queue_lb = tk.Listbox(f, height=6, selectmode='extended'); self.queue_lb.pack(fill='x')

        o = ttk.LabelFrame(f, text='Output', padding=6); o.pack(fill='x', pady=6)
        r0 = ttk.Frame(o); r0.pack(fill='x', pady=(0, 4))
        ttk.Label(r0, text='Load in:').pack(side='left')
        self.target = tk.StringVar(value=TARGETS[0][0])
        ttk.Combobox(r0, textvariable=self.target, values=[l for l, _ in TARGETS], width=28,
                     state='readonly').pack(side='left', padx=4)
        ttk.Label(r0, text='(pick a game if the mod has separate HL2 / episode versions)').pack(side='left')
        self.dest = tk.StringVar(value='sd')
        self.drive = tk.StringVar()
        r1 = ttk.Frame(o); r1.pack(fill='x')
        ttk.Radiobutton(r1, text='Install to SD card (hl2nx):', variable=self.dest, value='sd').pack(side='left')
        self.drive_cb = ttk.Combobox(r1, textvariable=self.drive, width=6, state='readonly'); self.drive_cb.pack(side='left')
        ttk.Button(r1, text='Refresh', command=self.refresh_drives).pack(side='left', padx=4)
        r2 = ttk.Frame(o); r2.pack(fill='x', pady=2)
        ttk.Radiobutton(r2, text='Folder:', variable=self.dest, value='dir').pack(side='left')
        self.outdir = tk.StringVar(value=DEFAULT_OUT)
        ttk.Entry(r2, textvariable=self.outdir, width=60).pack(side='left', fill='x', expand=True)
        ttk.Button(r2, text='...', width=3, command=lambda: self.outdir.set(filedialog.askdirectory() or self.outdir.get())).pack(side='left')
        r3 = ttk.Frame(o); r3.pack(fill='x')
        ttk.Label(r3, text='Max texture size:').pack(side='left')
        self.maxdim = tk.StringVar(value='1024')
        ttk.Combobox(r3, textvariable=self.maxdim, values=['512', '1024', '2048'], width=6, state='readonly').pack(side='left')
        ttk.Label(r3, text='  (1024 keeps memory safe on Switch)').pack(side='left')
        self.go = ttk.Button(o, text='Convert', command=self.start); self.go.pack(anchor='e')

        s = ttk.LabelFrame(f, text='Mods on SD card (checked = enabled)', padding=6); s.pack(fill='x')
        self.sd_lb = tk.Listbox(s, height=5); self.sd_lb.pack(side='left', fill='x', expand=True)
        sb = ttk.Frame(s); sb.pack(side='left', padx=4)
        ttk.Button(sb, text='Enable / Disable', command=self.toggle_sd).pack(fill='x')
        ttk.Button(sb, text='Delete...', command=self.delete_sd).pack(fill='x', pady=2)

        self.log = tk.Text(f, height=10, state='disabled', font=('Consolas', 9)); self.log.pack(fill='both', expand=True, pady=(6, 0))
        self.tmp = tempfile.mkdtemp(prefix='hl2nx_modporter_')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh_drives()
        try: self.dnd = DropTarget(root, self.add_paths)
        except Exception as e: self.write('Drag-and-drop unavailable (%s); use the Add buttons.' % e)
        self.add_paths(initial)
        root.after(100, self.pump)

    # ---- queue
    def add_paths(self, paths):
        for p in paths:
            try: found = expand(p, self.tmp)
            except Exception as e: self.write('!! %s: %s' % (p, e)); continue
            if not found: self.write('!! %s: no mod content found (needs models/, materials/, sound/... or a .vpk)' % p)
            for name, src in found:
                if any(os.path.normcase(s) == os.path.normcase(src) for _, s in self.items): continue
                self.items.append([name, src]); self.queue_lb.insert('end', '%s   <-  %s' % (name, src))

    def add_folder(self):
        d = filedialog.askdirectory()
        if d: self.add_paths([d])

    def add_files(self):
        self.add_paths(filedialog.askopenfilenames(filetypes=[('Mods', '*.vpk *.zip'), ('All', '*.*')]))

    def remove_sel(self):
        for i in reversed(self.queue_lb.curselection()):
            self.queue_lb.delete(i); del self.items[i]

    # ---- SD
    def refresh_drives(self):
        ds = sd_drives(); self.drive_cb['values'] = ds
        if ds and self.drive.get() not in ds: self.drive.set(ds[0])
        self.refresh_sd()

    def target_folder(self):
        return dict(TARGETS)[self.target.get()]

    def sd_dirs(self, folder='custom'):
        d = self.drive.get()
        return (os.path.join(d, 'hl2nx', folder), os.path.join(d, 'hl2nx', folder + '_disabled')) if d else (None, None)

    def refresh_sd(self):
        self.sd_lb.delete(0, 'end'); self.sd_list = []
        for _, tf in TARGETS:
            on, off = self.sd_dirs(tf)
            for folder, en in ((on, True), (off, False)):
                if folder and os.path.isdir(folder):
                    for m in sorted(os.listdir(folder)):
                        if not os.path.isdir(os.path.join(folder, m)): continue
                        self.sd_list.append((m, en, tf))
                        self.sd_lb.insert('end', '%s %s   (%s)' % ('[x]' if en else '[ ]', m, TARGET_LABEL[tf]))

    def toggle_sd(self):
        sel = self.sd_lb.curselection()
        if not sel: return
        m, en, tf = self.sd_list[sel[0]]; on, off = self.sd_dirs(tf)
        src, dst = (on, off) if en else (off, on)
        os.makedirs(dst, exist_ok=True)
        if os.path.exists(os.path.join(dst, m)): messagebox.showerror('Mod Porter', '%s exists in both folders' % m); return
        os.rename(os.path.join(src, m), os.path.join(dst, m))
        self.write('%s %s' % ('Disabled' if en else 'Enabled', m)); self.refresh_sd()

    def delete_sd(self):
        sel = self.sd_lb.curselection()
        if not sel: return
        m, en, tf = self.sd_list[sel[0]]; on, off = self.sd_dirs(tf)
        p = os.path.join(on if en else off, m)
        if messagebox.askyesno('Mod Porter', 'Permanently delete %s from the SD card?' % p):
            shutil.rmtree(p); self.write('Deleted ' + p); self.refresh_sd()

    # ---- convert
    def start(self):
        if self.busy or not self.items: return
        if self.dest.get() == 'sd':
            if not self.drive.get(): messagebox.showerror('Mod Porter', 'No SD card found. Mount it (Hekate USB) and press Refresh.'); return
            out = self.sd_dirs(self.target_folder())[0]
        else: out = self.outdir.get()
        self.busy = True; self.go['state'] = 'disabled'
        jobs = list(self.items)
        threading.Thread(target=self.work, args=(jobs, out, int(self.maxdim.get())), daemon=True).start()

    def work(self, jobs, out, maxdim):
        report = {}
        for name, src in jobs:
            dst = os.path.join(out, name)
            self.q.put('== %s -> %s' % (name, dst))
            try:
                if src.startswith('MMOD:'):
                    if os.path.basename(out) in ('custom_hl2', 'custom_episodes'):
                        # the game's MMod switch (Options -> MMod) looks for hl2nx/custom/hl2mmod
                        dst = os.path.join(os.path.dirname(out), 'custom', name)
                        self.q.put('   MMod always installs to hl2nx/custom (all games)')
                    self.q.put('   HL2 MMod detected: porting its models, textures, sounds and weapon scripts'
                               ' (its gameplay code, menus and HUD are PC-only)')
                    rep = report[name] = mmodnx.build(src[5:], dst, maxdim)
                    self.q.put('   installed as a normal mod: %s (remove the folder to turn MMod off)' % dst)
                    self.q.put('   done: %s MB -> %s MB, %d files kept, %d PC-only files left out'
                               % (rep.get('mb_in'), rep.get('mb_out'), rep['kept'], rep['skipped']))
                    continue
                for w in scan_warnings(src): self.q.put('   note: ' + w)
                if os.path.exists(dst): shutil.rmtree(dst); self.q.put('   replaced existing copy')
                rep = report[name] = {}
                tmp = dst + '.part'
                if os.path.exists(tmp): shutil.rmtree(tmp)
                modnx.convert(src, tmp, maxdim, rep)
                for dp, _, fns in os.walk(tmp, topdown=False):              # drop PC code / gameinfo
                    for f in fns:
                        if f.endswith(CODE_EXT) or f == 'gameinfo.txt': os.remove(os.path.join(dp, f))
                os.rename(tmp, dst)
                st = rep.get('stats', {})
                self.q.put('   done: %s MB -> %s MB; %s' % (rep.get('mb_in'), rep.get('mb_out'),
                           ', '.join('%s %d' % (k, v) for k, v in st.items()) or 'no changes needed'))
                for n in rep.get('notes', [])[:20]: self.q.put('   note: ' + n)
                if len(rep.get('notes', [])) > 20: self.q.put('   (%d more notes in modnx_report.json)' % (len(rep['notes']) - 20))
            except Exception as e:
                self.q.put('!! %s failed: %r' % (name, e))
        try:
            os.makedirs(out, exist_ok=True)
            json.dump(report, open(os.path.join(out, '..', 'modnx_report.json') if os.path.basename(out) in dict(TARGETS).values()
                                else os.path.join(out, 'modnx_report.json'), 'w'), indent=1)
        except Exception: pass
        self.q.put(None)

    def pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m is None:
                    self.busy = False; self.go['state'] = 'normal'; self.items.clear(); self.queue_lb.delete(0, 'end')
                    self.write('All done.' + ('  Eject the SD card safely before putting it back in the Switch.' if self.dest.get() == 'sd' else ''))
                    self.refresh_sd()
                else: self.write(m)
        except queue.Empty: pass
        self.root.after(100, self.pump)

    def write(self, s):
        self.log['state'] = 'normal'; self.log.insert('end', s + '\n'); self.log.see('end'); self.log['state'] = 'disabled'

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True); self.root.destroy()


if __name__ == '__main__':
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception: pass
    root = tk.Tk(); App(root, sys.argv[1:]); root.mainloop()
