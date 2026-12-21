"""Java Edition instances from other launchers, played in place.

Blockintosh finds the instances of Prism Launcher (and Freesm Launcher, PolyMC and MultiMC, which share its format), the Modrinth App,
the CurseForge app and the Minecraft Launcher, and a folder the player picks with Find Installation. Each becomes a
linked installation: Blockintosh keeps only its settings (DATA/java/instances/<id>/instance.json, with
linked.path) and plays the game in the other launcher's game folder, so its worlds, mods, resource packs, shader
packs and options are the same ones. The game files themselves (versions, libraries, Java) are Blockintosh's own.

Removing a linked installation forgets it and never touches the other launcher's folder; it stays forgotten
(DATA/java/linked-hidden.json) until the player finds it again. An instance on a loader Blockintosh doesn't install
is left out.
"""
import configparser
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path

import launcher_java_meta as meta

HOME = Path.home()
SUPPORT = HOME / 'Library' / 'Application Support'
HIDDEN = meta.JAVA / 'linked-hidden.json'
LIMIT = 4 * 1024 * 1024
# Prism's format: (launcher name, data folder, settings file)
MULTIMC = (('Prism Launcher', 'PrismLauncher', 'prismlauncher.cfg'), ('Freesm Launcher', 'FreesmLauncher', 'freesmlauncher.cfg'),
           ('PolyMC', 'PolyMC', 'polymc.cfg'), ('MultiMC', 'MultiMC', 'multimc.cfg'))
COMPONENTS = {'net.fabricmc.fabric-loader': 'fabric', 'org.quiltmc.quilt-loader': 'quilt',
              'net.minecraftforge': 'forge', 'net.neoforged': 'neoforge'}
VERSION = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+ -]{0,63}$')


def identifier(path):
    """The same installation ID for the same folder, every time it is found."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'blockintosh-linked:' + str(Path(path).resolve())))


def _json(path):
    try:
        if path.is_file() and path.stat().st_size <= LIMIT:
            value = json.loads(path.read_text(errors='replace'))
            return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        pass
    return None


def _found(source, name, game_directory, game, loader='vanilla', loader_version=None, origin=None, memory=None):
    if not game or not VERSION.match(str(game)) or (loader_version and not VERSION.match(str(loader_version))):
        return None
    return {'source': source, 'name': str(name or Path(game_directory).name).strip()[:48] or 'Minecraft',
            'path': str(Path(game_directory).resolve()), 'origin': str(Path(origin or game_directory).resolve()),
            'game': str(game), 'loader': loader, 'loaderVersion': loader_version, 'memory': memory}


# ------------------------------------------------------------------ Prism Launcher, PolyMC, MultiMC

def _ini(path):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        text = path.read_text(errors='replace')
        parser.read_string(text if text.lstrip().startswith('[') else '[General]\n' + text)
    except (OSError, configparser.Error):
        return {}
    return {key: value for section in parser.sections() for key, value in parser.items(section)}


def multimc_instance(folder, source='Prism Launcher'):
    pack = _json(folder / 'mmc-pack.json')
    if pack is None:
        return None
    game, loader, loader_version = None, 'vanilla', None
    for component in pack.get('components') or []:
        if not isinstance(component, dict):
            continue
        uid = component.get('uid')
        version = component.get('version') or component.get('cachedVersion')
        if uid == 'net.minecraft':
            game = version
        elif uid in COMPONENTS:
            loader, loader_version = COMPONENTS[uid], version
    settings = _ini(folder / 'instance.cfg')
    game_directory = next((folder / name for name in ('minecraft', '.minecraft') if (folder / name).is_dir()), folder / 'minecraft')
    memory = None
    if settings.get('overridememory', '').lower() == 'true' and settings.get('maxmemalloc', '').isdigit():
        memory = int(settings['maxmemalloc'])
    return _found(source, settings.get('name') or folder.name, game_directory, game, loader, loader_version, folder, memory)


def _multimc_instances(data, settings_name):
    """A Prism-format launcher's instances folder: its InstanceDir setting, else <data>/instances."""
    root = SUPPORT / data
    instances = Path(os.path.expanduser(_ini(root / settings_name).get('instancedir') or 'instances'))
    return (instances if instances.is_absolute() else root / instances).resolve()


