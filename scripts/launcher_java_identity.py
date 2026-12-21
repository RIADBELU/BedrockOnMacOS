"""Read-only identity discovery for installed Java content, separate from installation ownership.

The launcher-owned manifest remains authoritative for files Blockintosh installed.
Imported metadata and API matches are display-only and never written into other launchers.
"""
import json
import re
import sqlite3
import struct
import time
import urllib.parse
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

try:
    import tomllib
except ImportError:  # The packaged launcher uses Python 3.13, but older dev Pythons can still scan JSON.
    tomllib = None

import launcher_java_http as http
import launcher_java_curseforge as cf
import launcher_java_meta as meta
from launcher_profiles import atomic_json

MR = 'https://api.modrinth.com/v2'
ID = re.compile(r'^[A-Za-z0-9]{8}$')
LIMIT = 512 * 1024
MAX_FILE = 256 * 1024 * 1024
TTL = 7 * 86400
MISS_TTL = 86400
RETRY_TTL = 300


def _text(value, limit=240):
    return str(value).strip()[:limit] if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def _icon(value):
    return value if isinstance(value, str) and http.allowed(value) else None


def _json(path, limit=LIMIT):
    try:
        if path.is_file() and path.stat().st_size <= limit:
            return json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    return {}


def _signature(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def _digest(path, algorithm):
    try:
        return http.file_digest(path, algorithm)
    except (OSError, ValueError):
        return None


def _verified(path, algorithm, expected):
    length = {'sha1': 40, 'sha512': 128, 'sha256': 64}.get(algorithm)
    if not length or not isinstance(expected, str) or not re.fullmatch('[a-fA-F0-9]{%d}' % length, expected):
        return False
    return _digest(path, algorithm) == expected.lower()



def _read_zip(archive, name):
    try:
        info = archive.getinfo(name)
        if info.file_size <= LIMIT:
            return archive.read(info).decode('utf-8-sig')
    except (KeyError, UnicodeError, OSError, RuntimeError, zipfile.BadZipFile):
        pass
    return ''


def _embedded(path, kind):
    if kind != 'mod' or not path.is_file():
        return {}
    try:
        with zipfile.ZipFile(path) as archive:
            for name in ('fabric.mod.json', 'quilt.mod.json', 'META-INF/neoforge.mods.toml', 'META-INF/mods.toml', 'mcmod.info'):
                raw = _read_zip(archive, name)
                if not raw:
                    continue
                try:
                    if name.endswith('.toml'):
                        if tomllib is None:
                            continue
                        data = (tomllib.loads(raw).get('mods') or [{}])[0]
                        title, version = data.get('displayName'), data.get('version')
                    else:
                        data = json.loads(raw, strict=False)
                        if name == 'quilt.mod.json':
                            data = data.get('quilt_loader', {})
                            title, version = (data.get('metadata') or {}).get('name'), data.get('version')
                        else:
                            if isinstance(data, dict) and 'modList' in data:
                                data = data['modList']
                            if isinstance(data, list):
                                data = data[0] if data else {}
                            title, version = data.get('name'), data.get('version')
                    version = _text(version)
                    if version and '${' in version:
                        version = None
                    if title:
                        return {'title': _text(title), 'version': version, 'identitySource': 'local'}
                except (ValueError, TypeError, AttributeError, IndexError):
                    continue
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
        pass
    return {}


def _packwiz(folder, files):
    """Prism, Freesm, PolyMC, MultiMC and standalone packwiz sidecars."""
    result = {}
    if tomllib is None:
        return result
    for directory in (folder / '.index', folder):
        if not directory.is_dir() or directory.is_symlink():
            continue
        for sidecar in directory.glob('*.pw.toml'):
            try:
                if sidecar.is_symlink() or sidecar.stat().st_size > LIMIT:
                    continue
                data = tomllib.loads(sidecar.read_text())
                filename = data.get('filename')
                if not isinstance(filename, str) or filename not in files:
                    continue
                info = data.get('download') or {}
                if not _verified(files[filename], info.get('hash-format'), info.get('hash')):
                    continue
                update = data.get('update') or {}
                mr, curse = update.get('modrinth') or {}, update.get('curseforge') or {}
                project = mr.get('mod-id')
                if not isinstance(project, str) or not ID.fullmatch(project):
                    project = 'cf:' + str(curse.get('project-id'))
                    if not cf.PROJECT.fullmatch(project):
                        project = None
                result[filename] = {'title': _text(data.get('name')), 'project': project,
                                    'version': _text(data.get('x-prismlauncher-version-number')),
                                    'identitySource': 'index'}
            except (OSError, ValueError, TypeError, AttributeError):
                continue
    return result


def _mrpack_index(game, folder, files):
    result = {}
    candidates = (game / 'modrinth.index.json', game.parent / 'mrpack' / 'modrinth.index.json')
    for index in candidates:
        value = _json(index, 16 * 1024 * 1024)
        if not isinstance(value, dict):
            continue
        for item in value.get('files') or []:
            if not isinstance(item, dict):
                continue
            relative = item.get('path')
            if not isinstance(relative, str) or '/' not in relative:
                continue
            directory, filename = relative.rsplit('/', 1)
            if directory != folder.name or filename not in files:
                continue
            hashes = item.get('hashes') or {}
            algorithm = 'sha512' if hashes.get('sha512') else 'sha1'
            if not _verified(files[filename], algorithm, hashes.get(algorithm)):
                continue
            for url in item.get('downloads') or []:
                if not isinstance(url, str):
                    continue
                try:
                    parsed = urllib.parse.urlsplit(url)
                    hostname = parsed.hostname
                except ValueError:
                    continue
                match = re.fullmatch(r'/data/([A-Za-z0-9]{8})/versions/([A-Za-z0-9]{8})/[^/]+', parsed.path)
                if parsed.scheme == 'https' and hostname == 'cdn.modrinth.com' and match:
                    result[filename] = {'project': match[1], 'identitySource': 'index'}
                    break
    return result


def _curse_index(game, files):
    result = {}
    data = _json(game / 'minecraftinstance.json', 16 * 1024 * 1024)
    if not isinstance(data, dict):
        return result
    for addon in data.get('installedAddons') or []:
        if not isinstance(addon, dict):
            continue
        item = addon.get('installedFile') or {}
        if not isinstance(item, dict):
            continue
        filename = item.get('fileNameOnDisk') or item.get('fileName')
        if not isinstance(filename, str) or filename not in files:
            continue
        sha1 = _cf_sha1(item)
        if not _verified(files[filename], 'sha1', sha1):
            continue
        project = 'cf:' + str(addon.get('addonID') or addon.get('addonId') or addon.get('id') or item.get('modId'))
        if not cf.PROJECT.fullmatch(project):
            continue
        result[filename] = {'title': _text(addon.get('name')), 'project': project,
                            'version': _text(item.get('displayName')), 'identitySource': 'index'}
    return result


def _cf_sha1(item):
    for digest in item.get('hashes') or []:
        if isinstance(digest, dict) and digest.get('algo') in (1, 'sha1', 'Sha1'):
            return digest.get('value')
    return item.get('sha1')


def _mr_version_hashes(version):
    for item in version.get('files') or []:
        if isinstance(item, dict):
            hashes = item.get('hashes') or {}
            for algorithm in ('sha512', 'sha1'):
                digest = hashes.get(algorithm)
                if isinstance(digest, str):
                    yield algorithm, digest.lower()


def _mr_info(version, project=None, source='modrinth'):
    project = project or {}
    pid = version.get('project_id')
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        return {}
    return {'project': pid, 'title': _text(project.get('title')),
            'version': _text(version.get('version_number')), 'icon': _icon(project.get('icon_url')),
            'summary': _text(project.get('description'), 400),
            'downloads': project.get('downloads') if isinstance(project.get('downloads'), int) else None,
            'url': 'https://modrinth.com/' + str(project.get('project_type') or 'project') + '/' + pid,
            'identitySource': source}


def _modrinth_db(game, files):
    """Read only Modrinth's cache entries for actual matching file hashes, never accounts/settings."""
    database = game.parent.parent / 'app.db'
    if not database.is_file() or game.parent.name != 'profiles' or not files:
        return {}
    result = {}
    hashes = {_digest(path, 'sha1'): name for name, path in files.items()}
    hashes.pop(None, None)
    try:
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0.5)) as db:
            db.execute('PRAGMA query_only=ON')
            # JSON text and current SQLite JSONB are both decoded by SQLite's json function.
            versions = {}
            for (raw,) in db.execute("SELECT json(data) FROM cache WHERE data_type IN ('version','version_v3') AND data IS NOT NULL ORDER BY expires DESC LIMIT 2500"):
                try:
                    version = json.loads(raw)
                    if not isinstance(version, dict):
                        continue
                    for algo, digest in _mr_version_hashes(version):
                        if algo == 'sha1' and digest in hashes:
                            versions[hashes[digest]] = version
                except (ValueError, AttributeError, TypeError):
                    continue
            projects = {}
            ids = {v.get('project_id') for v in versions.values() if isinstance(v.get('project_id'), str)}
            for pid in ids:
                row = db.execute("SELECT json(data) FROM cache WHERE data_type='project' AND id=? LIMIT 1", (pid,)).fetchone()
                if row:
                    try:
                        projects[pid] = json.loads(row[0])
                    except ValueError:
                        pass
            for name, version in versions.items():
                result[name] = _mr_info(version, projects.get(version.get('project_id')), 'index')
    except (sqlite3.Error, OSError, TypeError, ValueError):
        pass
    return result


