"""Client DLLs from their own release pages: Latite and Flarial, added to DLL injection.

Add-ons → Enhancements → DLL injection → Get Latite / Get Flarial. Blockintosh hosts nothing and changes nothing:
each DLL comes from the client's own download, is checked against the SHA-256 the client publishes, and is then
added through launcher_dll_injection.add like a DLL the player chose, with where it came from recorded beside it.

- Latite (GPL-3.0): the latest release of github.com/LatiteClient/Latite, asset Latite.dll, checked against the
  digest GitHub publishes for the asset. Its own launcher downloads the same file. The DLL names the Minecraft builds
  it supports (LatiteGetSupportedMinecraftVersion); those are read from the file when its code has the known shape.
- Flarial Release: cdn.flarial.xyz/dll/latest.dll, checked against dll_hashes.json's "Release" hash, with the builds
  Flarial lists in launcher/Versions.json, as Flarial's launcher (github.com/flarialmc/Flarial.Launcher) does.
  Flarial's beta and v3 need a signed-in Flarial account (the launcher hands its token to the DLL), so they are not
  offered.

A build a client doesn't list gets a warning; installing is never blocked.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import launcher_dll_injection as dll_injection
from launcher_paths import DATA

LATITE_RELEASE = 'https://api.github.com/repos/LatiteClient/Latite/releases/latest'
LATITE_DOWNLOADS = 'https://github.com/LatiteClient/Latite/releases/download/'
FLARIAL_DLL = 'https://cdn.flarial.xyz/dll/latest.dll'
FLARIAL_HASHES = 'https://cdn.flarial.xyz/dll_hashes.json'
FLARIAL_VERSIONS = 'https://cdn.flarial.xyz/launcher/Versions.json'
CLIENTS = {
    'latite': {'name': 'Latite', 'file': 'Latite.dll', 'origin': 'GitHub',
               'homepage': 'https://github.com/LatiteClient/Latite'},
    'flarial': {'name': 'Flarial', 'file': 'Flarial.dll', 'origin': 'flarial.xyz', 'homepage': 'https://flarial.xyz'},
}
CACHE = 'dll-clients.json'
# the release checks the DLL injection page makes; GitHub allows 60 unauthenticated API requests an hour
MAX_AGE = 3600
JSON_BYTES = 2 * 1024 * 1024
SHA256 = re.compile(r'[0-9a-f]{64}')


def allowed(url):
    """Only the clients' own downloads, and the GitHub storage a release download redirects to."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != 'https' or parts.username or parts.password or port not in (None, 443):
        return False
    host, path = (parts.hostname or '').lower(), parts.path
    if host == 'github.com':
        return path.startswith('/LatiteClient/Latite/releases/')
    if host == 'api.github.com':
        return path.startswith('/repos/LatiteClient/Latite/releases/')
    if host in ('release-assets.githubusercontent.com', 'objects.githubusercontent.com'):
        return True
    if host == 'cdn.flarial.xyz':
        return path in ('/dll/latest.dll', '/dll_hashes.json', '/launcher/Versions.json')
    return False


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise RuntimeError('The download redirected to ' + (urlsplit(newurl).hostname or 'another site') +
                               ', which is not the client\'s own release page. Nothing was installed.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_open = build_opener(_Redirects()).open


def fetch(url, limit=JSON_BYTES, sink=None):
    """The response's bytes; with sink, writes them there and returns their SHA-256."""
    if not allowed(url):
        raise RuntimeError('Blockintosh only downloads client DLLs from the client\'s own release page.')
    parts = urlsplit(url)
    name, host = Path(parts.path).name, parts.hostname
    try:
        with _open(Request(url, headers={'User-Agent': 'Blockintosh-dll-clients'}), timeout=60) as response:
            if not allowed(response.geturl()):
                raise RuntimeError('The download came from another site. Nothing was installed.')
            if sink is None:
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise RuntimeError(name + ' from ' + host + ' is too large.')
                return data
            digest, total = hashlib.sha256(), 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise RuntimeError(name + ' from ' + host + ' is larger than 256 MB.')
                digest.update(chunk)
                sink.write(chunk)
            return digest.hexdigest()
    except HTTPError as error:
        raise RuntimeError(f'Could not download {name} from {host} (HTTP {error.code}). Try again later.') from error
    except (OSError, URLError) as error:
        raise RuntimeError(f'Could not download {name} from {host}. Check your connection and retry.') from error


def _json(url):
    try:
        return json.loads(fetch(url))
    except ValueError as error:
        raise RuntimeError(Path(urlsplit(url).path).name + ' from ' + urlsplit(url).hostname + ' is not readable.') from error


def upstream(client):
    """What installing the client downloads now: its URL, version (Latite) and the SHA-256 the client publishes."""
    if client == 'latite':
        release = _json(LATITE_RELEASE)
        assets = release.get('assets') if isinstance(release, dict) else None
        asset = next((a for a in assets or [] if isinstance(a, dict) and a.get('name') == 'Latite.dll'), None)
        if asset is None:
            raise RuntimeError('Latite\'s latest release has no Latite.dll.')
        url, digest = asset.get('browser_download_url'), asset.get('digest')
        if not isinstance(url, str) or not url.startswith(LATITE_DOWNLOADS) or not allowed(url):
            raise RuntimeError('Latite\'s latest release links somewhere other than its GitHub releases.')
        if not isinstance(digest, str) or not SHA256.fullmatch(digest.lower().removeprefix('sha256:')):
            raise RuntimeError('GitHub publishes no SHA-256 for Latite\'s latest release, so it can\'t be checked.')
        version = str(release.get('tag_name') or '')
        return {'client': 'latite', 'label': ('Latite ' + version).strip(), 'version': version, 'url': url,
                'sha256': digest.lower().removeprefix('sha256:'), 'origin': CLIENTS['latite']['origin']}
    if client == 'flarial':
        hashes = _json(FLARIAL_HASHES)
        digest = hashes.get('Release') if isinstance(hashes, dict) else None
        if not isinstance(digest, str) or not SHA256.fullmatch(digest.lower()):
            raise RuntimeError('flarial.xyz publishes no SHA-256 for Flarial Release, so it can\'t be checked.')
        info = {'client': 'flarial', 'label': 'Flarial Release', 'url': FLARIAL_DLL, 'sha256': digest.lower(),
                'origin': CLIENTS['flarial']['origin']}
        try:
            versions = _json(FLARIAL_VERSIONS)
        except RuntimeError:
            versions = None
        if isinstance(versions, list) and versions and all(isinstance(v, str) and re.fullmatch(r'\d+\.\d+\.\d+', v)
                                                          for v in versions):
            info['supports'] = versions
        return info
    raise RuntimeError('Choose Latite or Flarial.')


# ---- the Minecraft builds a client lists ----------------------------------------------------------------------------

def game_triplet(package_version):
    """Minecraft 1.26.5001.0 (the package version) as (1, 26, 50); None for another layout."""
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)\.\d+', str(package_version or ''))
    if not match or int(match[3]) < 100:
        return None
    return int(match[1]), int(match[2]), int(match[3]) // 100


