"""Modpacks for Java Edition: a new installation made from a Modrinth or CurseForge modpack, or from a pack file.

A pack names its game version and mod loader, lists its files and carries "overrides" (configs, resource packs, and
anything else it ships whole). Installing one makes a new installation with that version and loader, downloads each
file into the installation's game folder and unpacks the overrides there, as the Modrinth App and Prism do.

- **Modrinth** (.mrpack): modrinth.index.json lists each file with its SHA-512 and its download addresses, which the
  format limits to cdn.modrinth.com, github.com, raw.githubusercontent.com and gitlab.com. Files a pack marks as
  unsupported on the client are left out. Overrides come from overrides/ and then client-overrides/.
- **CurseForge** (.zip): manifest.json lists project and file IDs; each file's name, SHA-1 and download address come
  from CurseForge through the Blockintosh CurseForge proxy (launcher_java_curseforge.py). A file whose author allows
  downloads only on CurseForge's site can't be downloaded here: the pack installs without it and lists it, with its
  page, so the player can add it to the mods folder.

Every path a pack names stays inside the installation's game folder. If anything fails, the half-made installation
is removed again; a pack never writes into an installation that was already there.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import shutil
import tempfile
import time
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath

import launcher_java_curseforge as curseforge
import launcher_java_http as http
import launcher_java_instances as instances
import launcher_java_meta as meta

API = 'https://api.modrinth.com/v2'
SOURCES = ('modrinth', 'curseforge')
SORTS = ('relevance', 'downloads', 'follows', 'newest', 'updated')
PROJECT = re.compile(r'^[A-Za-z0-9]{8}$')
CF_FILE = re.compile(r'^[0-9]{1,10}$')
# .mrpack dependency: the launcher's loader
MRPACK_LOADERS = {'fabric-loader': 'fabric', 'quilt-loader': 'quilt', 'forge': 'forge', 'neoforge': 'neoforge'}
PACK_LIMIT = 2 * 1024 ** 3
INDEX_LIMIT = 32 * 1024 * 1024
CF_LOOKUPS = 8


# ------------------------------------------------------------------ search

def search(source='modrinth', query='', game=None, loader=None, offset=0, sort='relevance', limit=20):
    """Modpacks on Modrinth or CurseForge, optionally for one game version and loader."""
    if source not in SOURCES:
        raise RuntimeError('Unknown modpack source.')
    sort = sort if sort in SORTS else 'relevance'
    limit = max(1, min(50, int(limit)))
    offset = max(0, int(offset))
    game = meta.checked_version_id(game) if game else None
    loader = loader if loader in meta.LOADERS else None
    if source == 'curseforge':
        page = offset // limit
        result = curseforge._get('/java/search', q=str(query)[:200], type='modpacks', version=game, loader=loader,
                                 sort=curseforge.SORTS.get(sort, 'relevancy'), order='desc', page=page, pageSize=limit)
        hits = []
        for hit in (result or {}).get('results') or []:
            if not isinstance(hit, dict) or not isinstance(hit.get('id'), int):
                continue
            icon, url = hit.get('thumbnailUrl'), hit.get('websiteUrl')
            hits.append({'id': curseforge.PREFIX + str(hit['id']), 'title': str(hit.get('name') or '')[:120],
                         'description': str(hit.get('summary') or '')[:400], 'author': hit.get('author'),
                         'downloads': hit.get('downloads') or 0,
                         'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
                         'url': url if isinstance(url, str) and url.startswith('https://www.curseforge.com/') else None,
                         'categories': [c for c in hit.get('categories') or [] if isinstance(c, str)][:4],
                         'updated': hit.get('dateModified'), 'source': 'curseforge'})
        return {'total': int((result or {}).get('total') or 0), 'offset': page * limit, 'hits': hits, 'source': source}
    facets = [['project_type:modpack']]
    if game:
        facets.append(['versions:' + game])
    if loader:
        facets.append(['categories:' + loader])
    parameters = {'query': str(query)[:200], 'facets': json.dumps(facets), 'index': sort, 'offset': offset,
                  'limit': limit}
    result = http.fetch_json(API + '/search?' + urllib.parse.urlencode(parameters))
    hits = []
    for hit in result.get('hits') or []:
        if not isinstance(hit, dict) or not PROJECT.match(str(hit.get('project_id', ''))):
            continue
        icon = hit.get('icon_url')
        hits.append({'id': hit['project_id'], 'title': str(hit.get('title') or '')[:120],
                     'description': str(hit.get('description') or '')[:400], 'author': hit.get('author'),
                     'downloads': hit.get('downloads') or 0,
                     'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
                     'url': 'https://modrinth.com/modpack/' + str(hit.get('slug') or hit['project_id']),
                     'categories': [c for c in hit.get('display_categories') or [] if isinstance(c, str)][:4],
                     'updated': hit.get('date_modified'), 'source': 'modrinth'})
    return {'total': int(result.get('total_hits') or 0), 'offset': offset, 'hits': hits, 'source': source}


def versions(project):
    """A modpack's versions, newest first: [{id, number, games, loaders, type, date}]."""
    if curseforge.PROJECT.match(str(project)):
        listed = (curseforge._get('/java/project/' + curseforge.number(project) + '/files') or {}).get('data') or []
        result = []
        for item in listed:
            if not isinstance(item, dict) or not isinstance(item.get('id'), int) or not item.get('isAvailable', True):
                continue
            tags = [str(t) for t in item.get('gameVersions') or []]
            result.append({'id': str(item['id']), 'number': str(item.get('displayName') or item.get('fileName') or '')[:120],
                           'games': [t for t in tags if re.match(r'^\d', t)],
                           'loaders': [t.lower() for t in tags if t.lower() in meta.LOADERS],
                           'type': {1: 'release', 2: 'beta', 3: 'alpha'}.get(item.get('releaseType'), 'release'),
                           'date': item.get('fileDate')})
        result.sort(key=lambda v: str(v.get('date') or ''), reverse=True)
        return result
    if not PROJECT.match(str(project)):
        raise RuntimeError('That modpack could not be found.')
    listed = http.fetch_json(API + '/project/' + project + '/version')
    return [{'id': v['id'], 'number': str(v.get('version_number') or '')[:120], 'games': v.get('game_versions') or [],
             'loaders': v.get('loaders') or [], 'type': v.get('version_type') or 'release', 'date': v.get('date_published')}
            for v in listed or [] if isinstance(v, dict) and PROJECT.match(str(v.get('id', '')))]


