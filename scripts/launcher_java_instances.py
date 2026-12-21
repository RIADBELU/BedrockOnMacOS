"""Java Edition instances: a game version, a mod loader, Java settings and a game folder of their own.

DATA/java/instances/<id>/instance.json holds the settings; DATA/java/instances/<id>/minecraft is the game directory
(saves, mods, resourcepacks, shaderpacks, config, logs, screenshots). Instances are apart from Bedrock profiles;
they share the launcher's accounts — a Microsoft sign-in or a local profile (launcher_java_auth).
"""
import json
import shutil
from pathlib import Path
import time
import uuid

from launcher_profiles import atomic_json
import launcher_java_addons as addons_
import launcher_java_glue as glue
import launcher_java_linked as linked_
import launcher_java_meta as meta
import launcher_java_settings as settings_

INSTANCES = meta.JAVA / 'instances'
LOADERS = ('vanilla', 'fabric', 'quilt', 'forge', 'neoforge')
LIMIT = 64 * 1024


def valid_id(value):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise RuntimeError('That Java instance does not exist.') from None


def folder(identifier):
    return INSTANCES / valid_id(identifier)


def game_directory(identifier):
    """The instance's game folder: its own, or for a linked installation the other launcher's (launcher_java_linked)."""
    path = folder(identifier) / 'instance.json'
    if path.is_file():
        try:
            linked = json.loads(path.read_text()).get('linked')
            if isinstance(linked, dict) and isinstance(linked.get('path'), str):
                return Path(linked['path'])
        except (OSError, ValueError, AttributeError):
            pass
    return folder(identifier) / 'minecraft'


def _name(value):
    value = str(value).strip()
    if not value or len(value) > 48 or any(ord(c) < 32 for c in value):
        raise RuntimeError('Instance names must contain 1–48 printable characters.')
    return value


def _checked(record):
    if record.get('loader') not in LOADERS:
        raise RuntimeError('That mod loader is not available yet.')
    meta.checked_version_id(record['game'])
    record['addons'] = addons_.checked(record.get('addons'), record['loader'])
    record['addonVersions'] = addons_.checked_versions(record.get('addonVersions'), record['addons'])
    if record['loader'] != 'vanilla':
        meta.checked_version_id(record.get('loaderVersion') or '')
    # none: the memory in Java settings (launcher_java_settings)
    record['memory'] = settings_.checked_memory(record['memory']) if record.get('memory') is not None else None
    if record.get('renderer', glue.DEFAULT) not in glue.RENDERERS:
        raise RuntimeError('Unknown renderer.')
    record['jvmArguments'] = settings_.checked_arguments(record.get('jvmArguments') or [])
    linked = record.get('linked')
    if linked is not None and not (isinstance(linked, dict) and isinstance(linked.get('path'), str)
                                   and Path(linked['path']).is_absolute() and isinstance(linked.get('source'), str)):
        raise RuntimeError('The linked installation could not be read.')
    for key in ('width', 'height'):
        if record.get(key) is not None and not 320 <= int(record[key]) <= 16384:
            raise RuntimeError('The window size is out of range.')
    return record


def read(identifier):
    path = folder(identifier) / 'instance.json'
    if not path.is_file():
        raise RuntimeError('That Java instance does not exist.')
    if path.stat().st_size > LIMIT:
        raise RuntimeError('The Java instance settings could not be read.')
    record = json.loads(path.read_text())
    record['id'] = valid_id(identifier)
    return record


def write(record):
    record = _checked(dict(record))
    atomic_json(folder(record['id']) / 'instance.json', record)
    return record


def listing():
    try:
        sync()
    except (RuntimeError, OSError, ValueError):
        pass  # another launcher's files are never a reason the list can't show
    result = []
    if INSTANCES.is_dir():
        for path in sorted(INSTANCES.iterdir()):
            if not (path / 'instance.json').is_file():
                continue
            try:
                record = read(path.name)
            except (RuntimeError, ValueError):
                continue
            result.append(summary(record))
    result.sort(key=lambda record: record.get('lastPlayed') or record.get('created') or 0, reverse=True)
    return result


def summary(record):
    return {key: record.get(key) for key in ('id', 'name', 'game', 'loader', 'loaderVersion', 'created', 'lastPlayed',
                                             'memory', 'renderer', 'width', 'height', 'jvmArguments', 'account', 'playtime', 'addons', 'addonVersions', 'modpack')} | {
        'gameDirectory': str(game_directory(record['id'])),
        'detectedAddons': addons_.detected(game_directory(record['id'])),
        'linked': {key: (record.get('linked') or {}).get(key) for key in ('source', 'path', 'origin')} if record.get('linked') else None}


def default_loader_version(loader, game, wanted=None):
    """The loader version to use: the one asked for, else the newest stable one (or newest, for 'latest')."""
    listed = meta.loader_versions(loader, game)
    if not listed:
        raise RuntimeError(loader.capitalize() + ' is not available for Minecraft ' + game + '.')
    if wanted in (None, '', 'stable', 'latest'):
        return (next((item for item in listed if item['stable']), listed[0]) if wanted != 'latest' else listed[0])['id']
    return wanted


def create(name, game, loader='vanilla', loader_version=None, addons=None, addon_versions=None):
    meta.manifest_entry(game)
    if loader != 'vanilla':
        loader_version = default_loader_version(loader, game, loader_version)
    identifier = str(uuid.uuid4())
    record = write({'id': identifier, 'name': _name(name), 'game': game, 'loader': loader,
                    'loaderVersion': loader_version if loader != 'vanilla' else None, 'created': int(time.time()),
                    'lastPlayed': None, 'memory': None, 'renderer': glue.DEFAULT, 'jvmArguments': [],
                    'width': None, 'height': None, 'account': None, 'playtime': 0, 'addons': list(addons or []),
                    'addonVersions': dict(addon_versions or {})})
    game_directory(identifier).mkdir(parents=True, exist_ok=True)
    return summary(record)