def _multimc_source(folder):
    """Which Prism-format launcher an instance folder belongs to (Prism Launcher when none claims it)."""
    for source, data, settings_name in MULTIMC:
        if _multimc_instances(data, settings_name) == folder.parent or data in folder.parts:
            return source
    return 'Prism Launcher'


def _multimc_all():
    for source, data, settings_name in MULTIMC:
        instances = _multimc_instances(data, settings_name)
        if instances.is_dir():
            for folder in sorted(instances.iterdir()):
                if folder.is_dir() and not folder.name.startswith(('.', '_')):
                    yield multimc_instance(folder, source)


# ------------------------------------------------------------------ Modrinth App

MODRINTH = (SUPPORT / 'ModrinthApp', SUPPORT / 'com.modrinth.theseus')


def _modrinth_database(root):
    """{profile folder: (name, game version, loader, loader version)} from the Modrinth App's app.db."""
    database = root / 'app.db'
    if not database.is_file():
        return {}
    try:
        connection = sqlite3.connect('file:' + str(database) + '?mode=ro&immutable=1', uri=True, timeout=1)
        try:
            columns = {row[1] for row in connection.execute('PRAGMA table_info(profiles)')}
            if not {'path', 'name', 'game_version', 'mod_loader'} <= columns:
                return {}
            version_column = 'mod_loader_version' if 'mod_loader_version' in columns else 'NULL'
            rows = connection.execute('SELECT path, name, game_version, mod_loader, ' + version_column + ' FROM profiles')
            return {str(path): (name, game, loader, version) for path, name, game, loader, version in rows}
        finally:
            connection.close()
    except sqlite3.Error:
        return {}


def modrinth_instance(folder, known=None):
    known = known if known is not None else _modrinth_database(folder.parent.parent)
    if folder.name in known:
        name, game, loader, loader_version = known[folder.name]
    else:
        # the Modrinth App before 0.8 kept each profile's settings in profile.json
        metadata = (_json(folder / 'profile.json') or {}).get('metadata')
        if not isinstance(metadata, dict):
            return None
        version = metadata.get('loader_version')
        name, game, loader = metadata.get('name'), metadata.get('game_version'), metadata.get('loader')
        loader_version = version.get('id') if isinstance(version, dict) else version
    loader = str(loader or 'vanilla').lower()
    return _found('Modrinth App', name, folder, game, loader, loader_version if loader != 'vanilla' else None, folder)


def _modrinth_all():
    for root in MODRINTH:
        profiles = root / 'profiles'
        if profiles.is_dir():
            known = _modrinth_database(root)
            for folder in sorted(profiles.iterdir()):
                if folder.is_dir() and not folder.name.startswith('.'):
                    yield modrinth_instance(folder, known)


# ------------------------------------------------------------------ CurseForge app

CURSEFORGE = (HOME / 'Documents' / 'curseforge' / 'minecraft' / 'Instances',)


def curseforge_instance(folder):
    value = _json(folder / 'minecraftinstance.json')
    if value is None:
        return None
    loader, loader_version = 'vanilla', None
    base = (value.get('baseModLoader') or {}).get('name') if isinstance(value.get('baseModLoader'), dict) else None
    if isinstance(base, str) and '-' in base:
        # "fabric-0.16.10", "forge-1.20.1-47.2.0", "neoforge-21.1.77"
        loader, loader_version = base.split('-', 1)[0].lower(), base.split('-', 1)[1]
        if loader == 'forge' and loader_version.startswith(str(value.get('gameVersion')) + '-'):
            loader_version = loader_version[len(str(value.get('gameVersion'))) + 1:]
    return _found('CurseForge', value.get('name') or folder.name, folder, value.get('gameVersion'), loader, loader_version, folder)


def _curseforge_all():
    for root in CURSEFORGE:
        if root.is_dir():
            for folder in sorted(root.iterdir()):
                if folder.is_dir():
                    yield curseforge_instance(folder)


# ------------------------------------------------------------------ Minecraft Launcher

OFFICIAL = SUPPORT / 'minecraft'