# ------------------------------------------------------------------ install

def _curseforge_url(project, file, item):
    """A CurseForge file's download address, or None when its author allows downloads only on CurseForge's site
    (the API then refuses the address)."""
    if item.get('downloadUrl'):
        return item['downloadUrl']
    try:
        return (curseforge._get('/project/' + project + '/files/' + file + '/download-url') or {}).get('data')
    except http.Unreachable:
        raise
    except RuntimeError:
        return None


def install(project, version=None, name=None, emit=None):
    """Download a modpack version (the newest release when none is named) and make an installation from it."""
    emit = emit or (lambda event: None)
    emit({'type': 'progress', 'message': 'Finding the modpack…'})
    with tempfile.TemporaryDirectory(prefix='blockintosh-pack-', dir=meta.JAVA if meta.JAVA.is_dir() else None) as work:
        work = Path(work)
        if curseforge.PROJECT.match(str(project)):
            details = curseforge.details(project)
            listed = versions(project)
            chosen = next((v for v in listed if v['id'] == str(version)), None) if version else (
                next((v for v in listed if v['type'] == 'release'), listed[0] if listed else None))
            if chosen is None:
                raise RuntimeError('That modpack version could not be found.')
            item = (curseforge._get('/project/' + curseforge.number(project) + '/files/' + chosen['id']) or {}).get('data') or {}
            url = _curseforge_url(curseforge.number(project), chosen['id'], item)
            sha1 = next((h.get('value') for h in item.get('hashes') or [] if isinstance(h, dict) and h.get('algo') == 1), None)
            if not url:
                raise curseforge.Blocked(details['title'], details['url'])
            if not isinstance(sha1, str):
                raise RuntimeError('CurseForge listed a modpack file Blockintosh cannot verify.')
            pack = work / 'pack.zip'
            emit({'type': 'progress', 'message': 'Downloading ' + details['title'] + ' ' + chosen['number'] + '…'})
            http.download(url, pack, sha1=sha1.lower(), limit=PACK_LIMIT)
            origin = {'source': 'curseforge', 'project': project, 'version': chosen['id'], 'number': chosen['number'],
                      'title': details['title'], 'icon': details['icon'], 'url': details['url']}
        else:
            if not PROJECT.match(str(project)):
                raise RuntimeError('That modpack could not be found.')
            info = http.fetch_json(API + '/project/' + project)
            if version:
                if not PROJECT.match(str(version)):
                    raise RuntimeError('That modpack version could not be found.')
                chosen = http.fetch_json(API + '/version/' + version)
                if chosen.get('project_id') != project:
                    raise RuntimeError('That modpack version could not be found.')
            else:
                listed = [v for v in http.fetch_json(API + '/project/' + project + '/version') or [] if isinstance(v, dict)]
                chosen = next((v for v in listed if v.get('version_type') == 'release'), listed[0] if listed else None)
                if chosen is None:
                    raise RuntimeError('This modpack has no versions yet.')
            files = [f for f in chosen.get('files') or [] if isinstance(f, dict)]
            primary = next((f for f in files if f.get('primary')), files[0] if files else None)
            sha512 = ((primary or {}).get('hashes') or {}).get('sha512')
            if not primary or not str(primary.get('filename', '')).endswith('.mrpack') or not isinstance(sha512, str):
                raise RuntimeError('Modrinth listed a modpack file Blockintosh cannot verify.')
            pack = work / 'pack.mrpack'
            title = str(info.get('title') or project)[:120]
            emit({'type': 'progress', 'message': 'Downloading ' + title + ' ' + str(chosen.get('version_number') or '') + '…'})
            http.download(primary['url'], pack, sha512=sha512, size=primary.get('size'), limit=PACK_LIMIT)
            icon = info.get('icon_url')
            origin = {'source': 'modrinth', 'project': project, 'version': chosen.get('id'),
                      'number': str(chosen.get('version_number') or '')[:120], 'title': title,
                      'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
                      'url': 'https://modrinth.com/modpack/' + str(info.get('slug') or project)}
        return import_pack(pack, name or short_name(origin['title']), emit, origin)


