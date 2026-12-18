"""Minecraft: Java Edition versions and mod loaders, from Modrinth's launcher metadata (launcher-meta.modrinth.com).

That metadata is Mojang's, mirrored with PrismLauncher's library patches applied, so versions before 1.19 get
arm64 LWJGL on Apple silicon (docs/java-edition.md). The rules here follow the Modrinth App's
(packages/app-lib/src/launcher): an `os.name` rule of a library matches the exact platform (`osx-arm64`) for
versions before 22w16a and the base platform (`osx`) from 22w16a on; argument rules always match the base platform,
so the old versions' `-XstartOnFirstThread` (`osx`) applies on Apple silicon too.
"""
import json
import os
import platform
import re
import time
from pathlib import Path

from launcher_paths import DATA, INTEL
import launcher_java_http as http

META_URL = 'https://launcher-meta.modrinth.com'
MANIFEST_URL = META_URL + '/minecraft/v0/manifest.json'
LOADERS = {'fabric': 'fabric/v0', 'quilt': 'quilt/v1', 'forge': 'forge/v0', 'neoforge': 'neo/v0'}
# Forge's own pick of a version for each game version: '<game>-recommended' and '<game>-latest'
FORGE_PROMOTIONS = 'https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json'
GAME_VERSION_PLACEHOLDER = '${modrinth.gameVersion}'
FIRST_UPDATED = '22w16a'   # the first version whose library rules match the base platform
MANIFEST_AGE = 3600

JAVA = DATA / 'java'
META = JAVA / 'meta'
LIBRARIES = META / 'libraries'
ASSETS = META / 'assets'
VERSIONS = META / 'versions'
NATIVES = META / 'natives'
LOG_CONFIGS = META / 'log_configs'
CACHE = META / 'manifests'

VERSION_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+ -]{0,63}')
MAVEN = re.compile(r'([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+):([A-Za-z0-9_.+-]+)(?::([A-Za-z0-9_.-]+))?(?:@([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*))?')


def os_key():
    """Mojang's platform name for this Mac's Java: osx-arm64 on Apple silicon, osx on Intel."""
    return 'osx' if INTEL else 'osx-arm64'


def checked_version_id(value):
    value = str(value)
    if not VERSION_ID.fullmatch(value) or '..' in value or '/' in value:
        raise RuntimeError('That is not a Minecraft version Blockintosh knows.')
    return value


def _cached(name, url, max_age=MANIFEST_AGE, refresh=False):
    """JSON from url, kept in the cache folder; the cached copy is used for max_age, and offline."""
    path = CACHE / name
    if not refresh and path.is_file() and time.time() - path.stat().st_mtime < max_age:
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass
    try:
        value = http.fetch_json(url)
    except RuntimeError:
        if path.is_file():
            return json.loads(path.read_text())
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.tmp')
    temporary.write_text(json.dumps(value))
    temporary.replace(path)
    return value


def manifest(refresh=False):
    value = _cached('minecraft.json', MANIFEST_URL, refresh=refresh)
    if not isinstance(value, dict) or not isinstance(value.get('versions'), list):
        raise RuntimeError('The Minecraft version list could not be read.')
    return value


def versions(include=('release',), refresh=False):
    """Game versions, newest first: id, type and release time. include: release, snapshot, old_beta, old_alpha."""
    listed = manifest(refresh)
    return {'latest': listed.get('latest', {}),
            'versions': [{'id': entry['id'], 'type': entry['type'], 'releaseTime': entry.get('releaseTime')}
                         for entry in listed['versions'] if entry.get('type') in include]}


def manifest_entry(game, refresh=False):
    game = checked_version_id(game)
    for attempt in (refresh, True):
        entry = next((entry for entry in manifest(attempt)['versions'] if entry['id'] == game), None)
        if entry:
            return entry
    raise RuntimeError('Minecraft ' + game + ' is not in the version list.')


def is_updated(game):
    """Whether game is 22w16a or newer (the list is newest first; an unknown version counts as new)."""
    ids = [entry['id'] for entry in manifest()['versions']]
    try:
        return ids.index(game) <= ids.index(FIRST_UPDATED)
    except ValueError:
        return True


def loader_versions(loader, game):
    """Loader versions for a game version, newest first: id and stable."""
    if loader not in LOADERS:
        raise RuntimeError('Blockintosh does not install that mod loader yet.')
    listed = _cached(loader + '.json', META_URL + '/' + LOADERS[loader] + '/manifest.json')
    entries = listed.get('gameVersions') or []
    entry = next((entry for entry in entries if entry.get('id') == game), None)
    if entry is None:
        return []
    if not entry.get('loaders') and entry.get('versionGroup'):
        # Quilt (v1) puts game versions in groups and lists the loaders once per group
        entry = next((g for g in listed.get('versionGroups') or [] if g.get('id') == entry['versionGroup']), entry)
    if not entry.get('loaders'):
        # Fabric and Quilt list each supported game version without loaders, and their loaders once, under the
        # placeholder, for all of them
        entry = next((e for e in entries if e.get('id') == GAME_VERSION_PLACEHOLDER), None) or entry
    listed = [{'id': loader_entry['id'], 'stable': bool(loader_entry.get('stable')), 'url': loader_entry['url']}
              for loader_entry in entry.get('loaders') or []]
    return _stability(loader, game, listed)


