"""Minecraft Dungeons, Minecraft Dungeons II and Minecraft Legends, run from the player's own installation.

The player points the launcher at the game's folder (LOCATE): a Steam or Xbox PC installation they own, copied or
shared onto the Mac. Blockintosh never changes that folder. Each launch runs from a mirror of it in Blockintosh's data
folder (mirror): links to the game's files, with the files Blockintosh supplies beside the executable instead of the
game's own:

- for GDK builds (a MicrosoftGame.config, as Dungeons II's Steam and Xbox builds have), no xgameruntime: Windows' DLL
  search would otherwise take the game's own before WineGDK's, which is in the prefix's system32;
- for FEX with VKD3D-Proton, the renderer's D3D12 and DXGI DLLs (launcher_graphics.stage_native).

The games run on the same Blockintosh Wine runtimes and renderers as Bedrock: Rosetta with GPTK 4, GPTK 3 or Mullion,
or FEX with Mullion or VKD3D-Proton. Each game and lane has its own prefix. Unreal starts from Dungeons.exe, a small
bootstrap; Blockintosh runs the game itself (Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe). Minecraft Legends
(Microsoft.BadgerWin10) isn't Unreal: its executable is the one its MicrosoftGame.config names. A GDK build signs in with
the profile's Xbox account the way Windows 10 Edition does (launcher_xbox.prepare_launch).

Nothing here gets around a store's ownership check. A Steam build checks ownership through the Steam client: the launch
runs the installation's own Steam (from its Steam library, or the Wine prefix it is installed in) in the game's prefix
first (start_steam), and Steam decides. A game in the library of Blockintosh's own Steam (SET UP STEAM, launcher_steam)
is found there without LOCATE, and runs in that Steam's prefix, where the player signed in.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from launcher_paths import DATA, ENGINE, INTEL, ROOT, RUNTIME_ROOT, engine_root
import launcher_controllers
import launcher_dungeons_store as store

# steamAppId: each game's own Steam app, for an installation outside a Steam library (a copy) whose Steam client the
# player located
GAMES = {
    'dungeons': {'name': 'Minecraft Dungeons', 'identities': ('Microsoft.Lovika',), 'd3d12': False, 'steamAppId': '1672970'},
    'dungeons2': {'name': 'Minecraft Dungeons II', 'identities': ('Microsoft.MinecraftDungeons2',), 'd3d12': True,
                  'steamAppId': '1912410'},
    'legends': {'name': 'Minecraft Legends', 'identities': ('Microsoft.BadgerWin10',), 'd3d12': True,
                'steamAppId': '1928870'},
}
# The player's own Steam client, when it isn't beside the game's Steam library (locations.json)
STEAM_KEY = 'steamClient'
SHIPPING = Path('Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe')
# The game's executable in each layout: Steam's (Win64), Dungeons II's Xbox PC / Microsoft Store build (WinGDK), and
# Dungeons' Xbox PC / Microsoft Store build (Win64\Dungeons.exe, as its MicrosoftGame.config names it)
SHIPPINGS = (SHIPPING, Path('Dungeons/Binaries/WinGDK/Dungeons-WinGDK-Shipping.exe'),
             Path('Dungeons/Binaries/Win64/Dungeons.exe'))
# Minecraft Legends' executable, at the top of both its builds: the Xbox PC one (whose MicrosoftGame.config names it)
# and Steam's, which has no MicrosoftGame.config
LEGENDS_EXECUTABLE = Path('MinecraftLegends.Windows.exe')


def config_executable(root):
    """The PC executable a GDK build's MicrosoftGame.config names, relative to the installation, if it is there."""
    for name in ('MicrosoftGame.config', 'MicrosoftGame.Config'):
        path = Path(root) / name
        if not path.is_file():
            continue
        try:
            config = ET.parse(path).getroot()
        except ET.ParseError:
            return None
        for executable in config.iter('Executable'):
            value = executable.get('Name') or ''
            if executable.get('TargetDeviceFamily', 'PC') == 'PC' and value and '..' not in value.replace('\\', '/').split('/'):
                relative = Path(*value.replace('\\', '/').split('/'))
                if (Path(root) / relative).is_file():
                    return relative
        return None
    return None


def shipping_of(root):
    """The installation's executable, relative to it: an Unreal layout's, else the one its MicrosoftGame.config names
    (Minecraft Legends), else Steam's Unreal layout."""
    return (next((path for path in (*SHIPPINGS, LEGENDS_EXECUTABLE) if (Path(root) / path).is_file()), None)
            or config_executable(root) or SHIPPING)
STATE = DATA / 'dungeons'
LOCATIONS = STATE / 'locations.json'
GDK_DLL = ROOT / 'artifacts/gdk-build/xgameruntime.dll'
DUNGEONS_COMPAT = ROOT / 'artifacts/dll-injector/dungeons_version.dll'
LEGENDS_COMPAT = ROOT / 'artifacts/dll-injector/legends_d3d12.dll'
GPTK_BACKENDS = ('d3dmetal', 'd3dmetal-gptk3', 'fex-d3dmetal')
# Renderers: Dungeons is D3D11 (Unreal Engine 4); Dungeons II is D3D12 (its Agility SDK ships beside it).
ROSETTA_BACKENDS = ('d3dmetal', 'd3dmetal-gptk3', 'dxmt')
FEX_BACKENDS = {'dungeons': ('fex-mullion', 'fex-d3dmetal'), 'dungeons2': ('fex-vkd3d', 'fex-mullion', 'fex-d3dmetal'),
                'legends': ('fex-vkd3d', 'fex-mullion', 'fex-d3dmetal')}
DEFAULT_BACKEND = 'd3dmetal-gptk3'
# Game hosts: the Dock app each game runs as, per lane (scripts/build-game-host.py --dungeons)
HOST_NAMES = {('dungeons', 'rosetta'): 'MinecraftDungeonsGameHost.app', ('dungeons', 'fex'): 'MinecraftDungeonsFEXGameHost.app',
              ('dungeons2', 'rosetta'): 'MinecraftDungeons2GameHost.app', ('dungeons2', 'fex'): 'MinecraftDungeons2FEXGameHost.app',
              ('legends', 'rosetta'): 'MinecraftLegendsGameHost.app', ('legends', 'fex'): 'MinecraftLegendsFEXGameHost.app'}


