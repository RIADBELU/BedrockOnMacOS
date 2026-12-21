"""HTTPS for Java Edition: JSON metadata and verified downloads, from known hosts only.

Every download names its size or digest from metadata (Mojang's SHA-1, Azul's SHA-256, Modrinth's SHA-512), is
written beside its destination and moved into place only once it matches, so an interrupted or tampered download
never becomes a game file.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = 'Blockintosh (Java Edition; https://github.com/multision/BedrockOnMacOS)'
# Hosts a Java Edition download may come from (and redirect to)
HOSTS = (
    'launcher-meta.modrinth.com', 'piston-meta.mojang.com', 'piston-data.mojang.com', 'launchermeta.mojang.com',
    'launcher.mojang.com', 'libraries.minecraft.net', 'resources.download.minecraft.net',
    'maven.fabricmc.net', 'meta.fabricmc.net', 'maven.quiltmc.org', 'meta.quiltmc.org',
    'maven.neoforged.net', 'repo1.maven.org', 'maven.minecraftforge.net', 'files.minecraftforge.net',
    'github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com',
    # (with cdn.modrinth.com and github.com, the hosts a Modrinth modpack may download from)
    'raw.githubusercontent.com', 'gitlab.com',
    'api.azul.com', 'cdn.azul.com', 'api.modrinth.com', 'cdn.modrinth.com',
    'cf-proxy.djkiid-mason.workers.dev', 'edge.forgecdn.net', 'mediafilez.forgecdn.net', 'media.forgecdn.net',
)
CONCURRENCY = 8
ATTEMPTS = 3
LIMIT_JSON = 64 * 1024 * 1024


class Unreachable(RuntimeError):
    """The host could not be reached at all (no network, a firewall, a sandbox), as opposed to an error reply."""


def allowed(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == 'https' and parts.hostname in HOSTS


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        if not allowed(url):
            raise RuntimeError('A Java Edition download was redirected to an unexpected host.')
        return super().redirect_request(request, fp, code, message, headers, url)


_opener = urllib.request.build_opener(_Redirects)


def _open(url, timeout=30):
    if not allowed(url):
        raise RuntimeError('Blockintosh does not download Java Edition files from ' +
                           (urllib.parse.urlsplit(url).hostname or 'that address') + '.')
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'})
    return _opener.open(request, timeout=timeout)


def fetch_json(url, timeout=30):
    last = None
    for attempt in range(ATTEMPTS):
        try:
            with _open(url, timeout) as response:
                raw = response.read(LIMIT_JSON + 1)
            if len(raw) > LIMIT_JSON:
                raise RuntimeError('Java Edition metadata is unexpectedly large.')
            return json.loads(raw)
        except urllib.error.HTTPError as error:
            if error.code < 500 and error.code != 429:
                raise RuntimeError(f'Java Edition metadata could not be downloaded (HTTP {error.code}).') from None
            last = error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            last = error
        except ValueError:
            raise RuntimeError('Java Edition metadata could not be read.') from None
        time.sleep(1 + attempt)
    raise Unreachable('Java Edition metadata could not be downloaded. Check your connection.') from last


def post_json(url, payload, timeout=8):
    if not allowed(url):
        raise RuntimeError('Unexpected Java metadata host.')
    request = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                     headers={'User-Agent': USER_AGENT, 'Content-Type': 'application/json',
                                              'Accept': 'application/json', 'Accept-Encoding': 'identity'}, method='POST')
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = response.read(LIMIT_JSON + 1)
        if len(raw) > LIMIT_JSON:
            raise RuntimeError('Java Edition metadata is unexpectedly large.')
        return json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        raise RuntimeError('Java Edition identity lookup unavailable.') from error


def file_digest(path, algorithm):
    digest = hashlib.new(algorithm)
    with open(path, 'rb') as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def matches(path, sha1=None, sha256=None, sha512=None, size=None):
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        return False
    if size is not None and path.stat().st_size != size:
        return False
    for algorithm, expected in (('sha1', sha1), ('sha256', sha256), ('sha512', sha512)):
        if expected and file_digest(path, algorithm) != expected.lower():
            return False
    return True


def download(url, destination, sha1=None, sha256=None, sha512=None, size=None, progress=None, limit=None):
    """Download url to destination unless it is already there and matches. Needs a digest or a size."""
    destination = Path(destination)
    if not (sha1 or sha256 or sha512 or size is not None):
        raise RuntimeError('Blockintosh refuses an unverified Java Edition download.')
    if matches(destination, sha1, sha256, sha512, size):
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name('.' + destination.name + '.part-' + str(threading.get_ident()))
    limit = limit or (size if size is not None else 2 * 1024 ** 3)
    last = None
    for attempt in range(ATTEMPTS):
        try:
            digests = {name: hashlib.new(name) for name, value in
                       (('sha1', sha1), ('sha256', sha256), ('sha512', sha512)) if value}
            written = 0
            with _open(url, 60) as response, partial.open('wb') as output:
                while chunk := response.read(1024 * 1024):
                    written += len(chunk)
                    if written > limit:
                        raise RuntimeError('A Java Edition download is larger than expected: ' + destination.name)
                    output.write(chunk)
                    for digest in digests.values():
                        digest.update(chunk)
                    if progress:
                        progress(len(chunk))
            if size is not None and written != size:
                raise ValueError('size')
            for name, value in (('sha1', sha1), ('sha256', sha256), ('sha512', sha512)):
                if value and digests[name].hexdigest() != value.lower():
                    raise ValueError('digest')
            partial.replace(destination)
            return True
        except urllib.error.HTTPError as error:
            last = error
            if error.code < 500 and error.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as error:
            last = error
        finally:
            partial.unlink(missing_ok=True)
        time.sleep(1 + attempt)
    if isinstance(last, ValueError):
        raise RuntimeError('A Java Edition download did not match its checksum: ' + destination.name)
    if not isinstance(last, urllib.error.HTTPError):
        raise Unreachable('Could not download ' + destination.name + '. Check your connection and try again.') from last
    raise RuntimeError('Could not download ' + destination.name + '. Check your connection and try again.') from last


def download_all(items, progress=None):
    """items: dicts of download() arguments (url, destination, sha1/sha256/sha512, size). Runs CONCURRENCY at once;
    progress(done_files, total_files, bytes) after each byte chunk and file."""
    items = list(items)
    lock = threading.Lock()
    state = {'files': 0, 'bytes': 0}

    def chunk(count):
        with lock:
            state['bytes'] += count
            files, done = state['files'], state['bytes']
        if progress:
            progress(files, len(items), done)

    def one(item):
        download(progress=chunk, **item)
        with lock:
            state['files'] += 1
            files, done = state['files'], state['bytes']
        if progress:
            progress(files, len(items), done)

    with ThreadPoolExecutor(CONCURRENCY) as pool:
        futures = [pool.submit(one, item) for item in items]
        for future in as_completed(futures):
            error = future.exception()
            if error:
                for other in futures:
                    other.cancel()
                raise error
