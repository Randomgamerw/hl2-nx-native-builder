"""Default locations of the user's own files on Windows and Linux (keys, PC Half-Life 2, Steam)."""
import os

WIN = os.name == 'nt'
HOME = os.path.expanduser('~')


def first(paths):
    return next((p for p in paths if p and os.path.exists(p)), paths[0] if paths else '')


def default_keys():
    """prod.keys: Eden's keys folder, else the hactool-style ~/.switch/prod.keys."""
    if WIN:
        c = [os.path.join(os.environ.get('APPDATA', ''), 'eden', 'keys', 'prod.keys')]
    else:
        xdg = os.environ.get('XDG_DATA_HOME', os.path.join(HOME, '.local', 'share'))
        c = [os.path.join(xdg, 'eden', 'keys', 'prod.keys')]
    return first(c + [os.path.join(HOME, '.switch', 'prod.keys')])


def steam_roots():
    if WIN:
        return [r'C:/Program Files (x86)/Steam'] + ['%s:/SteamLibrary' % d for d in 'DEFGH'] + \
               ['%s:/Steam' % d for d in 'DEFGH']
    return [os.path.join(HOME, '.steam', 'steam'), os.path.join(HOME, '.local', 'share', 'Steam'),
            os.path.join(HOME, '.var', 'app', 'com.valvesoftware.Steam', '.local', 'share', 'Steam')]


def default_hl2():
    env = os.environ.get('HL2NX_HL2')
    if env: return env
    c = [os.path.join(r, 'steamapps', 'common', 'Half-Life 2') for r in steam_roots()]
    return next((p for p in c if os.path.isfile(os.path.join(p, 'hl2', 'hl2_pak_dir.vpk'))), c[0])


def steam_librarycache():
    return first([os.path.join(r, 'appcache', 'librarycache') for r in steam_roots()])


def open_folder(p):
    import subprocess
    if WIN: os.startfile(p)
    else: subprocess.Popen(['xdg-open', p])