KNOWN_IDENTITIES = {name for details in GAMES.values() for name in details['identities']}


def require_game(game):
    if game not in GAMES:
        raise RuntimeError('Unknown game: ' + str(game))
    return GAMES[game]


def find_root(folder):
    """The installation folder holding the game, from it, one inside it (such as Binaries/Win64) or the .exe."""
    folder = Path(folder).expanduser()
    if folder.is_file():
        folder = folder.parent
    for candidate in (folder, *list(folder.parents)[:5]):
        if any((candidate / path).is_file() for path in (*SHIPPINGS, LEGENDS_EXECUTABLE)):
            return candidate.resolve()
        if identity(candidate) in KNOWN_IDENTITIES and config_executable(candidate):
            return candidate.resolve()
    return None


def xbox_title(root):
    """The Xbox app (MSAAppId) and title (TitleId, hexadecimal) a GDK build's MicrosoftGame.config names, or None."""
    for name in ('MicrosoftGame.config', 'MicrosoftGame.Config'):
        path = Path(root) / name
        if path.is_file():
            try:
                config = ET.parse(path).getroot()
                client, title = config.findtext('MSAAppId'), config.findtext('TitleId')
                return (client.strip(), int(title.strip(), 16)) if client and title else None
            except (ET.ParseError, ValueError):
                return None
    return None


def identity(root):
    """The GDK package identity in MicrosoftGame.config, or None (Steam's Dungeons has none)."""
    for name in ('MicrosoftGame.config', 'MicrosoftGame.Config'):
        path = Path(root) / name
        if path.is_file():
            try:
                found = ET.parse(path).getroot().find('Identity')
            except ET.ParseError:
                return None
            return found.get('Name') if found is not None else None
    return None


def kind_of(root):
    """Which game a folder holds: its GDK identity, else Dungeons II's D3D12 Agility SDK beside the executable."""
    name = identity(root)
    for game, details in GAMES.items():
        if name in details['identities']:
            return game
    if (Path(root) / LEGENDS_EXECUTABLE).is_file():
        return 'legends'   # Steam's Minecraft Legends: no MicrosoftGame.config
    return 'dungeons2' if (Path(root) / shipping_of(root).parent / 'D3D12').is_dir() else 'dungeons'


def inspect(game, folder):
    details = require_game(game)
    root = find_root(folder)
    if root is None:
        raise RuntimeError('That folder has no ' + details['name'] + '. Choose the folder the game is installed in.')
    found = kind_of(root)
    if found != game:
        raise RuntimeError('That folder holds ' + GAMES[found]['name'] + ', not ' + details['name'] + '.')
    steam = (any(root.glob('Engine/Binaries/ThirdParty/Steamworks/*/Win64/steam_api64.dll'))
             or (root / shipping_of(root).parent / 'steam_api64.dll').is_file())
    client = steam_install(root, _locations().get(STEAM_KEY)) if steam else {}
    import launcher_steam
    return {'game': game, 'name': details['name'], 'path': str(root), 'executable': shipping_of(root).as_posix(),
            'gdk': identity(root) is not None, 'steam': steam,
            # Blockintosh's own Steam (launcher_steam): the game then runs in that Steam's prefix
            'steamClient': client.get('client'), 'ownSteam': steam and launcher_steam.owns(client.get('client')), 'steamAppId': client.get('appId') or (details['steamAppId'] if steam else None),
            # a Microsoft Store download (launcher_dungeons_store): how it was installed, and its encrypted executables
            'store': store.method_for(game, root), 'encrypted': store.encrypted(root)}


def _acf_values(path):
    return dict(re.findall(r'^\s*"(\w+)"\s+"([^"]*)"', Path(path).read_text(errors='replace'), re.M))


def _steam_exe(folder):
    folder = Path(folder)
    if folder.is_dir():
        for entry in folder.iterdir():
            if entry.name.lower() == 'steam.exe' and entry.is_file():
                return entry
    return None


def _app_id(steamapps, folder_name):
    for manifest in sorted(Path(steamapps).glob('appmanifest_*.acf')):
        try:
            values = _acf_values(manifest)
        except OSError:
            continue
        if values.get('installdir', '').lower() == folder_name.lower() and values.get('appid', '').isdigit():
            return values['appid']
    return None


def _libraries(client):
    """The steamapps folders of a Steam client: its own, and those its libraryfolders.vdf lists (Windows paths, mapped
    through the Wine prefix the client is in)."""
    steam = Path(client).parent
    found = [steam / 'steamapps']
    try:
        listed = re.findall(r'"path"\s+"([^"]+)"', (steam / 'steamapps/libraryfolders.vdf').read_text(errors='replace'))
    except OSError:
        listed = []
    drive_c = next((parent for parent in steam.parents if parent.name.lower() == 'drive_c'), None)
    for path in listed:
        path = path.replace('\\\\', '\\')
        match = re.match(r'^([A-Za-z]):\\(.*)$', path)
        if match and match.group(1).lower() == 'c' and drive_c is not None:
            found.append(drive_c / Path(*match.group(2).split('\\')) / 'steamapps')
        elif match and match.group(1).lower() == 'z':
            found.append(Path('/') / Path(*match.group(2).split('\\')) / 'steamapps')
    return found


def steam_install(root, located=None):
    """The Steam client to run a Steam edition with, and its app ID. The client: the one the player located, else
    the one beside the game's Steam library (<library>/steamapps/common/<game>), else the Steam installed in the Wine
    prefix (bottle) the library is in, found by going up the folders. The app ID: from the appmanifest of the game's
    library, or of a library the client knows. Nothing is assumed about where any of it is."""
    root = Path(root)
    steamapps = root.parent.parent
    in_library = root.parent.name.lower() == 'common' and steamapps.name.lower() == 'steamapps'
    candidates = [Path(located).parent] if located and Path(located).is_file() else []
    if in_library:
        candidates.append(steamapps.parent)
    for parent in root.parents:
        if (parent / 'drive_c').is_dir():
            candidates += [parent / 'drive_c/Program Files (x86)/Steam', parent / 'drive_c/Program Files/Steam']
            break
    client = next((found for folder in candidates if (found := _steam_exe(folder))), None)
    app_id = _app_id(steamapps, root.name) if in_library else None
    if app_id is None and client is not None:
        app_id = next((found for library in _libraries(client) if (found := _app_id(library, root.name))), None)
    return {'client': str(client) if client else None, 'appId': app_id}


