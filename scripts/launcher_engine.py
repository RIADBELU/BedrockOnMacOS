"""Finish a Wine runner transition before applying retained profile settings."""
import hashlib
import json
from pathlib import Path
import subprocess

import launcher_profiles as profiles
import launcher_setup
from launcher_wine_paths import profile_prefix, wine_prefix

MARKER = '.blockintosh-engine.json'
# Present while wineboot runs: left behind, an earlier setup was stopped partway (a timeout, a quit, a crash).
PENDING = '.blockintosh-boot-pending'
CORE_LIBRARIES = launcher_setup.CORE_LIBRARIES
# "wine: could not load kernel32.dll, status c0000135": STATUS_DLL_NOT_FOUND, which a shell sees as 53
DLL_NOT_FOUND = 0xC0000135 & 0xFF
FIRST_BOOT_TIMEOUT, UPDATE_TIMEOUT = 300, 90


def runtime_wine(engine):
    from launcher_paths import engine_root
    return engine_root(engine) / 'bin/wine'


def core_digest(wine):
    # Paths can change through app relocation; the actual core identifies the runner.
    wine = Path(wine)
    core = wine.parent.parent / 'lib/wine/x86_64-unix/ntdll.so'
    if not core.is_file():
        core = next((wine.parent.parent / 'lib/wine').glob('*-unix/ntdll.so'))
    return hashlib.sha256(core.read_bytes()).hexdigest()


def read_marker(prefix):
    marker = Path(prefix) / MARKER
    if marker.is_symlink():
        raise RuntimeError('The profile runtime marker must not be a symbolic link.')
    try:
        return json.loads(marker.read_text()) if marker.is_file() else {}
    except ValueError:
        return {}


def prefix_problem(prefix):
    """Why Wine cannot start in a prefix it has set up before, in a few words, or None.

    Only damage Wine does not repair itself: a new prefix (no system.reg yet) is wineboot's to create.
    """
    prefix = Path(prefix)
    if (prefix / PENDING).exists():
        return 'an earlier Windows setup did not finish'
    if not (prefix / 'system.reg').is_file():
        return None
    # Wine finds C:\windows through dosdevices/c:; a prefix that has dosdevices but no working c: is never set up again
    drive = prefix / 'dosdevices/c:'
    if (prefix / 'dosdevices').is_dir() and not (drive.is_dir() and drive.resolve() == (prefix / 'drive_c').resolve()):
        return 'drive C: does not lead to drive_c'
    system = prefix / 'drive_c/windows/system32'
    for name in CORE_LIBRARIES:
        library = system / name
        if not library.exists() and not library.is_symlink():
            continue  # Wine loads its own copy
        try:
            with library.open('rb') as stream:
                header = stream.read(2)
        except OSError:
            header = b''
        if header != b'MZ':
            return name + ' is damaged'
    return None


def needs_setup(wine, prefix):
    """Whether the next start of this prefix updates or repairs it (prepare's wineboot, or a rebuild).

    The service runs that setup on its own before Play adds Xbox credentials to the prefix: a rebuild would remove them.
    """
    prefix = Path(prefix)
    if prefix_problem(prefix):
        return True
    recorded = read_marker(prefix).get('coreSHA256')
    if not recorded:
        return False  # set up before this marker existed: the launch's own update, as before
    try:
        return recorded != core_digest(wine)
    except (OSError, StopIteration):
        return False  # an incomplete runtime: the launch itself says what is missing


def stop(wine, env):
    server = Path(wine).parent / 'wineserver'
    for flag in ('-k', '-w'):
        result = subprocess.run([str(server), flag], env=env, capture_output=True, timeout=25)
        if result.returncode and not (flag == '-k' and result.returncode == 1):
            raise RuntimeError('The selected Wine session could not stop for its runtime update.')


def owner(prefix):
    """The profile whose prefix this is, or None (a development prefix)."""
    prefix = Path(prefix).resolve()
    return next((record['id'] for record in profiles.profiles()
                 if any(Path(path).resolve() == prefix for path in record['prefixes'].values())), None)


