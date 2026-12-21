"""Account-aware Minecraft content imports and non-destructive world archives.

Account selection and pack classification follow BedrockOnLinux bol.content
(MIT); the archive validation and transactional staging are implemented here.
"""
import json
import hashlib
import fcntl
from datetime import datetime, timedelta
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import time
import uuid
import unicodedata
import zipfile
from launcher_content_migration import migrated_sources
from launcher_shared_content import managed_path

MAX_ARCHIVE_BYTES = 16 * 1024**3
MAX_ARCHIVE_ENTRIES = 100_000
MAX_PACK_LANG_BYTES = 8 * 1024**2


def read_pack_manifest(path):
    """Read Bedrock JSON comments without changing strings or the pack's files."""
    path = Path(path)
    text = path.read_text(encoding='utf-8-sig')
    # Match strings first so URLs, escaped quotes and comment markers in display
    # text survive. Whitespace preserves token boundaries and error positions.
    tokens = r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*[\s\S]*?\*/'
    text = re.sub(tokens, lambda match: match[0] if match[0].startswith('"') else
                  re.sub(r'[^\r\n]', ' ', match[0]), text)
    try:
        manifest = json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError(f'Invalid pack manifest.json at line {error.lineno}, '
                           f'column {error.colno}: {error.msg}.') from error
    if not isinstance(manifest, dict):
        raise RuntimeError('Invalid pack manifest.json: expected a JSON object.')
    return manifest


def content_roots(prefix, edition=None, *, include_migrated=False):
    """All saves in this Wine profile, including GDK Preview and legacy UWP."""
    prefix = Path(prefix).resolve()
    users = prefix / 'drive_c/users'
    patterns = []
    names = ['Minecraft Bedrock', 'Minecraft Bedrock Preview']
    if edition is not None:
        names = ['Minecraft Bedrock Preview' if edition == 'preview' else 'Minecraft Bedrock']
    for name in names:
        patterns.append('*/AppData/Roaming/' + name + '/Users/*/games/com.mojang')
    packages = ['Microsoft.MinecraftUWP_*', 'Microsoft.MinecraftWindowsBeta_*']
    if edition is not None:
        packages = [packages[1 if edition == 'preview' else 0]]
    for package in packages:
        patterns.append('*/AppData/Local/Packages/' + package + '/LocalState/games/com.mojang')
    roots = {}
    migrated = migrated_sources(prefix)
    for pattern in patterns:
        for path in users.glob(pattern):
            try:
                resolved = path.resolve()
                shared = managed_path(path, prefix)
                if (shared or resolved.is_relative_to(prefix)) and path.is_dir() and (shared or include_migrated or not any(resolved.is_relative_to(old) for old in migrated)):
                    roots.setdefault(resolved, path if shared else resolved)
            except OSError:
                continue
    return sorted(roots.values())


def options_files(prefix, edition=None):
    return [root / 'minecraftpe/options.txt' for root in content_roots(prefix, edition)
            if (root / 'minecraftpe/options.txt').is_file()]


def latest_options(prefix, edition=None):
    paths = options_files(prefix, edition)
    return max(paths, key=lambda p: p.stat().st_mtime_ns) if paths else None


def shared_content(prefix, edition=None):
    name = 'Minecraft Bedrock Preview' if edition == 'preview' else 'Minecraft Bedrock'
    paths = list((Path(prefix) / 'drive_c/users').glob(
        '*/AppData/Roaming/' + name + '/Users/Shared/games/com.mojang'))
    migrated = migrated_sources(prefix)
    paths = [p for p in paths if managed_path(p, prefix) or not any(p.resolve().is_relative_to(old) for old in migrated)]
    paths = list({p.resolve(): p for p in paths}.values())
    for path in paths:
        # Validate external edition aliases before using them for imports.
        if not path.resolve().is_relative_to(Path(prefix).resolve()) and not managed_path(path, prefix):
            raise RuntimeError('Minecraft content is outside this profile.')
    if len(paths) == 1:
        return paths[0]
    latest = latest_options(prefix, edition)
    if latest and 'Users' in latest.parts:
        return latest.parents[4] / 'Shared/games/com.mojang'
    users = [p for p in (Path(prefix) / 'drive_c/users').glob('*')
             if p.is_dir() and p.name.lower() not in ('public', 'default', 'default user')]
    if len(users) != 1:
        raise RuntimeError('Prepare this profile before importing Minecraft content.')
    return users[0] / ('AppData/Roaming/' + name + '/Users/Shared/games/com.mojang')