def fits(client, supports, package_version):
    """Whether the client lists this build: True, False, or None when either is unknown. Flarial's "1.26.70" covers
    1.26.70 to 1.26.79, as its launcher reads it; Latite's "1.26.4x" covers 1.26.40 to 1.26.49."""
    game = game_triplet(package_version)
    if game is None or not supports:
        return None
    if client == 'flarial':
        game = (game[0], game[1], game[2] // 10 * 10)
    for entry in supports:
        parts = entry.split('.')[:3]
        if len(parts) == 3 and all(re.fullmatch(r'\d+x?', p) for p in parts):
            if all(re.fullmatch(p.replace('x', r'\d'), str(g)) for p, g in zip(parts, game)):
                return True
    return False


def _sections(data):
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    count, = struct.unpack_from('<H', data, pe + 6)
    optional, = struct.unpack_from('<H', data, pe + 20)
    start = pe + 24
    if struct.unpack_from('<H', data, start)[0] != 0x20b:
        raise ValueError('not PE32+')
    image_base = struct.unpack_from('<Q', data, start + 24)[0]
    exports = struct.unpack_from('<I', data, start + 112)[0]
    sections = [struct.unpack_from('<IIII', data, start + optional + 40 * i + 8) for i in range(count)]
    return image_base, exports, sections


def latite_info(data):
    """(version, supported builds) Latite.dll reports through its exports, read without running it; (None, []) when
    the exports' code isn't the shape Latite's builds have had, rather than guess."""
    try:
        image_base, export_rva, sections = _sections(data)

        def offset(rva):
            for _, address, raw_size, raw in sections:
                if address <= rva < address + raw_size:
                    return rva - address + raw
            raise ValueError('outside the file')

        def text(rva, length):
            value = data[offset(rva):offset(rva) + length]
            if len(value) != length:
                raise ValueError('cut short')
            return value.decode('ascii')

        _, names, functions, name_table, ordinals = struct.unpack_from('<IIIII', data, offset(export_rva) + 20)
        exported = {}
        for i in range(min(names, 4096)):
            name_at = offset(struct.unpack_from('<I', data, offset(name_table) + 4 * i)[0])
            name = data[name_at:data.index(b'\0', name_at)]
            ordinal = struct.unpack_from('<H', data, offset(ordinals) + 2 * i)[0]
            exported[name] = struct.unpack_from('<I', data, offset(functions) + 4 * ordinal)[0]
        version = None
        rva = exported.get(b'LatiteGetDllVersion')
        # mov rax, [rip+x]; ret: a pointer to the version text
        if rva is not None and (found := re.match(rb'\x48\x8b\x05(.{4})\xc3', data[offset(rva):offset(rva) + 8], re.S)):
            pointer = struct.unpack_from('<Q', data, offset(rva + 7 + struct.unpack('<i', found[1])[0]))[0]
            at = offset(pointer - image_base)
            candidate = data[at:data.index(b'\0', at)].decode('ascii')
            version = candidate if re.fullmatch(r'v?\d+(\.\d+){1,3}', candidate) else None
        rva = exported.get(b'LatiteGetSupportedMinecraftVersion')
        # index < count, then entries of {const char *, size_t}: cmp ecx, n; jb; xor eax, eax; ret; mov eax, ecx;
        # lea rcx, [rip+x]; add rax, rax; mov rax, [rcx+rax*8]; ret
        code = data[offset(rva):offset(rva) + 32] if rva is not None else b''
        found = re.match(rb'\x83\xf9(.)\x72\x03\x33\xc0\xc3\x8b\xc1\x48\x8d\x0d(.{4})\x48\x03\xc0\x48\x8b\x04\xc1\xc3',
                         code, re.S)
        if not found or not 0 < found[1][0] <= 64:
            return version, []
        table = rva + 17 + struct.unpack('<i', found[2])[0]
        supports = []
        for i in range(found[1][0]):
            pointer, length = struct.unpack_from('<QQ', data, offset(table + 16 * i))
            entry = text(pointer - image_base, length) if 0 < length <= 32 else ''
            if not re.fullmatch(r'\d+\.\d+\.\d+x?(\.\d+)?', entry):
                return version, []
            supports.append(entry)
        return version, supports
    except (ValueError, struct.error, IndexError, UnicodeDecodeError):
        return None, []


def warning(name, supports, package_version):
    game = game_triplet(package_version)
    return (name + ' lists Minecraft ' + ', '.join(supports) + ', not ' + '.'.join(map(str, game)) +
            '. It may not load on this build; check for a newer ' + name + ' or play a build it lists.')


# ---- the page's state, and installing ------------------------------------------------------------------------------

def cache_path():
    return DATA / CACHE


def _read_cache():
    try:
        data = json.loads(cache_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get('clients'), dict) else {}


def _write_cache(cache):
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + str(os.getpid()) + '.tmp')
    temporary.write_text(json.dumps(cache, indent=1) + '\n')
    os.replace(temporary, path)


