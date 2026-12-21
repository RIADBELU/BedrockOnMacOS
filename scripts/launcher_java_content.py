"""Mods, resource packs and shader packs for a Java Edition installation, from Modrinth or CurseForge.

CurseForge goes through launcher_java_curseforge.py; everything below the search and the choice of file is shared.

Search uses Modrinth's API with the installation's game version (and, for mods, its loader). Install takes the newest
version that matches, preferring releases, checks Modrinth's SHA-512 and puts the file in the installation's own folder
(mods, resourcepacks or shaderpacks) with the mods it requires. Each folder's .blockintosh-content.json remembers what
came from Modrinth (project, title, version, icon) so the launcher can show it and replace it on update; files the
player added themselves are listed too. Removing moves a file to DATA/java/removed-content, never deleting it outright.
Shader packs run on Iris (launcher_java_addons.py); choosing one writes Iris's config/iris.properties.
"""
import json
import re
import shutil
import time
import urllib.parse
from pathlib import Path

import zipfile

import launcher_java_addons as addons
import launcher_java_curseforge as curseforge
import launcher_java_http as http
import launcher_java_instances as instances
import launcher_java_meta as meta
import launcher_java_identity as identity

API = addons.API
KINDS = {
    # kind: (Modrinth project type, folder, file suffixes)
    'mod': ('mod', 'mods', ('.jar',)),
    'resourcepack': ('resourcepack', 'resourcepacks', ('.zip',)),
    'shader': ('shader', 'shaderpacks', ('.zip',)),
}
SORTS = ('relevance', 'downloads', 'follows', 'newest', 'updated')
MANIFEST = '.blockintosh-content.json'
PROJECT = re.compile(r'^[A-Za-z0-9]{8}$')
SOURCES = ('modrinth', 'curseforge')
STAGING = '.blockintosh-staging'


def valid_project(project):
    return bool(PROJECT.match(str(project)) or curseforge.PROJECT.match(str(project)))


def _kind(kind):
    if kind not in KINDS:
        raise RuntimeError('Unknown kind of content.')
    return KINDS[kind]


def _loaders(kind, record):
    if kind == 'mod':
        return ['fabric', 'quilt'] if record['loader'] == 'quilt' else [record['loader']]
    if kind == 'shader':
        return ['iris', 'optifine']
    return ['minecraft']


def folder(record, kind):
    path = instances.game_directory(record['id']) / _kind(kind)[1]
    path.mkdir(parents=True, exist_ok=True)
    return path


def _installed_projects(record, kind):
    projects = {entry.get('project') for entry in _manifest(folder(record, kind)).values()}
    if kind == 'mod':
        projects |= {entry.get('project') for entry in addons._manifest(folder(record, 'mod')).get('files', {}).values()}
    return projects


def search(identifier, kind, query='', offset=0, sort='relevance', limit=24, source='modrinth'):
    record = instances.read(identifier)
    project_type = _kind(kind)[0]
    if sort not in SORTS:
        sort = 'relevance'
    if source == 'curseforge':
        result = curseforge.search(record, kind, query, offset, sort, limit)
        installed = _installed_projects(record, kind)
        for hit in result['hits']:
            hit['installed'] = hit['id'] in installed
        return dict(result, game=record['game'], loader=record['loader'], source=source)
    facets = [['project_type:' + project_type], ['versions:' + record['game']]]
    if kind == 'mod':
        facets.append(['categories:' + loader for loader in _loaders(kind, record)])
    parameters = {'query': str(query)[:200], 'facets': json.dumps(facets), 'index': sort,
                  'offset': max(0, int(offset)), 'limit': max(1, min(50, int(limit)))}
    result = http.fetch_json(API + '/search?' + urllib.parse.urlencode(parameters))
    installed = _installed_projects(record, kind)
    hits = []
    for hit in result.get('hits') or []:
        if not isinstance(hit, dict) or not PROJECT.match(str(hit.get('project_id', ''))):
            continue
        icon = hit.get('icon_url')
        hits.append({'id': hit['project_id'], 'slug': hit.get('slug'), 'title': str(hit.get('title') or '')[:120],
                     'description': str(hit.get('description') or '')[:400], 'author': hit.get('author'),
                     'downloads': hit.get('downloads') or 0, 'follows': hit.get('follows') or 0,
                     'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
                     'url': 'https://modrinth.com/' + project_type + '/' + str(hit.get('slug') or hit['project_id']),
                     'categories': [c for c in hit.get('display_categories') or [] if isinstance(c, str)][:6],
                     'updated': hit.get('date_modified'), 'installed': hit['project_id'] in installed})
    return {'total': int(result.get('total_hits') or 0), 'offset': parameters['offset'], 'hits': hits,
            'game': record['game'], 'loader': record['loader'], 'source': 'modrinth'}