def active_content(prefix, edition=None):
    latest = latest_options(prefix, edition)
    return latest.parent.parent if latest else shared_content(prefix, edition)


def content_destination(prefix, subfolder, edition=None):
    if subfolder in ('minecraftWorlds', 'world_templates', 'custom_skins'):
        return active_content(prefix, edition) / subfolder
    return shared_content(prefix, edition) / subfolder


def worlds(prefix):
    prefix = Path(prefix).resolve()
    output = []
    for root in content_roots(prefix):
        edition = 'preview' if any('Preview' in p or 'WindowsBeta' in p for p in root.parts) else 'release'
        for folder in sorted((root / 'minecraftWorlds').glob('*')):
            if folder.is_symlink() or not folder.is_dir():
                continue
            try:
                if not (folder / 'level.dat').is_file():
                    continue
                try:
                    name = (folder / 'levelname.txt').read_text(encoding='utf-8').strip()[:200]
                except (OSError, UnicodeError):
                    name = folder.name
                # Bedrock updates LevelDB throughout play; level.dat alone can lag.
                saved = (folder / 'level.dat').stat().st_mtime
                for entry in (folder / 'db').glob('*'):
                    if not entry.is_symlink() and entry.is_file() and entry.suffix.lower() in ('.ldb', '.log', '.sst'):
                        saved = max(saved, entry.stat().st_mtime)
                output.append({'id': folder.relative_to(prefix).as_posix(),
                               'name': name or folder.name, 'path': str(folder),
                               'edition': edition, 'modified': saved})
            except OSError:
                # A single save being moved/deleted must not hide other worlds.
                continue
    return output


def world_folder(prefix, identifier):
    matches = [w for w in worlds(prefix) if w['id'] == identifier or Path(w['path']).name == identifier]
    match = matches[0] if len(matches) == 1 else None
    if match is None:
        raise RuntimeError('The selected world was not found in this profile.')
    return Path(match['path'])


def world_activity(prefix, saves):
    """Preserve observed save days instead of moving a world between chart bars."""
    from launcher_profiles import DATA, atomic_json
    today = datetime.now().date()
    days = [(today - timedelta(days=6 - index)).isoformat() for index in range(7)]
    scope = hashlib.sha256(str(Path(prefix).resolve()).encode()).hexdigest()
    path = DATA / 'world-activity' / (scope + '.json')
    events = {}
    def update():
        nonlocal events
        try:
            previous = json.loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if not isinstance(previous, dict):
            previous = {}
        events = {day: set(value for value in previous.get(day, []) if isinstance(value, str))
                  for day in days if isinstance(previous.get(day, []), list)}
        for world in saves:
            day = datetime.fromtimestamp(world['modified']).date().isoformat()
            if day in days:
                events.setdefault(day, set()).add(world['id'])
        serialized = {day: sorted(values) for day, values in events.items() if values}
        if serialized != previous:
            atomic_json(path, serialized)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            update()
    except OSError:
        # Save discovery still works when history storage is temporarily unavailable.
        pass
    return [{'day': day, 'count': len(events.get(day, []))} for day in days]


def pack_translations(folder):
    """Read English display strings without making a broken lang file hide a pack."""
    folder = Path(folder).resolve()
    path = folder / 'texts/en_US.lang'
    try:
        if not path.resolve().is_relative_to(folder) or not path.is_file():
            return {}
        with path.open('rb') as stream:
            data = stream.read(MAX_PACK_LANG_BYTES + 1)
        if len(data) > MAX_PACK_LANG_BYTES:
            return {}
        text = data.decode('utf-8-sig')
    except (OSError, UnicodeError, RuntimeError):
        return {}
    translations = {}
    for line in text.splitlines():
        if line.lstrip().startswith('#'):
            continue
        key, separator, value = line.partition('=')
        # Bedrock translator comments follow a tab + # (commonly ###).
        value = value.split('\t#', 1)[0].split('##', 1)[0].strip()
        key = key.strip()
        if separator and key and value:
            translations[key] = value
    return translations