def _merge(*entries):
    data = {}
    for entry in entries:
        data.update({k: v for k, v in entry.items() if v is not None and v != ''})
    return data


def _cache_path(identifier, kind):
    return meta.JAVA / 'content-identities' / identifier / (kind + '.json')


def local(record, folder, kind, files, known):
    """Fast local rows. Return valid cached metadata and which files need network enrichment."""
    cache = _json(_cache_path(record['id'], kind), 16 * 1024 * 1024)
    cache = cache if isinstance(cache, dict) else {}
    external = {name: path for name, path in files.items() if path.is_file() and not path.is_symlink()}
    indices = _mrpack_index(folder.parent, folder, external)
    indices.update(_packwiz(folder, external))
    if (folder.parent / 'minecraftinstance.json').is_file():
        indices.update(_curse_index(folder.parent, external))
    if (record.get('linked') or {}).get('source') == 'Modrinth App':
        indices.update(_modrinth_db(folder.parent, external))
    details, pending = {}, {}
    now = time.time()
    for name, path in files.items():
        try:
            signature = _signature(path)
        except OSError:
            continue
        cached = cache.get(name, {})
        valid = isinstance(cached, dict) and cached.get('signature') == signature
        info = _merge(_embedded(path, kind), indices.get(name, {}), cached.get('info', {}) if valid else {}, known.get(name, {}))
        if known.get(name, {}).get('project'):
            info['identitySource'] = 'blockintosh'
        details[name] = info
        # Only unknown/missing metadata needs looking up. Preserve original ownership.
        if name in external and signature[0] <= MAX_FILE and not (info.get('project') and info.get('icon') and info.get('title') and info.get('version')):
            if not valid or cached.get('retryAfter', 0) <= now:
                pending[name] = (path, signature, info)
    return details, pending, cache