def _stability(loader, game, listed):
    """Modrinth lists every Forge and NeoForge build as unstable: Forge's recommended build (from Forge's own
    promotions) is the stable one, and NeoForge's builds are stable unless they are betas."""
    if loader == 'neoforge':
        for item in listed:
            item['stable'] = '-beta' not in item['id'] and '-alpha' not in item['id']
    elif loader == 'forge':
        try:
            promos = _cached('forge-promotions.json', FORGE_PROMOTIONS).get('promos') or {}
        except (RuntimeError, AttributeError):
            promos = {}
        recommended = promos.get(game + '-recommended')
        for item in listed:
            item['stable'] = item['id'] == recommended
            item['recommended'] = item['id'] == recommended
    return listed


def loader_supports(loader, game):
    listed = _cached(loader + '.json', META_URL + '/' + LOADERS[loader] + '/manifest.json')
    return any(entry.get('id') == game for entry in listed.get('gameVersions') or [])


# Rules

def _rule_applies(rule, base_match, features):
    system = rule.get('os') or {}
    name = system.get('name')
    key = os_key()
    if name and not (name == key or (base_match and key.startswith(name + '-'))):
        return False
    arch = system.get('arch')
    if arch and not ((arch == 'x86_64' and INTEL) or (arch in ('arm64', 'aarch64') and not INTEL)):
        return False
    version = system.get('version')
    if version:
        try:
            if not re.search(version, platform.mac_ver()[0]):
                return False
        except re.error:
            return False
    for feature, wanted in (rule.get('features') or {}).items():
        if bool(features.get(feature)) != bool(wanted):
            return False
    return True


def allowed(rules, base_match=True, features=None):
    """Mojang's rule list: no rules allow; otherwise the last rule that applies decides (none: disallowed)."""
    if not rules:
        return True
    result = False
    for rule in rules:
        if _rule_applies(rule, base_match, features or {}):
            result = rule.get('action') == 'allow'
    return result


# Libraries

def maven_path(name):
    match = MAVEN.fullmatch(name)
    if not match:
        raise RuntimeError('A library has a name Blockintosh cannot read: ' + name)
    group, artifact, version, classifier, extension = match.groups()
    if any(part in ('', '.', '..') for part in group.split('.')):
        raise RuntimeError('A library has a name Blockintosh cannot read: ' + name)
    file = artifact + '-' + version + ('-' + classifier if classifier else '') + '.' + (extension or 'jar')
    return '/'.join(group.split('.') + [artifact, version, file])


def _download_entry(entry, fallback_path, base_url):
    """A library file: its path under libraries/, url and digest."""
    path = entry.get('path') or fallback_path
    url = entry.get('url') or (base_url.rstrip('/') + '/' + path if base_url else None)
    return {'path': path, 'url': url, 'sha1': entry.get('sha1'), 'size': entry.get('size')}


def resolve_libraries(info):
    """The libraries this Mac uses: (classpath files, native jars to extract), each a file dict, de-duplicated."""
    base_match = is_updated(info.get('inheritsFrom') or info['id'])
    classpath, natives, seen = [], [], set()
    key = os_key()
    for library in info.get('libraries') or []:
        if not allowed(library.get('rules'), base_match):
            continue
        name = library['name']
        downloads = library.get('downloads') or {}
        base_url = library.get('url') or 'https://libraries.minecraft.net/'
        native = (library.get('natives') or {}).get(key)
        if native:
            classifier = native.replace('${arch}', '64')
            entry = (downloads.get('classifiers') or {}).get(classifier)
            match = MAVEN.fullmatch(name)
            file = _download_entry(entry or {}, maven_path(':'.join(match.groups()[:3]) + ':' + classifier), base_url)
            if file['path'] not in seen:
                seen.add(file['path'])
                natives.append({**file, 'exclude': (library.get('extract') or {}).get('exclude') or []})
        if library.get('natives') and not downloads.get('artifact'):
            continue  # (a natives-only library has no classpath jar, even without natives for this Mac)
        if library.get('include_in_classpath', True) is False:
            continue  # (a Forge or NeoForge library it loads itself: processor_libraries)
        if not downloads.get('artifact') and library.get('downloadable') is False:
            continue
        file = _download_entry(downloads.get('artifact') or {}, maven_path(name), base_url)
        if file['path'] not in seen:
            seen.add(file['path'])
            classpath.append(file)
    return classpath, natives