def installed_packs(prefix):
    output = []
    for root in content_roots(prefix):
        edition = 'preview' if any('Preview' in p or 'WindowsBeta' in p for p in root.parts) else 'release'
        for kind in ('behavior_packs', 'resource_packs', 'skin_packs', 'world_templates',
                     'development_behavior_packs', 'development_resource_packs'):
            for folder in sorted((root / kind).glob('*')):
                try:
                    if not folder.is_dir():
                        continue
                    manifest = read_pack_manifest(folder / 'manifest.json')
                    header = manifest['header']
                    if not isinstance(header, dict):
                        continue
                    translations = pack_translations(folder)
                    name = str(header.get('name') or folder.name)
                    description = str(header.get('description', ''))
                    version = header.get('version', [])
                    version = '.'.join(map(str, version)) if isinstance(version, list) else str(version)
                    minimum = header.get('min_engine_version')
                    minimum = '.'.join(map(str, minimum)) if isinstance(minimum, list) else ''
                    try:
                        source = json.loads((folder / '.bom-source.json').read_text())
                        if not isinstance(source, dict):
                            source = {}
                    except (OSError, ValueError):
                        source = {}
                    output.append({'id': str(folder), 'path': str(folder),
                                   'linked': folder.is_symlink() or folder.parent.is_symlink(),
                                   'name': translations.get(name, name)[:200],
                                   'version': version, 'kind': kind, 'edition': edition,
                                   'uuid': str(header.get('uuid', '')),
                                   'description': translations.get(description, description)[:10000],
                                   'minimumGameVersion': minimum,
                                   'sourceProject': source.get('project') if type(source.get('project')) is int else None,
                                   'sourceFile': source.get('file') if type(source.get('file')) is int else None,
                                   'iconPath': str(folder / 'pack_icon.png') if (folder / 'pack_icon.png').is_file() else None})
                except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                    continue
    return output


PACK_KINDS = ('behavior_packs', 'resource_packs', 'skin_packs', 'world_templates',
              'development_behavior_packs', 'development_resource_packs')
# How long the poll made while a game runs may reuse its last scan when no world or pack folder changed
PLAYING_SCAN_SECONDS = 60


def content_signature(prefix):
    """The dates of the world and pack folders and of what they hold: they change when a world or pack is added,
    removed, renamed or replaced, but not each time the game saves a world."""
    entries = []
    for root in content_roots(prefix):
        for kind in ('minecraftWorlds',) + PACK_KINDS:
            folder = root / kind
            try:
                entries.append([str(folder), folder.stat().st_mtime_ns])
                with os.scandir(folder) as children:
                    entries += sorted([child.path, child.stat(follow_symlinks=False).st_mtime_ns] for child in children)
            except OSError:
                continue
    return entries


def while_playing(prefix, now=None):
    """worlds() and installed_packs() for the launcher's poll while a game runs (content-status). A full scan reads
    every world's LevelDB file dates and every pack's manifest and language file; the last one is reused for up to a
    minute while the folders' dates are unchanged, so a world's play date may trail by that much."""
    from launcher_profiles import DATA, atomic_json
    now = time.time() if now is None else now
    scope = hashlib.sha256(str(Path(prefix).resolve()).encode()).hexdigest()
    path = DATA / 'content-status' / (scope + '.json')
    signature = content_signature(prefix)
    try:
        cached = json.loads(path.read_text())
        if (isinstance(cached, dict) and cached.get('signature') == signature and
                isinstance(cached.get('time'), (int, float)) and 0 <= now - cached['time'] < PLAYING_SCAN_SECONDS and
                isinstance(cached.get('worlds'), list) and isinstance(cached.get('packs'), list)):
            return cached['worlds'], cached['packs']
    except (OSError, ValueError):
        pass
    saves, packs = worlds(prefix), installed_packs(prefix)
    try:
        atomic_json(path, {'time': now, 'signature': signature, 'worlds': saves, 'packs': packs})
    except OSError:
        pass
    return saves, packs


def regular_tree(folder):
    for root, dirs, files in os.walk(folder, followlinks=False):
        for name in dirs + files:
            path = Path(root) / name
            if path.is_symlink():
                raise RuntimeError('Content contains a symbolic link: ' + name)
            if name in files and not stat.S_ISREG(path.stat().st_mode):
                raise RuntimeError('Content contains a non-regular file: ' + name)
        for name in files:
            yield Path(root) / name