def _chunks(items, size=100):
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start:start + size]


def murmur2(data):
    """CurseForge's unsigned MurmurHash2, seed 1, excluding four ASCII whitespace bytes."""
    data = data.translate(None, b'\t\n\r ')
    m, mask = 0x5bd1e995, 0xffffffff
    h = (1 ^ len(data)) & mask
    end = len(data) & ~3
    for (k,) in struct.iter_unpack('<I', memoryview(data)[:end]):
        k = (k * m) & mask
        k ^= k >> 24
        k = (k * m) & mask
        h = ((h * m) & mask) ^ k
    if end < len(data):
        h ^= int.from_bytes(data[end:], 'little')
        h = (h * m) & mask
    h ^= h >> 13
    h = (h * m) & mask
    return (h ^ (h >> 15)) & mask


def _mr_lookup(hashes, kind):
    versions = {}
    for batch in _chunks(hashes, 100):
        value = http.post_json(MR + '/version_files', {'hashes': batch, 'algorithm': 'sha512'}, timeout=8)
        if isinstance(value, dict):
            for digest, version in value.items():
                if digest in batch and isinstance(version, dict) and ('sha512', digest) in set(_mr_version_hashes(version)):
                    versions[digest] = version
    projects = {}
    ids = {v.get('project_id') for v in versions.values() if isinstance(v.get('project_id'), str) and ID.fullmatch(v['project_id'])}
    for batch in _chunks(ids, 50):
        rows = http.fetch_json(MR + '/projects?' + urllib.parse.urlencode({'ids': json.dumps(batch)}), timeout=8)
        for p in rows if isinstance(rows, list) else []:
            if isinstance(p, dict) and p.get('id') in batch and p.get('project_type') == kind:
                projects[p['id']] = p
    return {digest: _mr_info(v, projects[v['project_id']]) for digest, v in versions.items() if v.get('project_id') in projects}