def _official_version(version_id, root):
    """(game, loader, loader version) for a launcher profile's lastVersionId."""
    if version_id in (None, '', 'latest-release'):
        return meta.versions(('release',))['latest'].get('release'), 'vanilla', None
    if version_id == 'latest-snapshot':
        return None, None, None
    for loader in ('fabric', 'quilt'):
        match = re.match(r'^' + loader + r'-loader-([^-]+)-(.+)$', version_id)
        if match:
            return match.group(2), loader, match.group(1)
    if 'forge' in version_id.lower():
        return None, 'forge', None
    # a version folder of the launcher's own: its JSON names what it inherits from
    info = _json(root / 'versions' / version_id / (version_id + '.json')) or {}
    return info.get('inheritsFrom') or version_id, 'vanilla', None


def _official_all():
    profiles = (_json(OFFICIAL / 'launcher_profiles.json') or {}).get('profiles')
    if not isinstance(profiles, dict):
        return
    for key, profile in profiles.items():
        if not isinstance(profile, dict) or profile.get('type') == 'latest-snapshot':
            continue
        try:
            game, loader, loader_version = _official_version(profile.get('lastVersionId'), OFFICIAL)
        except RuntimeError:
            continue
        if loader is None:
            continue
        game_directory = Path(os.path.expanduser(profile.get('gameDir') or str(OFFICIAL)))
        name = profile.get('name') or {'latest-release': 'Latest release'}.get(profile.get('type'), key)
        found = _found('Minecraft Launcher', name, game_directory, game, loader, loader_version, game_directory)
        if found:
            # several launcher profiles can share one game folder; each is its own installation
            found['key'] = str(game_directory.resolve()) + '#' + key
        yield found


# ------------------------------------------------------------------ all of them, and a folder the player picks

def discover():
    """Every instance found in the other launchers, supported or not (loader forge/neoforge)."""
    found = []
    for finder in (_multimc_all, _modrinth_all, _curseforge_all, _official_all):
        try:
            found.extend(item for item in finder() if item)
        except OSError:
            continue
    return found


def detect(path):
    """What a folder the player picked is: another launcher's instance, or a plain game folder."""
    folder = Path(os.path.expanduser(str(path))).resolve()
    if not folder.is_dir():
        raise RuntimeError('That folder could not be opened.')
    if folder.name in ('minecraft', '.minecraft') and (folder.parent / 'mmc-pack.json').is_file():
        folder = folder.parent
    if (folder / 'mmc-pack.json').is_file():
        return multimc_instance(folder, _multimc_source(folder))
    if (folder / 'minecraftinstance.json').is_file():
        return curseforge_instance(folder)
    if folder.parent.name == 'profiles' and ((folder / 'profile.json').is_file() or (folder.parent.parent / 'app.db').is_file()):
        return modrinth_instance(folder)
    if not any((folder / name).exists() for name in ('saves', 'options.txt', 'mods', 'resourcepacks', 'versions')):
        raise RuntimeError('That folder doesn\'t look like a Minecraft installation. Choose the folder with its '
                           'saves, mods and options.txt.')
    # a plain game folder: the newest version it has played, else the newest release
    versions = folder / 'versions'
    game = None
    if versions.is_dir():
        played = sorted((v for v in versions.iterdir() if (v / (v.name + '.json')).is_file()),
                        key=lambda v: v.stat().st_mtime, reverse=True)
        for candidate in played:
            game, loader, loader_version = _official_version(candidate.name, folder)
            if game and loader in ('vanilla', 'fabric', 'quilt'):
                return _found('Folder', folder.name, folder, game, loader, loader_version, folder)
    return _found('Folder', folder.name, folder, meta.versions(('release',))['latest'].get('release'), origin=folder)


def hidden():
    value = _json(HIDDEN) or {}
    return set(value.get('paths') or [])


def hide(key, show=False):
    paths = hidden()
    (paths.discard if show else paths.add)(key)
    HIDDEN.parent.mkdir(parents=True, exist_ok=True)
    temporary = HIDDEN.with_name('.' + HIDDEN.name + '.tmp')
    temporary.write_text(json.dumps({'paths': sorted(paths)}, indent=2) + '\n')
    temporary.replace(HIDDEN)
