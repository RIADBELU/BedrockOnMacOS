"""Intel Mac runtime: upstream Wine 11.20 with DXVK for MoltenVK (aaf2tbz/blockintosh-wine, intel-x86_64).

On an Intel Mac the Apple-silicon runtimes (Blockintosh Wine, GPTK/D3DMetal, Mullion, FEX) cannot run. When an
Intel Wine build is installed, Play uses it with Wine's builtin Direct3D, which that build replaces with DXVK, and
Minecraft's Direct3D 11 renderer (Direct3D 12 is disabled; DXVK translates 9-11 only).

The build is found at $BOM_INTEL_WINE (the wine executable) or ~/wine-build/out/bin/wine.
"""
import os
from pathlib import Path
import platform
import subprocess

GRAPHICS = 'builtin'
DEFAULT_WINE = Path.home() / 'wine-build/out/bin/wine'


def wine():
    return Path(os.environ.get('BOM_INTEL_WINE', DEFAULT_WINE)).expanduser()


def native_intel():
    """True on an Intel Mac; False on Apple silicon, including Python running under Rosetta."""
    if platform.system() != 'Darwin' or platform.machine() != 'x86_64':
        return False
    try:
        translated = subprocess.run(['/usr/sbin/sysctl', '-in', 'sysctl.proc_translated'],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        translated = ''
    return translated != '1'


def active():
    return native_intel() and os.access(wine(), os.X_OK)


def launch_arguments():
    """launch-experiment.py runtime arguments, replacing --engine and --graphics."""
    return ['--wine', str(wine()), '--graphics', GRAPHICS, '--disable-d3d12']
