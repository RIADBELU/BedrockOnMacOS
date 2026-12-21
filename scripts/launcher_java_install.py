"""Install a Java Edition version into the shared meta folder: client jar, libraries, natives, assets, log config.

Files are shared between instances (meta/libraries, meta/assets, meta/versions), as in the Modrinth App, and each is
checked against the SHA-1 Mojang's metadata gives before it is used. An installed version is recorded in
meta/versions/<id>/installed.json; a repair downloads anything missing or changed again.

Forge and NeoForge (1.13 and later) also run their installer's steps once the files are here
(launcher_java_processors.py), which needs the Java the game plays with.
"""
import json
import shutil
import zipfile
from pathlib import Path

import launcher_java_http as http
import launcher_java_meta as meta
import launcher_java_processors as processors

RESOURCES = 'https://resources.download.minecraft.net/'


def _library_items(files):
    items = []
    for file in files:
        destination = meta.LIBRARIES / file['path']
        if not file.get('url'):
            if destination.is_file():
                continue
            raise RuntimeError('A library has no download: ' + file['path'])
        if not file.get('sha1') and file.get('size') is None:
            # (Maven libraries some loaders list without a digest: their own Maven's SHA-1 is not fetched here)
            if destination.is_file():
                continue
            items.append({'url': file['url'], 'destination': destination, 'limit': 256 * 1024 * 1024,
                          'unverified': True})
            continue
        items.append({'url': file['url'], 'destination': destination, 'sha1': file.get('sha1'),
                      'size': file.get('size')})
    return items


def _extract_natives(files, folder):
    """Old-style natives jars, unpacked into the version's natives folder (META-INF and listed paths left out)."""
    folder.mkdir(parents=True, exist_ok=True)
    root = folder.resolve()
    for file in files:
        excluded = tuple(file.get('exclude') or ()) + ('META-INF/',)
        with zipfile.ZipFile(meta.LIBRARIES / file['path']) as archive:
            for member in archive.infolist():
                if member.is_dir() or member.filename.startswith(excluded):
                    continue
                target = (folder / member.filename).resolve()
                if root not in target.parents:
                    raise RuntimeError('A natives library has an unsafe path.')
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, open(target, 'wb') as output:
                    shutil.copyfileobj(source, output)


def asset_items(info):
    index = info.get('assetIndex') or {}
    if not index.get('id') or not index.get('url'):
        raise RuntimeError('This Minecraft version names no assets.')
    index_path = meta.ASSETS / 'indexes' / (meta.checked_version_id(index['id']) + '.json')
    http.download(index['url'], index_path, sha1=index.get('sha1'), size=index.get('size'))
    objects = json.loads(index_path.read_text())
    items, seen = [], set()
    for name, entry in (objects.get('objects') or {}).items():
        digest = entry.get('hash', '')
        if len(digest) != 40 or not all(c in '0123456789abcdef' for c in digest) or digest in seen:
            continue
        seen.add(digest)
        items.append({'url': RESOURCES + digest[:2] + '/' + digest, 'destination': meta.ASSETS / 'objects' / digest[:2] / digest,
                      'sha1': digest, 'size': entry.get('size')})
    return objects, items


def _legacy_assets(objects, index_id, game_directory=None):
    """Pre-1.7 asset layouts: a virtual copy by name, or the instance's resources folder."""
    targets = []
    if objects.get('virtual'):
        targets.append(meta.ASSETS / 'virtual' / index_id)
    if objects.get('map_to_resources') and game_directory:
        targets.append(Path(game_directory) / 'resources')
    for target in targets:
        for name, entry in (objects.get('objects') or {}).items():
            destination = target / name
            if '..' in Path(name).parts or Path(name).is_absolute():
                continue
            source = meta.ASSETS / 'objects' / entry['hash'][:2] / entry['hash']
            if not destination.is_file():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)


