"""Java runtimes for Java Edition: Azul Zulu JREs, as the Modrinth App uses, one per major version.

Each is found through Azul's metadata API, downloaded from cdn.azul.com, checked against Azul's SHA-256 and size,
unpacked with ditto (which keeps the permissions and the signed bundle intact) beside its final folder, checked to
run as this Mac's architecture, and moved into DATA/runtimes/java-<major> in one step.
"""
import json
import shutil
import subprocess
import tempfile
import urllib.parse
import uuid
from pathlib import Path

from launcher_paths import DATA, INTEL
import launcher_java_http as http

RUNTIMES = DATA / 'runtimes'
API = 'https://api.azul.com/metadata/v1/zulu/packages'
MAJORS = (8, 16, 17, 21, 25)
RECORD = 'blockintosh-java.json'


def architecture():
    return 'x86_64' if INTEL else 'aarch64'


def folder(major):
    return RUNTIMES / ('java-' + str(int(major)))


def executable(major):
    """The installed java for a major version, or None."""
    root = folder(major)
    record = root / RECORD
    if not record.is_file():
        return None
    try:
        relative = json.loads(record.read_text())['java']
    except (ValueError, KeyError):
        return None
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        return None
    return path


def installed():
    result = {}
    for major in MAJORS:
        record = folder(major) / RECORD
        if executable(major) and record.is_file():
            value = json.loads(record.read_text())
            result[str(major)] = {'version': value.get('version'), 'path': str(executable(major))}
    return result


def package(major):
    """Azul's newest GA JRE (CA) for this Mac and major version: name, url, sha256, size and version."""
    query = urllib.parse.urlencode({
        'arch': architecture(), 'java_version': int(major), 'os': 'macos', 'archive_type': 'zip',
        'javafx_bundled': 'false', 'java_package_type': 'jre', 'crac_supported': 'false',
        'release_status': 'ga', 'availability_types': 'CA', 'latest': 'true', 'page_size': 1})
    listed = http.fetch_json(API + '?' + query)
    if not isinstance(listed, list) or not listed:
        raise RuntimeError('Azul has no Java ' + str(major) + ' for this Mac.')
    details = http.fetch_json(API + '/' + urllib.parse.quote(str(listed[0]['package_uuid']), safe=''))
    url, sha256, size = details.get('download_url'), details.get('sha256_hash'), details.get('size')
    if (not isinstance(url, str) or not http.allowed(url) or not isinstance(sha256, str) or len(sha256) != 64
            or not isinstance(size, int) or not 0 < size < 512 * 1024 ** 2):
        raise RuntimeError('Azul\'s Java ' + str(major) + ' package is not one Blockintosh can verify.')
    return {'name': details.get('name') or url.rsplit('/', 1)[-1], 'url': url, 'sha256': sha256, 'size': size,
            'version': '.'.join(str(part) for part in details.get('java_version') or [])}


def _find_java(root):
    candidates = sorted(root.glob('**/Contents/Home/bin/java')) + sorted(root.glob('*/bin/java'))
    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    raise RuntimeError('The downloaded Java has no java program.')


def probe(java):
    """os.arch and java.version of a java, from its own settings."""
    result = subprocess.run([str(java), '-XshowSettings:properties', '-version'], capture_output=True, text=True,
                            timeout=60)
    values = {}
    for line in result.stderr.splitlines():
        line = line.strip()
        if ' = ' in line:
            key, value = line.split(' = ', 1)
            values.setdefault(key.strip(), value.strip())
    if result.returncode or 'os.arch' not in values:
        raise RuntimeError('The downloaded Java does not run on this Mac.')
    return {'arch': values['os.arch'], 'version': values.get('java.version')}


def install(major, emit=None):
    """Make sure Java <major> is installed; returns its java."""
    major = int(major)
    if major not in MAJORS:
        # Mojang names 16 for 21w19a-1.17.1 and newer majors in future versions; take the next one Azul has
        later = [candidate for candidate in MAJORS if candidate >= major]
        if not later:
            raise RuntimeError('This Minecraft version needs Java ' + str(major) + ', which Blockintosh cannot install yet.')
        major = later[0]
    existing = executable(major)
    if existing:
        return existing
    emit = emit or (lambda event: None)
    chosen = package(major)
    RUNTIMES.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = folder(major)
    with tempfile.TemporaryDirectory(prefix='.java-' + str(major) + '-', dir=RUNTIMES) as temporary:
        archive = Path(temporary) / 'java.zip'
        state = {'bytes': 0}

        def progress(count):
            state['bytes'] += count
            emit({'type': 'download-progress', 'phase': 'java', 'completedBytes': state['bytes'],
                  'totalBytes': chosen['size']})

        emit({'type': 'download-progress', 'phase': 'java', 'completedBytes': 0, 'totalBytes': chosen['size']})
        # (Azul's listed size is approximate: the SHA-256 is the check, the size only a ceiling)
        http.download(chosen['url'], archive, sha256=chosen['sha256'], progress=progress,
                      limit=chosen['size'] + 16 * 1024 * 1024)
        staged = Path(temporary) / 'java'
        staged.mkdir()
        result = subprocess.run(['/usr/bin/ditto', '-x', '-k', str(archive), str(staged)], capture_output=True,
                                timeout=600)
        if result.returncode:
            raise RuntimeError('The downloaded Java could not be unpacked.')
        archive.unlink()
        for path in staged.rglob('*'):
            if path.is_symlink() and staged.resolve() not in path.resolve().parents:
                raise RuntimeError('The downloaded Java has a link outside itself.')
        java = _find_java(staged)
        info = probe(java)
        if info['arch'] != architecture():
            raise RuntimeError('The downloaded Java is not built for this Mac.')
        (staged / RECORD).write_text(json.dumps({
            'major': major, 'version': info['version'] or chosen['version'], 'package': chosen['name'],
            'source': chosen['url'], 'sha256': chosen['sha256'], 'java': java.relative_to(staged).as_posix()},
            indent=2) + '\n')
        previous = destination.with_name(destination.name + '.previous-' + uuid.uuid4().hex)
        if destination.exists():
            destination.rename(previous)
        try:
            staged.rename(destination)
        except BaseException:
            if previous.exists():
                previous.rename(destination)
            raise
        if previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
    return executable(major)