def edit(identifier, **changes):
    record = read(identifier)
    if 'name' in changes and changes['name'] is not None:
        changes['name'] = _name(changes['name'])
    moved = any(changes.get(key) is not None and changes[key] != record.get(key) for key in ('game', 'loader'))
    record.update({key: value for key, value in changes.items() if value is not None})
    if moved and changes.get('addonVersions') is None:
        # a chosen Sodium or Iris is for one game version and loader
        record['addonVersions'] = {}
    if record['loader'] == 'vanilla':
        record['loaderVersion'] = None
        record['addons'] = []
    elif not record.get('loaderVersion') or 'loader' in changes and changes['loader'] is not None and 'loaderVersion' not in {
            key for key, value in changes.items() if value is not None}:
        # a new loader (or one without a version) takes its newest stable version
        record['loaderVersion'] = default_loader_version(record['loader'], record['game'], record.get('loaderVersion')
                                                         if record.get('loaderVersion') and changes.get('loader') is None else None)
    return summary(write(record))


def duplicate(identifier, name=None):
    record = read(identifier)
    copy = dict(record, id=str(uuid.uuid4()), name=_name(name or (record['name'] + ' (copy)')[:48]),
                created=int(time.time()), lastPlayed=None, playtime=0)
    copy.pop('linked', None)  # a copy of a linked installation is Blockintosh's own, with a copy of its folder
    source = game_directory(identifier)
    target = game_directory(copy['id'])
    if source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        target.mkdir(parents=True)
    return summary(write(copy))


def delete(identifier):
    """Moves the instance to DATA/java/removed-instances, which a later cleanup may empty. A linked installation is
    only forgotten: the other launcher's folder is never touched, and it isn't found again automatically."""
    source = folder(identifier)
    if not source.is_dir():
        raise RuntimeError('That Java instance does not exist.')
    linked = read(identifier).get('linked')
    if linked:
        linked_.hide(linked.get('key') or linked['path'])
    removed = meta.JAVA / 'removed-instances'
    removed.mkdir(parents=True, exist_ok=True)
    source.rename(removed / (source.name + '-' + str(int(time.time()))))
    return listing()


def version_info(record, refresh=False):
    return meta.version_info(record['game'], record['loader'], record.get('loaderVersion'), refresh=refresh)


# ------------------------------------------------------------------ linked installations (launcher_java_linked)

def _linked_record(found, record=None):
    """An instance record for another launcher's instance; an existing one keeps the player's own settings."""
    loader_version = found['loaderVersion']
    if found['loader'] != 'vanilla' and not loader_version:
        loader_version = default_loader_version(found['loader'], found['game'])
    seen = [found['game'], found['loader'], loader_version]
    key = found.get('key') or found['path']
    if record is None:
        return {'id': linked_.identifier(key), 'name': _name(found['name']), 'game': found['game'],
                'loader': found['loader'], 'loaderVersion': loader_version if found['loader'] != 'vanilla' else None,
                'created': int(time.time()), 'lastPlayed': None, 'memory': found.get('memory') or None,
                'renderer': glue.DEFAULT, 'jvmArguments': [], 'width': None, 'height': None, 'account': None,
                'playtime': 0, 'addons': [], 'addonVersions': {},
                'linked': {'source': found['source'], 'path': found['path'], 'origin': found['origin'], 'key': key, 'seen': seen}}
    if record['linked'].get('seen') != seen:
        # changed in the other launcher since: follow it
        record.update(game=found['game'], loader=found['loader'],
                      loaderVersion=loader_version if found['loader'] != 'vanilla' else None)
        if found['loader'] == 'vanilla':
            record['addons'] = []
        record['addonVersions'] = {}
        record['linked'] = dict(record['linked'], seen=seen, path=found['path'])
    return record


def sync():
    """Add the other launchers' instances that aren't here yet, and follow version changes made there."""
    forgotten = linked_.hidden()
    for found in linked_.discover():
        key = found.get('key') or found['path']
        if found['loader'] not in LOADERS or key in forgotten:
            continue
        identifier = linked_.identifier(key)
        try:
            record = read(identifier) if (folder(identifier) / 'instance.json').is_file() else None
            before = (record or {}).get('linked', {}).get('seen')
            updated = _linked_record(found, record)
            if record is None or updated['linked'].get('seen') != before:
                write(updated)
        except (RuntimeError, OSError, ValueError, KeyError):
            continue


def link(path):
    """Find Installation: link a folder the player picked."""
    found = linked_.detect(path)
    if found is None:
        raise RuntimeError('Blockintosh couldn\'t tell which version of Minecraft that installation plays.')
    if found['loader'] not in LOADERS:
        raise RuntimeError('That installation uses ' + found['loader'].capitalize() + ', which Blockintosh doesn\'t support yet.')
    key = found.get('key') or found['path']
    linked_.hide(key, show=True)
    identifier = linked_.identifier(key)
    existing = read(identifier) if (folder(identifier) / 'instance.json').is_file() else None
    return summary(write(_linked_record(found, existing)))


def unsupported():
    """Other launchers' instances on a loader Blockintosh doesn't install: [{name, source, loader}]."""
    try:
        return [{'name': f['name'], 'source': f['source'], 'loader': f['loader']}
                for f in linked_.discover() if f['loader'] not in LOADERS]
    except OSError:
        return []
