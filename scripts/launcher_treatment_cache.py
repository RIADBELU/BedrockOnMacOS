"""Opt-in recovery for repeat-launch freezes associated with treatment caches.

Only the two GDK cache directories are moved, after the launcher's running-game
gate. Keep backups outside the prefix so runtime repair/reset cannot erase them.
This is a workaround, not evidence of a particular region or signaling bug.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid

import launcher_graphics as graphics
from launcher_shared_content import managed_path
from launcher_profiles import DATA, atomic_json

SETTING = 'treatmentCacheWorkaround'
ENVIRONMENT = 'BOM_TREATMENT_CACHE_WORKAROUND'
NAMESPACES = {'release': 'Minecraft Bedrock', 'preview': 'Minecraft Bedrock Preview'}
CACHES = ('Flighting', 'treatments')


def preferences(identifier):
    value = graphics.read_settings(identifier).get(SETTING, {})
    if (not isinstance(value, dict) or any(key not in NAMESPACES for key in value)
            or any(type(enabled) is not bool for enabled in value.values())):
        raise RuntimeError('The treatment cache workaround setting is invalid.')
    return dict(value)


def save(identifier, edition, enabled):
    if edition not in NAMESPACES or type(enabled) is not bool:
        raise ValueError('Choose a Minecraft edition and enable or disable the workaround.')
    graphics.save_settings(identifier, {SETTING: {**preferences(identifier), edition: enabled}})


def configure_launch(identifier, env):
    # Never inherit another launch/profile's choice from the environment.
    env.pop(ENVIRONMENT, None)
    settings = preferences(identifier)
    if any(settings.values()):
        env[ENVIRONMENT] = json.dumps({'profile': identifier, 'editions': settings})


def _local(path, boundary):
    path, boundary = Path(path).absolute(), Path(boundary).absolute()
    if not path.is_relative_to(boundary):
        raise RuntimeError('Treatment cache storage is outside its managed directory.')
    if managed_path(path, boundary):
        return path
    current = path
    while True:
        if current.is_symlink():
            raise RuntimeError('Treatment cache storage must not use symbolic links: ' + str(current))
        if current.exists() and not current.is_dir():
            raise RuntimeError('Expected a treatment cache directory: ' + str(current))
        if current == boundary:
            break
        current = current.parent
    return path


def backup_root(identifier):
    if identifier != 'default' and str(uuid.UUID(identifier)) != identifier:
        raise ValueError('Invalid profile identifier.')
    return _local(DATA / 'backups/treatment-cache' / identifier, DATA)


def clear(prefix, edition, identifier, *, emit=print):
    """Move exact cache roots as one recoverable operation; never delete data.

    The service owns operation.lock and checks Minecraft is closed. The automatic
    launch hook runs under that same lock, after prefix/content recovery.
    """
    if edition not in NAMESPACES:
        raise ValueError('Unknown Minecraft edition.')
    root = backup_root(identifier)
    prefix = _local(prefix, prefix)
    users = _local(prefix / 'drive_c/users', prefix)
    sources = []
    if users.is_dir():
        for user in sorted(users.iterdir()):
            if user.name.casefold() in ('public', 'default', 'default user'):
                continue
            namespace = _local(user / 'AppData/Roaming' / NAMESPACES[edition], prefix)
            for name in CACHES:
                source = _local(namespace / name, prefix)
                if source.is_dir():
                    if not any(source.resolve() == old.resolve() for old in sources):
                        sources.append(source)
    if not sources:
        emit('No Flighting or treatments caches found for this profile’s ' + edition + ' edition.')
        return None
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-') + uuid.uuid4().hex[:8]
    destination = _local(root / edition / stamp, DATA)
    destination.mkdir(parents=True, mode=0o700)
    moves = [(source, destination / source.relative_to(prefix)) for source in sources]
    # Write the complete recovery map before moving the first directory. All
    # destination paths are new; cross-volume renames fail safely, never copy
    # or delete player data as a fallback.
    atomic_json(destination / 'manifest.json', {
        'version': 1, 'profile': identifier, 'edition': edition, 'prefix': str(prefix),
        'createdAt': stamp, 'state': 'moving',
        'folders': [source.relative_to(prefix).as_posix() for source in sources]})
    moved = []
    try:
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            source.rename(target)
            moved.append((source, target))
    except OSError as error:
        failures = []
        for source, target in reversed(moved):
            try:
                if source.exists() or source.is_symlink():
                    raise RuntimeError('The original cache path was recreated.')
                target.rename(source)
            except (OSError, RuntimeError) as rollback_error:
                failures.append(str(rollback_error))
        raise RuntimeError('Could not clear treatment caches; Minecraft was not started. '
                           + ('Some folders remain in the backup. ' if failures else 'Moved folders were restored. ')
                           + 'Recovery manifest: ' + str(destination / 'manifest.json') + '. ' + str(error)) from error
    manifest = json.loads((destination / 'manifest.json').read_text())
    manifest['state'] = 'backed-up'
    atomic_json(destination / 'manifest.json', manifest)
    # every launch with the workaround on makes one: keep the newest few, not one per launch forever
    try:
        import launcher_caches
        launcher_caches.keep_newest_treatment_backups(DATA, identifier, edition)
    except (OSError, RuntimeError) as error:
        emit('Older treatment cache backups could not be removed: ' + str(error))
    emit('Backed up and cleared ' + str(len(moved)) + ' treatment cache folders for '
         + edition + '. Backup: ' + str(destination))
    return destination


def prepare(prefix, edition, env, *, emit=print):
    raw = env.pop(ENVIRONMENT, None)
    if raw is None:
        return None
    plan = json.loads(raw)
    if (not isinstance(plan, dict) or set(plan) != {'profile', 'editions'}
            or not isinstance(plan['editions'], dict)
            or any(key not in NAMESPACES or type(value) is not bool
                   for key, value in plan['editions'].items())):
        raise RuntimeError('Invalid treatment cache launch preference.')
    if plan['editions'].get(edition, False):
        return clear(prefix, edition, plan['profile'], emit=emit)
    return None
