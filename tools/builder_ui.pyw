#!/usr/bin/env python3
"""HL2 NX Builder: builds your own Half-Life 2 NX .nsp from files you own.

Pick your Portal NX dump (.nsp), your prod.keys, your PC Half-Life 2 folder and an output folder,
then press Build. It runs tools/build_hl2nx.py and shows its progress. Nothing is downloaded; the
result is for your own use only.
"""
import os, sys, json, subprocess, threading, queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

TOOLS = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(TOOLS)
SETTINGS = os.path.join(PROJ, 'builder_settings.json')
sys.path.insert(0, TOOLS)
import hostpaths

FIELDS = [  # key, label, kind (file/dir), file types
    ('portal_nsp', 'Portal NX dump (.nsp)', 'file', [('Switch package', '*.nsp'), ('All files', '*.*')]),
    ('keys', 'prod.keys', 'file', [('Keys', '*.keys'), ('All files', '*.*')]),
    ('hl2', 'PC Half-Life 2 folder', 'dir', None),
    ('out', 'Output folder', 'dir', None),
]


def defaults():
    d = {'portal_nsp': '', 'keys': hostpaths.default_keys(), 'hl2': hostpaths.default_hl2(),
         'out': os.path.join(PROJ, 'build'), 'mmod': ''}
    try:
        d.update(json.load(open(SETTINGS)))
    except (OSError, ValueError):
        pass
    return d