def import_pack(path, name=None, emit=None, origin=None):
    """Make an installation from a .mrpack or a CurseForge modpack .zip on disk."""
    emit = emit or (lambda event: None)
    path = Path(path).expanduser()
    if not path.is_file():
        raise RuntimeError('That modpack file could not be found.')
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise RuntimeError('That isn\'t a modpack file Blockintosh can read.') from None
    with archive:
        names = set(archive.namelist())
        if 'modrinth.index.json' in names:
            plan = _mrpack_plan(_read_json(archive, 'modrinth.index.json'))
            plan['overrides'] = ['overrides/', 'client-overrides/']
            plan.setdefault('origin', origin or {'source': 'file', 'title': plan['title']})
        elif 'manifest.json' in names:
            plan = _curseforge_plan(_read_json(archive, 'manifest.json'))
            plan.setdefault('origin', origin or {'source': 'file', 'title': plan['title']})
        else:
            raise RuntimeError('That isn\'t a Modrinth (.mrpack) or CurseForge modpack.')
        if origin:
            plan['origin'] = origin
        return _make(archive, plan, name, emit)


def short_name(title):
    """A pack's title as an installation name (48 characters at most): "DarkRPG - RPG with Magic, …" is "DarkRPG"."""
    title = ' '.join(str(title or 'Modpack').split())
    if len(title) > 48:
        for mark in (' - ', ' | ', ' (', ' [', ': '):
            if 0 < title.find(mark) <= 48:
                title = title[:title.find(mark)]
                break
    return title[:48].strip() or 'Modpack'


def _read_json(archive, member):
    info = archive.getinfo(member)
    if info.file_size > INDEX_LIMIT:
        raise RuntimeError('The modpack\'s file list is unexpectedly large.')
    try:
        value = json.loads(archive.read(member))
    except ValueError:
        raise RuntimeError('The modpack\'s file list could not be read.') from None
    if not isinstance(value, dict):
        raise RuntimeError('The modpack\'s file list could not be read.')
    return value


def _safe(relative):
    """A pack's path as a relative POSIX path inside the game folder, or None for one that would leave it."""
    relative = str(relative or '').replace('\\', '/')
    parts = PurePosixPath(relative).parts
    if not parts or relative.startswith('/') or any(part in ('', '.', '..') for part in parts) or ':' in parts[0]:
        return None
    return PurePosixPath(*parts)