def _manifest(path):
    try:
        value = json.loads((path / MANIFEST).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_manifest(path, value):
    (path / MANIFEST).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def _content_files(path, kind):
    suffixes = _kind(kind)[2]
    result = {}
    for item in sorted(path.iterdir(), key=lambda p: p.name.lower()):
        name = item.name
        base = name[:-len('.disabled')] if name.endswith('.disabled') else name
        if name.startswith('.') or item.is_symlink() or not (base.endswith(suffixes) or (kind != 'mod' and item.is_dir())):
            continue
        # If both enabled and disabled copies exist, show both rather than hiding a file.
        result[base if base not in result else name] = item
    return result


def installed(identifier, kind, identify=False):
    record = instances.read(identifier)
    path = folder(record, kind)
    known = _manifest(path)
    managed = addons._manifest(path).get('files', {}) if kind == 'mod' else {}
    active = shader_in_use(record) if kind == 'shader' else None
    files = _content_files(path, kind)
    tracked = {**managed, **known}
    tracked = {key: tracked.get(key, tracked.get(key[:-len('.disabled')], {}) if key.endswith('.disabled') else {}) for key in files}
    if identify:
        identity.enrich(record, path, kind, files, tracked)
    identities, pending, _ = identity.local(record, path, kind, files, tracked)
    entries = []
    for base, item in files.items():
        name = item.name
        disabled = name.endswith('.disabled')
        entry = identities.get(base, {})
        entries.append({'file': name, 'title': entry.get('title') or Path(base).stem, 'project': entry.get('project'),
                        'version': entry.get('version'), 'icon': entry.get('icon'), 'dependency': entry.get('dependency', False),
                        'aliases': entry.get('aliases') or [], 'summary': entry.get('summary'), 'url': entry.get('url'),
                        'downloads': entry.get('downloads'), 'identitySource': entry.get('identitySource'),
                        'managed': (name[:-len('.disabled')] if disabled else name) in managed, 'enabled': not disabled, 'active': kind == 'shader' and name == active,
                        'size': item.stat().st_size if item.is_file() else None})
    return {'kind': kind, 'folder': str(path), 'entries': entries, 'loader': record['loader'],
            'needsIdentification': bool(pending),
            'addons': record.get('addons') or [], 'detectedAddons': addons.detected(instances.game_directory(identifier))}


def _newest(project, record, kind):
    loaders = _loaders(kind, record)
    query = urllib.parse.urlencode({'loaders': json.dumps(loaders), 'game_versions': json.dumps([record['game']])})
    listed = http.fetch_json(API + '/project/' + project + '/version?' + query)
    if not listed and kind != 'mod':
        # packs often list only the versions they were tested on; take the newest one for any version
        listed = http.fetch_json(API + '/project/' + project + '/version?' + urllib.parse.urlencode(
            {'loaders': json.dumps(loaders)}))
    listed = [v for v in listed or [] if isinstance(v, dict)]
    return next((v for v in listed if v.get('version_type') == 'release'), listed[0] if listed else None)


def _file(version, kind):
    files = [f for f in version.get('files') or [] if isinstance(f, dict)]
    chosen = next((f for f in files if f.get('primary')), files[0] if files else None)
    name = (chosen or {}).get('filename') or ''
    sha512 = ((chosen or {}).get('hashes') or {}).get('sha512')
    if (not chosen or not http.allowed(chosen.get('url', '')) or not name.endswith(_kind(kind)[2]) or '/' in name
            or '\\' in name or name.startswith('.') or not isinstance(sha512, str) or len(sha512) != 128):
        raise RuntimeError('Modrinth listed a file Blockintosh cannot verify.')
    return chosen


def _release(project, record, kind, pinned=None):
    """The file to install for a project, as {project, version, file, url, hashes, size, dependencies}."""
    if curseforge.PROJECT.match(str(project)):
        return curseforge.newest(project, record, kind)
    version = addons.pinned(pinned) if pinned else None
    if version is None or version.get('project_id') != project:
        version = _newest(project, record, kind)
    if version is None:
        return None
    chosen = _file(version, kind)
    dependencies = []
    if kind == 'mod':
        dependencies = [(d['project_id'], d.get('version_id')) for d in version.get('dependencies') or []
                        if d.get('dependency_type') == 'required' and PROJECT.match(str(d.get('project_id', '')))]
    return {'project': project, 'version': version.get('version_number'), 'file': chosen['filename'],
            'url': chosen['url'], 'hashes': {'sha512': chosen['hashes']['sha512']}, 'size': chosen.get('size'),
            'dependencies': dependencies}


def _details(project):
    if curseforge.PROJECT.match(str(project)):
        return curseforge.details(project)
    value = http.fetch_json(API + '/project/' + project)
    icon = value.get('icon_url')
    return {'title': str(value.get('title') or project)[:120], 'icon': icon if isinstance(icon, str) and http.allowed(icon) else None}


def project_detail(project, identifier=None, kind=None):
    """Read-only project overview, shared by content and modpack browsers."""
    if not valid_project(project):
        raise RuntimeError('Invalid project.')
    if curseforge.PROJECT.match(project):
        value = (curseforge._get('/project/' + curseforge.number(project)) or {}).get('data') or {}
        description = ''
        try:
            raw = (curseforge._get('/project/' + curseforge.number(project) + '/description') or {}).get('data')
            if isinstance(raw, dict):
                raw = raw.get('description')
            if isinstance(raw, str):
                description = raw
        except RuntimeError:
            pass
        gallery = value.get('screenshots') or []
        body = description or value.get('summary') or ''
        is_html = bool(description)
        base_url = (value.get('links') or {}).get('websiteUrl') or 'https://www.curseforge.com/'
        images = [item.get('url') for item in gallery if isinstance(item, dict)]
    else:
        value = http.fetch_json(API + '/project/' + project)
        body = value.get('body') or value.get('description') or ''
        is_html = False
        base_url = 'https://modrinth.com/' + str(value.get('project_type') or 'mod') + '/' + str(value.get('slug') or project)
        images = [item.get('url') for item in value.get('gallery') or [] if isinstance(item, dict)]
    from launcher_java_description import render_description
    body = str(body)[:100000]
    result = {'body': body, 'bodyHTML': render_description(body, is_html=is_html, base_url=base_url), 'images': [url for url in images if isinstance(url, str) and http.allowed(url)][:12]}
    if identifier and kind in KINDS:
        record = instances.read(identifier)
        try:
            if curseforge.PROJECT.match(project):
                loader = curseforge._search_loader(kind, record['loader'])
                listed = curseforge._files(project, record['game'], loader)
                result['versions'] = [{'name': str(item.get('displayName') or item.get('fileName') or ''),
                                       'dependencies': sum(dep.get('relationType') == 3 for dep in item.get('dependencies') or [])}
                                      for item in listed[:20]]
            else:
                query = urllib.parse.urlencode({'loaders': json.dumps(_loaders(kind, record)), 'game_versions': json.dumps([record['game']])})
                listed = http.fetch_json(API + '/project/' + project + '/version?' + query)
                result['versions'] = [{'name': str(item.get('version_number') or item.get('name') or ''),
                                       'dependencies': sum(dep.get('dependency_type') == 'required' for dep in item.get('dependencies') or [])}
                                      for item in (listed or [])[:20]]
        except RuntimeError:
            pass  # Details remain useful while the releases endpoint is unavailable.
    return result


def mod_id(path):
    """A mod jar's own ID (fabric.mod.json or quilt.mod.json), which is the same whichever site it came from."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if 'quilt.mod.json' in names:
                value = json.loads(archive.read('quilt.mod.json')).get('quilt_loader', {}).get('id')
                if isinstance(value, str):
                    return value
            if 'fabric.mod.json' in names:
                value = json.loads(archive.read('fabric.mod.json'), strict=False).get('id')
                return value if isinstance(value, str) else None
    except (OSError, ValueError, zipfile.BadZipFile, AttributeError):
        return None
    return None


def _mod_ids(path, skip):
    """{mod ID: file} for the jars in a mods folder (turned-off ones too), leaving out the files in skip."""
    found = {}
    for item in path.iterdir():
        name = item.name[:-len('.disabled')] if item.name.endswith('.disabled') else item.name
        if item.is_file() and name.endswith('.jar') and name not in skip:
            identifier = mod_id(item)
            if identifier:
                found[identifier] = item.name
    return found


def install(identifier, kind, project, emit=None):
    """Install a Modrinth or CurseForge project (and, for a mod, the mods it requires) into the installation.

    A mod that is already there, from either site or added by the player, is recognised by its own mod ID: a required
    mod that's already present is left as it is, and installing a mod twice says where it already is.
    """
    emit = emit or (lambda event: None)
    if not valid_project(project):
        raise RuntimeError('That project could not be found.')
    record = instances.read(identifier)
    if kind == 'mod' and record['loader'] == 'vanilla':
        raise RuntimeError('Mods need a mod loader. Change this installation\'s mod loader first.')
    if kind == 'shader' and 'iris' not in set((record.get('addons') or []) + addons.detected(instances.game_directory(identifier))):
        raise RuntimeError('Shader packs need Iris. Turn on Iris for this installation first.')
    path = folder(record, kind)
    known = _manifest(path)
    managed = set(addons._manifest(path).get('files', {})) if kind == 'mod' else set()
    managed_projects = {e.get('project') for e in addons._manifest(path).get('files', {}).values()} if kind == 'mod' else set()
    staging = path / STAGING
    done, pending, added = set(), [(project, False, None)], []
    try:
        while pending:
            current, dependency, pinned = pending.pop(0)
            if current in done or current in managed_projects:
                continue
            done.add(current)
            release = _release(current, record, kind, pinned)
            if release is None:
                raise RuntimeError('This has no version for Minecraft ' + record['game'] +
                                   (' on ' + record['loader'].capitalize() if kind == 'mod' else '') + '.')
            name = release['file']
            if (not name.endswith(_kind(kind)[2]) or '/' in name or '\\' in name or name.startswith('.')
                    or not http.allowed(release['url'])):
                raise RuntimeError('That download is not a file Blockintosh can install.')
            info = _details(current)
            emit({'type': 'progress', 'message': 'Downloading ' + info['title'] + ' ' + str(release['version'] or '') + '…'})
            replaced = {n for n, e in known.items() if e.get('project') == current}
            destination = path / name
            elsewhere = name in managed or (name in known and known[name].get('project') != current)
            if destination.exists() and elsewhere:
                # the same file is already here: with the installation's Sodium and Iris, or from the other site
                if dependency:
                    continue
                raise RuntimeError(info['title'] + ' is already in this installation (' + name + ').')
            if destination.exists() and name not in known and name not in managed and not http.matches(destination, **release['hashes']):
                if dependency:
                    continue
                raise RuntimeError(name + ' is already in the folder and isn\'t this file. Remove it first.')
            staged = staging / name
            http.download(release['url'], staged, size=release['size'], **release['hashes'])
            if kind == 'mod':
                own = mod_id(staged)
                present = _mod_ids(path, replaced | {name}) if own else {}
                if own and own in present:
                    staged.unlink()
                    if dependency:
                        continue  # the required mod is already here, from wherever it came
                    raise RuntimeError(info['title'] + ' is already in this installation (' + present[own] + ').')
            for old in replaced:
                for item in (path / old, path / (old + '.disabled')):
                    if item.is_file() and old != name:
                        item.unlink()
                known.pop(old, None)
            staged.replace(destination)
            known[name] = {'project': current, 'title': info['title'], 'version': release['version'],
                           'dependency': dependency, 'icon': info['icon'], 'installed': int(time.time()),
                           **{k: v for k, v in release['hashes'].items()}}
            added.append(name)
            pending.extend((required, True, pin) for required, pin in release['dependencies'])
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        _write_manifest(path, known)
    if kind == 'shader' and added and not shader_in_use(record):
        use_shader(identifier, added[0])
    return {'installed': added, **installed(identifier, kind)}


def _entry_path(record, kind, name):
    if not isinstance(name, str) or '/' in name or '\\' in name or name in ('', '.', '..') or name.startswith('.'):
        raise RuntimeError('That file is not in this installation.')
    path = folder(record, kind) / name
    if not (path.is_file() or path.is_dir()) or path.is_symlink():
        raise RuntimeError('That file is not in this installation.')
    return path


def remove(identifier, kind, name):
    record = instances.read(identifier)
    path = _entry_path(record, kind, name)
    base = name[:-len('.disabled')] if name.endswith('.disabled') else name
    if kind == 'mod' and base in addons._manifest(path.parent).get('files', {}):
        raise RuntimeError('Sodium and Iris come with the installation. Turn them off in its settings.')
    removed = meta.JAVA / 'removed-content' / record['id']
    removed.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(removed / (str(int(time.time())) + '-' + name)))
    known = _manifest(path.parent)
    if known.pop(base, None) is not None:
        _write_manifest(path.parent, known)
    if kind == 'shader' and shader_in_use(record) == name:
        use_shader(identifier, None)
    return installed(identifier, kind)


def toggle(identifier, kind, name, enabled):
    """Mods and packs can be turned off without removing them (name.disabled), as other launchers do."""
    record = instances.read(identifier)
    path = _entry_path(record, kind, name)
    if not path.is_file():
        raise RuntimeError('Only files can be turned off.')
    if enabled and name.endswith('.disabled'):
        path.rename(path.with_name(name[:-len('.disabled')]))
    elif not enabled and not name.endswith('.disabled'):
        path.rename(path.with_name(name + '.disabled'))
    return installed(identifier, kind)


# Iris's choice of shader pack (config/iris.properties: shaderPack, enableShaders)

def _iris_properties(record):
    return instances.game_directory(record['id']) / 'config' / 'iris.properties'


def _read_properties(path):
    values = {}
    try:
        for line in path.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


def shader_in_use(record):
    values = _read_properties(_iris_properties(record))
    if values.get('enableShaders', 'true') != 'true':
        return None
    return values.get('shaderPack') or None


def use_shader(identifier, name):
    """Make a shader pack Iris's choice (None turns shaders off); the game picks it up when it starts."""
    record = instances.read(identifier)
    if name:
        _entry_path(record, 'shader', name)
    path = _iris_properties(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    values = _read_properties(path)
    if name:
        values.update(shaderPack=name, enableShaders='true')
    else:
        values['enableShaders'] = 'false'
    path.write_text('# Written by Blockintosh and Iris\n' + ''.join(k + '=' + v + '\n' for k, v in sorted(values.items())))
    return installed(identifier, 'shader')
