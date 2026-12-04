"""Check the translation layer before starting the x64 game runtime."""
import platform
import subprocess
import json
from launcher_paths import ROOT

ROSETTA_MESSAGE = ('Rosetta 2 is required to run Minecraft on this Apple-silicon Mac. '
                   'Open Terminal and run: softwareupdate --install-rosetta '
                   'Then follow Apple’s prompts and retry in Blockintosh.')


def require_game_macos(backend='d3dmetal'):
    if platform.system() != 'Darwin':
        return
    import launcher_intel
    if launcher_intel.active():
        return  # Intel Wine + DXVK has no GPTK/Mullion macOS minimum
    if backend in ('fex-vkd3d', 'fex-mullion'):
        import launcher_metalsharp
        launcher_metalsharp.require_supported()
        return
    release = json.loads((ROOT / 'release.json').read_text())
    minimum = release.get('minimumGameMacOSByBackend', {}).get(backend, release['minimumGameMacOS'])
    current = platform.mac_ver()[0]
    if not current or tuple(map(int, current.split('.'))) < tuple(map(int, minimum.split('.'))):
        renderer = {'d3dmetal-gptk3': 'GPTK 3', 'dxmt': 'Mullion', 'fex-vkd3d': 'VKD3D-Proton',
                    'fex-mullion': 'Mullion', 'intel-dxvk': 'DXVK',
                    'intel-vkd3d': 'VKD3D-Proton'}.get(backend, 'GPTK 4')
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