def remove_pack(prefix, identifier, edition):
    """Uninstall exactly one listed pack, retaining its files for recovery."""
    prefix = Path(prefix).resolve()
    match = next((pack for pack in installed_packs(prefix)
                  if pack['id'] == identifier and pack['edition'] == edition), None)
    if match is None:
        raise RuntimeError('The selected pack is no longer installed in this profile and edition.')
    folder = Path(match['path'])
    # Enumeration alone is insufficient when a parent folder is a junction.
    for path in (folder, *folder.parents):
        if path == prefix:
            break
        if path.is_symlink() or not path.is_relative_to(prefix):
            if path != folder and managed_path(folder, prefix):
                continue
            raise RuntimeError('Installed pack paths must not contain symbolic links.')
    list(regular_tree(folder))
    removed = prefix / '.removed-packs'
    if removed.is_symlink():
        raise RuntimeError('The removed-pack folder must not be a symbolic link.')
    removed.mkdir(exist_ok=True)
    destination = removed / str(uuid.uuid4())
    destination.mkdir()
    try:
        (destination / 'removal.json').write_text(json.dumps({
            'name': match['name'], 'originalPath': str(folder.relative_to(prefix)),
            'edition': edition, 'removedAt': datetime.now().isoformat()}, indent=2) + '\n')
        folder.rename(destination / folder.name)
    except Exception:
        (destination / 'removal.json').unlink(missing_ok=True)
        destination.rmdir()
        raise
    return str(destination)


def export_world(prefix, identifier, destination):
    folder = world_folder(prefix, identifier)
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.lower() != '.mcworld':
        raise RuntimeError('Choose a .mcworld destination.')
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('Choose a new filename; existing exports are not overwritten.')
    if destination.resolve().is_relative_to(folder.resolve()):
        raise RuntimeError('Export outside the live world folder.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.world-export-', dir=destination.parent)
    os.close(fd)
    staged = Path(temporary)
    try:
        with zipfile.ZipFile(staged, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path in regular_tree(folder):
                archive.write(path, path.relative_to(folder).as_posix())
        with zipfile.ZipFile(staged) as archive:
            bad = archive.testzip()
            if bad:
                raise RuntimeError('Archive verification failed: ' + bad)
        # Atomic publication with no overwrite, even if another process wins.
        os.link(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    return str(destination)


def validate_entries(archive, budget):
    entries = archive.infolist()
    budget['count'] += len(entries)
    budget['bytes'] += sum(entry.file_size for entry in entries)
    if budget['count'] > MAX_ARCHIVE_ENTRIES or budget['bytes'] > MAX_ARCHIVE_BYTES:
        raise RuntimeError('This content archive is too large to import.')
    seen = set()
    components = {}
    kinds = {}
    for entry in entries:
        raw = entry.filename
        path = PurePosixPath(raw)
        mode = entry.external_attr >> 16
        if (not raw or '\\' in raw or ':' in raw or path.is_absolute() or '..' in path.parts or
            any(ord(c) < 32 for c in raw) or not path.parts or
            stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))):
            raise RuntimeError('Unsafe content archive path: ' + raw)
        key = unicodedata.normalize('NFC', '/'.join(path.parts)).casefold()
        if key in seen:
            raise RuntimeError('Duplicate content archive path: ' + raw)
        seen.add(key)
        for length in range(1, len(path.parts) + 1):
            spelling = '/'.join(path.parts[:length])
            component = unicodedata.normalize('NFC', spelling).casefold()
            if component in components and components[component] != spelling:
                raise RuntimeError('Case-colliding content archive path: ' + raw)
            components[component] = spelling
            kind = 'directory' if length < len(path.parts) or entry.is_dir() else 'file'
            if component in kinds and kinds[component] != kind:
                raise RuntimeError('Conflicting content archive path: ' + raw)
            kinds[component] = kind


def safe_extract(source, destination, budget):
    with zipfile.ZipFile(source) as archive:
        validate_entries(archive, budget)
        archive.extractall(destination)


def pack_type(manifest):
    modules = manifest.get('modules', [])
    types = {str(m.get('type', '')).lower() for m in modules if isinstance(m, dict)}
    if types & {'skin_pack', 'skins'}:
        return 'skin_packs'
    if types & {'data', 'script', 'client_data'}:
        return 'behavior_packs'
    if 'world_template' in types:
        return 'world_templates'
    if 'resources' in types:
        return 'resource_packs'
    raise RuntimeError('The manifest does not declare a supported Bedrock pack type.')


