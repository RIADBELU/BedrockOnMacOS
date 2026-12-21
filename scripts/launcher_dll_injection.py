"""DLL injection: player-chosen 64-bit DLLs loaded into Minecraft after it starts.

Add-ons → Enhancements → DLL injection. Separate from LeviLamina: nothing is
patched or staged, and the licensed image is not touched. Each DLL is copied
into the profile's enhancement store for the selected build (the same scope as
LeviLamina's mods), so a DLL that is moved or deleted in Finder keeps working.

At launch, wine-handoff starts the native helper (native/dll_injector) with the
game's own Wine and prefix. It waits for Minecraft.Windows.exe, waits the chosen
delay, then loads each enabled DLL in order with LoadLibraryW on a remote
thread. The helper reports one line per DLL; nothing else is recorded.

Get Latite and Get Flarial (launcher_dll_clients) download a client from its own release page and add it here, with
where it came from recorded beside it.

Client DLLs (Vesper, Latite and the like) draw their menus by hooking the game's renderer. The hidden window they
make to find it hung Blockintosh Wine 7.0 (#37; patches/blockintosh-wine). They draw with DirectX 11, and under
DirectX 12 through D3D11On12, which D3DMetal has not: the game runs but the client's menu never shows. On a GPTK
DirectX 12 launch the helper therefore loads D3D11ON12 (native/d3d11on12_compat) ahead of the player's DLLs. For a
client that still doesn't show, the DirectX 11 setting starts Minecraft on its DirectX 11 renderer while injection is on (launch-experiment.py
--disable-d3d12, launcher_graphics.directx11). GPTK has it; Mullion and FEX's renderers have no DirectX 11 lane, so a
launch there keeps DirectX 12 and says so.

A client that makes WinRT's HttpClient (Latite, for its plugin list) closed Minecraft where Wine has no such class:
the helper loads WEB_HTTP (native/winrt_http_compat) ahead of the player's DLLs on every launch. Its requests fail,
which a client handles; nothing is sent.
"""
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import threading
import time

import launcher_enhancements as enhancements
from launcher_paths import ROOT
from launcher_profiles import atomic_json

ID = 'dll-injection'
HELPER = ROOT / 'artifacts/dll-injector/blockintosh-injector.exe'
# D3D11On12 on D3DMetal (native/d3d11on12_compat): loaded ahead of the player's DLLs on a GPTK DirectX 12 launch, so a
# client DLL's DirectX 11 drawing lands on the game's DirectX 12 picture
D3D11ON12 = ROOT / 'artifacts/dll-injector/d3d11on12.dll'
# Windows.Web.Http for client DLLs (native/winrt_http_compat): the WinRT classes a client makes before a web request,
# which Blockintosh Wine has not. Loaded ahead of the player's DLLs on every launch, under this exact name: C++/WinRT
# finds a class's DLL by it.
WEB_HTTP = ROOT / 'artifacts/dll-injector/Windows.Web.Http.dll'
SETTINGS = 'settings.json'
DELAYS = (0, 5, 10, 20, 30, 60)
DEFAULT_DELAY = 10
# the renderers with a DirectX 11 launch (launcher_graphics.directx11): Rosetta's GPTK 4 and GPTK 3. Mullion's Wine
# loads Mullion's own d3d12.dll whatever the overrides say, so a launch there stays on DirectX 12.
DIRECTX11_BACKENDS = ('d3dmetal', 'd3dmetal-gptk3')
MAX_BYTES = 256 * 1024 * 1024
# how long the helper waits for the game process itself (FEX's first start is slow)
GAME_TIMEOUT = 240
# the game host routing a Blockintosh Wine process into the native game host; the helper is an ordinary program
HOST_KEYS = ('BOM_GAME_HOST_EXEC', 'BOM_GAME_HOST_CHAIN', 'BOM_GAME_HOST_TARGET', 'WINELOADERNOEXEC',
             'DYLD_INSERT_LIBRARIES')


def root(prefix, game):
    return enhancements.local(enhancements.base(prefix, game), ID)