class App:
    def __init__(self, root):
        self.root = root
        root.title('HL2 NX Builder')
        root.minsize(640, 420)
        self.vars = {k: tk.StringVar(value=v) for k, v in defaults().items() if k in {f[0] for f in FIELDS} | {'mmod'}}
        self.q = queue.Queue()
        self.proc = None

        frm = ttk.Frame(root, padding=10); frm.pack(fill='both', expand=True)
        frm.columnconfigure(1, weight=1)
        for r, (key, label, kind, types) in enumerate(FIELDS):
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky='w', pady=2)
            ttk.Entry(frm, textvariable=self.vars[key]).grid(row=r, column=1, sticky='we', padx=6)
            ttk.Button(frm, text='Browse...', command=lambda k=key, kd=kind, t=types: self.browse(k, kd, t)
                       ).grid(row=r, column=2)
        r = len(FIELDS)
        mm = ttk.LabelFrame(frm, text='HL2 MMod (optional)', padding=6)
        mm.grid(row=r, column=0, columnspan=3, sticky='we', pady=(8, 0)); mm.columnconfigure(1, weight=1)
        ttk.Label(mm, text='MMod 1.3 folder or .zip').grid(row=0, column=0, sticky='w')
        ttk.Entry(mm, textvariable=self.vars['mmod']).grid(row=0, column=1, sticky='we', padx=6)
        ttk.Button(mm, text='Folder...', command=lambda: self.browse('mmod', 'dir', None)).grid(row=0, column=2)
        ttk.Button(mm, text='Zip...', command=lambda: self.browse('mmod', 'file', [('Zip', '*.zip'), ('All files', '*.*')])
                   ).grid(row=0, column=3, padx=(4, 0))
        ttk.Label(mm, text='Leave empty to skip. Ported to <output>/sd_card/hl2nx: copy that hl2nx folder to '
                  'your SD card root, then turn it on in Options -> MMod.', foreground='#555', wraplength=560,
                  justify='left').grid(
                  row=1, column=0, columnspan=4, sticky='w', pady=(4, 0))
        r += 1
        self.status = tk.StringVar(value='Ready')
        ttk.Label(frm, textvariable=self.status).grid(row=r, column=0, columnspan=3, sticky='w', pady=(10, 2))
        self.bar = ttk.Progressbar(frm, maximum=100)
        self.bar.grid(row=r + 1, column=0, columnspan=3, sticky='we')
        self.log = tk.Text(frm, height=14, wrap='none', state='disabled')
        self.log.grid(row=r + 2, column=0, columnspan=3, sticky='nsew', pady=6)
        frm.rowconfigure(r + 2, weight=1)
        btns = ttk.Frame(frm); btns.grid(row=r + 3, column=0, columnspan=3, sticky='e')
        self.open_btn = ttk.Button(btns, text='Open output folder', command=self.open_out)
        self.open_btn.pack(side='left', padx=4)
        self.build_btn = ttk.Button(btns, text='Build', command=self.start)
        self.build_btn.pack(side='left')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll)

    def browse(self, key, kind, types):
        cur = self.vars[key].get()
        start = cur if os.path.isdir(cur) else os.path.dirname(cur) or PROJ
        p = (filedialog.askdirectory(initialdir=start) if kind == 'dir'
             else filedialog.askopenfilename(initialdir=start, filetypes=types))
        if p: self.vars[key].set(p)

    def append(self, line):
        self.log.configure(state='normal'); self.log.insert('end', line + '\n'); self.log.see('end')
        self.log.configure(state='disabled')

    def start(self):
        v = {k: x.get().strip() for k, x in self.vars.items()}
        extracted = os.path.exists(os.path.join(PROJ, 'work', 'portal1', 'program_01007bb017812000', 'sec0', 'main'))
        if not extracted and not os.path.isfile(v['portal_nsp']):
            return messagebox.showerror('HL2 NX Builder', 'Pick your Portal NX .nsp.')
        if not extracted and not os.path.isfile(v['keys']):
            return messagebox.showerror('HL2 NX Builder', 'Pick your prod.keys.')
        if not os.path.isfile(os.path.join(v['hl2'], 'hl2', 'hl2_pak_dir.vpk')):
            return messagebox.showerror('HL2 NX Builder', 'That folder is not a PC Half-Life 2 install '
                                        '(hl2/hl2_pak_dir.vpk not found).')
        if not v['out']:
            return messagebox.showerror('HL2 NX Builder', 'Pick an output folder.')
        if v['mmod'] and not os.path.exists(v['mmod']):
            return messagebox.showerror('HL2 NX Builder', 'The HL2 MMod folder or zip was not found '
                                        '(leave it empty to build without MMod).')
        json.dump(v, open(SETTINGS, 'w'), indent=1)
        py = sys.executable
        if hostpaths.WIN and py.lower().endswith('pythonw.exe'): py = py[:-len('pythonw.exe')] + 'python.exe'
        cmd = [py, '-u', os.path.join(TOOLS, 'build_hl2nx.py'),
               '--hl2', v['hl2'], '--out', v['out']]
        if not extracted: cmd += ['--portal-nsp', v['portal_nsp'], '--keys', v['keys']]
        if v['mmod']: cmd += ['--mmod', v['mmod']]
        self.build_btn.configure(state='disabled'); self.bar['value'] = 0
        self.status.set('Starting...'); self.append('> ' + ' '.join(cmd))
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self.proc = subprocess.Popen(cmd, cwd=PROJ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding='utf-8', errors='replace', creationflags=flags)
        threading.Thread(target=self.reader, args=(self.proc,), daemon=True).start()

    def reader(self, proc):
        for line in proc.stdout: self.q.put(line.rstrip('\n'))
        self.q.put(('exit', proc.wait()))

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    self.build_btn.configure(state='normal'); self.proc = None
                    if item[1] == 0:
                        self.bar['value'] = 100; self.status.set('Done. Your .nsp is in the output folder.')
                    else:
                        self.status.set('Build failed (exit %d). See the log above.' % item[1])
                elif item.startswith('@@PROGRESS '):
                    pct, _, label = item[11:].partition(' ')
                    self.bar['value'] = int(pct); self.status.set('%s%%  %s' % (pct, label))
                else:
                    self.append(item)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def open_out(self):
        p = self.vars['out'].get()
        if os.path.isdir(p): hostpaths.open_folder(p)

    def close(self):
        if self.proc and not messagebox.askyesno('HL2 NX Builder', 'A build is running. Stop it and quit?'):
            return
        if self.proc: self.proc.kill()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk(); App(root); root.mainloop()