def locate_steam(folder):
    """LOCATE STEAM: the player's Steam folder (or steam.exe in it), for Steam editions whose client wasn't found."""
    folder = Path(folder).expanduser()
    client = folder if folder.is_file() and folder.name.lower() == 'steam.exe' else _steam_exe(folder)
    if client is None:
        raise RuntimeError('That folder has no steam.exe. Choose the folder Steam for Windows is installed in '
                           '(usually Program Files (x86)/Steam in your Wine prefix).')
    from launcher_profiles import atomic_json
    locations = _locations()
    locations[STEAM_KEY] = str(client.resolve())
    atomic_json(LOCATIONS, locations)
    return status()


def _locations():
    try:
        value = json.loads(LOCATIONS.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


# Games the player took out of Blockintosh while Blockintosh's own Steam still has them installed (locations.json):
# they aren't found there again until the player locates one
STEAM_DECLINED = 'steamDeclined'


def _declined(locations):
    value = locations.get(STEAM_DECLINED)
    return [game for game in value if game in GAMES] if isinstance(value, list) else []


def locate(game, folder):
    record = inspect(game, folder)
    from launcher_profiles import atomic_json
    locations = _locations()
    locations[game] = record['path']
    if game in _declined(locations):
        locations[STEAM_DECLINED] = [other for other in _declined(locations) if other != game]
    atomic_json(LOCATIONS, locations)
    return record


def forget(game):
    require_game(game)
    import launcher_steam
    from launcher_profiles import atomic_json
    locations = _locations()
    path = locations.pop(game, None)
    if path is not None:
        if launcher_steam.games().get(game) == path:
            locations[STEAM_DECLINED] = sorted({*_declined(locations), game})
        atomic_json(LOCATIONS, locations)


def adopt_steam_games():
    """Take up the games Blockintosh's own Steam has finished installing, for a game with no installation located
    (or whose located folder is gone). Returns the games taken up."""
    import launcher_steam
    locations = _locations()
    taken = []
    for game, path in launcher_steam.games().items():
        located = locations.get(game)
        if (located and Path(located).is_dir()) or game in _declined(locations):
            continue
        try:
            locate(game, path)
        except RuntimeError:
            continue   # not what its manifest says (still being written, or another game's folder)
        taken.append(game)
    return taken


def status():
    """Each game's located installation: its record, or {'missing': True} when the folder is gone, or None."""
    result = {}
    for game in GAMES:
        path = _locations().get(game)
        if not path:
            result[game] = None
            continue
        try:
            result[game] = inspect(game, path)
        except RuntimeError as error:
            result[game] = {'game': game, 'name': GAMES[game]['name'], 'path': path, 'missing': True,
                            'problem': str(error)}
    return result


def is_fex(backend):
    return str(backend).startswith('fex-')


def lane_of(backend):
    return 'fex' if is_fex(backend) else 'rosetta'


def resolve_backend(game, engine, backend, *, announce=False):
    """The renderer for the runtime the player chose, from the profile's selection when the game can use it."""
    import launcher_metalsharp
    if INTEL:
        # Blockintosh Intel: its DXVK or VKD3D-Proton (whose Direct3D 11 is staged with it), as the profile selects
        import launcher_graphics as graphics
        return backend if backend in graphics.INTEL_BACKENDS else graphics.DEFAULT
    if engine == launcher_metalsharp.ENGINE:
        choices = FEX_BACKENDS[game]
        chosen = backend if backend in choices else choices[0]
        if announce and backend and backend != chosen:
            print(GAMES[game]['name'] + ' on FEX renders with ' + chosen + ' (' + backend + ' has no D3D11).', flush=True)
        return chosen
    if backend in ROSETTA_BACKENDS:
        return backend
    if announce and backend:
        print(GAMES[game]['name'] + ' on Rosetta uses ' + DEFAULT_BACKEND + ' instead of ' + backend + '.', flush=True)
    return DEFAULT_BACKEND


def runtime_id(backend):
    """The runtime ID that owns a lane's prefix (its wineserver stops it; launcher_xbox)."""
    import launcher_metalsharp
    return launcher_metalsharp.ENGINE if is_fex(backend) else ENGINE


def wine_for(backend):
    return engine_root(runtime_id(backend)) / 'bin/wine'


def prefix_for(game, profile, backend):
    return STATE / 'prefixes' / lane_of(backend) / game / re.sub(r'[^A-Za-z0-9._-]', '_', profile)


def prefixes_with_engines():
    """(prefix, runtime ID) for every Dungeons prefix, for scrubbing sign-in leftovers (launcher_xbox.sign_out)."""
    import launcher_metalsharp
    import launcher_steam
    found = []
    if (launcher_steam.PREFIX / 'system.reg').is_file() and launcher_steam.lane():
        # Blockintosh's own Steam: its games run, and sign in to Xbox, in its prefix
        found.append((launcher_steam.PREFIX, launcher_steam.engine_of(launcher_steam.lane())))
    for lane, engine in (('rosetta', ENGINE), ('fex', launcher_metalsharp.ENGINE)):
        folder = STATE / 'prefixes' / lane
        if folder.is_dir():
            found += [(path, engine) for path in sorted(folder.glob('*/*')) if (path / 'system.reg').is_file()]
    return found


def game_running(game):
    """Whether the game runs: an executable from its launch mirror (Wine shows the path with Windows or Unix
    separators). Every layout's executable runs from there, whichever one a build's MicrosoftGame.config names."""
    require_game(game)
    pattern = r'mirror[/\\]' + re.escape(game) + r'[/\\]([^/\\ ]+[/\\])*[^/\\ ]+\.exe'
    result = subprocess.run(['/usr/bin/pgrep', '-if', pattern], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError('Could not check whether the game is running.')
    return result.returncode == 0


def launched_marker(game):
    """A file there while a game play() started runs: the status poll checks only those games."""
    return STATE / 'launched' / game


def running_games(launched_only=False):
    """The games running now, for the launcher's Stop buttons (launcher status) and the mods page. launched_only, for
    the launcher's status poll: only games started from here, or any while Blockintosh's own Steam runs (a game
    started from Steam itself), as each check is a scan of every process, every few seconds of a Bedrock session."""
    if launched_only:
        import launcher_steam
        steam = launcher_steam.session_running()
        return [game for game in GAMES if (steam or launched_marker(game).exists()) and game_running(game)]
    return [game for game in GAMES if game_running(game)]


def stop(game):
    """Stop the game at once, as its Cmd+Opt+Q does: every Wine process of its prefixes (each lane, each profile),
    with each prefix's own wineserver. The launch waiting on the game then finishes as for a normal quit. Returns the
    prefixes that had a Wine session."""
    import launcher_metalsharp
    import launcher_quit
    import launcher_steam
    require_game(game)
    stopped = []
    record = status().get(game) or {}
    if record.get('ownSteam') and (launcher_steam.PREFIX / 'system.reg').is_file():
        # played with Blockintosh's own Steam: the game and Steam run in that Steam's prefix
        launcher_quit.request(launcher_steam.PREFIX)
        if launcher_steam.stop_sessions():
            stopped.append('steam')
        else:
            launcher_quit.consume(launcher_steam.PREFIX)
    for lane, engine in (('rosetta', ENGINE), ('fex', launcher_metalsharp.ENGINE)):
        folder = STATE / 'prefixes' / lane / game
        try:
            server = engine_root(engine) / 'bin/wineserver'
        except (KeyError, OSError, RuntimeError):
            continue
        if not folder.is_dir() or not server.is_file():
            continue
        for prefix in sorted(folder.iterdir()):
            if not (prefix / 'system.reg').is_file():
                continue
            launcher_quit.request(prefix)
            if launcher_quit.stop_prefix(prefix, server):
                stopped.append(lane + '/' + prefix.name)
            else:
                launcher_quit.consume(prefix)
    return stopped


def environment(game, backend, prefix):
    """Wine's environment for the renderer, as GDK launches set it up (scripts/launch-experiment.py)."""
    import launcher_graphics as graphics
    env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'DYLD_'))}
    plan = dict(graphics.apply_environment(backend, env, RUNTIME_ROOT), backend=backend)
    if not env.get('WINEDLLPATH'):
        env.pop('WINEDLLPATH', None)
    overrides = list(plan['overrides'])
    if not GAMES[game]['d3d12']:
        # Dungeons renders with D3D11, which the Bedrock lanes turn off (Minecraft is D3D12 only)
        overrides = [item for item in overrides if not item.startswith('d3d11')]
    overrides += ['winemenubuilder.exe=d', 'mscoree,mshtml=d', 'xgameruntime=n,b']
    if game == 'dungeons':
        overrides.append('version=n,b')   # the launch folder's version.dll (mirror)
    if game == 'legends' and backend in GPTK_BACKENDS and LEGENDS_COMPAT.is_file():
        # the launch folder's d3d12.dll (mirror), which loads GPTK's from system32
        overrides = [gptk_without_d3d12(item) for item in overrides]
        overrides = [item for item in overrides if item] + ['d3d12=n,b']
    wine = wine_for(backend)
    if is_fex(backend):
        env.update(WINEMSYNC='1', FEX_TSOENABLED='1',
                   GST_PLUGIN_SYSTEM_PATH_1_0=str(wine.parent.parent / 'lib/gstreamer-1.0'),
                   GST_PLUGIN_SCANNER=str(wine.parent.parent / 'libexec/gstreamer-1.0/gst-plugin-scanner'),
                   GST_PLUGIN_SCANNER_1_0=str(wine.parent.parent / 'libexec/gstreamer-1.0/gst-plugin-scanner'))
    else:
        env['WINEMSYNC'] = '0'
    if backend in GPTK_BACKENDS:
        # GPTK keeps its own identity (AMD Compatibility Mode), as for Bedrock without GPTK DLSS
        env['D3DM_VENDOR_ID'] = '0x1002'
    env.update(WINEPREFIX=str(prefix), BOM_CPU_RUNTIME=runtime_id(backend), BOM_GRAPHICS_BACKEND=backend,
               WINEDLLOVERRIDES=';'.join(overrides), WINEDEBUG=os.environ.get('BOM_DUNGEONS_WINEDEBUG', '-all,err+module'))
    return env, plan


