"""Check the translation layer before starting the x64 game runtime."""
import platform
import subprocess
import json
from launcher_paths import ROOT

ROSETTA_MESSAGE = ('Rosetta 2 is required to run Minecraft on this Apple-silicon Mac. '
                   'Open Terminal and run: softwareupdate --install-rosetta '
                   'Then follow Apple’s prompts and retry in Blockintosh.')
TRANSLOCATED_MESSAGE = ('macOS is running Blockintosh from a temporary copy that can’t be changed, so Windows can’t '
                        'start. Move Blockintosh to Applications, then open it again.')


def require_installed_location(root=ROOT):
    # App Translocation: an app opened from where it was downloaded runs from a random read-only folder each time
    if '/AppTranslocation/' in str(root):
        raise RuntimeError(TRANSLOCATED_MESSAGE)


def minimum_game_macos(backend):
    """The oldest macOS a renderer plays on (release.json): 27 for GPTK 4 and for the FEX runtime's two."""
    release = json.loads((ROOT / 'release.json').read_text())
    return release.get('minimumGameMacOSByBackend', {}).get(backend, release['minimumGameMacOS'])


def game_macos_supported(backend):
    if platform.system() != 'Darwin':
        return True
    current = platform.mac_ver()[0]
    return bool(current) and tuple(map(int, current.split('.'))) >= tuple(map(int, minimum_game_macos(backend).split('.')))


def require_game_macos(backend='d3dmetal'):
    if platform.system() != 'Darwin':
        return
    minimum, supported = minimum_game_macos(backend), game_macos_supported(backend)
    if backend.startswith('fex-'):
        if not supported:
            raise RuntimeError(f'The FEX runtime requires macOS {minimum} or later. Select Rosetta in Settings → Runtime.')
        import launcher_metalsharp
        launcher_metalsharp.require_supported()
        return
    if not supported:
        renderer = {'d3dmetal-gptk3': 'GPTK 3', 'dxmt': 'Mullion',
                    'intel-dxvk': 'DXVK', 'intel-vkd3d': 'VKD3D-Proton'}.get(backend, 'GPTK 4')
        fallback = (' Select GPTK 3 (macOS 15.4+) or Mullion (macOS 15+) in Settings → Runtime.'
                    if backend == 'd3dmetal' else '')
        raise RuntimeError(f'Minecraft gameplay requires macOS {minimum} or later with the {renderer} renderer.' + fallback)


def require_rosetta():
    # An Intel Mac, or a Python process already running through Rosetta, can
    # execute x64 code. Native Apple-silicon Python needs an execution probe.
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        return
    try:
        result = subprocess.run(['/usr/bin/arch', '-x86_64', '/usr/bin/true'],
                                capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise RuntimeError('The Rosetta 2 check timed out. Retry the operation in Blockintosh.') from None
    except OSError as error:
        if error.errno == 86:
            raise RuntimeError(ROSETTA_MESSAGE) from None
        raise RuntimeError('Could not check Rosetta 2: ' + str(error)) from None
    if result.returncode:
        raise RuntimeError(ROSETTA_MESSAGE)


def require_loadable_runtime(wine, env=None):
    """Fail with the real reason when the selected Wine runner cannot load.

    A runner built against a newer SDK can import a symbol its declared
    deployment target does not guarantee. Wine then reports the last path it
    searched, which is usually an unrelated renderer directory, so probe the
    runner first and surface its own loader error instead.
    """
    try:
        result = subprocess.run([str(wine), '--version'], env=env, capture_output=True,
                                text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise RuntimeError('The selected Wine runtime did not respond. Retry in Blockintosh.') from None
    except OSError as error:
        raise RuntimeError(runtime_os_error(error)) from None
    if not result.returncode:
        return
    output = (result.stderr or result.stdout or '').strip()
    detail = next((line.strip() for line in output.splitlines()
                   if 'Symbol not found' in line or 'Library not loaded' in line), '')
    if 'Symbol not found' in detail:
        raise RuntimeError('This Blockintosh runtime needs a newer macOS than ' + platform.mac_ver()[0]
                           + '. Its Wine runner requires ' + detail.split(':', 1)[-1].strip()
                           + ', which this macOS version does not provide. Update macOS, or install a '
                             'Blockintosh build whose runtime supports this version.')
    summary = detail or (output.splitlines()[0] if output else 'no diagnostic output')
    raise RuntimeError('The selected Wine runtime could not start: ' + summary)


def runtime_os_error(error):
    return ROSETTA_MESSAGE if error.errno == 86 else 'Could not start the runtime: ' + str(error)