def processor_libraries(info):
    """The libraries a version lists off the classpath (include_in_classpath false): Forge's and NeoForge's own jars,
    which their module launcher finds in the libraries folder, and what their installer steps run
    (launcher_java_processors.py). Files only the server's installer steps use are left out."""
    client = set()
    for processor in info.get('processors') or []:
        if processor.get('sides') and 'client' not in processor['sides']:
            continue
        client.update([processor.get('jar')] + list(processor.get('classpath') or []))
    server_only = set()
    for entry in (info.get('data') or {}).values():
        values = {side: str((entry or {}).get(side) or '') for side in ('client', 'server')}
        for side, value in values.items():
            if value.startswith('[') and value.endswith(']'):
                (client if side == 'client' else server_only).add(value[1:-1])
    server_only -= client
    files, seen = [], set()
    base_match = is_updated(info.get('inheritsFrom') or info['id'])
    for library in info.get('libraries') or []:
        if library.get('include_in_classpath', True) is not False or library.get('name') in server_only:
            continue
        if not allowed(library.get('rules'), base_match):
            continue
        if library.get('downloadable') is False and not (library.get('downloads') or {}).get('artifact'):
            continue
        file = _download_entry((library.get('downloads') or {}).get('artifact') or {}, maven_path(library['name']),
                               library.get('url') or 'https://libraries.minecraft.net/')
        if file['path'] not in seen:
            seen.add(file['path'])
            files.append(file)
    return files


# Version JSON

def _merge_partial(vanilla, partial, game):
    """A loader's partial profile over the vanilla version, as the Modrinth App's merge_partial_version."""
    text = json.dumps(partial).replace(GAME_VERSION_PLACEHOLDER, game)
    partial = json.loads(text)
    loader_names = {':'.join(library['name'].split(':')[:2]) for library in partial.get('libraries') or []
                    if library.get('include_in_classpath', True)}
    merged = dict(vanilla)
    merged['libraries'] = [library for library in vanilla.get('libraries') or []
                           if ':'.join(library['name'].split(':')[:2]) not in loader_names] + (partial.get('libraries') or [])
    if partial.get('mainClass'):
        merged['mainClass'] = partial['mainClass']
    if partial.get('minecraftArguments'):
        merged['minecraftArguments'] = partial['minecraftArguments']
    if partial.get('arguments'):
        arguments = {key: list(value) for key, value in (vanilla.get('arguments') or {}).items()}
        for key, value in partial['arguments'].items():
            arguments[key] = arguments.get(key, []) + list(value)
        merged['arguments'] = arguments
    for key in ('data', 'processors'):
        if partial.get(key):
            merged[key] = partial[key]
    merged['inheritsFrom'] = game
    merged['id'] = partial.get('id') or merged['id']
    return merged


def version_info(game, loader='vanilla', loader_version=None, refresh=False):
    """The full version JSON (with the loader merged in), cached under meta/versions/<id>/<id>.json."""
    game = checked_version_id(game)
    version_id = game if loader == 'vanilla' else game + '-' + loader + '-' + checked_version_id(loader_version)
    path = VERSIONS / version_id / (version_id + '.json')
    if path.is_file() and not refresh:
        return json.loads(path.read_text())
    entry = manifest_entry(game)
    vanilla_path = VERSIONS / game / (game + '.json')
    # (checked against the manifest's SHA-1; download() keeps a file that already matches)
    if not entry.get('sha1'):
        raise RuntimeError('The metadata for Minecraft ' + game + ' has no checksum.')
    http.download(entry['url'], vanilla_path, sha1=entry['sha1'], limit=32 * 1024 * 1024)
    vanilla = json.loads(vanilla_path.read_text())
    if vanilla.get('id') != game:
        raise RuntimeError('The metadata for Minecraft ' + game + ' does not match its version.')
    if loader == 'vanilla':
        return vanilla
    listed = next((item for item in loader_versions(loader, game) if item['id'] == loader_version), None)
    if listed is None:
        raise RuntimeError(loader.capitalize() + ' ' + str(loader_version) + ' is not available for Minecraft ' + game + '.')
    merged = _merge_partial(vanilla, http.fetch_json(listed['url']), game)
    merged['id'] = version_id
    _write(path, merged)
    return merged


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.tmp')
    temporary.write_text(json.dumps(value))
    temporary.replace(path)


def java_major(info):
    return int((info.get('javaVersion') or {}).get('majorVersion') or 8)


def lwjgl_window_library(info):
    """Which LWJGL window library the version loads, and its version: ('sdl'|'glfw'|'lwjgl2', version) or None."""
    classpath, natives = resolve_libraries(info)
    names = [file['path'] for file in classpath + natives]
    for module in ('lwjgl-sdl', 'lwjgl-glfw'):
        for path in names:
            parts = path.split('/')
            if len(parts) >= 3 and parts[-3] == module:
                return module.split('-')[1], parts[-2]
    for path in names:
        if '/org/lwjgl/lwjgl/lwjgl/2.' in '/' + path:
            return 'lwjgl2', path.split('/')[-2]
    return None