def safe_name(name):
    return re.sub(r'[^\w .()-]', '_', str(name).strip())[:80] or 'Imported'


def import_content(prefix, source, edition=None):
    source = Path(source).expanduser().resolve()
    extension = source.suffix.lower()
    if extension not in ('.mcworld', '.mcpack', '.mcaddon', '.mctemplate', '.mcskin', '.zip'):
        raise RuntimeError('Choose a Minecraft world, pack, addon, template or skin archive.')
    if not source.is_file() or not zipfile.is_zipfile(source):
        raise RuntimeError('The selected file is not a Minecraft ZIP archive.')
    base = active_content(prefix, edition)
    base.mkdir(parents=True, exist_ok=True)
    budget = {'count': 0, 'bytes': 0}
    committed = []
    with tempfile.TemporaryDirectory(prefix='.import-', dir=base) as temporary:
        staging = Path(temporary) / 'payload'
        staging.mkdir()
        safe_extract(source, staging, budget)
        # Addons may wrap BP/RP archives; ZIP is accepted only after inspection.
        expanded = set()
        for depth in range(5):
            nested = [p for p in staging.rglob('*') if p.is_file() and
                      p.suffix.lower() in ('.mcpack', '.mcaddon', '.mcworld', '.mctemplate', '.zip') and p not in expanded]
            if not nested:
                break
            if depth == 4:
                raise RuntimeError('Content archives are nested too deeply.')
            for path in nested:
                expanded.add(path)
                target = path.parent / ('.unpacked-' + uuid.uuid4().hex)
                target.mkdir()
                safe_extract(path, target, budget)
        if list(staging.rglob('level.dat')):
            # Support both archives rooted at the world and one enclosing folder.
            levels = list(staging.rglob('level.dat'))
            roots = [p.parent for p in levels if (p.parent / 'db').is_dir()]
            if len(roots) != 1:
                raise RuntimeError('The archive must contain one complete Bedrock world (level.dat and db).')
            is_template = extension == '.mctemplate'
            if (roots[0] / 'manifest.json').is_file():
                manifest = read_pack_manifest(roots[0] / 'manifest.json')
                is_template = is_template or any(m.get('type') == 'world_template' for m in manifest.get('modules', []) if isinstance(m, dict))
            plans = [(roots[0], 'world_templates' if is_template else 'minecraftWorlds', source.stem)]
        else:
            plans = []
            claimed = []
            for path in sorted(staging.rglob('manifest.json'), key=lambda p: len(p.parts)):
                folder = path.parent
                if any(folder.is_relative_to(parent) for parent in claimed):
                    continue
                manifest = read_pack_manifest(path)
                if (not isinstance(manifest, dict) or not isinstance(manifest.get('header'), dict)
                        or not isinstance(manifest.get('modules'), list) or not manifest['modules']):
                    raise RuntimeError('A pack has an invalid manifest.')
                name = manifest['header'].get('name', source.stem)
                plans.append((folder, pack_type(manifest), name))
                claimed.append(folder)
            if not plans:
                raise RuntimeError('No Minecraft pack manifest was found.')
        destinations = []
        # Validate all roots before publishing any part of an addon.
        for folder, subfolder, name in plans:
            list(regular_tree(folder))
            target_root = content_destination(prefix, subfolder, edition)
            target_root.mkdir(parents=True, exist_ok=True)
            if (folder / 'manifest.json').is_file():
                header = read_pack_manifest(folder / 'manifest.json').get('header', {})
                pack_uuid = header.get('uuid')
                if pack_uuid:
                    for existing in target_root.glob('*/manifest.json'):
                        try:
                            current = read_pack_manifest(existing).get('header', {})
                        except (OSError, ValueError, RuntimeError):
                            continue
                        if str(current.get('uuid', '')).casefold() == str(pack_uuid).casefold():
                            raise RuntimeError('This pack UUID is already installed: ' + str(name) + '. Reveal the existing pack in Add-ons before importing another version.')
            destination = target_root / (safe_name(name) + '-' + uuid.uuid4().hex[:12])
            destinations.append((folder, destination))
        try:
            for folder, destination in destinations:
                folder.rename(destination)
                committed.append(destination)
        except BaseException:
            # Only newly imported directories are rolled back; existing data is untouched.
            for i, destination in enumerate(committed):
                destination.rename(Path(temporary) / ('rollback-' + str(i)))
            raise
    return [str(path) for path in committed]
