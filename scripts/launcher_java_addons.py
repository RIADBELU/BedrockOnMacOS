"""Sodium and Iris for Java Edition installations, from Modrinth.

An installation on Fabric, Quilt or NeoForge can ask for Sodium (a faster renderer) and Iris (shader packs, which needs Sodium).
Blockintosh downloads the newest release of each for the installation's game version and loader from Modrinth's API,
checks Modrinth's SHA-512 and puts it in the game's mods folder, with each one's required mods. The files it put
there are listed in mods/.blockintosh-addons.json, so an update replaces only those and never a mod the player
added; turning an add-on off removes its files.
"""
import json
import re
import urllib.parse
import zipfile
from pathlib import Path

import launcher_java_http as http

API = 'https://api.modrinth.com/v2'
# key: (Modrinth project ID, name shown in the launcher)
ADDONS = {'sodium': ('AANobbMI', 'Sodium'), 'iris': ('YL57xq9U', 'Iris Shaders')}
ORDER = ('sodium', 'iris')
LOADERS = ('fabric', 'quilt', 'neoforge')
MANIFEST = '.blockintosh-addons.json'
VERSION_ID = re.compile(r'^[A-Za-z0-9]{8}$')


def detected(game_directory):
    """Read enabled mod metadata, not filenames or the managed add-on manifest."""
    found = set()
    try:
        jars = list((Path(game_directory) / 'mods').glob('*.jar'))
    except OSError:
        return []
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as archive:
                for name in ('fabric.mod.json', 'quilt.mod.json', 'META-INF/neoforge.mods.toml', 'META-INF/mods.toml'):
                    try:
                        info = archive.getinfo(name)
                    except KeyError:
                        continue
                    if info.file_size > 256 * 1024:
                        continue
                    raw = archive.read(info)
                    if name.endswith('.json'):
                        data = json.loads(raw, strict=False)
                        if name == 'quilt.mod.json':
                            data = data.get('quilt_loader', {})
                        ids = [data.get('id')]
                    else:
                        # Only declarations in [[mods]], not dependency modId entries.
                        ids = [match.group(1) for section in re.split(r'(?m)^\s*\[\[mods\]\]\s*$', raw.decode('utf-8'))[1:]
                               if (match := re.search(r'(?m)^\s*modId\s*=\s*["\']([^"\']+)["\']', section.split('[[dependencies', 1)[0]))]
                    found.update(x for x in ids if isinstance(x, str) and x in ADDONS)
        except (OSError, ValueError, AttributeError, TypeError, RuntimeError, zipfile.BadZipFile):
            continue
    return [addon for addon in ORDER if addon in found]


def checked(addons, loader):
    """The add-ons an installation may have: known keys, on Fabric, Quilt or NeoForge; Iris brings Sodium."""
    addons = list(addons or [])
    if any(addon not in ADDONS for addon in addons):
        raise RuntimeError('Unknown add-on.')
    if addons and loader not in LOADERS:
        raise RuntimeError('Sodium and Iris need Fabric, Quilt or NeoForge.')
    if 'iris' in addons and 'sodium' not in addons:
        addons.append('sodium')
    return [addon for addon in ORDER if addon in addons]


def _versions(project, game, loader):
    loaders = ['fabric', 'quilt'] if loader == 'quilt' else [loader]
    query = urllib.parse.urlencode({'loaders': json.dumps(loaders), 'game_versions': json.dumps([game])})
    listed = http.fetch_json(API + '/project/' + urllib.parse.quote(project, safe='') + '/version?' + query)
    return [version for version in listed if isinstance(version, dict)] if isinstance(listed, list) else []


def _newest(project, game, loader):
    versions = _versions(project, game, loader)
    return next((v for v in versions if v.get('version_type') == 'release'), versions[0] if versions else None)


def pinned(version_id):
    """The exact Modrinth version a dependency names (Iris names the Sodium it was built against)."""
    if not VERSION_ID.match(str(version_id or '')):
        return None
    version = http.fetch_json(API + '/version/' + version_id)
    return version if isinstance(version, dict) else None


def checked_versions(pins, addons):
    """{addon: Modrinth version ID} the player chose, for add-ons the installation has; others follow the newest."""
    if not pins:
        return {}
    if not isinstance(pins, dict):
        raise RuntimeError('The Sodium and Iris versions could not be read.')
    result = {}
    for addon, version_id in pins.items():
        if addon not in ADDONS or not (version_id is None or VERSION_ID.match(str(version_id))):
            raise RuntimeError('The Sodium and Iris versions could not be read.')
        if version_id and addon in (addons or []):
            result[addon] = version_id
    return result


