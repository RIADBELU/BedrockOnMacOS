"""Skin packs kept by the launcher and copied into every profile's premium_cache.

Custom geometry skin packs only load from Minecraft's premium_cache, which the
game prunes on its own. The launcher keeps one library in its data directory and,
before each GDK launch, copies every enabled pack back into the premium_cache of
the edition being launched. Copies are real files (APFS clones where possible),
never links: a cleanup that deleted through a link would empty the library.

A record beside the copies lists the folders the launcher placed. Only those are
ever replaced or removed; the player's own folders are never touched.
"""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import uuid

import launcher_profiles as profiles
from launcher_content import pack_translations, pack_type, read_pack_manifest, regular_tree, safe_extract
from launcher_content_migration import signature
from launcher_shared_content import managed_path

STORE = 'global-skin-packs'
SOURCE = '.source.json'
PAYLOAD = 'pack'
LOCK = '.lock'
SETTINGS = 'settings.json'
RECORD = '.blockintosh-global-skins.json'
STAGED = '.blockintosh-copy-'
NAMESPACES = {'release': 'Minecraft Bedrock', 'preview': 'Minecraft Bedrock Preview'}
ARCHIVES = ('.mcpack', '.mcaddon', '.zip')
# Off by default: .lru.json's format is inferred from players' folders, not
# documented. Restoring at every launch already undoes an eviction; writing the
# game's own file could only add protection during a session, at the risk of
# confusing the game if the guess is wrong.
TOUCH_LRU = 'touchLRU'


def store():
    return profiles.DATA / STORE


def _plain(path, boundary):
    path, boundary = Path(path).absolute(), Path(boundary).absolute()
    if not path.is_relative_to(boundary):
        raise RuntimeError('Global skin pack storage is outside its folder.')
    for current in (path, *path.parents):
        if current.is_symlink():
            raise RuntimeError('Global skin pack storage must not use symbolic links: ' + str(current))
        if current == boundary:
            return path
    return path


def _root():
    root = store()
    _plain(root, profiles.DATA)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


class _Locked:
    """One writer at a time: imports from the launcher and the launch-time restore."""
    def __enter__(self):
        self.stream = (_root() / LOCK).open('a')
        fcntl.flock(self.stream, fcntl.LOCK_EX)
        return self

    def __exit__(self, *_):
        self.stream.close()


def _uuid(value):
    try:
        text = str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as error:
        raise RuntimeError('This skin pack’s manifest has no valid UUID.') from error
    return text


def _uuid_or_none(value):
    try:
        return _uuid(value)
    except RuntimeError:
        return None


