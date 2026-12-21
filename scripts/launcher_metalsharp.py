"""Pinned Blockintosh Wine runtimes and their matching game hosts."""
import platform
import hashlib
import json
from pathlib import Path

from launcher_paths import DATA, PACKAGED, RUNTIME_ROOT, ROOT

ENGINE = 'metalsharp-fex'
VERSION = '9.0'
# Blockintosh Wine 8.0 to 9.0 ship 7.0's Intel app unchanged, so Blockintosh Intel stays on the 7.0 release.
INTEL_VERSION = '7.0'
INTEGRATION = 'blockintosh-wine-' + VERSION
RUNTIME_NAME = 'blockintosh-wine-' + VERSION
DEVELOPMENT_RUNTIME_NAME = 'blockintosh-wine-' + VERSION + '-arm64'
ARCHIVE = 'Blockintosh-Wine-' + VERSION + '-arm64.zip'
SHA256 = '8b35bcc0a5f14bff41dce598650b3e2c7c424a8452ce4a8d3ffff9db276acb77'
URL = 'https://github.com/aaf2tbz/blockintosh-wine/releases/download/v' + VERSION + '/' + ARCHIVE


def installed_root(architecture='arm64'):
    base = DATA / 'runtimes' if PACKAGED else RUNTIME_ROOT / 'engines'
    if PACKAGED:
        # Like Rosetta, use the read-only runtime paired with this app's hosts.
        return RUNTIME_ROOT / (RUNTIME_NAME if architecture == 'arm64' else 'wine')
    return base / ('blockintosh-wine-' + (INTEL_VERSION if architecture == 'intel' else VERSION) + '-' + architecture)


def require_supported():
    if platform.system() == 'Darwin':
        if platform.machine().lower() not in ('arm64', 'aarch64'):
            raise RuntimeError('Blockintosh Wine requires native Apple silicon execution.')
        version = platform.mac_ver()[0]
        if not version or int(version.split('.')[0]) < 15:
            raise RuntimeError('Blockintosh Wine requires macOS 15 or later.')
    root = installed_root()
    for relative in ('bin/wine', 'bin/wineserver', 'lib/wine/aarch64-unix/wine', 'lib/wine/aarch64-unix/ntdll.so',
                     'lib/wine/aarch64-windows/libarm64ecfex.dll'):
        if not (root / relative).is_file():
            raise RuntimeError('Blockintosh Wine ' + VERSION + ' is incomplete. Install it again (scripts/install-metalsharp.py). Missing: ' + relative)
    require_integration(root)


# sources.lock.json keys of each lane: Apple silicon's FEX (arm64), Rosetta's (x86_64), and Intel Macs' (intel)
LOCK_SUFFIX = {'arm64': '', 'x86_64': '_x86_64', 'intel': '_intel'}


def require_integration(root, architecture='arm64'):
    root = Path(root)
    try:
        record = json.loads((root / '.blockintosh-runtime.json').read_text())
        lock = json.loads((ROOT / 'sources.lock.json').read_text())
        expected = lock['metalsharp_blockintosh' + LOCK_SUFFIX[architecture]]
        receipt = json.loads((root / '.blockintosh-install.json').read_text())
        pin = lock['blockintosh_wine_release' + LOCK_SUFFIX[architecture]]
        # Blockintosh Wine Intel is upstream Wine with DXVK and VKD3D-Proton, not MetalSharp Wine: its record names
        # the Wine release, and the lock pins its core, driver and graphics files.
        fields = (('integration', 'blockintoshWine', 'wineVersion', 'architecture') if architecture == 'intel' else
                  ('integration', 'metalsharpVersion', 'wineCommit', 'architecture'))
        if (receipt['archiveSHA256'] != pin['sha256'] or
                receipt['recordSHA256'] != hashlib.sha256((root / '.blockintosh-runtime.json').read_bytes()).hexdigest() or
                receipt['recordSHA256'] != expected['recordSHA256'] or
                any(record.get(k) != expected[k] for k in fields)):
            raise ValueError('release mismatch')
        if architecture == 'intel':
            hashes = expected['fileSHA256']
        else:
            unix = 'lib/wine/' + ('aarch64' if architecture == 'arm64' else 'x86_64') + '-unix/'
            hashes = {**record['graphicsSHA256'], unix + 'ntdll.so': record['coreSHA256'],
                      unix + 'winemac.so': record['driverSHA256']}
        for relative, digest in hashes.items():
            path = root / relative
            if Path(relative).is_absolute() or '..' in Path(relative).parts or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('runtime mismatch')
    except (OSError, KeyError, ValueError, TypeError):
        raise RuntimeError('Blockintosh Wine ' + VERSION + ' is missing or changed. Install it again (scripts/install-metalsharp.py).') from None


def graphics_for(engine, backend):
    # FEX uses its matched ARM64 stack. Rosetta retains the profile’s renderer,
    # including D3DMetal/D3D12 and its matched Mullion (DirectX 12).
    if engine == ENGINE:
        return backend if backend.startswith('fex-') else 'fex-vkd3d'
    if backend.startswith('fex-'):
        raise RuntimeError('The selected ARM64 graphics stack requires Blockintosh Wine (FEX).')
    return backend