def gptk_without_d3d12(item):
    """A WINEDLLOVERRIDES entry without d3d12 in its list of DLLs ('' when nothing is left)."""
    names, separator, mode = item.partition('=')
    kept = [name for name in names.split(',') if name.strip().lower() != 'd3d12']
    return (','.join(kept) + separator + mode) if kept else ''


def quiet_crash_dialogs(wine, prefix, env):
    """No Wine crash window for a helper that crashes in the game's prefix (Steam's steamwebhelper.exe does, and
    Steam restarts it): the game and Steam carry on, and the window only interrupts the launch."""
    from prefix_setup import configure_registry
    configure_registry(wine, prefix, env, {r'Software\Wine\WineDbg': {'ShowCrashDialog': 0}}, hive='HKEY_CURRENT_USER')


def prepare_prefix(game, profile, backend, env):
    """The game's prefix for this profile and lane, created on first use."""
    prefix = Path(env['WINEPREFIX'])
    prefix.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    wine = wine_for(backend)
    record = wine.parent.parent / '.blockintosh-runtime.json'
    stamp = prefix / '.blockintosh-dungeons-runtime'
    runtime = record.read_text() if record.is_file() else str(wine)
    if not (prefix / 'system.reg').is_file() or not stamp.is_file() or stamp.read_text() != runtime:
        print('Preparing the ' + GAMES[game]['name'] + ' prefix (the first time takes a few minutes)…', flush=True)
        subprocess.run([str(wine), 'wineboot', '-u'], env=env, check=True, timeout=900,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Wine saves a new prefix's registry when its wineserver exits; the Xbox sign-in step edits that file
        subprocess.run([str(wine.parent / 'wineserver'), '-w'], env=env, check=False, timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stamp.write_text(runtime)
    return prefix


# Wine's mode changes as emulated ones: a game's fullscreen resolution is scaled to the display instead of switching
# the Mac's display mode, which captures every display (the others go black) and leaves the cursor mapped to the old
# mode. Unreal sets its saved fullscreen resolution as a mode at start.
DISPLAY_SETTINGS = {r'Software\Wine\X11 Driver': {'EmulateModeset': 'y'}}


def display_settings(backend, prefix, env):
    from prefix_setup import configure_registry
    configure_registry(wine_for(backend), prefix, env, DISPLAY_SETTINGS, hive='HKEY_CURRENT_USER')


def main_display_size():
    """The main display's current mode in points (as Wine lists it), or None."""
    import ctypes
    try:
        cg = ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
        cg.CGDisplayModeGetWidth.restype = cg.CGDisplayModeGetHeight.restype = ctypes.c_size_t
        cg.CGDisplayModeGetWidth.argtypes = cg.CGDisplayModeGetHeight.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
        mode = cg.CGDisplayCopyDisplayMode(cg.CGMainDisplayID())
        if not mode:
            return None
        size = (int(cg.CGDisplayModeGetWidth(mode)), int(cg.CGDisplayModeGetHeight(mode)))
        cg.CGDisplayModeRelease(mode)
        return size if all(size) else None
    except (OSError, AttributeError):
        return None


def fit_saved_resolution(prefix, env, size=None):
    """Without MetalFX, a Dungeons game's saved fullscreen size is the main display's.

    A size saved for a MetalFX launch (the display divided by its factor) would otherwise be kept: Wine resets a saved
    size only when MetalFX shows the game a smaller display, and an emulated mode below the display's leaves Mullion's
    picture and the cursor out of step on FEX. Windowed sizes (FullscreenMode=2) are left alone."""
    if env.get('BOM_METALFX_SPATIAL_FACTOR') or env.get('BOM_FEX_METALFX_SCALE', 'off') != 'off':
        return []
    size = size or main_display_size()
    if not size:
        return []
    fitted = []
    for settings in sorted(Path(prefix).glob('drive_c/users/*/AppData/Local/*/Saved/Config/*/GameUserSettings.ini')):
        try:
            text = settings.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            continue
        mode = re.search(r'^FullscreenMode=(\d+)', text, re.M)
        if not mode or mode.group(1) not in ('0', '1'):
            continue
        updated = text
        for key, value in (('ResolutionSizeX', size[0]), ('ResolutionSizeY', size[1]),
                           ('LastUserConfirmedResolutionSizeX', size[0]), ('LastUserConfirmedResolutionSizeY', size[1])):
            updated = re.sub(r'^(' + key + r')=\d+', lambda m: m.group(1) + '=' + str(value), updated, flags=re.M)
        if updated != text:
            settings.write_text(updated, encoding='utf-8')
            fitted.append(settings)
    if fitted:
        print('Fullscreen resolution set to the main display, %dx%d.' % size, flush=True)
    return fitted


# WineGDK's Xbox Live (XSAPI) context: GDK games create it through COM, so its class must be registered in the prefix
XSAPI_CONTEXT = '{834366da-2d43-4fe3-8dcd-42ff2274bd0d}'


def register_gdk_classes(wine, env):
    """Register the COM classes WineGDK's xgameruntime serves, once per prefix."""
    prefix = Path(env['WINEPREFIX'])
    stamp = prefix / '.blockintosh-dungeons-com'
    if stamp.is_file() and stamp.read_text() == XSAPI_CONTEXT:
        return
    key = 'HKLM\\Software\\Classes\\CLSID\\' + XSAPI_CONTEXT + '\\InprocServer32'
    for value in (['/ve', '/d', 'C:\\windows\\system32\\xgameruntime.dll'], ['/v', 'ThreadingModel', '/d', 'Both']):
        subprocess.run([str(wine), 'reg', 'add', key, *value, '/f'], env=env, check=True, timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([str(Path(wine).parent / 'wineserver'), '-w'], env=env, check=False, timeout=120,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stamp.write_text(XSAPI_CONTEXT)


def install_gdk_runtime(prefix):
    """WineGDK's xgameruntime and the Xbox threading delegate in the prefix, as GDK launches install them."""
    from prefix_setup import install_dll
    from threading_runtime import verify_delegate
    system = Path(prefix) / 'drive_c/windows/system32'
    install_dll(GDK_DLL, system / 'xgameruntime.dll')
    install_dll(verify_delegate(), system / 'xgameruntime.dll.threading')


def mirror(game, record, plan=None):
    """A launch folder for the installation: links to its files, rebuilt each launch, without the game's own
    xgameruntime (GDK builds) and with the renderer's native DLLs (VKD3D-Proton) beside the executable. The real folders
    are only the ones on the way to the executable, so what the game writes there stays in the mirror."""
    source = Path(record['path'])
    destination = STATE / 'mirror' / game
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, mode=0o700)
    shipping = Path(record.get('executable') or shipping_of(source))
    along = [source.joinpath(*shipping.parts[:index]) for index in range(1, len(shipping.parts))]
    for folder, target in [(source, destination)] + [(path, destination / path.relative_to(source)) for path in along]:
        target.mkdir(exist_ok=True)
        for entry in folder.iterdir():
            if entry in along or entry.name.startswith('.'):
                continue
            (target / entry.name).symlink_to(entry)
    binaries = destination / shipping.parent
    replaced = []
    if record.get('gdk') and os.environ.get('BOM_DUNGEONS_GAME_RUNTIME') != '1':   # diagnostic: the game's own runtime
        # Leave the game's own xgameruntime out, so Windows' DLL search reaches the prefix's (install_gdk_runtime).
        # A copy beside the game too would load as a second runtime: the Gaming Runtime library also loads it from
        # system32 by its full path, and two runtimes don't share their state.
        for folder in (destination, binaries):
            local = folder / 'xgameruntime.dll'
            if local.is_symlink() or local.exists():
                local.unlink()
        replaced.append('xgameruntime.dll')
    if game == 'dungeons' and DUNGEONS_COMPAT.is_file():
        # Minecraft Dungeons' Microsoft sign-in loops on what Wine's macOS Keychain credential listing adds; this
        # version.dll stand-in forwards to Wine's and, in the game only, skips that listing, as CodeWeavers' CrossOver
        # fix does (native/dungeons_compat)
        local = binaries / 'version.dll'
        if local.is_symlink() or local.exists():
            local.unlink()
        local.symlink_to(DUNGEONS_COMPAT)
        replaced.append('version.dll')
    if game == 'legends' and plan is not None and plan.get('backend') in GPTK_BACKENDS and LEGENDS_COMPAT.is_file():
        # Minecraft Legends calls through a DRED settings interface GPTK refuses to give it; this d3d12.dll stand-in
        # forwards to GPTK's and answers that one request (native/legends_compat)
        local = binaries / 'd3d12.dll'
        if local.is_symlink() or local.exists():
            local.unlink()
        local.symlink_to(LEGENDS_COMPAT)
        replaced.append('d3d12.dll')
    shim = os.environ.get('BOM_DUNGEONS_XCURL_SHIM')   # diagnostic: a logging XCurl.dll in front of the game's own
    if shim and Path(shim).is_file() and (binaries / 'XCurl.dll').is_symlink():
        original = (binaries / 'XCurl.dll').resolve()
        (binaries / 'XCurl.dll').unlink()
        (binaries / 'XCurl.dll').symlink_to(Path(shim))
        (binaries / 'XCurlReal.dll').symlink_to(original)
        replaced.append('XCurl.dll (diagnostic)')
    if plan and plan.get('native'):
        import launcher_graphics as graphics
        for name in plan['native']:
            local = binaries / name
            if local.is_symlink():
                local.unlink()
        graphics.stage_native(plan, binaries)
        replaced += sorted(plan['native'])
    # the mods in Blockintosh's library, in the mirror's Dungeons/Content/Paks/~mods (launcher_dungeons_mods)
    import launcher_dungeons_mods
    if game in launcher_dungeons_mods.GAMES and launcher_dungeons_mods.link_into_mirror(game, destination):
        replaced.append(launcher_dungeons_mods.MODS_FOLDER)
    return destination, replaced


def renderer_settings(game, profile, env, prefix, backend):
    """The profile's MetalFX spatial upscaling and sharpening for the renderer, as Bedrock and Windows 10 Edition use
    them. Ray tracing and DLSS stay off: they belong to Minecraft's own RTX renderer."""
    import launcher_graphics as graphics
    if backend in GPTK_BACKENDS:
        import launcher_metalfx as gptk
        gptk.configure_launch(profile, env, backend)
        if env.get('BOM_METALFX_SPATIAL_FACTOR'):
            env['D3DM_MTL4'] = '0'   # the Metal helper upscales what D3DMetal presents through Metal 3
    else:
        import launcher_fex_features as features
        import launcher_fex_metalfx as metalfx
        lane = features.lane_for(backend)
        env[metalfx.ENVIRONMENT] = metalfx.scale(profile, lane)
        env[metalfx.SHARPNESS_ENVIRONMENT] = metalfx.sharpness(profile, lane)
        env[features.ENVIRONMENT['rtx']] = '0'
        env[features.ENVIRONMENT['dlss']] = '0'
        folder = STATE / 'launch' / game / backend
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        metalfx.prepare(backend, folder, env)
    graphics.prepare_session(wine_for(backend), prefix, env, backend)


STEAM_SIGN_IN_WAIT = 300


def _steam_user(wine, env):
    """The signed-in Steam account's ID in this prefix (Steam's own ActiveProcess key), or 0."""
    try:
        result = subprocess.run([str(wine), 'reg', 'query', 'HKCU\\Software\\Valve\\Steam\\ActiveProcess', '/v', 'ActiveUser'],
                                env=env, capture_output=True, text=True, timeout=45)
    except subprocess.TimeoutExpired:
        return 0   # Wine is busy while Steam starts (or updates itself); ask again
    found = re.search(r'ActiveUser\s+REG_DWORD\s+0x([0-9a-fA-F]+)', result.stdout)
    return int(found.group(1), 16) if found else 0


def start_steam(record, env, backend):
    """Run the installation's own Steam client in this prefix, and wait until it is signed in. A Steam edition
    checks ownership through it, and Steam decides that; Blockintosh only starts it. The game is told its app ID
    (SteamAppId, as Steam and Proton set it), so it attaches to this client instead of relaunching through Steam,
    which would start it outside Blockintosh's runtime. Returns the Steam process, or None without a client."""
    import time
    client, app_id = record.get('steamClient'), record.get('steamAppId')
    if not client or not Path(client).is_file():
        print('This is the Steam edition, and no Steam client was found for it. Locate your Steam folder on the '
              'game\'s Play tab; without Steam the game checks ownership and closes.', flush=True)
        return None
    if app_id:
        env['SteamAppId'] = env['SteamGameId'] = app_id
    wine = wine_for(backend)
    steam_env = {key: value for key, value in env.items()
                 if key not in ('DYLD_INSERT_LIBRARIES', 'BOM_GAME_HOST_EXEC', 'BOM_GAME_DIR', 'SteamAppId', 'SteamGameId')}
    print('Starting Steam from ' + str(Path(client).parent) + ' (Steam edition, app ' + str(app_id) + '). Sign in '
          'there if it asks: Steam keeps that sign-in in Blockintosh\'s prefix for this game.', flush=True)
    sign_in = SteamSignIn(Path(client).parent)   # from here on: only what this Steam writes
    process = subprocess.Popen([str(wine), client, '-silent'], env=steam_env, cwd=str(Path(client).parent),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return _wait_for_steam(process, wine, steam_env, sign_in)
    except BaseException:
        stop_steam(process, env, backend)
        raise


STEAM_LOG_ON = re.compile(rb"RecvMsgClientLogOnResponse\(\) : \[U:1:\d+\] 'OK'")


class SteamSignIn:
    """Steam's own record of signing in: the 'OK' log-on response it writes to logs/connection_log.txt.

    Reading the log costs nothing, so Play notices the sign-in within a fraction of a second. Asking Wine
    (`wine reg query`, Steam's ActiveUser) starts a Wine process in the prefix Steam is starting in, and that
    query can wait behind Steam's startup for its whole timeout: 45 s on one Dungeons II launch whose Steam had
    signed in after 7 s. Only lines written after Play started count."""

    def __init__(self, steam_folder):
        self.log = Path(steam_folder) / 'logs' / 'connection_log.txt'
        self.offset = self._size()
        self.partial = b''

    def _size(self):
        try:
            return self.log.stat().st_size
        except OSError:
            return 0

    def signed_in(self):
        size = self._size()
        if size < self.offset:   # Steam started a new log (connection_log.previous.txt has the old one)
            self.offset, self.partial = 0, b''
        if size == self.offset:
            return False
        try:
            with self.log.open('rb') as log:
                log.seek(self.offset)
                data = log.read(size - self.offset)
        except OSError:
            return False
        self.offset += len(data)
        lines = (self.partial + data).split(b'\n')
        self.partial = lines.pop()
        return any(STEAM_LOG_ON.search(line) for line in lines)


STEAM_REGISTRY_FIRST = 10   # seconds before also asking Wine, for a Steam that doesn't log its sign-in (offline)
STEAM_REGISTRY_EVERY = 5


def _wait_for_steam(process, wine, steam_env, sign_in=None):
    import threading
    import time
    started = time.monotonic()
    deadline = started + STEAM_SIGN_IN_WAIT
    registry = threading.Event()
    stop = threading.Event()

    def ask_wine():
        # In the background, so a query stuck behind Steam's startup never holds up the log.
        if stop.wait(0 if sign_in is None else STEAM_REGISTRY_FIRST):
            return
        while not stop.is_set():
            if _steam_user(wine, steam_env):
                registry.set()
                return
            stop.wait(STEAM_REGISTRY_EVERY)

    threading.Thread(target=ask_wine, name='steam-active-user', daemon=True).start()
    waiting = updating = False
    try:
        while time.monotonic() < deadline:
            if (sign_in is not None and sign_in.signed_in()) or registry.is_set():
                print('Steam is running and signed in.', flush=True)
                return process
            if process.poll() is not None and not updating:
                print('Steam is updating or restarting itself…', flush=True)
                updating = True
            if not waiting:
                print('Waiting for Steam to start and sign in…', flush=True)
                waiting = True
            time.sleep(0.2)
    finally:
        stop.set()
    print('Steam didn\'t sign in within ' + str(STEAM_SIGN_IN_WAIT // 60) + ' minutes; starting the game anyway.',
          flush=True)
    return process


def stop_steam(process, env, backend):
    """Close the Steam client started for this launch."""
    client = [item for item in process.args[1:2]]
    if client:
        steam_env = {key: value for key, value in env.items() if key not in ('DYLD_INSERT_LIBRARIES', 'BOM_GAME_HOST_EXEC')}
        subprocess.run([str(wine_for(backend)), client[0], '-shutdown'], env=steam_env, timeout=120, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def host_bundle(game, backend):
    return ROOT / 'artifacts' / HOST_NAMES[(game, lane_of(backend))]


def hosted(game, profile, env, executable_path, backend, source):
    """The game's own Dock app (its game host, with Game Mode, Blockintosh's overlay and Cmd+Opt+Q), as the game's
    process; without one (a build whose host icon isn't compiled yet, or a FEX host this Mac can't sign), Wine runs
    the game directly."""
    import launcher_game_host
    import launcher_overlay
    import launcher_video
    wine = wine_for(backend)
    env['BOM_WINE_EXEC'] = str(wine)     # the quit shortcut stops the prefix with this Wine's wineserver
    env['BOM_GAME_DIR'] = str(source)     # the overlay and quit shortcuts start only for a game
    env.pop('BOM_GAME_HOST_NTDLL', None)
    launcher_overlay.configure_launch(profile, env)
    if launcher_video.HELPER.is_file():
        env['DYLD_INSERT_LIBRARIES'] = str(launcher_video.HELPER)
    try:
        bundle = host_bundle(game, backend)
        if not bundle.is_dir():
            raise RuntimeError('this build has no ' + bundle.name)
        host = launcher_game_host.executable(wine, bundle)
        if is_fex(backend) and not (bundle / 'Contents/embedded.provisionprofile').is_file():
            raise RuntimeError('the FEX host is not signed with Blockintosh Wine\'s profile yet')
    except RuntimeError as error:
        print('Running under Blockintosh Wine directly: ' + str(error).split('\n')[0], flush=True)
        return [str(wine), str(executable_path)]
    env['BOM_GAME_HOST_EXEC'] = str(host)
    launcher_game_host.prepare_session(wine, env)
    print('Native ' + GAMES[game]['name'] + ' game host: Game Mode support declared; Cmd+Opt+Q quits.', flush=True)
    return [str(host), str(executable_path)]


def play(game, profile, engine, backend=None, *, metal_hud=False):
    """Run the located installation. Returns the game's exit status."""
    from launcher_process import run_streamed
    import launcher_quit
    import launcher_xbox as xbox
    details = require_game(game)
    record = status()[game]
    if record is None:
        raise RuntimeError('Locate your ' + details['name'] + ' installation first.')
    if record.get('missing'):
        raise RuntimeError(record['problem'] + ' Locate it again.')
    backend = resolve_backend(game, engine, backend, announce=True)
    # A game installed with Blockintosh's own Steam runs in that Steam's prefix, where the player signed in to it;
    # any other in its own prefix for this profile and lane.
    import launcher_steam
    shared = bool(record['steam'] and record.get('ownSteam'))
    if shared:
        others = [GAMES[other]['name'] for other, found in status().items()
                  if other != game and found and found.get('ownSteam') and game_running(other)]
        if others:
            raise RuntimeError('Close ' + others[0] + ' first: it is running with Blockintosh\'s Steam, which ' +
                               details['name'] + ' needs too.')
    prefix = launcher_steam.PREFIX if shared else prefix_for(game, profile, backend)
    env, plan = environment(game, backend, prefix)
    # Controllers reach the game through Wine's SDL bus, as they do Bedrock (scripts/launcher_controllers.py). Its
    # environment must be in place before wineboot starts WineBus; without the bus, a controller never becomes an
    # XInput pad in these prefixes, with or without Steam.
    launcher_controllers.environment(env, wine_for(backend))
    if shared:
        # made by Set Up Steam; updated in place when the selected runtime isn't the one it last ran on
        launcher_steam.prepare(wine_for(backend), env, lane_of(backend))
    else:
        prepare_prefix(game, profile, backend, env)
    launcher_controllers.apply(wine_for(backend), prefix, env)
    quiet_crash_dialogs(wine_for(backend), prefix, env)
    display_settings(backend, prefix, env)
    online = False
    title = None
    # BOM_DUNGEONS_SKIP_STEAM=1: test the Xbox side alone (the game will likely close without Steam)
    skip_steam = os.environ.get('BOM_DUNGEONS_SKIP_STEAM') == '1'
    if record['gdk'] and os.environ.get('BOM_DUNGEONS_GAME_RUNTIME') != '1':
        install_gdk_runtime(prefix)
        register_gdk_classes(wine_for(backend), env)
        if game == 'legends':
            # Minecraft Legends registers for events on no task queue (the process's default); WineGDK's queued
            # delivery (WINEGDK_QUEUE_EVENTS) submits to that null queue and the threading runtime faults, so it
            # gets the events directly
            pass
        elif game == 'dungeons2' or not record['steam']:
            # both are Unreal Engine GDK titles here (Dungeons II, and Dungeons' Xbox PC build):
            # leave Unreal's main thread its own COM apartment, or its text input fails and it quits (patches/gdk/0010)
            env['WINEGDK_TITLE_APARTMENT'] = 'keep'
            # it waits to hear about the signed-in user before its online sign-in (patches/gdk/0011)
            env['WINEGDK_QUEUE_EVENTS'] = '1'
        # the profile's Xbox account, as Windows 10 Edition signs in (a Windows-title session in a pre-auth file)
        # the Xbox PC build signs in as its own title, or Minecraft's services refuse its login (0064); the Steam
        # build signs in to PlayFab through Steam and keeps Minecraft for Windows' title, as tested
        title = 'dungeons2' if game == 'dungeons2' and not record['steam'] else 'minecraft'
        if game == 'legends' and not record['steam']:
            # Minecraft Legends signs in as its own title (its MicrosoftGame.config names it)
            import launcher_auth
            found = xbox_title(record['path'])
            # its PlayFab login takes Xbox's default PlayFab relying party, in the sisu slot and for
            # *.playfabapi.com (patches/gdk/0018)
            title = launcher_auth.register_title('legends', *(found or (None, None)), details['name'],
                                                 {**launcher_auth.WINDOWS_TITLE_RELYING_PARTIES,
                                                  'sisu': launcher_auth.PLAYFAB_RP})
            env['WINEGDK_PLAYFAB_RP'] = launcher_auth.PLAYFAB_RP
        # a Steam edition mints its Xbox title tokens while Steam starts (finish_title, below)
        env, online = xbox.prepare_launch(profile, prefix, runtime_id(backend), env, title=title,
                                          defer_title=bool(record['steam']) and not skip_steam)
        if title == 'dungeons2':
            import launcher_auth
            # its login at vex.minecraftservices.com takes this relying party's token (patches/gdk/0012)
            env['WINEGDK_MINECRAFT_SERVICES_RP'] = launcher_auth.MINECRAFT_SERVICES_RP
        if not online:
            env.pop('WINEGDK_PREAUTH_DEVICE', None)
    folder, replaced = mirror(game, record, plan)
    if replaced:
        print('Launch folder: ' + ', '.join(replaced) + ' from Blockintosh; the rest is your installation, unchanged.',
              flush=True)
    renderer_settings(game, profile, env, prefix, backend)
    fit_saved_resolution(prefix, env)
    env.pop('MTL_HUD_ENABLED', None)
    if metal_hud:
        env['MTL_HUD_ENABLED'] = '1'
    shipping = Path(record['executable'])
    command = hosted(game, profile, env, folder / shipping, backend, Path(record['path']))
    # after the host has stopped the prefix's earlier session: Steam belongs to this one
    steam = start_steam(record, env, backend) if record['steam'] and not skip_steam else None
    if online:
        xbox.finish_title(profile, title)
    print('Starting ' + details['name'] + ' (' + backend + ', ' +
          ('signed in to Xbox' if online else 'not signed in to Xbox') + ').', flush=True)
    renewal = xbox.title_renewal(profile, env) if online else None
    # the game's Store licence-token requests (patches/gdk/0013), answered with the profile's Store sign-in
    broker = store.store_broker(game, profile, record, env) if online else None
    if record.get('encrypted'):
        # a Microsoft Store download: Xodus gets this launch's licence and decrypts the executables for it
        if game == 'legends':
            # Minecraft Legends waits while loading for an active game licence (patches/gdk/0017): this launch has
            # one, the one Xodus is getting. Dungeons and Dungeons II play without one, as tested, so they keep the
            # runtime's store error.
            env['WINEGDK_STORE_LICENSED'] = '1'
            env['WINEGDK_STORE_SKU'] = store.PRODUCTS[game] + '0010'
        print('Asking Microsoft for ' + details['name'] + '\'s licence' +
              (' (Xbox Game Pass).' if record.get('store') == 'gamepass' else '.'), flush=True)
        command = store.licensed(command, env, profile, record, folder, folder / shipping.parent)
    launcher_quit.consume(prefix)   # forget an earlier quit request
    launched = launched_marker(game)
    try:
        launched.parent.mkdir(parents=True, exist_ok=True)
        launched.touch()
    except OSError:
        pass
    try:
        code = run_streamed(command, env=env, cwd=str(folder / shipping.parent))
    finally:
        launched.unlink(missing_ok=True)
        if renewal is not None:
            renewal.stop()
        if broker is not None:
            broker.stop()
        if steam is not None:
            stop_steam(steam, env, backend)
        if online:
            xbox.clear_registry(prefix, runtime_id(backend))
    if launcher_quit.consume(prefix):
        print(details['name'] + ' quit with the quit shortcut; its Wine session was stopped.', flush=True)
        return 0
    print(details['name'] + ' exited (status ' + str(code) + ').', flush=True)
    return code
