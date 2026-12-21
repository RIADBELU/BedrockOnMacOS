"""Caches the player can see and clear in Settings → App & storage.

Each kind is a fixed set of Blockintosh's own folders and files under one known root. Nothing outside those roots is
removed, symbolic links are never followed, and the service clears only under its operation lock while no game runs
(launcher_service.py). Worlds, settings, sign-ins and installed builds are never part of any kind.
"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

from launcher_paths import ARTIFACTS, DATA

KINDS = ('shaders', 'downloads', 'launcher', 'logs', 'treatment-backups')
# The games' executables, as the renderers name their per-game cache folders: Bedrock (and the Windows 10 Edition's
# two names), Dungeons in each of its layouts, and Legends
GAME_EXECUTABLES = ('Minecraft.Windows.exe', 'Minecraft.Win10.DX11.exe', 'MinecraftLegends.Windows.exe',
                    'Dungeons.exe', 'Dungeons-Win64-Shipping.exe', 'Dungeons-WinGDK-Shipping.exe')
# Folders in the user cache folder that GPTK's D3DMetal and Mullion keep per executable
RENDERER_CACHES = ('d3dm', 'mullion')
# The game host apps (scripts/build-game-host.py), whose Metal caches macOS keeps under their bundle identifiers;
# Bedrock's have a suffix per build and lane. The launcher's own (dev.bedrockonmacos.launcher) isn't a game's.
GAME_HOSTS = ('dev.bedrockonmacos.minecraft', 'dev.bedrockonmacos.dungeons', 'dev.bedrockonmacos.dungeons2',
              'dev.bedrockonmacos.legends')
HOST_CACHES = ('com.apple.metal', 'com.apple.gpuarchiver', 'com.apple.metalfe')
# Treatment-cache backups kept for each profile and edition after a new one (launcher_treatment_cache.clear)
KEEP_TREATMENT_BACKUPS = 3


def user_cache_directory():
    """macOS's per-user cache folder (getconf DARWIN_USER_CACHE_DIR), where Metal and the renderers cache shaders."""
    try:
        result = subprocess.run(['/usr/bin/getconf', 'DARWIN_USER_CACHE_DIR'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return Path(value).resolve() if result.returncode == 0 and value.startswith('/') else None


def roots(cache=None, data=None, artifacts=None):
    return {'cache': Path(cache).resolve() if cache else user_cache_directory(),
            'data': Path(data or DATA).resolve(), 'artifacts': Path(artifacts or ARTIFACTS).resolve()}


def _contained(path, root):
    """path, with its folder resolved but not itself (it may be a link), when it is strictly inside root."""
    root = Path(root).resolve()
    path = Path(path)
    candidate = path.parent.resolve() / path.name
    if candidate == root or not candidate.is_relative_to(root) or path.name in ('', '.', '..'):
        raise RuntimeError('Refusing to clear a path outside Blockintosh’s caches: ' + str(path))
    return candidate


def _children(folder, match):
    try:
        return sorted(entry for entry in Path(folder).iterdir() if match(entry.name))
    except OSError:
        return []


def _exists(path):
    return os.path.lexists(path)


def treatment_backups(data):
    """Finished treatment-cache backups (manifest state backed-up), newest first per profile and edition. A backup
    still marked as moving is a recovery map and stays."""
    groups = {}
    root = Path(data) / 'backups/treatment-cache'
    for profile in _children(root, lambda name: not name.startswith('.')):
        for edition in _children(profile, lambda name: not name.startswith('.')):
            for backup in _children(edition, lambda name: not name.startswith('.')):
                if backup.is_symlink() or not backup.is_dir():
                    continue
                try:
                    manifest = json.loads((backup / 'manifest.json').read_text())
                except (OSError, ValueError):
                    continue
                if isinstance(manifest, dict) and manifest.get('state') == 'backed-up':
                    groups.setdefault((profile.name, edition.name), []).append(backup)
    # the folder names start with a UTC timestamp
    return {key: sorted(found, key=lambda path: path.name, reverse=True) for key, found in groups.items()}


def _logs(data):
    """Launch logs by session (.log, .events.jsonl, .lock), newest first."""
    folder = Path(data) / 'logs/launches'
    sessions = [path for path in _children(folder, lambda name: name.endswith('.log')) if not path.is_symlink()]
    return sorted(sessions, key=lambda path: path.lstat().st_mtime, reverse=True)


def entries(kind, places):
    """(root, path) for everything clearing kind removes now. Logs keep the newest session."""
    if kind not in KINDS:
        raise ValueError('Unknown cache kind.')
    cache, data, artifacts = places['cache'], places['data'], places['artifacts']
    found = []
    if kind == 'shaders' and cache is not None:
        for renderer in RENDERER_CACHES:
            for executable in GAME_EXECUTABLES:
                found.append((cache, cache / renderer / executable))
        for host in _children(cache, lambda name: any(name == host or name.startswith(host + '.') for host in GAME_HOSTS)):
            if not host.is_symlink():
                found += [(cache, host / name) for name in HOST_CACHES]
    elif kind == 'downloads':
        # staging folders a download left when it was interrupted (finished ones are renamed or removed)
        for edition in _children(artifacts / 'games', lambda name: not name.startswith('.')):
            if not edition.is_symlink():
                found += [(artifacts, path) for path in _children(edition, lambda name: name.startswith('.download-'))]
        found += [(data, path) for path in _children(data / 'runtimes', lambda name: name.startswith('.gptk-3-download-'))]
    elif kind == 'launcher':
        found += [(artifacts, artifacts / 'launcher/news'), (artifacts, artifacts / 'launcher/catalogue.json')]
    elif kind == 'logs':
        for log in _logs(data)[1:]:
            found += [(data, log), (data, log.with_suffix('.events.jsonl'))]
    elif kind == 'treatment-backups':
        for backups in treatment_backups(data).values():
            found += [(data, backup) for backup in backups]
    return [(root, path) for root, path in found if _exists(path)]


def size(path):
    """The space path takes on disk, its links not followed."""
    try:
        info = os.lstat(path)
    except OSError:
        return 0
    if not stat.S_ISDIR(info.st_mode):
        return info.st_blocks * 512
    total = info.st_blocks * 512
    for folder, directories, files in os.walk(path):
        for name in directories + files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_blocks * 512
            except OSError:
                pass
    return total


def status(places=None):
    places = places or roots()
    kinds = []
    for kind in KINDS:
        found = entries(kind, places)
        kinds.append({'kind': kind, 'bytes': sum(size(path) for _, path in found),
                      'items': len({path for _, path in found if not str(path).endswith('.events.jsonl')})})
    return {'kinds': kinds}


def _remove(path, root):
    path = _contained(path, root)
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)


def _remove_log(log, root):
    """A launch log's session, unless its capture still holds it (launcher_log_capture.prune_logs does the same)."""
    log = _contained(log, root)
    lock = log.with_suffix('.lock')
    try:
        with lock.open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            log.unlink(missing_ok=True)
            log.with_suffix('.events.jsonl').unlink(missing_ok=True)
            lock.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def clear(kind, places=None, emit=print):
    """Remove kind's caches. The caller holds the operation lock and has checked no game runs."""
    places = places or roots()
    found = entries(kind, places)
    freed, removed = 0, 0
    for root, path in found:
        if kind == 'logs' and path.suffix == '.jsonl':
            continue
        amount = size(path) + (size(path.with_suffix('.events.jsonl')) if kind == 'logs' else 0)
        if kind == 'logs':
            if not _remove_log(path, root):
                continue
        else:
            _remove(path, root)
        freed += amount
        removed += 1
    emit('Cleared ' + kind + ': ' + str(removed) + ' item' + ('' if removed == 1 else 's') + ', '
         + format_size(freed) + ' freed.')
    return {'kind': kind, 'bytes': freed, 'items': removed}


def keep_newest_treatment_backups(data, profile, edition, keep=KEEP_TREATMENT_BACKUPS):
    """After a new backup: only the newest few of that profile and edition stay."""
    backups = treatment_backups(data).get((profile, edition), [])
    for backup in backups[keep:]:
        _remove(backup, Path(data))
    return backups[keep:]


def format_size(value):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if value < 1000 or unit == 'GB':
            return (str(value) if unit == 'bytes' else f'{value:.1f}') + ' ' + unit
        value /= 1000
    return str(value)