def _clone(source, destination):
    """APFS clone of the whole tree (instant, no extra space); a plain copy elsewhere."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        clonefile = libc.clonefile
        clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
        # CLONE_NOFOLLOW | CLONE_NOOWNERCOPY
        if clonefile(os.fsencode(source), os.fsencode(destination), 0x0001 | 0x0002) == 0:
            return
    except (AttributeError, OSError):
        pass
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, symlinks=True)


def _write_json(path, value):
    temporary = path.with_name('.' + path.name + '-' + uuid.uuid4().hex)
    try:
        temporary.write_text(json.dumps(value, indent=2) + '\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def settings():
    try:
        value = json.loads((store() / SETTINGS).read_text())
    except (OSError, ValueError):
        return {TOUCH_LRU: False}
    return {TOUCH_LRU: isinstance(value, dict) and value.get(TOUCH_LRU) is True}


def _source(folder):
    try:
        record = json.loads((folder / SOURCE).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get('uuid') != folder.name:
        return None
    editions = record.get('editions')
    if not isinstance(editions, dict):
        editions = {}
    record['editions'] = {edition: editions.get(edition, True) is not False for edition in NAMESPACES}
    record['enabled'] = record.get('enabled', True) is not False
    return record


def packs():
    root = store()
    if not root.is_dir() or root.is_symlink():
        return []
    output = []
    for folder in sorted(root.iterdir()):
        if folder.name.startswith('.') or folder.is_symlink() or not folder.is_dir():
            continue
        record = _source(folder)
        payload = folder / PAYLOAD
        if record is None or payload.is_symlink() or not (payload / 'manifest.json').is_file():
            continue
        icon = payload / 'pack_icon.png'
        output.append({'uuid': record['uuid'], 'name': record.get('name') or record['uuid'],
                       'version': record.get('version', ''), 'skins': record.get('skins'),
                       'hasGeometry': record.get('hasGeometry') is True, 'enabled': record['enabled'],
                       'release': record['editions']['release'], 'preview': record['editions']['preview'],
                       'path': str(payload), 'iconPath': str(icon) if icon.is_file() else None,
                       'importedAt': record.get('importedAt')})
    return sorted(output, key=lambda pack: pack['name'].casefold())


def _describe(folder, manifest):
    header = manifest['header']
    translations = pack_translations(folder)
    name = str(header.get('name') or folder.name)
    name = translations.get(name, name)
    skins = None
    try:
        listing = json.loads((folder / 'skins.json').read_text(encoding='utf-8-sig'))
        if isinstance(listing, dict):
            if isinstance(listing.get('skins'), list):
                skins = len(listing['skins'])
            # A skin pack's display name is usually skinpack.<localization_name>.
            local = translations.get('skinpack.' + str(listing.get('localization_name', '')))
            if local:
                name = local
    except (OSError, ValueError):
        pass
    version = header.get('version', [])
    version = '.'.join(map(str, version)) if isinstance(version, list) else str(version)
    has_geometry = any(path.name.casefold() == 'geometry.json' for path in regular_tree(folder))
    return {'uuid': _uuid(header.get('uuid')), 'name': name[:200], 'version': version,
            'skins': skins, 'hasGeometry': has_geometry}


def _skin_packs(staging):
    """Skin pack folders in an unpacked archive or folder; other pack types are refused."""
    found, claimed, others = [], [], 0
    for path in sorted(staging.rglob('manifest.json'), key=lambda p: len(p.parts)):
        folder = path.parent
        if any(folder.is_relative_to(parent) for parent in claimed):
            continue
        manifest = read_pack_manifest(path)
        if (not isinstance(manifest.get('header'), dict) or not isinstance(manifest.get('modules'), list)
                or not manifest['modules']):
            raise RuntimeError('A pack has an invalid manifest.')
        claimed.append(folder)
        try:
            kind = pack_type(manifest)
        except RuntimeError:
            kind = None
        if kind == 'skin_packs':
            found.append((folder, manifest))
        else:
            others += 1
    if not found:
        raise RuntimeError('No skin pack found. Choose a skin pack’s .mcpack, .zip or folder.'
                           if not others else 'This is not a skin pack. Import other packs with Import File.')
    return found


def add(source, *, replace=False):
    """Import skin packs; a pack already in the library is replaced only when asked."""
    source = Path(source).expanduser().resolve()
    if source.is_file():
        if source.suffix.lower() not in ARCHIVES:
            raise RuntimeError('Choose a skin pack’s .mcpack, .zip or folder.')
    elif not source.is_dir():
        raise RuntimeError('The chosen skin pack was not found.')
    imported, duplicates = [], []
    with _Locked():
        root = _root()
        with tempfile.TemporaryDirectory(prefix='.import-', dir=root) as temporary:
            staging = Path(temporary) / 'payload'
            if source.is_dir():
                list(regular_tree(source))  # refuses links and special files
                shutil.copytree(source, staging)
            else:
                staging.mkdir()
                budget = {'count': 0, 'bytes': 0}
                safe_extract(source, staging, budget)
                # An .mcaddon or a bundle may wrap each pack in its own archive.
                for path in sorted(staging.rglob('*')):
                    if path.is_file() and path.suffix.lower() in ARCHIVES:
                        target = path.with_name('.unpacked-' + uuid.uuid4().hex)
                        target.mkdir()
                        safe_extract(path, target, budget)
            plans = []
            for folder, manifest in _skin_packs(staging):
                list(regular_tree(folder))
                details = _describe(folder, manifest)
                if any(plan[1]['uuid'] == details['uuid'] for plan in plans):
                    raise RuntimeError('This file contains the same skin pack twice.')
                existing = root / details['uuid']
                if (existing.exists() or existing.is_symlink()) and not replace:
                    duplicates.append({'uuid': details['uuid'], 'name': details['name']})
                    continue
                plans.append((folder, details))
            for folder, details in plans:
                entry = Path(temporary) / ('entry-' + details['uuid'])
                entry.mkdir()
                folder.rename(entry / PAYLOAD)
                _write_json(entry / SOURCE, {
                    'version': 1, **details, 'signature': signature(entry / PAYLOAD),
                    'source': source.name, 'importedAt': int(time.time()),
                    'enabled': True, 'editions': {edition: True for edition in NAMESPACES}})
                destination = _plain(root / details['uuid'], root)
                if destination.exists():
                    previous = _source(destination)
                    if previous is not None:
                        # A new version keeps the player's choices for that pack.
                        record = json.loads((entry / SOURCE).read_text())
                        record.update(enabled=previous['enabled'], editions=previous['editions'])
                        _write_json(entry / SOURCE, record)
                    destination.rename(Path(temporary) / ('replaced-' + details['uuid']))
                entry.rename(destination)
                imported.append(details['uuid'])
    return {'imported': imported, 'duplicates': duplicates, 'packs': packs()}


def remove(identifier):
    identifier = _uuid(identifier)
    with _Locked():
        root = _root()
        folder = _plain(root / identifier, root)
        if not folder.is_dir():
            raise RuntimeError('That skin pack is no longer in your global skin packs.')
        # Rename first so a half-deleted pack is never restored into a profile.
        trash = root / ('.removed-' + uuid.uuid4().hex)
        folder.rename(trash)
        shutil.rmtree(trash)
    return {'packs': packs()}


def configure(identifier=None, *, enabled=None, release=None, preview=None, touch_lru=None):
    with _Locked():
        root = _root()
        if touch_lru is not None:
            _write_json(root / SETTINGS, {**settings(), TOUCH_LRU: touch_lru})
        if identifier is not None:
            folder = _plain(root / _uuid(identifier), root)
            record = _source(folder)
            if record is None:
                raise RuntimeError('That skin pack is no longer in your global skin packs.')
            if enabled is not None:
                record['enabled'] = enabled
            for edition, value in (('release', release), ('preview', preview)):
                if value is not None:
                    record['editions'][edition] = value
            _write_json(folder / SOURCE, record)
    return {'packs': packs(), **settings()}


def _destinations(prefix, edition):
    """Each Wine user's premium_cache/skin_packs for this edition, once per real folder."""
    prefix = Path(prefix).absolute()
    users = prefix / 'drive_c/users'
    output = {}
    if not users.is_dir() or users.is_symlink():
        return []
    for user in sorted(users.iterdir()):
        if user.name.casefold() in ('public', 'default', 'default user') or user.is_symlink():
            continue
        namespace = user / 'AppData/Roaming' / NAMESPACES[edition]
        target = namespace / 'premium_cache/skin_packs'
        try:
            # A profile's shared library is reached through its own validated
            # edition link; any other link is refused.
            if not managed_path(target, prefix):
                _plain(target, prefix)
        except (OSError, ValueError, RuntimeError):
            continue
        if not namespace.is_dir():
            continue  # The game hasn't made this edition's folder for this user.
        output.setdefault(namespace.resolve(), target)
    return list(output.values())