def _settings(folder):
    try:
        data = json.loads((folder / SETTINGS).read_text())
    except (OSError, ValueError):
        data = {}
    dlls = [d for d in data.get('dlls', []) if isinstance(d, dict) and isinstance(d.get('file'), str)
            and (folder / 'dlls' / d['file']).is_file()]
    delay = data.get('delaySeconds')
    return {'enabled': data.get('enabled') is True,
            'delaySeconds': delay if delay in DELAYS else DEFAULT_DELAY,
            'directx11': data.get('directx11') is True,
            'dlls': [{'file': d['file'], 'enabled': d.get('enabled', True) is not False,
                      'size': d.get('size', 0), 'sha256': d.get('sha256', ''),
                      **({'source': source} if (source := _source(d.get('source'))) else {})} for d in dlls]}


def _source(value):
    """Where a client DLL Blockintosh downloaded came from (launcher_dll_clients), so the list can say so and offer
    its updates; None for the player's own DLLs."""
    if not isinstance(value, dict) or not isinstance(value.get('client'), str):
        return None
    source = {key: value[key] for key in ('client', 'label', 'version', 'origin', 'sha256')
              if isinstance(value.get(key), str)}
    if isinstance(value.get('supports'), list):
        source['supports'] = [entry for entry in value['supports'] if isinstance(entry, str)]
    return source


def _save(folder, settings):
    folder.mkdir(parents=True, exist_ok=True)
    atomic_json(folder / SETTINGS, settings)


def status(prefix, game):
    folder = root(prefix, game)
    settings = _settings(folder)
    return {**settings, 'helperAvailable': HELPER.is_file(),
            'folder': str(folder / 'dlls') if (folder / 'dlls').is_dir() else None}


def check_dll(data):
    """A 64-bit (x86-64) Windows DLL, the only kind Minecraft for Windows can load."""
    if len(data) < 0x40 or data[:2] != b'MZ':
        raise RuntimeError('This is not a Windows DLL.')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if pe + 24 > len(data) or data[pe:pe + 4] != b'PE\0\0':
        raise RuntimeError('This is not a Windows DLL.')
    machine, = struct.unpack_from('<H', data, pe + 4)
    characteristics, = struct.unpack_from('<H', data, pe + 22)
    if not characteristics & 0x2000:
        raise RuntimeError('This is a Windows program, not a DLL.')
    if machine == 0x014c:
        raise RuntimeError('This DLL is 32-bit. Minecraft is 64-bit and can only load 64-bit (x64) DLLs.')
    if machine == 0xaa64:
        raise RuntimeError('This DLL is for Windows on ARM. Minecraft runs as x64; choose the x64 build of this DLL.')
    if machine != 0x8664:
        raise RuntimeError('This DLL is not built for x64 Windows.')


def _safe_name(name):
    stem = re.sub(r'[^A-Za-z0-9._ -]+', '_', Path(name).stem).strip(' .') or 'mod'
    return stem[:80] + '.dll'


def add(prefix, game, source, client=None):
    """client: where launcher_dll_clients downloaded this DLL from, recorded with it."""
    source = Path(source)
    if source.suffix.casefold() != '.dll' or not source.is_file() or source.is_symlink():
        raise RuntimeError('Choose a .dll file.')
    if source.stat().st_size > MAX_BYTES:
        raise RuntimeError('This DLL is larger than 256 MB.')
    data = source.read_bytes()
    check_dll(data)
    folder = root(prefix, game)
    settings = _settings(folder)
    name = _safe_name(source.name)
    target = enhancements.local(folder, 'dlls/' + name)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name('.' + name + '.partial')
    temporary.write_bytes(data)
    temporary.replace(target)
    replaced = any(d['file'] == name for d in settings['dlls'])
    # a replaced DLL (a client's update) keeps the player's choice to skip it
    record = {'file': name, 'enabled': all(d['enabled'] for d in settings['dlls'] if d['file'] == name),
              'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
              **({'source': _source(client)} if _source(client) else {})}
    settings['dlls'] = [record if d['file'] == name else d for d in settings['dlls']] if replaced else settings['dlls'] + [record]
    # the first DLL turns injection on; later ones keep the player's choice
    if not replaced and len(settings['dlls']) == 1:
        settings['enabled'] = True
    _save(folder, settings)
    print(('Replaced ' if replaced else 'Added ') + name + ' for DLL injection. Loads into Minecraft on its next launch.',
          flush=True)
    return status(prefix, game)


def remove(prefix, game, name):
    folder = root(prefix, game)
    settings = _settings(folder)
    if not any(d['file'] == name for d in settings['dlls']):
        raise RuntimeError('That DLL is no longer in the list.')
    enhancements.local(folder, 'dlls/' + name).unlink(missing_ok=True)
    settings['dlls'] = [d for d in settings['dlls'] if d['file'] != name]
    _save(folder, settings)
    print('Removed ' + name + ' from DLL injection.', flush=True)
    return status(prefix, game)


