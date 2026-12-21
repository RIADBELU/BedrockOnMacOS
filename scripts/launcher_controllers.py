"""Controllers in Blockintosh's Wine sessions: Wine's SDL bus, how SDL finds pads, and the mappings it reads.

Every Windows game (Bedrock, Windows 10 Edition, Dungeons, Dungeons II and Legends) gets the same setup; see
docs/controllers.md.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess

from launcher_paths import DATA, ROOT
from launcher_wine_paths import wine_prefix
from prefix_setup import configure_registry


WINEBUS = r'System\CurrentControlSet\Services\WineBus'
PENDING_RESTART = '.blockintosh-controllers-pending'
# Match Wine's is_dualshock4_gamepad / is_dualsense_gamepad device lists.
SONY_PRODUCTS = ('05c4', '09cc', '0ba0', '0ce6', '0df2')
# Nintendo's pads that SDL 2's Switch driver reads: Joy-Con (L) and (R), the Switch Pro Controller, the charging grip
# and the Switch Online SNES, N64 and Genesis controllers. (Switch 2 pads need SDL 3, which the runtime doesn't have.)
NINTENDO_PRODUCTS = ('2006', '2007', '2009', '200e', '2017', '2019', '201e')
SDL_LIBRARY = 'libSDL2-2.0.0.dylib'
DYLD_DEFAULT_FALLBACK = [str(Path.home() / 'lib'), '/usr/local/lib', '/usr/lib']
# The community SDL_GameControllerDB (zlib), pinned in sources.lock.json: mappings for pads SDL's built-in list lacks.
MAPPINGS = ROOT / 'assets/controllers/gamecontrollerdb.txt'
# A player's own mappings, in the same format; they win over the bundled ones.
PLAYER_MAPPINGS = DATA / 'controllers/gamecontrollerdb.txt'
MAPPING_LINE = re.compile(r'^[0-9a-fA-F]{32},[^\n]*$')
PLATFORM = 'platform:Mac OS X'
# OpenJoystickDriver's command-line tool (Settings > Advanced > Install Command-Line Tool links it here).
OJD = ('/usr/local/bin/ojd', '/opt/homebrew/bin/ojd')


def environment(env, wine=None):
    # Set before wineboot or any helper starts the shared WineBus service.
    # SDL handles USB/Bluetooth report differences and the physical button layout.
    env['SDL_JOYSTICK_HIDAPI_PS4'] = '1'
    env['SDL_JOYSTICK_HIDAPI_PS5'] = '1'
    # Nintendo's pads through SDL's Switch driver too: the Pro Controller, Joy-Con (a left and right pair played as one
    # pad) and the Switch Online controllers.
    env['SDL_JOYSTICK_HIDAPI_SWITCH'] = '1'
    env['SDL_JOYSTICK_HIDAPI_JOY_CONS'] = '1'
    env.setdefault('SDL_JOYSTICK_HIDAPI_COMBINE_JOY_CONS', '1')
    env['SDL_JOYSTICK_HIDAPI_NINTENDO_CLASSIC'] = '1'
    # Xbox layout by position, not by label. SDL 2 maps a Nintendo pad by the letters printed on it, so Nintendo's A
    # (on the right) becomes Xbox's A (at the bottom) and B, X and Y move with it; the games only speak Xbox, so every
    # face button did the job of the one beside it. By position, the bottom button is A on every pad, as the games'
    # prompts show it. SDL_GAMECONTROLLER_USE_BUTTON_LABELS=1 in Blockintosh's environment keeps the letters.
    env.setdefault('SDL_GAMECONTROLLER_USE_BUTTON_LABELS', '0')
    # SDL 2.32's IOKit driver drops every pad Apple's GameController framework says it supports, leaving it to SDL's
    # GameController (MFi) driver, and GameController can claim a pad without ever producing it: SDL then lists no
    # controller at all (libsdl-org/SDL#16473, not fixed in SDL 2). In Wine that path can't deliver input anyway:
    # WineBus runs SDL in its own service process, which is never the front app. So IOKit reads every HID pad, with
    # SDL's HIDAPI drivers still taking Xbox, PlayStation, Switch and the other pads they know first. An explicit
    # SDL_JOYSTICK_MFI=1 keeps the GameController path, and background events let it deliver input when it's on.
    env.setdefault('SDL_JOYSTICK_MFI', '0')
    env.setdefault('SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS', '1')
    mappings(env)
    if wine is not None:
        sdl_search_path(env, wine)


def _ojd_mappings():
    """The SDL mapping lines of OpenJoystickDriver's virtual pads, when its command-line tool is installed.

    `ojd virtual export-mapping` prints one line per virtual pad. Its Xbox, DualShock 4 and DualSense pads already work
    through SDL's own drivers; this covers its generic HID pad, which SDL knows only through a mapping."""
    tool = next((path for path in (shutil.which('ojd'), *OJD) if path and os.access(path, os.X_OK)), None)
    if not tool:
        return []
    try:
        result = subprocess.run([tool, 'virtual', 'export-mapping'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode:
        return []
    return _for_macos(line.strip() for line in result.stdout.splitlines() if MAPPING_LINE.match(line.strip()))


def _for_macos(lines):
    """SDL 2 loads a mapping-file line only when its platform field names this platform: keep the macOS lines and
    those that name none, which are given macOS's."""
    kept = []
    for line in lines:
        if 'platform:' not in line:
            line = line.rstrip(',') + ',' + PLATFORM + ','
        if PLATFORM + ',' in line:
            kept.append(line)
    return kept


def _read_mappings(path):
    try:
        return _for_macos(line.strip() for line in Path(path).read_text(errors='replace').splitlines()
                          if MAPPING_LINE.match(line.strip()))
    except OSError:
        return []


def mappings(env):
    """Point SDL at one mapping file: the bundled database, then OpenJoystickDriver's virtual pads, then the player's
    own file. SDL keeps the last mapping it reads for a controller, so a later source wins, and SDL_GAMECONTROLLERCONFIG
    (read after the file) wins over all of them. A file the player chose with SDL_GAMECONTROLLERCONFIG_FILE is kept."""
    if env.get('SDL_GAMECONTROLLERCONFIG_FILE'):
        return None
    lines = []
    for source, found in (('bundled', _read_mappings(MAPPINGS)), ('OpenJoystickDriver', _ojd_mappings()),
                          ('player', _read_mappings(PLAYER_MAPPINGS))):
        if found:
            lines += ['# ' + source] + found
    if not lines:
        return None
    text = '\n'.join(lines) + '\n'
    target = DATA / 'controller-sdl/gamecontrollerdb.txt'
    try:
        if not target.is_file() or target.read_text(errors='replace') != text:
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name('.' + target.name + '.' + str(os.getpid()))
            staged.write_text(text)
            os.replace(staged, target)
    except OSError:
        return None   # SDL keeps its built-in mappings
    env['SDL_GAMECONTROLLERCONFIG_FILE'] = str(target)
    return target


def _sdl_library(wine):
    return Path(wine).resolve().parent.parent / 'lib' / SDL_LIBRARY


def sdl_search_path(env, wine):
    """Let WineBus find the engine's own SDL2.

    winebus.so loads SDL by its bare name (dlopen of libSDL2-2.0.0.dylib), which macOS resolves only through
    winebus.so's LC_RPATHs and the dyld search paths. Blockintosh Wine 6.0's x86_64 winebus.so searches only its own
    folder (lib/wine/x86_64-unix), not lib/ where the engine keeps SDL, so its SDL bus never starts and, with raw Sony
    HID turned off below, no controller reaches the game. A launcher-owned folder holding only a link to the engine's
    SDL goes first on DYLD_FALLBACK_LIBRARY_PATH (Wine's binaries are entitled to read it), so no other library the
    engine loads by bare name (FreeType, Vulkan, GnuTLS) is found anywhere new. The arm64 engine already finds SDL
    through its rpath; the link is the same file, so both runtimes behave alike.
    """
    library = _sdl_library(wine)
    if not library.is_file():
        return None
    folder = DATA / 'controller-sdl' / hashlib.sha256(str(library).encode()).hexdigest()[:16]
    link = folder / SDL_LIBRARY
    if not (link.is_symlink() and os.readlink(link) == str(library)):
        folder.mkdir(parents=True, exist_ok=True)
        staged = folder / ('.' + SDL_LIBRARY + '.' + str(os.getpid()))
        staged.unlink(missing_ok=True)
        staged.symlink_to(library)
        os.replace(staged, link)
    current = [part for part in env.get('DYLD_FALLBACK_LIBRARY_PATH', '').split(':') if part and part != str(folder)]
    # dyld's own defaults apply only while the variable is unset, so keep them once it is.
    env['DYLD_FALLBACK_LIBRARY_PATH'] = ':'.join([str(folder)] + (current or DYLD_DEFAULT_FALLBACK))
    return folder


def apply(wine, prefix, env):
    prefix = wine_prefix(prefix)
    pending = prefix / PENDING_RESTART
    entries = {WINEBUS: {'Enable SDL': 1, 'Map Controllers': 1}}
    # Wine otherwise prefers raw Sony HID reports over its mapped SDL device. Turn raw HID off for these pads only
    # when SDL can provide the mapped one; without the engine's SDL, or with SDL's HIDAPI drivers off, keep Wine's
    # raw-HID fallback so the pad still reaches the game. Other HID devices keep their defaults.
    sdl = env.get('SDL_JOYSTICK_HIDAPI', '1') != '0' and _sdl_library(wine).is_file()
    for product in SONY_PRODUCTS:
        entries[WINEBUS + r'\Devices\054c/' + product] = {'Hidraw': 0 if sdl else 1}
    # Nintendo's pads only ever as SDL's mapped Xbox pad: their raw HID reports mean nothing to the games
    if sdl:
        for product in NINTENDO_PRODUCTS:
            entries[WINEBUS + r'\Devices\057e/' + product] = {'Hidraw': 0}
    changed = configure_registry(wine, prefix, env, entries)
    if changed:
        pending.touch()
    if changed or pending.is_file():
        # WineBus caches its device policy at service startup. Flush the import and restart only this profile,
        # including when upgrading an old prefix. The marker stays until the restart succeeds, so a failed one is
        # retried on the next launch even though the registry already matches by then.
        server = Path(wine).parent / 'wineserver'
        for flag in ('-k', '-w'):
            try:
                result = subprocess.run([str(server), flag], env=env, capture_output=True, timeout=25)
            except subprocess.TimeoutExpired as error:
                raise RuntimeError('The selected Wine session could not restart for its controller settings.') from error
            if result.returncode and not (flag == '-k' and result.returncode == 1):
                raise RuntimeError('The selected Wine session could not restart for its controller settings.')
        pending.unlink(missing_ok=True)
    if sdl:
        print('Controllers: SDL maps pads to Xbox controls' +
              (', with ' + Path(env['SDL_GAMECONTROLLERCONFIG_FILE']).name if env.get('SDL_GAMECONTROLLERCONFIG_FILE') else '') +
              '; DualShock 4, DualSense and Nintendo pads through SDL, '
              + ('by button position (Xbox layout).' if env.get('SDL_GAMECONTROLLER_USE_BUTTON_LABELS', '0') == '0'
                 else 'by button label.'), flush=True)
    else:
        print('Controllers: SDL mapping unavailable; Sony pads keep raw HID.', flush=True)
    return changed