def _identity(folder):
    try:
        return _uuid(read_pack_manifest(folder / 'manifest.json')['header']['uuid'])
    except (OSError, KeyError, TypeError, RuntimeError):
        return None


def _touch_lru(cache, identifiers):
    """Mark the packs as just used, only in a file whose shape matches what we expect."""
    path = cache / '.lru.json'
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if (not isinstance(value, dict) or value.get('version') != 1 or not isinstance(value.get('entries'), list)
            or not all(isinstance(entry, dict) and isinstance(entry.get('id'), str) for entry in value['entries'])):
        return
    now = int(time.time())
    entries = {entry['id']: entry for entry in value['entries']}
    for identifier in identifiers:
        entries.setdefault(identifier, {'id': identifier})['last_used_sec'] = now
    value['entries'] = list(entries.values())
    _write_json(path, value)


def _restore_into(target, wanted, *, touch):
    """Bring one skin_packs folder in line with the library; returns (restored, removed)."""
    target.mkdir(parents=True, exist_ok=True)
    try:
        record = json.loads((target / RECORD).read_text())
        placed = record['placed'] if record.get('version') == 1 and isinstance(record.get('placed'), list) else []
    except (OSError, ValueError, AttributeError, KeyError):
        placed = []
    # Folder names are pack UUIDs; anything else in the record is ignored.
    placed = {name for name in placed if isinstance(name, str) and name == _uuid_or_none(name)}
    restored = removed = 0
    for entry in target.iterdir():
        # A copy an interrupted launch left half made.
        if entry.name.startswith('.') and STAGED in entry.name and entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
    # Packs the player put here themselves: never replaced, never doubled.
    foreign = {_identity(entry) for entry in target.iterdir()
               if entry.name not in placed and entry.is_dir() and not entry.is_symlink()}
    for name in sorted(placed - set(wanted)):
        folder = target / name
        if folder.is_dir() and not folder.is_symlink() and _identity(folder) in (name, None):
            shutil.rmtree(folder)
            removed += 1
        placed.discard(name)
    for identifier, (payload, digest) in sorted(wanted.items()):
        folder = target / identifier
        if identifier not in placed:
            if identifier in foreign or folder.exists() or folder.is_symlink():
                continue
        elif folder.is_symlink() or (folder.exists() and _identity(folder) not in (identifier, None)):
            placed.discard(identifier)  # Something else took the name; leave it alone.
            continue
        elif folder.is_dir() and signature(folder) == digest:
            continue
        staged = target / ('.' + identifier + STAGED + uuid.uuid4().hex[:8])
        _clone(payload, staged)
        try:
            if signature(staged) != digest:
                raise RuntimeError('A global skin pack copy failed verification.')
            if folder.exists():
                shutil.rmtree(folder)
            staged.rename(folder)
        finally:
            if staged.exists():
                shutil.rmtree(staged)
        placed.add(identifier)
        restored += 1
    _write_json(target / RECORD, {'version': 1, 'placed': sorted(placed)})
    if touch and placed:
        _touch_lru(target.parent, sorted(placed))
    return restored, removed