def _cf_lookup(files, kind, verified=None):
    # Index-derived CurseForge IDs avoid computing the expensive fingerprint where possible;
    # still verify the returned exact match using SHA-1, since Murmur2 alone is collision-prone.
    verified = verified or {}
    fps = {}
    matches = {name: (info['project'], {'displayName': info.get('version')})
               for name, info in verified.items() if name in files and cf.PROJECT.fullmatch(str(info.get('project')))}
    for name, path in files.items():
        if name in matches:
            continue
        try:
            if path.stat().st_size <= MAX_FILE:
                fp = murmur2(path.read_bytes())
                fps.setdefault(fp, []).append((name, path))
        except OSError:
            continue
    for batch in _chunks(fps, 100):
        value = http.post_json(cf.API + '/java/fingerprints', {'fingerprints': batch}, timeout=8)
        payload = value.get('data') if isinstance(value, dict) else None
        if not isinstance(payload, dict):
            continue
        for match in payload.get('exactMatches') or []:
            if not isinstance(match, dict):
                continue
            item = match.get('file') or {}
            fp = item.get('fileFingerprint')
            pid = item.get('modId') or match.get('id')
            project = 'cf:' + str(pid)
            if fp not in fps or not cf.PROJECT.fullmatch(project):
                continue
            for name, path in fps[fp]:
                if _verified(path, 'sha1', _cf_sha1(item)):
                    matches[name] = (project, item)
    def get_project(project):
        try:
            data = (http.fetch_json(cf.API + '/project/' + cf.number(project), timeout=5) or {}).get('data') or {}
            expected_class = {'mod': 6, 'resourcepack': 12, 'shader': 6552}[kind]
            if data.get('gameId') != 432 or data.get('classId') != expected_class:
                return {}
            return {'title': _text(data.get('name')), 'icon': _icon((data.get('logo') or {}).get('thumbnailUrl')),
                    'summary': _text(data.get('summary'), 400), 'url': (data.get('links') or {}).get('websiteUrl'),
                    'downloads': data.get('downloadCount')}
        except (RuntimeError, ValueError, OSError):
            return {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        projects = list({project for project, _ in matches.values()})
        details = dict(zip(projects, executor.map(get_project, projects)))
    return {name: _merge(details[project], {'project': project, 'version': _text(item.get('displayName')),
                                           'identitySource': 'curseforge'})
            for name, (project, item) in matches.items() if details.get(project)}


def enrich(record, folder, kind, files, known):
    _, pending, cache = local(record, folder, kind, files, known)
    if not pending:
        return
    hashes = {}
    for name, (path, signature, info) in pending.items():
        digest = _digest(path, 'sha512')
        if digest:
            hashes.setdefault(digest, []).append(name)
    identified = {}
    failed = False
    try:
        for digest, info in _mr_lookup(hashes, kind).items():
            for name in hashes.get(digest, []):
                identified[name] = info
    except (RuntimeError, OSError, ValueError, TypeError, AttributeError):
        failed = True
    # A verified Modrinth match needs no second request. CurseForge is tried for the remainder.
    remaining = {name: path for name, (path, _, _) in pending.items() if name not in identified}
    # Do not fingerprint an already verified Modrinth index entry when Modrinth is temporarily unavailable.
    if failed:
        remaining = {name: path for name, path in remaining.items()
                     if not ID.fullmatch(str(pending[name][2].get('project')))}
    if remaining:
        try:
            verified = {name: info for name, (_, _, info) in pending.items()
                        if info.get('identitySource') in ('index', 'blockintosh') and info.get('project')}
            identified.update(_cf_lookup(remaining, kind, verified))
        except (RuntimeError, OSError, ValueError, TypeError, AttributeError):
            failed = True
    now = time.time()
    for name, (path, signature, local_info) in pending.items():
        try:
            if _signature(path) != signature:
                continue
        except OSError:
            continue
        online = identified.get(name, {})
        # Do not overwrite the identity of a file tracked by a managed manifest.
        if local_info.get('project') and online.get('project') and local_info['project'] != online['project']:
            online['aliases'] = [online['project']]
            online['project'] = local_info['project']
        cache[name] = {'signature': signature, 'info': online,
                       'retryAfter': now + (TTL if online else RETRY_TTL if failed else MISS_TTL)}
    cache = {name: value for name, value in cache.items() if name in files}
    try:
        atomic_json(_cache_path(record['id'], kind), cache)
    except OSError:
        pass
