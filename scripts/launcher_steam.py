"""Blockintosh's own Steam, for the Steam editions of Minecraft Dungeons, Dungeons II and Legends.

SET UP STEAM (a game's Manage installation tab) downloads Valve's installer and installs Steam for Windows in one Wine
prefix of Blockintosh's, steam/prefix. The player opens that Steam, signs in and installs the game there; Blockintosh
then finds the game in that Steam's library (games) and plays it from there (launcher_dungeons.play).

A game played with this Steam runs in this prefix too, with Steam: the sign-in the player made there is the one the
game's launch uses, and Steam decides ownership as it does everywhere. Blockintosh never reads or copies that sign-in.

One prefix serves both runtimes. It is made by the runtime selected when Steam is set up (Rosetta unless the player
chose FEX), and prepare updates it in place when the other one is selected: every Wine session in it is stopped, its
registry files are copied aside, and the selected runtime's wineboot rewrites Wine's own files. Steam, its sign-in and
its games are files in drive_c the update doesn't touch.
"""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time

from launcher_paths import DATA, ENGINE, engine_root

STATE = DATA / 'steam'
PREFIX = STATE / 'prefix'
STEAM_FOLDER = Path('drive_c/Program Files (x86)/Steam')
# Valve's own installer, the one store.steampowered.com's Install Steam button downloads
INSTALLER_URL = 'https://cdn.akamai.steamstatic.com/client/installer/SteamSetup.exe'
INSTALLER_HOSTS = ('steamstatic.com',)
INSTALLER_LIMITS = (512 * 1024, 64 * 1024 * 1024)
# The runtime the prefix was last prepared with (its record, as launcher_dungeons.prepare_prefix keeps it), and its lane
STAMP = '.blockintosh-steam-runtime'
LANE = '.blockintosh-steam-lane'
BACKUP = '.blockintosh-steam-registry'
REGISTRY = ('system.reg', 'user.reg', 'userdef.reg')
LANES = ('rosetta', 'fex')
LANE_NAMES = {'rosetta': 'Rosetta', 'fex': 'FEX'}


def folder():
    return PREFIX / STEAM_FOLDER


def client():
    """This Steam's steam.exe, or None until it is set up."""
    steam = folder()
    if steam.is_dir():
        for entry in steam.iterdir():
            if entry.name.lower() == 'steam.exe' and entry.is_file():
                return entry
    return None


def owns(path):
    """Whether a Steam client (its steam.exe) is this one."""
    if not path:
        return False
    try:
        return Path(path).resolve().parent == folder().resolve()
    except OSError:
        return False


def lane():
    """The lane the prefix was last prepared for: 'rosetta', 'fex', or None before it exists."""
    try:
        value = (PREFIX / LANE).read_text().strip()
    except OSError:
        return None
    return value if value in LANES else None


def engine_of(name):
    import launcher_metalsharp
    return launcher_metalsharp.ENGINE if name == 'fex' else ENGINE


def _servers():
    """Each runtime's wineserver that is installed: either can have a session in the prefix."""
    found = []
    for name in LANES:
        try:
            server = engine_root(engine_of(name)) / 'bin/wineserver'
        except (KeyError, OSError, RuntimeError):
            continue
        if server.is_file():
            found.append(server)
    return found


def session_running():
    """Whether a Wine session (Steam, or a game played with it) is running in the prefix: its wineserver answers on
    the socket Wine keeps for the prefix's folder."""
    try:
        details = PREFIX.stat()
    except OSError:
        return False
    path = '/tmp/.wine-%d/server-%x-%x/socket' % (os.getuid(), details.st_dev, details.st_ino)
    if not os.path.exists(path):
        return False
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(2)
    try:
        # the socket's folder is longer than a Unix socket address may be for some data folders: go there first
        previous = os.getcwd()
        os.chdir(os.path.dirname(path))
        try:
            connection.connect('socket')
        finally:
            os.chdir(previous)
        return True
    except OSError:
        return False
    finally:
        connection.close()


def stop_sessions():
    """Stop every Wine process of the prefix, whichever runtime started it. True when one was running."""
    import launcher_quit
    if not (PREFIX / 'system.reg').is_file():
        return False
    stopped = False
    for server in _servers():
        stopped = launcher_quit.stop_prefix(PREFIX, server) or stopped
    return stopped