def restore(prefix, edition, *, emit=print):
    """Copy enabled library packs into this prefix's premium_cache for one edition.

    Runs before each launch with Minecraft closed. A failure is reported and the
    launch goes on: skin packs are never a reason not to play.
    """
    if edition not in NAMESPACES:
        return 0
    try:
        with _Locked():
            wanted = {}
            for pack in packs():
                if pack['enabled'] and pack[edition]:
                    payload = Path(pack['path'])
                    wanted[pack['uuid']] = (payload, signature(payload))
            destinations = _destinations(prefix, edition)
            restored = removed = 0
            for target in destinations:
                try:
                    added, gone = _restore_into(target, wanted, touch=settings()[TOUCH_LRU])
                except (OSError, RuntimeError) as error:
                    emit('Could not restore global skin packs in ' + str(target) + ': ' + str(error))
                    continue
                restored += added
                removed += gone
    except (OSError, RuntimeError) as error:
        emit('Could not restore global skin packs: ' + str(error))
        return 0
    if restored:
        emit('Restored ' + str(restored) + ' global skin pack' + ('' if restored == 1 else 's') + '.')
    if removed:
        emit('Removed ' + str(removed) + ' skin pack' + ('' if removed == 1 else 's')
             + ' no longer in your global skin packs.')
    return restored