def latest(refresh='auto', now=None):
    """{client: upstream info or {'error': why}}. refresh: 'never' reads the copy on disk; 'auto' checks again when
    it is over an hour old; 'force' always does. A failed check keeps the last answer and says why."""
    cache = _read_cache()
    now = time.time() if now is None else now
    stale = now - (cache.get('fetched') or 0) > MAX_AGE
    found = {client: dict(info) for client, info in cache.get('clients', {}).items()
             if client in CLIENTS and isinstance(info, dict)}
    if refresh == 'force' or (refresh == 'auto' and stale):
        for client in CLIENTS:
            try:
                found[client] = upstream(client)
            except RuntimeError as error:
                found[client] = {**{k: v for k, v in found.get(client, {}).items() if k != 'error'}, 'error': str(error)}
        _write_cache({'fetched': now, 'clients': found})
    return found


def installed(prefix, game, client):
    return next((d for d in dll_injection.status(prefix, game)['dlls'] if d.get('source', {}).get('client') == client),
                None)


def catalogue(prefix, game, package_version, refresh='never'):
    """Each client: what is installed for this build, the newest release, whether it is an update, and a warning
    when the client doesn't list this build."""
    found = latest(refresh)
    clients = []
    for client, about in CLIENTS.items():
        record, info = installed(prefix, game, client), found.get(client, {})
        source = record.get('source', {}) if record else {}
        # the installed Latite's own list; Flarial's list is the website's
        supports = source.get('supports') if client == 'latite' else info.get('supports')
        known = fits(client, supports, package_version)
        clients.append({
            'id': client, 'name': about['name'], 'origin': about['origin'], 'homepage': about['homepage'],
            'installedFile': record['file'] if record else None,
            'installedLabel': source.get('label') if record else None,
            'latestLabel': info.get('label'), 'latestSHA256': info.get('sha256'),
            'updateAvailable': bool(record and info.get('sha256') and record['sha256'] != info['sha256']),
            'supports': supports or [], 'fits': known,
            'warning': warning(about['name'], supports, package_version) if known is False else None,
            'error': info.get('error')})
    return {'clients': clients}