def _mrpack_plan(index):
    if index.get('game') != 'minecraft' or index.get('formatVersion') != 1:
        raise RuntimeError('This .mrpack is for a format Blockintosh doesn\'t know.')
    dependencies = index.get('dependencies') or {}
    game = dependencies.get('minecraft')
    if not game:
        raise RuntimeError('This modpack doesn\'t name its Minecraft version.')
    loader, loader_version = 'vanilla', None
    for key, value in dependencies.items():
        if key in MRPACK_LOADERS:
            loader, loader_version = MRPACK_LOADERS[key], str(value)
    downloads = []
    for entry in index.get('files') or []:
        if not isinstance(entry, dict):
            continue
        if (entry.get('env') or {}).get('client') == 'unsupported':
            continue
        target = _safe(entry.get('path'))
        sha512 = (entry.get('hashes') or {}).get('sha512')
        urls = [u for u in entry.get('downloads') or [] if isinstance(u, str)]
        if target is None:
            raise RuntimeError('The modpack names a file outside its folder: ' + str(entry.get('path')))
        if not isinstance(sha512, str) or len(sha512) != 128:
            raise RuntimeError('The modpack lists ' + target.name + ' without a SHA-512 Blockintosh can check.')
        url = next((u for u in urls if http.allowed(u)), None)
        if url is None:
            raise RuntimeError('The modpack downloads ' + target.name + ' from a site Blockintosh doesn\'t download from.')
        downloads.append({'url': url, 'path': target, 'sha512': sha512.lower(), 'size': entry.get('fileSize')})
    return {'title': str(index.get('name') or 'Modpack')[:48], 'version': str(index.get('versionId') or '')[:64],
            'game': str(game), 'loader': loader, 'loaderVersion': loader_version, 'downloads': downloads, 'manual': [],
            'curseforge': []}


def _curseforge_plan(manifest):
    if manifest.get('manifestType') != 'minecraftModpack':
        raise RuntimeError('This CurseForge file isn\'t a Minecraft modpack.')
    minecraft = manifest.get('minecraft') or {}
    game = minecraft.get('version')
    if not game:
        raise RuntimeError('This modpack doesn\'t name its Minecraft version.')
    loaders = [l for l in minecraft.get('modLoaders') or [] if isinstance(l, dict) and isinstance(l.get('id'), str)]
    chosen = next((l for l in loaders if l.get('primary')), loaders[0] if loaders else None)
    loader, loader_version = 'vanilla', None
    if chosen:
        kind, _, loader_version = chosen['id'].partition('-')
        loader = {'forge': 'forge', 'neoforge': 'neoforge', 'fabric': 'fabric', 'quilt': 'quilt'}.get(kind.lower())
        if loader is None:
            raise RuntimeError('This modpack uses ' + kind + ', which Blockintosh doesn\'t install.')
        if loader_version.startswith(str(game) + '-'):
            # "forge-1.20.1-47.2.0", and NeoForge's 1.20.1 builds
            loader_version = loader_version[len(str(game)) + 1:]
    files = []
    for entry in manifest.get('files') or []:
        if not isinstance(entry, dict) or entry.get('required') is False:
            continue
        project, file = str(entry.get('projectID', '')), str(entry.get('fileID', ''))
        if CF_FILE.match(project) and CF_FILE.match(file):
            files.append((project, file))
    overrides = _safe(manifest.get('overrides') or 'overrides')
    return {'title': str(manifest.get('name') or 'Modpack')[:48], 'version': str(manifest.get('version') or '')[:64],
            'game': str(game), 'loader': loader, 'loaderVersion': loader_version, 'downloads': [], 'manual': [],
            'curseforge': files, 'overrides': [str(overrides) + '/'] if overrides else []}


# CurseForge class: folder in the game directory
CF_FOLDERS = {6: 'mods', 12: 'resourcepacks', 6552: 'shaderpacks', 17: 'saves', 4546: 'resourcepacks'}