def configure(prefix, game, enabled=None, delay=None, dll=None, dll_enabled=None, directx11=None):
    folder = root(prefix, game)
    settings = _settings(folder)
    if enabled is not None:
        settings['enabled'] = enabled
    if directx11 is not None:
        settings['directx11'] = directx11
    if delay is not None:
        if delay not in DELAYS:
            raise RuntimeError('Choose a delay of ' + ', '.join(map(str, DELAYS)) + ' seconds.')
        settings['delaySeconds'] = delay
    if dll is not None:
        if not any(d['file'] == dll for d in settings['dlls']):
            raise RuntimeError('That DLL is no longer in the list.')
        for d in settings['dlls']:
            if d['file'] == dll:
                d['enabled'] = dll_enabled is not False
    _save(folder, settings)
    return status(prefix, game)


def plan(prefix, game):
    """The DLLs to load at this launch, in order, and the delay; None when injection is off or empty."""
    folder = root(prefix, game)
    settings = _settings(folder)
    dlls = [folder / 'dlls' / d['file'] for d in settings['dlls'] if d['enabled']]
    if not settings['enabled'] or not dlls:
        return None
    return dlls, settings['delaySeconds']


def directx11(prefix, game):
    """Whether this launch starts Minecraft with DirectX 11: the setting is on and DLLs load at this launch."""
    try:
        return plan(prefix, game) is not None and _settings(root(prefix, game))['directx11']
    except (OSError, RuntimeError):
        return False


def windows_path(path):
    return 'Z:' + str(Path(path)).replace('/', '\\')


def start(prefix, game, wine, env, emit=print, d3d11on12=False):
    """Start the helper beside the game; returns its process (or None). Never stops the game from launching.
    d3d11on12: a GPTK launch on DirectX 12, where D3D11ON12 loads first."""
    try:
        launch = plan(prefix, game)
    except (OSError, RuntimeError) as error:
        emit('DLL injection skipped: ' + str(error))
        return None
    if launch is None:
        return None
    dlls, delay = launch
    if not HELPER.is_file():
        emit('DLL injection skipped: the injector helper is missing from this Blockintosh build.')
        return None
    helper_env = {key: value for key, value in env.items() if key not in HOST_KEYS}
    helper_env['WINEDEBUG'] = '-all'
    # Blockintosh's own, ahead of the player's: (file, what it is for, said when it loads)
    first = [(path, purpose, said) for wanted, path, purpose, said in (
        (d3d11on12, D3D11ON12, 'DirectX 11 drawing on DirectX 12', True),
        (True, WEB_HTTP, 'web requests', False)) if wanted and path.is_file()]
    command = ([str(wine), str(HELPER), 'inject', str(GAME_TIMEOUT), str(delay * 1000)] +
               [windows_path(d) for d in [path for path, _, _ in first] + dlls])
    emit('DLL injection: loading ' + str(len(dlls)) + ' DLL' + ('s' if len(dlls) != 1 else '') +
         ' after Minecraft starts' + (' (+' + str(delay) + ' s)' if delay else '') + '.')
    try:
        process = subprocess.Popen(command, env=helper_env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, text=True, errors='replace')
    except OSError as error:
        emit('DLL injection could not start: ' + str(error))
        return None
    names = {windows_path(d): d.name for d in dlls}

    def report():
        for line in process.stdout:
            line = line.strip()
            own = next((entry for entry in first if windows_path(entry[0]) in line), None)
            if own:
                if line.startswith('ok '):
                    if own[2]:
                        emit('DLL injection: ' + own[1] + ' is ready for client DLLs.')
                else:
                    emit('DLL injection: ' + own[1] + ' for client DLLs ' + ('is' if own[2] else 'are') +
                         ' unavailable (' + line.split(': ', 1)[-1] + ').')
                continue
            for path, name in names.items():
                line = line.replace(path, name)
            if line.startswith('ok '):
                emit('DLL injection: loaded ' + line[3:] + '.')
            elif line:
                emit('DLL injection: ' + line.removeprefix('fail ') + '.')
    threading.Thread(target=report, daemon=True).start()
    return process


def stop(process, timeout=2):
    """The game ended: the helper has nothing left to do."""
    if process is None or process.poll() is not None:
        return
    process.terminate()
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if process.poll() is None:
        process.kill()