def install(prefix, game, client, package_version):
    """Download the client from its own release page, check it, and add it to DLL injection (or update it there)."""
    if client not in CLIENTS:
        raise RuntimeError('Choose Latite or Flarial.')
    about = CLIENTS[client]
    print('Checking ' + about['name'] + '\'s newest release on ' + about['origin'] + '…', flush=True)
    info = upstream(client)
    cache = _read_cache()
    _write_cache({'fetched': cache.get('fetched') or 0, 'clients': {**cache.get('clients', {}), client: info}})
    record = installed(prefix, game, client)
    if record and record['sha256'] == info['sha256']:
        print(info['label'] + ' is already installed for this build and up to date.', flush=True)
        return dll_injection.status(prefix, game)
    with tempfile.TemporaryDirectory(prefix='blockintosh-dll-client-') as folder:
        path = Path(folder) / about['file']
        print('Downloading ' + info['label'] + ' from ' + info['origin'] + '…', flush=True)
        with path.open('wb') as sink:
            digest = fetch(info['url'], dll_injection.MAX_BYTES, sink)
        if digest != info['sha256']:
            raise RuntimeError('The downloaded ' + about['name'] + ' does not match the SHA-256 ' + info['origin'] +
                               ' publishes for it, so it was not installed. It may have just been updated: '
                               'try again in a minute.')
        data = path.read_bytes()
        dll_injection.check_dll(data)
        source = {key: info[key] for key in ('client', 'label', 'version', 'origin', 'sha256', 'supports') if key in info}
        if client == 'latite':
            version, supports = latite_info(data)
            source['supports'] = supports
            if version and not source.get('version'):
                source.update(version=version, label='Latite ' + version)
        print(info['label'] + ' downloaded; its SHA-256 matches the one ' + info['origin'] + ' publishes.', flush=True)
        status = dll_injection.add(prefix, game, path, client=source)
    if fits(client, source.get('supports'), package_version) is False:
        print('Warning: ' + warning(about['name'], source['supports'], package_version), flush=True)
    return status