def _curseforge_file(project, file):
    """One CurseForge file of a pack: a download, or (author allows CurseForge's site only) a file to add by hand."""
    item = (curseforge._get('/project/' + project + '/files/' + file) or {}).get('data') or {}
    name = str(item.get('fileName') or '')
    sha1 = next((h.get('value') for h in item.get('hashes') or [] if isinstance(h, dict) and h.get('algo') == 1), None)
    if not name or '/' in name or '\\' in name or name.startswith('.'):
        raise RuntimeError('CurseForge listed a modpack file Blockintosh can\'t install (project ' + project + ').')
    folder = 'mods'
    if not name.endswith('.jar'):
        details = (curseforge._get('/project/' + project) or {}).get('data') or {}
        folder = CF_FOLDERS.get(details.get('classId'), 'mods')
    url = _curseforge_url(project, file, item)
    if not url or not http.allowed(url):
        info = curseforge.details(curseforge.PREFIX + project)
        return {'manual': {'title': info['title'], 'file': name, 'folder': folder,
                           'url': (info['url'] + '/files/' + file) if info['url'] else None}}
    if not isinstance(sha1, str) or not re.match(r'^[0-9a-f]{40}$', sha1.lower()):
        raise RuntimeError('CurseForge listed ' + name + ' without a checksum Blockintosh can verify.')
    return {'download': {'url': url, 'path': PurePosixPath(folder, name), 'sha1': sha1.lower(),
                         'size': item.get('fileLength')}}


def _loader_version(loader, game, wanted, emit):
    if loader == 'vanilla':
        return None
    listed = meta.loader_versions(loader, game)
    if not listed:
        raise RuntimeError('This modpack needs ' + loader.capitalize() + ' for Minecraft ' + game +
                           ', which Blockintosh can\'t install.')
    if wanted and any(item['id'] == wanted for item in listed):
        return wanted
    fallback = (next((item for item in listed if item['stable']), listed[0]))['id']
    if wanted:
        emit({'type': 'progress', 'message': loader.capitalize() + ' ' + wanted + ' isn\'t available, so the pack uses ' +
              fallback + '.'})
    return fallback


def _extract(archive, prefix, root):
    for member in archive.infolist():
        if member.is_dir() or not member.filename.startswith(prefix):
            continue
        relative = _safe(member.filename[len(prefix):])
        if relative is None:
            continue
        target = root / relative
        if root.resolve() not in target.resolve().parents:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, open(target, 'wb') as output:
            shutil.copyfileobj(source, output)


def _make(archive, plan, name, emit):
    game = meta.checked_version_id(plan['game'])
    meta.manifest_entry(game)
    loader_version = _loader_version(plan['loader'], game, plan['loaderVersion'], emit)
    if plan['curseforge']:
        emit({'type': 'progress', 'message': 'Finding ' + str(len(plan['curseforge'])) + ' files on CurseForge…'})
        with ThreadPoolExecutor(CF_LOOKUPS) as pool:
            for found in pool.map(lambda pair: _curseforge_file(*pair), plan['curseforge']):
                if 'download' in found:
                    plan['downloads'].append(found['download'])
                else:
                    plan['manual'].append(found['manual'])
    record = instances.create(short_name(name or plan['title']), game, plan['loader'], loader_version)
    identifier = record['id']
    root = instances.game_directory(identifier)
    try:
        items = [{'url': d['url'], 'destination': root / d['path'], 'size': d.get('size'),
                  **({'sha512': d['sha512']} if d.get('sha512') else {'sha1': d['sha1']})} for d in plan['downloads']]
        total = sum(item.get('size') or 0 for item in items)

        def progress(done, count, completed):
            emit({'type': 'download-progress', 'phase': 'downloading', 'completedBytes': min(completed, total or completed),
                  'totalBytes': total, 'completedFiles': done, 'totalFiles': count})
        emit({'type': 'progress', 'message': 'Downloading ' + str(len(items)) + ' files…'})
        http.download_all(items, progress)
        emit({'type': 'progress', 'message': 'Unpacking the modpack\'s settings and files…'})
        for prefix in plan.get('overrides') or []:
            _extract(archive, prefix, root)
        current = instances.read(identifier)
        current['modpack'] = dict(plan['origin'], packVersion=plan['version'], installed=int(time.time()),
                                  manual=plan['manual'])
        record = instances.summary(instances.write(current))
    except BaseException:
        shutil.rmtree(instances.folder(identifier), ignore_errors=True)
        raise
    emit({'type': 'installed', 'instance': identifier,
          'message': record['name'] + ' is ready' + (', but ' + str(len(plan['manual'])) + ' files need adding by hand.'
                                                     if plan['manual'] else '.')})
    return record
