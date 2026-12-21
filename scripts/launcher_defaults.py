"""Settings a new player starts with.

    macOS 15 to 27   Rosetta, Mullion
    macOS 28 and up  FEX, Mullion

On every Mac, both runtimes start on Mullion, with ray tracing and DLSS off and MetalFX upscaling at 1.5x; so does
GPTK, for a player who picks it. Measured from the app at Minecraft's main menu (an M6, 1080p), GPTK 4 with ray
tracing and DLSS on held 3.56 GB of Metal memory, with both off 2.3 GB, and Mullion with both off 1.2 GB: on an 8 GB
Mac that is the difference between fitting and paging. A player can still turn each on. DLSS, when turned on, renders
at Ultra Performance on M1 to M4 and at Performance on M5 and later. The Metal performance HUD starts off. The app
picks the runtime and the HUD (LauncherModel); everything else is a profile setting, read here.

They are defaults only: a setting the player saved always wins. And they are for new players: a profile follows them
while its launch settings carry AUTOMATIC, which launcher_graphics.save_settings writes into a profile's first
settings file. A profile whose settings file is older than this keeps the defaults it had, and so does a profile that
had been played before this launcher first ran without ever saving a setting (keep_existing_defaults).
"""
from functools import lru_cache
import json
from pathlib import Path
import platform
import re
import subprocess

from launcher_paths import INTEL

AUTOMATIC = 'automaticDefaults'
# a chip argument left out: this Mac's (None is a chip that is not M-series)
THIS_MAC = object()
FEX_FIRST_MACOS = 28
GPTK4_MACOS = 27
# DLSS at Performance from this generation of Apple silicon; Ultra Performance below it
PERFORMANCE_GENERATION = 5
# MetalFX spatial upscaling every renderer starts with
METALFX_SCALE = '1.5'
# In the data folder once keep_existing_defaults has run; Reset launcher keeps it (launcher_profile_lifecycle)
SETTLED = 'automatic-defaults-settled.json'


@lru_cache(maxsize=None)
def brand():
    try:
        return subprocess.run(['/usr/sbin/sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def generation(name=None):
    """The M-series generation ("Apple M4 Pro" is 4), or None for a chip that isn't one."""
    match = re.match(r'Apple M(\d+)\b', brand() if name is None else name)
    return int(match.group(1)) if match else None


def macos():
    major = platform.mac_ver()[0].split('.')[0]
    return int(major) if major.isdigit() else 0


def automatic(settings, exists=True):
    """Whether a profile follows these defaults: one with no settings file yet, or one marked when its file was made."""
    return not INTEL and (not exists or settings.get(AUTOMATIC) is True)


def dlss_quality(chip=THIS_MAC):
    chip = generation() if chip is THIS_MAC else chip
    return 'performance' if chip is not None and chip >= PERFORMANCE_GENERATION else 'ultra_performance'


def fex_first(version=None):
    return (macos() if version is None else version) >= FEX_FIRST_MACOS


def recommended(chip=THIS_MAC, version=None):
    """Every automatic default for a Mac, by profile setting; 'engine' and 'metalHUD' are the app's own."""
    version = macos() if version is None else version
    quality = dlss_quality(chip)
    return {'engine': 'metalsharp-fex' if fex_first(version) else 'mcsoda-x64', 'metalHUD': False,
            'graphicsBackend': 'dxmt', 'fexGraphicsBackend': 'fex-mullion',
            'mullionRayTracing': False, 'mullionDLSS': False, 'mullionDLSSQuality': quality,
            'mullionMetalFXScale': METALFX_SCALE,
            'fexRayTracing': False, 'fexDLSS': False, 'fexDLSSQuality': quality, 'fexMetalFXScale': METALFX_SCALE,
            'gptk3RayTracing': False, 'gptk4RayTracing': False, 'gptkDLSS': False, 'gptkDLSSQuality': quality,
            'gptkMetalFXScale': METALFX_SCALE}


def value(identifier, key, legacy):
    """A profile's setting: the player's own, else this Mac's automatic default for a profile that follows them, else
    the default it always had."""
    import launcher_graphics as graphics
    settings = graphics.read_settings(identifier)
    if key in settings:
        return settings[key]
    if automatic(settings, graphics.settings_path(identifier).exists()):
        return recommended().get(key, legacy)
    return legacy


def keep_existing_defaults(data):
    """Once per data folder: every profile that has been played (it has a Wine prefix) but has no settings file keeps
    the defaults it always had. Build 85 gave the automatic ones to any profile without a settings file, so players
    who had never changed a setting found ray tracing and DLSS on after updating (DLSS's NVIDIA identity on Rosetta,
    Mullion with both on FEX), with the heat that comes with them. A profile that has not been played yet, and every
    profile made from now on, follows the automatic defaults as before. Returns the profiles it settled."""
    data = Path(data)
    marker = data / SETTLED
    if marker.exists() or not data.is_dir():
        return []
    import launcher_profiles as profiles
    folders = [data / 'default'] + sorted(path.parent for path in (data / 'profiles').glob('*/profile.json'))
    settled = []
    for folder in folders:
        path = folder / 'launch-settings.json'
        if folder.is_symlink() or path.exists() or path.is_symlink():
            continue
        if any((folder / 'prefixes').glob('*/system.reg')):
            profiles.atomic_json(path, {AUTOMATIC: False})
            settled.append(folder.name)
    profiles.atomic_json(marker, {'settledProfiles': settled})
    return settled


def settle_on_start(data):
    """keep_existing_defaults for the player's own data, as launcher_transition.check: a development checkout's data
    belongs to its developer, and tests run without it."""
    from launcher_paths import USER_STORAGE
    return keep_existing_defaults(data) if USER_STORAGE else []