def install(info, emit=None, game_directory=None, java=None):
    """Download everything the version needs, and run Forge's or NeoForge's installer steps with java.
    emit gets download-progress events."""
    if processors.needed(info) and not java:
        raise RuntimeError('Installing this mod loader needs Java.')
    emit = emit or (lambda event: None)
    version_id = meta.checked_version_id(info['id'])
    folder = meta.VERSIONS / version_id
    client = (info.get('downloads') or {}).get('client') or {}
    jar_id = meta.checked_version_id(info.get('inheritsFrom') or version_id)
    jar = meta.VERSIONS / jar_id / (jar_id + '.jar')
    classpath, natives = meta.resolve_libraries(info)
    items = []
    if client.get('url'):
        items.append({'url': client['url'], 'destination': jar, 'sha1': client.get('sha1'), 'size': client.get('size')})
    elif not jar.is_file():
        raise RuntimeError('This Minecraft version has no game download.')
    items += _library_items(classpath + natives + meta.processor_libraries(info))
    logging = ((info.get('logging') or {}).get('client') or {}).get('file') or {}
    if logging.get('url') and logging.get('id'):
        items.append({'url': logging['url'], 'destination': meta.LOG_CONFIGS / meta.checked_version_id(logging['id']),
                      'sha1': logging.get('sha1'), 'size': logging.get('size')})
    emit({'type': 'download-progress', 'phase': 'preparing', 'completedBytes': 0, 'totalBytes': 0})
    objects, assets = asset_items(info)
    items += assets
    total = sum(item.get('size') or 0 for item in items)
    unverified = [item for item in items if item.get('unverified')]
    verified = [item for item in items if not item.get('unverified')]

    def progress(done, count, completed):
        emit({'type': 'download-progress', 'phase': 'downloading', 'completedBytes': min(completed, total),
              'totalBytes': total, 'completedFiles': done, 'totalFiles': count})

    http.download_all(verified, progress)
    for item in unverified:
        _download_unverified(item)
    emit({'type': 'download-progress', 'phase': 'natives', 'completedBytes': total, 'totalBytes': total})
    if natives:
        natives_folder = meta.NATIVES / version_id
        if natives_folder.exists():
            shutil.rmtree(natives_folder)
        _extract_natives(natives, natives_folder)
    _legacy_assets(objects, (info.get('assetIndex') or {}).get('id', ''), game_directory)
    if processors.needed(info):
        processors.run(info, java, game_directory or meta.JAVA, emit)
    record = {'id': version_id, 'libraries': len(classpath), 'natives': len(natives), 'assets': len(assets)}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'installed.json').write_text(json.dumps(record, indent=2) + '\n')
    emit({'type': 'download-progress', 'phase': 'complete', 'completedBytes': total, 'totalBytes': total})
    return record


# Where a loader library's SHA-1 is published when its download (Modrinth's Maven mirror) has none
UPSTREAM_MAVENS = ('https://maven.fabricmc.net/', 'https://maven.quiltmc.org/repository/release/',
                   'https://repo1.maven.org/maven2/')


def _published_sha1(url):
    try:
        with http._open(url) as response:
            text = response.read(128).decode('ascii', 'replace').split()
    except Exception:
        return None
    value = text[0].strip().lower() if text else ''
    return value if len(value) == 40 and all(c in '0123456789abcdef' for c in value) else None


# Files Modrinth extracts from Forge's and NeoForge's installers (their binary patches), published beside the
# metadata with no digest of their own; Forge's patched game is checked against Forge's SHA-1 once they are applied
META_MAVEN = 'https://launcher-meta.modrinth.com/maven/'
EXTRACT_PATHS = ('com/modrinth/daedalus/forge-installer-extracts/', 'com/modrinth/daedalus/neoforge-installer-extracts/')


def _download_unverified(item):
    """A loader library its metadata lists without a digest: a Maven repository's own SHA-1 is the check."""
    path = item['destination'].relative_to(meta.LIBRARIES).as_posix()
    expected = None
    for candidate in [item['url'] + '.sha1'] + [maven + path + '.sha1' for maven in UPSTREAM_MAVENS]:
        expected = _published_sha1(candidate)
        if expected:
            break
    if not expected and item['url'] == META_MAVEN + path and path.startswith(EXTRACT_PATHS):
        return _download_extract(item)
    if not expected:
        raise RuntimeError('A mod loader library has no checksum Blockintosh can verify: ' + item['destination'].name)
    http.download(item['url'], item['destination'], sha1=expected, limit=item.get('limit'))


def _download_extract(item):
    """An installer extract from Modrinth's metadata host, trusted as the metadata naming it is (over HTTPS)."""
    destination = item['destination']
    if destination.is_file():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name('.' + destination.name + '.part')
    limit = item.get('limit') or 256 * 1024 * 1024
    try:
        written = 0
        with http._open(item['url'], 60) as response, partial.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise RuntimeError('A mod loader download is larger than expected: ' + destination.name)
                output.write(chunk)
        if not written:
            raise RuntimeError('A mod loader download was empty: ' + destination.name)
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
    return True


def installed(info):
    """Whether the version's files are all present (not re-hashed: a launch checks the classpath exists)."""
    version_id = info['id']
    if not (meta.VERSIONS / version_id / 'installed.json').is_file():
        return False
    jar_id = info.get('inheritsFrom') or version_id
    if not (meta.VERSIONS / jar_id / (jar_id + '.jar')).is_file():
        return False
    classpath, _ = meta.resolve_libraries(info)
    return (all((meta.LIBRARIES / file['path']).is_file() for file in classpath + meta.processor_libraries(info))
            and processors.complete(info))