def managed(prefix):
    return profile_prefix(prefix).absolute().is_relative_to(profiles.DATA)


def clear(wine, prefix, env, *, backup=True):
    """Remove a prefix's Windows files, keeping its worlds, add-ons and skins; the next wineboot builds it again.

    Sign-ins are kept: Store and Xbox credentials live in the Keychain and the launcher's data, not in the prefix.
    Returns False for a prefix outside the launcher's data (development prefixes are never removed).
    """
    import launcher_content as content
    import launcher_profile_lifecycle as lifecycle
    if not managed(prefix):
        return False
    real = profile_prefix(prefix)
    if not real.is_dir():
        return True  # nothing set up yet
    stop(wine, dict(env, WINEPREFIX=str(wine_prefix(real))))
    identifier = owner(real)
    if identifier:
        # enhancements an older Blockintosh kept inside the prefix move to the profile's own folder first
        import launcher_enhancements
        launcher_enhancements.store(real)
    if backup and identifier and content.content_roots(real, include_migrated=True):
        print('Minecraft data backup:', lifecycle.repair_backup(identifier), flush=True)
    return lifecycle.scrub_prefix(real)


def boot(wine, prefix, env, stage='Wine prefix initialization (wineboot -u)'):
    prefix = Path(prefix)
    timeout = UPDATE_TIMEOUT if (prefix / 'system.reg').is_file() else FIRST_BOOT_TIMEOUT
    (prefix / PENDING).write_text('')
    launcher_setup.run([str(wine), 'wineboot', '-u'], env=env, stage=stage, timeout=timeout)


def rebuild(wine, prefix, env, reason):
    if not managed(prefix):
        return False
    print('Rebuilding this profile\'s Windows environment (' + reason + '). Worlds, add-ons, skins and '
          'sign-ins are kept.', flush=True)
    if not clear(wine, prefix, env):
        return False
    Path(prefix).mkdir(parents=True, exist_ok=True, mode=0o700)
    boot(wine, prefix, env, stage='Wine prefix rebuild (wineboot -u)')
    print(json.dumps({'type': 'self-heal', 'what': 'wine-prefix-rebuilt'}), flush=True)
    return True


def prepare(wine, prefix, env):
    wine, prefix = Path(wine), Path(prefix)
    # Flush a previous runner before reading or importing its registry.
    digest = core_digest(wine)
    marker = prefix / MARKER
    previous = read_marker(prefix)
    sync_mode = 'msync' if env.get('WINEMSYNC') == '1' else 'server'
    core_changed = previous.get('coreSHA256') != digest
    problem = prefix_problem(prefix)
    if not core_changed and previous.get('synchronization') == sync_mode and not problem:
        return False

    prefix.mkdir(parents=True, exist_ok=True, mode=0o700)
    stop(wine, env)
    # wineboot may reset shell-folder defaults during an engine upgrade. Run
    # it first; launcher_user_paths then restores this profile's actual AppData.
    # The rest of this profile's Windows setup (registry, user folders, GameInput, the GDK and WinRT modules) is
    # checked and applied on every launch after this, so a rebuilt prefix is complete again by the time the game starts.
    if problem and rebuild(wine, prefix, env, problem):
        stop(wine, env)
    elif core_changed:
        try:
            boot(wine, prefix, env)
        except subprocess.CalledProcessError as error:
            # A prefix a stopped setup left half-updated fails like this on every launch. A runtime missing files
            # fails the same way, and only downloading Blockintosh again helps that.
            if error.returncode != DLL_NOT_FOUND or launcher_setup.missing_runtime_files(wine):
                raise
            if not rebuild(wine, prefix, env, 'Windows could not start in it'):
                raise
        stop(wine, env)
    profiles.atomic_json(marker, {'coreSHA256': digest, 'synchronization': sync_mode})
    (prefix / PENDING).unlink(missing_ok=True)
    return True
