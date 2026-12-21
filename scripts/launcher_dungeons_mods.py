"""Mod libraries for Minecraft Dungeons (CurseForge) and Minecraft Dungeons II (Nexus Mods).

Both games are Unreal Engine games whose mods are pak files the engine mounts from Dungeons/Content/Paks/~mods
(UE4 .pak for Dungeons; UE5 IoStore .pak/.utoc/.ucas for Dungeons II). Blockintosh never changes the player's game
folder: a mod is kept in Blockintosh's data folder (dungeons/mods/<game>/<id>, with a .bom-source.json receipt), and
each launch links the installed mods into the launch mirror's ~mods (launcher_dungeons.mirror). Install and remove
hold the launcher's operation lock and need the game closed (launcher_service).

Mods that need a script loader (UE4SS: dwmapi.dll, Lua or LogicMods) or ship program files are refused: those change
how the game's executable runs, which a pak doesn't.

Catalogs: launcher_curseforge_dungeons (Dungeons, through the CurseForge proxy) and launcher_nexus (Dungeons II).
"""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import uuid
import zipfile

from launcher_paths import DATA

GAMES = ('dungeons', 'dungeons2')
PROVIDERS = {'dungeons': 'curseforge', 'dungeons2': 'nexus'}
LIBRARY = DATA / 'dungeons' / 'mods'
REMOVED = LIBRARY / '.removed'
RECEIPT = '.bom-source.json'
# Where Unreal mounts mods from, relative to the installation (launcher_dungeons.SHIPPING's game folder)
PAKS = Path('Dungeons/Content/Paks')
MODS_FOLDER = '~mods'
PAK_SUFFIXES = ('.pak', '.utoc', '.ucas', '.sig')
ARCHIVE_SUFFIXES = ('.zip', '.7z', '.rar')
# Files that mean a mod changes how the game's executable runs (a script loader or injected code), not only paks
DOCUMENT_SUFFIXES = ('.txt', '.md', '.pdf', '.html', '.htm', '.url', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.rtf')
PROGRAM_SUFFIXES = ('.dll', '.exe', '.asi', '.lua', '.bat', '.cmd', '.ps1', '.so', '.dylib')
LOADER_FOLDERS = ('ue4ss', 'logicmods', 'win64')
MAX_DOWNLOAD = 2 * 1024 ** 3
MAX_EXTRACTED = 8 * 1024 ** 3
MAX_ENTRIES = 10_000
BSDTAR = '/usr/bin/bsdtar'
ID = re.compile(r'^(curseforge|nexus|local)-[A-Za-z0-9-]{1,80}$')


def require_game(game):
    if game not in GAMES:
        raise RuntimeError('Unknown game: ' + str(game))
    return game


def library(game):
    return LIBRARY / require_game(game)


def game_running(game):
    """Whether the game runs (launcher_dungeons.game_running: any of its executables, from its launch mirror)."""
    import launcher_dungeons
    return launcher_dungeons.game_running(require_game(game))


def require_closed(game):
    if game_running(game):
        raise RuntimeError('Close ' + ('Minecraft Dungeons II' if game == 'dungeons2' else 'Minecraft Dungeons') +
                           ' first: mods are installed and removed while the game is closed.')


# Installed mods

def _receipt(folder):
    try:
        value = json.loads((folder / RECEIPT).read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def installed(game):
    """The game's installed mods, from their receipts. A folder without a readable receipt is skipped."""
    root = library(game)
    output = []
    if not root.is_dir() or root.is_symlink():
        return output
    for folder in sorted(root.iterdir()):
        if not ID.match(folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        record = _receipt(folder)
        if record is None:
            continue
        files = [name for name in record.get('files') or [] if isinstance(name, str) and (folder / name).is_file()]
        output.append({'id': folder.name, 'path': str(folder), 'provider': record.get('provider'),
                       'project': record.get('project'), 'file': record.get('file'),
                       'name': record.get('name') or folder.name, 'version': record.get('version'),
                       'fileName': record.get('fileName'), 'author': record.get('author'),
                       'thumbnailUrl': record.get('thumbnailUrl'), 'websiteUrl': record.get('websiteUrl'),
                       'installedAt': record.get('installedAt'), 'files': files,
                       'size': sum((folder / name).stat().st_size for name in files),
                       'complete': len(files) == len(record.get('files') or [])})
    return output


def game_folder_mods(game, root=None):
    """The mods in the located installation's own Dungeons/Content/Paks/~mods, which load beside Blockintosh's
    (link_into_mirror). Read only: Blockintosh never changes the game folder. Each folder there is one mod; loose
    paks are grouped by name (a .pak with its .utoc/.ucas/.sig)."""
    if root is None:
        import launcher_dungeons
        record = launcher_dungeons.status().get(require_game(game))
        if not record or record.get('missing'):
            return []
        root = record['path']
    folder = Path(root) / PAKS / MODS_FOLDER
    if not folder.is_dir():
        return []
    groups = {}
    for entry in sorted(folder.iterdir(), key=lambda path: path.name.casefold()):
        if entry.name.startswith('.'):
            continue
        if entry.is_dir():
            groups[entry.name] = [entry]
        elif entry.suffix.lower() in PAK_SUFFIXES:
            groups.setdefault(entry.stem, []).append(entry)
    output = []
    for name, entries in groups.items():
        files, size = [], 0
        for entry in entries:
            for path in ([entry] if entry.is_file() else _walk_files(entry)):
                if path.suffix.lower() in PAK_SUFFIXES:
                    files.append(path.relative_to(folder).as_posix())
                try:
                    size += path.stat().st_size
                except OSError:
                    pass
        if not files:
            continue
        # folder names are written together (BlueprintLoader): spaced for reading
        output.append({'id': 'game-' + name, 'path': str(entries[0]), 'provider': 'game',
                       'name': re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', name).replace('_', ' '),
                       'files': sorted(files), 'size': size, 'complete': True})
    return output


def _walk_files(folder, limit=5000):
    found = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not name.startswith('.')]
        found += [Path(base) / name for name in files if not name.startswith('.')]
        if len(found) > limit:
            break
    return found[:limit]


def installed_from(game, provider, project, file):
    return next((mod for mod in installed(game) if mod['provider'] == provider and mod['project'] == project
                 and mod['file'] == file), None)


def remove(game, identifier):
    """Remove one installed mod. Its files move to dungeons/mods/.removed for recovery."""
    require_game(game)
    require_closed(game)
    match = next((mod for mod in installed(game) if mod['id'] == identifier), None)
    if match is None or not ID.match(str(identifier)):
        raise RuntimeError('That mod is no longer installed.')
    folder = library(game) / identifier
    for path in (folder, folder.parent, folder.parent.parent):
        if path.is_symlink():
            raise RuntimeError('Installed mod folders must not be symbolic links.')
    REMOVED.mkdir(parents=True, exist_ok=True, mode=0o700)
    if REMOVED.is_symlink():
        raise RuntimeError('The removed-mod folder must not be a symbolic link.')
    destination = REMOVED / str(uuid.uuid4())
    destination.mkdir()
    (destination / 'removal.json').write_text(json.dumps({
        'game': game, 'name': match['name'], 'originalPath': str(folder.relative_to(LIBRARY)),
        'removedAt': datetime.now().isoformat()}, indent=2) + '\n')
    folder.rename(destination / folder.name)
    print('Removed ' + match['name'] + '. Its files are kept in ' + str(destination) + '.', flush=True)
    return str(destination)


# Reading a mod's files out of what was downloaded or imported

def _safe_member(name):
    path = PurePosixPath(name.replace('\\', '/'))
    if (not name or path.is_absolute() or '..' in path.parts or any(ord(c) < 32 for c in name) or ':' in name
            or not path.parts):
        raise RuntimeError('This archive has an unsafe path: ' + name)
    return path


def _extract_zip(source, destination):
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_EXTRACTED:
            raise RuntimeError('This archive is too large to install.')
        for entry in entries:
            _safe_member(entry.filename)
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode) or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise RuntimeError('This archive has a link or special file: ' + entry.filename)
        archive.extractall(destination)


def _extract_other(source, destination):
    """7z and RAR, with macOS's bsdtar (libarchive), after checking its listing: regular files and folders only, no
    absolute or parent paths, within the size limits. bsdtar also refuses those paths and extracting through links."""
    try:
        listing = subprocess.run([BSDTAR, '-tvf', str(source)], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('This archive could not be read.') from None
    if listing.returncode:
        raise RuntimeError('This archive could not be read (' + source.suffix + ').')
    total = 0
    lines = [line for line in listing.stdout.splitlines() if line.strip()]
    if len(lines) > MAX_ENTRIES:
        raise RuntimeError('This archive is too large to install.')
    for line in lines:
        fields = line.split(None, 8)
        if len(fields) < 9 or fields[0][:1] not in ('-', 'd') or not fields[4].isdigit():
            raise RuntimeError('This archive has a link or special file.')
        total += int(fields[4])
        _safe_member(fields[8])
    if total > MAX_EXTRACTED:
        raise RuntimeError('This archive is too large to install.')
    try:
        result = subprocess.run([BSDTAR, '-xf', str(source), '-C', str(destination), '--no-same-owner',
                                 '--no-same-permissions'], capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('This archive could not be extracted.') from None
    if result.returncode:
        raise RuntimeError('This archive could not be extracted.')


def regular_files(folder):
    for root, dirs, files in os.walk(folder, followlinks=False):
        for name in dirs + files:
            path = Path(root) / name
            if path.is_symlink() or (name in files and not stat.S_ISREG(path.lstat().st_mode)):
                raise RuntimeError('This mod has a link or special file: ' + name)
        for name in files:
            yield Path(root) / name


def mod_files(folder):
    """The files of an extracted mod, by where they go in ~mods: {relative path: path}. An archive with a ~mods folder
    keeps that folder's layout (some mods add asset folders beside their pak, such as ~mods/skins); otherwise its pak
    files go straight into ~mods. Refuses script loaders and program files, and paks that belong in another folder
    than ~mods (LogicMods is UE4SS's)."""
    files = list(regular_files(folder))
    roots = sorted({path.relative_to(folder).parts[:index + 1] for path in files
                    for index, part in enumerate(path.relative_to(folder).parts[:-1]) if part.lower() == MODS_FOLDER},
                   key=len)
    if any(root[:len(roots[0])] != roots[0] for root in roots[1:]):
        raise RuntimeError('This archive has more than one ~mods folder. Import the one you want on its own.')
    base = folder.joinpath(*roots[0]) if roots else None
    pak_folders = {path.parent for path in files if path.suffix.lower() in PAK_SUFFIXES}
    # paks in one folder of their own keep that folder's name in ~mods (Dungeons II mods look for theirs)
    prefix = next(iter(pak_folders)).name + '/' if len(pak_folders) == 1 and next(iter(pak_folders)) != folder else ''
    found = {}
    for path in files:
        relative = path.relative_to(folder)
        lowered = [part.lower() for part in relative.parts]
        suffix = path.suffix.lower()
        if suffix in PROGRAM_SUFFIXES or any(part in LOADER_FOLDERS for part in lowered[:-1]):
            raise RuntimeError('This mod needs a script loader such as UE4SS or includes program files (' +
                               relative.as_posix() + '). Blockintosh installs pak mods only; follow the mod page\'s '
                               'own instructions for this one.')
        if base is not None and path.is_relative_to(base):
            name = unicodedata.normalize('NFC', path.relative_to(base).as_posix())
        elif suffix in PAK_SUFFIXES or (base is None and path.parent in pak_folders and suffix not in DOCUMENT_SUFFIXES):
            # a pak, or a file beside one that the mod reads with it (such as Dungeons II's .neorune.json)
            name = unicodedata.normalize('NFC', prefix + path.name)
        else:
            continue   # read-mes, pictures, licences outside ~mods
        if any(existing.casefold() == name.casefold() for existing in found):
            raise RuntimeError('This mod has two files named ' + name + ' in different folders. Choose one of them '
                               'and import it on its own.')
        found[name] = path
    stems = {}
    for name in found:
        if Path(name).suffix.lower() in PAK_SUFFIXES:
            stems.setdefault(str(PurePosixPath(name).with_suffix('')).casefold(), set()).add(Path(name).suffix.lower())
    if not any('.pak' in suffixes for suffixes in stems.values()):
        raise RuntimeError('This download has no .pak file, so it isn\'t a pak mod Blockintosh can install.')
    for stem, suffixes in stems.items():
        if ('.utoc' in suffixes) != ('.ucas' in suffixes) or (('.utoc' in suffixes) and '.pak' not in suffixes):
            raise RuntimeError('This mod is incomplete: Unreal needs its .pak, .utoc and .ucas together (' + stem + ').')
    return found


def unpack(source, destination):
    """Extract (or copy) a downloaded or imported mod into destination and return its pak files."""
    source = Path(source)
    suffix = source.suffix.lower()
    if suffix in PAK_SUFFIXES:
        shutil.copy2(source, destination / source.name)
    elif suffix == '.zip' or (suffix not in ARCHIVE_SUFFIXES and zipfile.is_zipfile(source)):
        if not zipfile.is_zipfile(source):
            raise RuntimeError('This .zip file is damaged.')
        _extract_zip(source, destination)
    elif suffix in ('.7z', '.rar'):
        _extract_other(source, destination)
    else:
        raise RuntimeError('Choose a .pak file or a .zip, .7z or .rar archive with one.')
    return mod_files(destination)


def install_files(game, source, receipt, *, label):
    """Install the pak files in source (an archive or a pak) as one mod, with its receipt. Returns the mod's ID."""
    require_game(game)
    require_closed(game)
    root = library(game)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink():
        raise RuntimeError('The mod library must not be a symbolic link.')
    if receipt['provider'] == 'local':
        identifier = 'local-' + uuid.uuid4().hex[:12]
    else:
        identifier = receipt['provider'] + '-' + str(receipt['project']) + '-' + str(receipt['file'])
    if (root / identifier).exists():
        raise RuntimeError('This file is already installed.')
    with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as temporary:
        staging = Path(temporary) / 'extracted'
        staging.mkdir()
        found = unpack(source, staging)
        if game == 'dungeons2' and all('/' not in name for name in found):
            # Dungeons II mods go in a folder of their own in ~mods (~mods/<Mod>/<Mod>_P.pak)
            folder_name = re.sub(r'[^\w .()+-]', '_', str(receipt.get('name') or Path(source).stem)).strip(' .')[:60] or 'Mod'
            found = {folder_name + '/' + name: path for name, path in found.items()}
        taken = {name.casefold(): mod['name'] for mod in installed(game) for name in mod['files']}
        for name in found:
            if name.casefold() in taken:
                raise RuntimeError(name + ' is already installed by ' + taken[name.casefold()] + '. Remove that mod '
                                   'first: two mods with the same pak name would replace each other.')
        # a mod the player already has in the game folder's own ~mods loads from there; a second copy wouldn't
        there = {PurePosixPath(name).name.casefold(): mod['name'] for mod in game_folder_mods(game) for name in mod['files']}
        for name in found:
            if Path(name).suffix.lower() in PAK_SUFFIXES and PurePosixPath(name).name.casefold() in there:
                raise RuntimeError(PurePosixPath(name).name + ' is already in your game folder\'s ~mods (' +
                                   there[PurePosixPath(name).name.casefold()] + '), so it already loads when you play.')
        folder = Path(temporary) / identifier
        folder.mkdir()
        for name, path in found.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            path.rename(folder / name)
            (folder / name).chmod(0o644)
        record = {**receipt, 'game': game, 'files': sorted(found), 'installedAt': datetime.now().isoformat(),
                  'sha256': {name: _digest(folder / name) for name in found}}
        (folder / RECEIPT).write_text(json.dumps(record, indent=2) + '\n')
        folder.rename(root / identifier)
    print('Installed ' + label + ': ' + ', '.join(sorted(found)), flush=True)
    print('It loads the next time you play from Blockintosh. Your game folder is unchanged.', flush=True)
    return identifier


def _digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def import_local(game, paths):
    """Import mods the player downloaded themselves (a .pak, or an archive with one), each as its own mod."""
    for path in paths:
        path = Path(path).expanduser()
        if not path.is_file():
            raise RuntimeError('Choose a mod file: ' + str(path))
        install_files(game, path, {'provider': 'local', 'project': None, 'file': None, 'name': path.stem,
                                   'fileName': path.name}, label=path.name)


# Downloads, from the providers' own hosts only

def download(url, destination, check_host, *, expected_length=None, digests=None, headers=None):
    """Download url into destination, following redirects only to hosts check_host accepts. digests: {name: hex}
    for hashlib algorithms (sha1, md5) the provider publishes. Returns the length."""
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, fp, code, msg, response_headers, newurl):
            check_host(newurl)
            return super().redirect_request(request, fp, code, msg, response_headers, newurl)
    check_host(url)
    if isinstance(expected_length, int) and expected_length > MAX_DOWNLOAD:
        raise RuntimeError('This file is larger than the 2 GB download limit.')
    running = {name: hashlib.new(name) for name in (digests or {})}
    length = 0
    request = urllib.request.Request(url, headers={'User-Agent': 'Blockintosh', **(headers or {})})
    try:
        with urllib.request.build_opener(Redirect()).open(request, timeout=30) as response, \
                open(destination, 'wb') as output:
            check_host(response.geturl())
            while chunk := response.read(1024 * 1024):
                length += len(chunk)
                if length > MAX_DOWNLOAD:
                    raise RuntimeError('This download is larger than the 2 GB limit.')
                output.write(chunk)
                for digest in running.values():
                    digest.update(chunk)
    except OSError:
        raise RuntimeError('The download failed. Try again.') from None
    if isinstance(expected_length, int) and expected_length > 0 and length != expected_length:
        raise RuntimeError('The download is incomplete. Nothing was installed.')
    for name, value in (digests or {}).items():
        if value and running[name].hexdigest().lower() != str(value).lower():
            raise RuntimeError('The download failed its integrity check. Nothing was installed.')
    return length


def https_host(url, suffixes):
    """url, if it is HTTPS on one of the hosts (or their subdomains), without credentials or another port."""
    try:
        parsed = urllib.parse.urlsplit(url or '')
        host = (parsed.hostname or '').lower()
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme != 'https' or parsed.username or parsed.password or port not in (None, 443):
        return None
    return url if any(host == suffix or host.endswith('.' + suffix) for suffix in suffixes) else None


def download_name(url, fallback):
    """A safe local file name for a download, from its URL path (keeping its extension), else fallback."""
    name = Path(urllib.parse.unquote(urllib.parse.urlsplit(url).path)).name
    name = re.sub(r'[^\w .()+-]', '_', name).strip(' .')[:120]
    return name or fallback


# The launch mirror (launcher_dungeons.mirror)

def _real_folder(base, folder):
    """Make each folder from base down to folder a real folder in the mirror. A link to one of the player's own folders
    becomes a real folder of links to its entries, so nothing is ever written into the game folder. False when a
    file is in the way."""
    current = Path(base)
    for part in Path(folder).relative_to(base).parts:
        current = current / part
        if current.is_symlink():
            if not current.is_dir():
                return False
            source = current.resolve()
            current.unlink()
            current.mkdir()
            for entry in source.iterdir():
                if not entry.name.startswith('.'):
                    (current / entry.name).symlink_to(entry)
        elif current.exists():
            if not current.is_dir():
                return False
        else:
            current.mkdir()
    return True


# A Dungeons II mod compiled before a game update can call game functions the update removed; the game crashes when it
# does (launcher_iostore). Such a mod is left out of the launch, and the Installed list says why.
OUTDATED = ('Made for an earlier version of Minecraft Dungeons II: it calls game functions this version no longer '
            'has, and the game crashes when it does. Blockintosh leaves it out until its author updates it.')


def script_objects(game, paks):
    """The installation's script objects, to check Dungeons II mods against (None: no check)."""
    if game != 'dungeons2':
        return None
    import launcher_iostore
    return launcher_iostore.game_script_objects(Path(paks))


def outdated(base, files, objects):
    """Whether a mod's IoStore containers import script objects the game doesn't have. Unknown counts as fine."""
    if objects is None:
        return False
    import launcher_iostore
    for name in files:
        if name.lower().endswith('.utoc') and launcher_iostore.missing_imports(Path(base) / name, objects):
            return True
    return False


def check(game, mods, game_folder=(), root=None):
    """Mark installed and game-folder mods the located installation can't load (problem: OUTDATED)."""
    if game != 'dungeons2' or not (mods or game_folder):
        return
    if root is None:
        import launcher_dungeons
        record = launcher_dungeons.status().get(game)
        if not record or record.get('missing'):
            return
        root = record['path']
    objects = script_objects(game, Path(root) / PAKS)
    for mod in mods:
        if outdated(mod['path'], mod['files'], objects):
            mod['problem'] = OUTDATED
    for mod in game_folder:
        if outdated(Path(root) / PAKS / MODS_FOLDER, mod['files'], objects):
            mod['problem'] = OUTDATED


def _leave_out_game_folder_mods(game, mirror, paks, objects):
    """Take the player's own ~mods entries that the game can't load out of the mirror (never out of the game folder).
    Returns their names."""
    if objects is None:
        return []
    found = [mod for mod in game_folder_mods(game, root=mirror) if outdated(paks / MODS_FOLDER, mod['files'], objects)]
    if not found or not _real_folder(Path(mirror), paks / MODS_FOLDER):
        return []
    for mod in found:
        for top in {PurePosixPath(name).parts[0] for name in mod['files']}:
            entry = paks / MODS_FOLDER / top
            if entry.is_symlink():
                entry.unlink()
        print('Left out ' + mod['name'] + ' from your game folder\'s ' + MODS_FOLDER + ': ' + OUTDATED, flush=True)
    return [mod['name'] for mod in found]


def link_into_mirror(game, mirror):
    """Link the installed mods into the mirror's Dungeons/Content/Paks/~mods, which the mirror builds as a real folder
    (keeping links to the player's own ~mods files). Dungeons II mods the installation can't load are left out
    (OUTDATED). Returns the names linked."""
    mods = [mod for mod in installed(game) if mod['files']]
    paks = Path(mirror) / PAKS
    objects = script_objects(game, paks) if paks.is_dir() else None
    _leave_out_game_folder_mods(game, mirror, paks, objects)
    if not mods:
        return []
    if not paks.is_dir():
        print('This installation has no ' + PAKS.as_posix() + ' folder, so mods were not loaded.', flush=True)
        return []
    folder = paks / MODS_FOLDER
    # Content and Paks are links to the installation's folders until here
    if not _real_folder(Path(mirror), folder):
        print('The game folder\'s ' + MODS_FOLDER + ' isn\'t a folder, so mods were not loaded.', flush=True)
        return []
    linked = []
    left_out = [mod for mod in mods if outdated(mod['path'], mod['files'], objects)]
    for mod in left_out:
        print('Left out ' + mod['name'] + ': ' + OUTDATED, flush=True)
    mods = [mod for mod in mods if mod not in left_out]
    for mod in mods:
        groups = {}
        for name in mod['files']:
            groups.setdefault(PurePosixPath(name).parts[0], []).append(name)
        for top, names in groups.items():
            target = folder / top
            if not (target.exists() or target.is_symlink()):
                # the mod's own file or folder, whole: what the player adds to that folder in the library loads too
                target.symlink_to(Path(mod['path']) / top)
                linked.append(top)
                continue
            if '/' not in names[0]:
                print('Skipped ' + top + ' from ' + mod['name'] + ': your game folder\'s ~mods has a file with '
                      'that name.', flush=True)
                continue
            _link_files(mod, folder, names, linked)
    if linked:
        print('Mods: ' + str(len(mods)) + ' from Blockintosh\'s library (' + ', '.join(linked) + ').', flush=True)
    return linked


def _link_files(mod, folder, names, linked):
    """A mod folder whose name ~mods already has (the player's own, or another mod's): its files, one by one."""
    for name in names:
        target = folder / name
        if not _real_folder(folder, target.parent):
            print('Skipped ' + name + ' from ' + mod['name'] + ': your game folder\'s ~mods has a folder link '
                  'there.', flush=True)
            continue
        if target.exists() or target.is_symlink():
            print('Skipped ' + name + ' from ' + mod['name'] + ': your game folder\'s ~mods has a file with '
                  'that name.', flush=True)
            continue
        target.symlink_to(Path(mod['path']) / name)
        linked.append(name)


# Minecraft Dungeons on CurseForge, through the launcher's CurseForge proxy (launcher_mods.BASE). The proxy keeps the
# CurseForge API key. Projects and files are CurseForge's own and checked for Dungeons' game ID here; the catalog is
# the proxy's dungeons/search route (docs/dungeons.md, Mods), which names the game it searched.

CURSEFORGE_GAME = 69271
CURSEFORGE_SORTS = {'popular': 2, 'updated': 3, 'downloads': 6, 'newest': 11}
CURSEFORGE_IMAGE_HOSTS = ('forgecdn.net',)


def _curseforge_project(project):
    import launcher_mods
    if project <= 0:
        raise RuntimeError('Invalid CurseForge project.')
    payload = launcher_mods.api('project/' + str(project))
    detail = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(detail, dict) or detail.get('gameId') != CURSEFORGE_GAME or detail.get('id') != project:
        raise RuntimeError('This project is not a Minecraft Dungeons mod.')
    return detail


def curseforge_search(query='', sort='popular', page=0):
    import launcher_mods
    if sort not in CURSEFORGE_SORTS or not 0 <= page <= 500:
        raise RuntimeError('Invalid CurseForge search filter.')
    try:
        payload = launcher_mods.api('dungeons/search', q=query[:200], sortField=CURSEFORGE_SORTS[sort],
                                    sortOrder='desc', page=page, pageSize=20)
    except RuntimeError as error:
        if 'HTTP 404' in str(error):
            raise RuntimeError('Blockintosh\'s CurseForge proxy can\'t search Minecraft Dungeons mods yet. Its '
                               'update is waiting to be deployed.') from None
        raise
    if (not isinstance(payload, dict) or payload.get('gameId') != CURSEFORGE_GAME
            or not isinstance(payload.get('results'), list)):
        raise RuntimeError('Blockintosh\'s CurseForge proxy returned another game\'s catalog. Its Minecraft Dungeons '
                           'update is waiting to be deployed.')
    results = [{'id': item.get('id'), 'name': item.get('name') or '', 'summary': item.get('summary') or '',
                'author': item.get('author') or '', 'downloads': item.get('downloads'),
                'thumbnailUrl': https_host(item.get('thumbnailUrl'), CURSEFORGE_IMAGE_HOSTS),
                'updatedAt': item.get('dateModified')}
               for item in payload['results'] if isinstance(item, dict) and isinstance(item.get('id'), int)]
    return {'results': results, 'total': int(payload.get('total') or 0), 'page': page,
            'pageSize': int(payload.get('pageSize') or 20)}


def curseforge_details(project):
    import launcher_mods
    detail = _curseforge_project(project)
    description, description_error = '', None
    try:
        payload = launcher_mods.api(f'project/{project}/description')
        text = payload.get('data', '') if isinstance(payload, dict) else payload
        if isinstance(text, dict):
            text = text.get('description', '')
        if isinstance(text, str):
            parser = launcher_mods.DescriptionText()
            parser.feed(text)
            description = parser.text()
    except RuntimeError as error:
        description_error = str(error)
    return {'id': project, 'name': detail.get('name', ''), 'summary': detail.get('summary', ''),
            'authors': [author.get('name', '') for author in detail.get('authors') or []],
            'description': description, 'descriptionError': description_error,
            'logoUrl': https_host((detail.get('logo') or {}).get('url'), CURSEFORGE_IMAGE_HOSTS),
            'screenshots': [{'id': item['id'], 'url': https_host(item.get('url'), CURSEFORGE_IMAGE_HOSTS),
                             'title': item.get('title', '')} for item in detail.get('screenshots') or [] if 'id' in item],
            'categories': [item.get('name', '') for item in detail.get('categories') or []],
            'downloadCount': detail.get('downloadCount', 0), 'endorsements': None,
            'dateModified': detail.get('dateModified'), 'version': None,
            'distributionAllowed': detail.get('allowModDistribution') is not False,
            'websiteUrl': launcher_mods.website_url((detail.get('links') or {}).get('websiteUrl')), 'requirements': []}


RELEASES = {1: 'Release', 2: 'Beta', 3: 'Alpha'}


def _curseforge_files(project, page):
    import launcher_mods
    if not 0 <= page <= 500:
        raise RuntimeError('Invalid CurseForge page.')
    payload = launcher_mods.api('project/' + str(project) + '/files', page=page, pageSize=50)
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        raise RuntimeError('CurseForge returned an invalid file list.')
    return payload


def curseforge_files(project, page=0):
    import launcher_mods
    detail = _curseforge_project(project)
    payload = _curseforge_files(project, page)
    website = launcher_mods.website_url((detail.get('links') or {}).get('websiteUrl'))
    allowed = detail.get('allowModDistribution') is not False
    listed = []
    for item in payload['data']:
        if not isinstance(item, dict) or item.get('gameId') != CURSEFORGE_GAME or not isinstance(item.get('id'), int):
            continue
        name = item.get('fileName') or ''
        suffix = Path(name).suffix.lower()
        installable = item.get('isAvailable') is not False and suffix in ARCHIVE_SUFFIXES + PAK_SUFFIXES
        listed.append({'id': item['id'], 'name': item.get('displayName') or name or 'File', 'version': None,
                       'fileName': name, 'format': suffix.lstrip('.').upper(), 'size': item.get('fileLength'),
                       'date': item.get('fileDate'), 'label': RELEASES.get(item.get('releaseType'), 'File'),
                       'description': '', 'primary': False, 'installable': installable,
                       'note': None if installable else ('Unavailable' if item.get('isAvailable') is False
                                                         else 'Install this format by hand'),
                       'websiteUrl': website + '/files/' + str(item['id']) if website else None})
    pagination = payload.get('pagination') or {}
    has_next = (isinstance(pagination.get('index'), int) and pagination.get('resultCount', 0) > 0
                and pagination['index'] + pagination['resultCount'] < min(pagination.get('totalCount', 0), 10000))
    return {'files': listed, 'websiteUrl': website, 'distributionAllowed': allowed, 'hasNext': bool(has_next),
            'download': 'direct' if allowed else 'website', 'account': None}


def curseforge_install(project, file_id, page=0):
    import launcher_mods
    require_closed('dungeons')
    detail = _curseforge_project(project)
    if detail.get('allowModDistribution') is False:
        raise RuntimeError('The author requires downloading from CurseForge. Download it there, then use Import File.')
    if installed_from('dungeons', 'curseforge', project, file_id):
        raise RuntimeError('This file is already installed.')
    selected = next((item for item in _curseforge_files(project, page)['data'] if item.get('id') == file_id), None)
    if selected is None or selected.get('isAvailable') is False:
        raise RuntimeError('This file is no longer available. Refresh the file list.')
    if selected.get('gameId') != CURSEFORGE_GAME:
        raise RuntimeError('This file is not a Minecraft Dungeons mod.')
    suffix = Path(selected.get('fileName') or '').suffix.lower()
    if suffix not in ARCHIVE_SUFFIXES + PAK_SUFFIXES:
        raise RuntimeError('This file isn\'t a .pak or an archive with one. Download it from CurseForge instead.')
    url = launcher_mods.resolve_download(project, selected)
    digests = {{1: 'sha1', 2: 'md5'}[entry['algo']]: entry.get('value') for entry in selected.get('hashes') or []
               if isinstance(entry, dict) and entry.get('algo') in (1, 2)}
    label = selected.get('displayName') or selected.get('fileName') or str(file_id)
    print('Downloading ' + label + ' from CurseForge', flush=True)
    with tempfile.TemporaryDirectory(prefix='bom-curseforge-') as temporary:
        archive = Path(temporary) / ('download' + suffix)
        download(url, archive, launcher_mods.download_host, expected_length=selected.get('fileLength'), digests=digests)
        install_files('dungeons', archive, {
            'provider': 'curseforge', 'project': project, 'file': file_id, 'name': detail.get('name') or label,
            'version': selected.get('displayName'), 'fileName': selected.get('fileName'),
            'author': ', '.join(author.get('name', '') for author in detail.get('authors') or []) or None,
            'thumbnailUrl': https_host((detail.get('logo') or {}).get('thumbnailUrl') or (detail.get('logo') or {}).get('url'),
                                       CURSEFORGE_IMAGE_HOSTS),
            'websiteUrl': launcher_mods.website_url((detail.get('links') or {}).get('websiteUrl'))}, label=label)


# One interface for both games' Mods tabs (launcher_service: dungeons-mods-*)

def search(game, query='', sort='popular', page=0):
    import launcher_nexus
    return curseforge_search(query, sort, page) if require_game(game) == 'dungeons' else launcher_nexus.search(query, sort, page)


def details(game, project):
    import launcher_nexus
    return curseforge_details(project) if require_game(game) == 'dungeons' else launcher_nexus.details(project)


def files(game, project, page=0):
    import launcher_nexus
    return curseforge_files(project, page) if require_game(game) == 'dungeons' else launcher_nexus.files(project)


def install(game, project, file_id, page=0):
    import launcher_nexus
    if require_game(game) == 'dungeons':
        curseforge_install(project, file_id, page)
    else:
        launcher_nexus.install(project, file_id)