def versions(addon, game, loader):
    """Every version of an add-on for a game version and loader, newest first: [{id, number, type, date}]."""
    if addon not in ADDONS or loader not in LOADERS:
        return []
    return [{'id': v.get('id'), 'number': v.get('version_number'), 'type': v.get('version_type'),
             'date': v.get('date_published'),
             'sodium': next((d.get('version_id') for d in v.get('dependencies') or []
                             if d.get('project_id') == ADDONS['sodium'][0] and d.get('dependency_type') == 'required'), None)}
            for v in _versions(ADDONS[addon][0], game, loader) if VERSION_ID.match(str(v.get('id', '')))]


def available(game, loader):
    """{addon: version number or None} for a game version and loader."""
    if loader not in LOADERS:
        return {addon: None for addon in ORDER}
    result = {}
    for addon in ORDER:
        version = _newest(ADDONS[addon][0], game, loader)
        result[addon] = version.get('version_number') if version else None
    return result


def _primary(version):
    files = [f for f in version.get('files') or [] if isinstance(f, dict)]
    chosen = next((f for f in files if f.get('primary')), files[0] if files else None)
    name = (chosen or {}).get('filename') or ''
    sha512 = ((chosen or {}).get('hashes') or {}).get('sha512')
    if (not chosen or not http.allowed(chosen.get('url', '')) or not name.endswith('.jar') or '/' in name
            or name.startswith('.') or not isinstance(sha512, str) or len(sha512) != 128):
        raise RuntimeError('Modrinth listed a file Blockintosh cannot verify.')
    return chosen


def _plan(addons, game, loader, pins=None):
    """[(project ID, version)] for the add-ons and their required mods, without repeats.

    Iris goes first, because it names the exact Sodium version it works with (a newer Sodium can refuse an older
    Iris); a dependency that names a version gets that version rather than the newest one. A version the player chose
    (pins: {addon: version ID}) beats both.
    """
    chosen = {ADDONS[addon][0]: version_id for addon, version_id in (pins or {}).items() if addon in ADDONS}
    plan, seen = [], set()
    pending = [(ADDONS[addon][0], None) for addon in reversed(addons)]
    while pending:
        project, version_id = pending.pop(0)
        if project in seen:
            continue
        seen.add(project)
        version_id = chosen.get(project) or version_id
        version = pinned(version_id) if version_id else None
        if version is None or version.get('project_id') != project:
            version = _newest(project, game, loader)
        if version is None:
            name = next((title for key, (identifier, title) in ADDONS.items() if identifier == project), 'A required mod')
            raise RuntimeError(name + ' has no release for Minecraft ' + game + ' on ' + loader.capitalize() + ' yet.')
        plan.append((project, version))
        for dependency in version.get('dependencies') or []:
            if dependency.get('dependency_type') == 'required' and isinstance(dependency.get('project_id'), str):
                pending.insert(0, (dependency['project_id'], dependency.get('version_id')))
    return list(reversed(plan))


def _manifest(mods):
    try:
        value = json.loads((mods / MANIFEST).read_text())
        return value if isinstance(value, dict) and isinstance(value.get('files'), dict) else {'files': {}}
    except (OSError, ValueError):
        return {'files': {}}


def present(addons, game_directory):
    """Whether the files the add-ons were last installed with are all still in the mods folder."""
    if not addons:
        return True
    mods = Path(game_directory) / 'mods'
    files = _manifest(mods)['files']
    projects = {entry.get('project') for entry in files.values()}
    return all(ADDONS[a][0] in projects for a in addons) and all((mods / Path(n).name).is_file() for n in files)


def ensure(addons, game, loader, game_directory, emit=None, pins=None):
    """Make the mods folder hold exactly the chosen add-ons' newest files (and keep the player's own mods)."""
    emit = emit or (lambda event: None)
    mods = Path(game_directory) / 'mods'
    mods.mkdir(parents=True, exist_ok=True)
    previous = _manifest(mods)['files']
    wanted = {}
    if addons:
        emit({'type': 'progress', 'message': 'Checking ' + ' and '.join(ADDONS[a][1] for a in addons) + ' on Modrinth…'})
        for project, version in _plan(addons, game, loader, pins):
            primary = _primary(version)
            destination = mods / primary['filename']
            if destination.exists() and primary['filename'] not in previous and not http.matches(
                    destination, sha512=primary['hashes']['sha512']):
                raise RuntimeError(primary['filename'] + ' in the mods folder is not Modrinth\'s file. Remove it and try again.')
            http.download(primary['url'], destination, sha512=primary['hashes']['sha512'], size=primary.get('size'))
            wanted[primary['filename']] = {'project': project, 'version': version.get('version_number'),
                                           'sha512': primary['hashes']['sha512']}
    for name in previous:
        # earlier versions of these add-ons, or ones turned off; only files Blockintosh put there
        path = mods / Path(name).name
        if name not in wanted and path.is_file() and http.matches(path, sha512=previous[name].get('sha512')):
            path.unlink()
    (mods / MANIFEST).write_text(json.dumps({'files': wanted}, indent=2) + '\n')
    return wanted