def _runtime_record(wine):
    record = Path(wine).parent.parent / '.blockintosh-runtime.json'
    return record.read_text() if record.is_file() else str(wine)


def needs_update(wine):
    """Whether the prefix exists and was prepared with another runtime than this one."""
    stamp = PREFIX / STAMP
    return (PREFIX / 'system.reg').is_file() and (not stamp.is_file() or stamp.read_text() != _runtime_record(wine))


def _keep_registry(name):
    """Copy the prefix's registry files aside before another runtime rewrites them (one copy per lane left)."""
    target = PREFIX / BACKUP / (name or 'unknown')
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    for entry in REGISTRY:
        source = PREFIX / entry
        if source.is_file():
            shutil.copy2(source, target / entry)


def prepare(wine, env, name, emit=print):
    """The prefix, made on first use and updated in place to the selected runtime when it was prepared with another.
    Returns what was done: 'created', 'updated' or None."""
    from launcher_wine_paths import wine_prefix
    if name not in LANES:
        raise RuntimeError('Unknown runtime lane: ' + str(name))
    wine = Path(wine)
    fresh = not (PREFIX / 'system.reg').is_file()
    if not fresh and not needs_update(wine):
        return None
    PREFIX.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(env, WINEPREFIX=str(wine_prefix(PREFIX)))
    if fresh:
        emit('Preparing Blockintosh\'s Steam prefix on ' + LANE_NAMES[name] + ' (the first time takes a few minutes)…')
    else:
        previous = lane()
        # the other runtime's wineserver must be gone: a Wine of this runtime would otherwise join its session
        stop_sessions()
        _keep_registry(previous)
        emit('Updating Blockintosh\'s Steam to run on ' + LANE_NAMES[name] +
             (' instead of ' + LANE_NAMES[previous] if previous and previous != name else '') +
             '. Steam, its sign-in and its games stay as they are…')
    # -r: without it wineboot also runs the prefix's Run keys, which start Steam and keep wineserver -w waiting
    subprocess.run([str(wine), 'wineboot', '-u', '-r'], env=env, check=True, timeout=900,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([str(wine.parent / 'wineserver'), '-w'], env=env, check=False, timeout=180,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not (PREFIX / 'system.reg').is_file():
        raise RuntimeError('Wine didn\'t create Blockintosh\'s Steam prefix.')
    (PREFIX / STAMP).write_text(_runtime_record(wine))
    (PREFIX / LANE).write_text(name)
    return 'created' if fresh else 'updated'


def _check_host(url):
    from launcher_dungeons_mods import https_host
    if https_host(url, INSTALLER_HOSTS) is None:
        raise RuntimeError('Steam\'s installer must come from Valve (steamstatic.com).')


def download_installer(destination):
    """Valve's SteamSetup.exe, over HTTPS from Valve's hosts only."""
    from launcher_dungeons_mods import download
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = destination.with_name(destination.name + '.partial')
    try:
        length = download(INSTALLER_URL, partial, _check_host)
        with partial.open('rb') as installer:
            magic = installer.read(2)
        if magic != b'MZ' or not INSTALLER_LIMITS[0] <= length <= INSTALLER_LIMITS[1]:
            raise RuntimeError('What Valve\'s server sent isn\'t Steam\'s installer. Try again.')
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination


def setup(wine, env, name, emit=print):
    """SET UP STEAM: download Valve's installer and install Steam for Windows in the prefix, silently. Steam downloads
    the rest of itself the first time it is opened."""
    from launcher_wine_paths import wine_prefix
    wine = Path(wine)
    if client() is not None:
        prepare(wine, env, name, emit)
        emit('Steam is already set up.')
        return
    emit('Downloading Steam from Valve…')
    installer = download_installer(STATE / 'SteamSetup.exe')
    try:
        prepare(wine, env, name, emit)
        env = dict(env, WINEPREFIX=str(wine_prefix(PREFIX)))
        emit('Installing Steam…')
        # /S: the installer's silent mode. It doesn't start Steam.
        try:
            subprocess.run([str(wine), str(installer), '/S'], env=env, check=False, timeout=900,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run([str(wine.parent / 'wineserver'), '-w'], env=env, check=False, timeout=180,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            pass
        stop_sessions()
    finally:
        installer.unlink(missing_ok=True)
    if client() is None:
        raise RuntimeError('Steam\'s installer didn\'t finish. Try Set Up Steam again.')
    emit('Steam is set up. Start it, sign in and install your game; Blockintosh finds it in Steam\'s library.')


def open_steam(wine, env, name, emit=print):
    """OPEN STEAM: the client's own window, for signing in and installing games. It keeps running after this returns."""
    from launcher_wine_paths import wine_prefix
    steam = client()
    if steam is None:
        raise RuntimeError('Set up Steam first.')
    wine = Path(wine)
    if session_running() and not needs_update(wine):
        # a second steam.exe hands over to the running one, which shows its window
        pass
    else:
        prepare(wine, env, name, emit)
    env = dict(env, WINEPREFIX=str(wine_prefix(PREFIX)))
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / 'steam.log').open('ab') as log:
        subprocess.Popen([str(wine), str(steam)], env=env, cwd=str(steam.parent), stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True)


def close_steam(wait=30):
    """CLOSE STEAM: ask it to shut down, then stop what is left of the prefix's session."""
    from launcher_wine_paths import wine_prefix
    steam, name = client(), lane()
    if steam is not None and name is not None and session_running():
        wine = engine_root(engine_of(name)) / 'bin/wine'
        env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'DYLD_'))}
        env.update(WINEPREFIX=str(wine_prefix(PREFIX)), WINEDEBUG='-all')
        try:
            subprocess.run([str(wine), str(steam), '-shutdown'], env=env, cwd=str(steam.parent), check=False, timeout=30,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        # Steam saves its state and exits; Wine's session ends a few seconds after its last process
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and session_running():
            time.sleep(0.5)
    stop_sessions()


def uninstall(emit=print):
    """UNINSTALL STEAM: delete this Steam with its prefix, which holds its sign-in files and every game installed in
    its own library. Blockintosh forgets the games that were in it. A library the player added on another drive stays.
    Returns the games forgotten."""
    import launcher_dungeons as dungeons
    from launcher_profiles import atomic_json
    if not PREFIX.exists():
        return []
    # only ever Blockintosh's own Steam prefix: a real folder in its data folder that this module prepared
    if (PREFIX.is_symlink() or PREFIX.resolve().parent != STATE.resolve()
            or not ((PREFIX / STAMP).is_file() or (PREFIX / 'drive_c').is_dir())):
        raise RuntimeError('Blockintosh did not create ' + str(PREFIX) + ', so it will not delete it.')
    emit('Stopping Steam…')
    close_steam()
    inside = PREFIX.resolve()
    locations = dungeons._locations()
    forgotten = [game for game in dungeons.GAMES
                 if locations.get(game) and inside in Path(locations[game]).resolve().parents]
    emit('Deleting Steam' + (' and ' + ', '.join(dungeons.GAMES[game]['name'] for game in forgotten) if forgotten else '') + '…')
    shutil.rmtree(PREFIX)
    (STATE / 'steam.log').unlink(missing_ok=True)
    for game in forgotten:
        locations.pop(game, None)
        shutil.rmtree(dungeons.STATE / 'mirror' / game, ignore_errors=True)
    if forgotten or locations.get(dungeons.STEAM_DECLINED):
        locations.pop(dungeons.STEAM_DECLINED, None)
        atomic_json(dungeons.LOCATIONS, locations)
    emit('Steam was uninstalled from Blockintosh.')
    return forgotten


def games():
    """The Dungeons and Legends games this Steam has fully installed: {game: its folder}."""
    import launcher_dungeons as dungeons
    steam = client()
    if steam is None:
        return {}
    found = {}
    libraries = dungeons._libraries(steam)
    for game, details in dungeons.GAMES.items():
        for library in libraries:
            manifest = library / ('appmanifest_' + details['steamAppId'] + '.acf')
            try:
                values = dungeons._acf_values(manifest)
            except OSError:
                continue
            path = library / 'common' / values.get('installdir', '')
            # StateFlags 4: fully installed (not downloading or updating)
            if values.get('StateFlags') == '4' and values.get('installdir') and path.is_dir():
                found[game] = str(path)
                break
    return found


def status(wine=None):
    """What the Manage installation tab shows about this Steam."""
    steam = client()
    return {'installed': steam is not None, 'client': str(steam) if steam else None, 'prefix': str(PREFIX),
            'lane': lane(), 'running': steam is not None and session_running(),
            'needsUpdate': bool(steam is not None and wine is not None and needs_update(wine)),
            'games': games()}
