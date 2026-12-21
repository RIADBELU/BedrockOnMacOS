"""Data-only archives, recoverable removal and permanent profile deletion.

The service holds operation.lock and checks Minecraft is closed. Wine prefixes
are stopped before reading saves; portable archives exclude registry hives,
Keychain credentials, Xbox caches and runtime binaries.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import stat
import uuid
import zipfile

import launcher_profiles as profiles
import launcher_accounts as accounts
from launcher_content import safe_extract
import launcher_content as content
import launcher_display as display
import launcher_graphics as graphics
import launcher_video as video
import launcher_presence as presence
import launcher_shared_content as shared_content

EXTENSION = '.bomprofile'
# A reset clears everything in the launcher's Application Support directory
# except the player's own content: the Minecraft data roots inside each Wine
# prefix (worlds, add-ons, skins), the world and profile archives in backups,
# and the downloaded runtimes a reinstall would otherwise have to fetch again.
# Profile identities are kept so the preserved worlds stay reachable, and the
# global skin pack library (launcher_global_skins.py) is the player's content too.
RESET_KEEP = ('profiles', 'default', 'removed-profiles', 'backups', 'runtimes',
              'operation.lock', '.runtime-compatibility.lock', 'global-skin-packs',
              # after a reset every profile starts on the automatic defaults, as a new player's do
              'automatic-defaults-settled.json')
PROFILE_KEEP = ('profile.json', 'prefixes', shared_content.LIBRARY, shared_content.BACKUPS,
                shared_content.JOURNAL, shared_content.LOCK)


def local_folder(path, boundary):
    path, boundary = Path(path), Path(boundary).absolute()
    if not path.absolute().is_relative_to(boundary):
        raise RuntimeError('Profile storage is outside its managed directory.')
    current = path
    while current != boundary.parent:
        if current.is_symlink():
            raise RuntimeError('Profile storage must not contain symbolic links.')
        current = current.parent
    return path


def managed_folder(identifier):
    record = profiles.find_profile(identifier)
    if not record['managed']:
        raise RuntimeError('Default cannot be removed; archive its Minecraft data instead.')
    return local_folder(profiles.DATA / 'profiles' / identifier, profiles.DATA)


def stop_profile(record):
    import launcher_xbox as xbox
    for engine, path in record['prefixes'].items():
        # Also scrub stale handoff credentials before retaining a local prefix.
        xbox.clear_registry(Path(path), engine)


def data_roots(record):
    seen = set()
    for engine, prefix in record['prefixes'].items():
        prefix = Path(prefix)
        if prefix.is_symlink():
            raise RuntimeError('Profile prefixes must not be symbolic links.')
        # An older runner can write into a previously migrated user folder.
        # Exports must retain it even before the next launch reconciles it.
        for root in content.content_roots(prefix, include_migrated=True):
            if not shared_content.managed_path(root, prefix):
                local_folder(root, prefix)
            if root.resolve() in seen:
                continue
            seen.add(root.resolve())
            parts = root.relative_to(prefix.resolve()).parts
            wine_user = parts[2]
            if parts[4] == 'Roaming':
                namespace = 'data-preview' if parts[5] == 'Minecraft Bedrock Preview' else 'data'
                account = parts[7]
            else:
                namespace, account = 'data-uwp', parts[6]
            yield root, Path(namespace) / engine / wine_user / account



def archive_profile(identifier, destination, *, prefix_override=None, engine=None):
    record = profiles.find_profile(identifier)
    if prefix_override is not None:
        if record['managed'] or engine not in profiles.ENGINES:
            raise RuntimeError('Only Default can use an explicit experimental prefix.')
        record = {**record, 'prefixes': {engine: str(Path(prefix_override).expanduser().resolve())}}
    if record['managed']:
        managed_folder(identifier)
        for path in record['prefixes'].values():
            local_folder(path, profiles.DATA)
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.lower() != EXTENSION:
        raise RuntimeError('Choose a .bomprofile destination.')
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('Choose a new filename; profile archives are never overwritten.')
    for prefix in record['prefixes'].values():
        if destination.resolve().is_relative_to(Path(prefix).resolve()):
            raise RuntimeError('Save the archive outside the live profile prefixes.')
        scope = shared_content.context(prefix)
        if scope and destination.resolve().is_relative_to(scope[0] / shared_content.LIBRARY):
            raise RuntimeError('Save the archive outside the live Minecraft library.')
    stop_profile(record)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.profile-export-', dir=destination.parent)
    os.close(fd)
    staged = Path(temporary)
    try:
        with zipfile.ZipFile(staged, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('profile.json', json.dumps({'format': 'BedrockOnMacOS-profile', 'version': 2,
                'name': record['name'], 'graphicsBackend': graphics.read_backend(identifier),
                'xboxPresence': presence.enabled(identifier), 'highDPI': display.enabled(identifier),
                'metal3Fallback': graphics.read_settings(identifier).get('metal3Fallback'),
                'videoSettings': video.preferences(identifier),
                'createdAt': datetime.now(timezone.utc).isoformat()}))
            count, size = 1, 0
            for folder, relative in data_roots(record):
                # Explicit directory entries preserve even empty world DBs and
                # pack folders. Prefix junctions are outside these data roots.
                for root, dirs, files in os.walk(folder, followlinks=False):
                    paths = [Path(root)] + [Path(root) / name for name in files]
                    if any((Path(root) / name).is_symlink() for name in dirs):
                        raise RuntimeError('Profile data contains a symbolic link.')
                    for path in paths:
                        mode = path.lstat().st_mode
                        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                            raise RuntimeError('Profile data contains a link or non-regular file.')
                        count += 1
                        size += path.stat().st_size if path.is_file() else 0
                        if count > content.MAX_ARCHIVE_ENTRIES or size > content.MAX_ARCHIVE_BYTES:
                            raise RuntimeError('This profile exceeds the archive restore size limit.')
                        archive.write(path, (relative / path.relative_to(folder)).as_posix())
        with zipfile.ZipFile(staged) as archive:
            content.validate_entries(archive, {'count': 0, 'bytes': 0})
            if archive.testzip() is not None:
                raise RuntimeError('Profile archive verification failed.')
        os.link(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    return str(destination)


def restore_profile(source, name=None):
    source = Path(source).expanduser().resolve()
    if source.suffix.lower() != EXTENSION or not zipfile.is_zipfile(source):
        raise RuntimeError('Choose a BedrockOnMacOS .bomprofile archive.')
    parent = profiles.DATA / 'profiles'
    local_folder(parent, profiles.DATA)
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    identifier = str(uuid.uuid4())
    destination = parent / identifier
    with tempfile.TemporaryDirectory(prefix='.profile-restore-', dir=parent) as temporary:
        staging = Path(temporary)
        payload = staging / 'payload'
        payload.mkdir()
        safe_extract(source, payload, {'count': 0, 'bytes': 0})
        manifest_path = payload / 'profile.json'
        if not manifest_path.is_file() or manifest_path.stat().st_size > 16_384:
            raise RuntimeError('The profile archive has no valid manifest.')
        manifest = json.loads(manifest_path.read_text())
        if (not isinstance(manifest, dict) or manifest.get('format') != 'BedrockOnMacOS-profile'
                or manifest.get('version') not in (1, 2)):
            raise RuntimeError('Unsupported profile archive format.')
        requested_name = name if name is not None else manifest.get('name')
        if not isinstance(requested_name, str):
            raise RuntimeError('The profile archive has no valid name.')
        restored_name = profiles.profile_name(requested_name)
        high_dpi = manifest.get('highDPI', False)
        if not isinstance(high_dpi, bool):
            raise RuntimeError('The archive contains an invalid HiDPI setting.')
        metal3 = manifest.get('metal3Fallback')
        if metal3 is not None and not isinstance(metal3, bool):
            raise RuntimeError('The archive contains an invalid Metal 3 fallback setting.')
        frame_pacing = video.validate_preferences(manifest.get('videoSettings', {}))
        backend = manifest.get('graphicsBackend', graphics.DEFAULT)
        if backend in graphics.RETIRED_BACKENDS:
            backend = graphics.DEFAULT
        if backend not in graphics.BACKENDS:
            raise RuntimeError('The archive contains an unknown graphics backend.')
        # Accept legacy archives, but never restore an app-wide preference.
        compatibility = manifest.get('previewRuntimeCompatibility', False)
        if not isinstance(compatibility, bool):
            raise RuntimeError('The archive contains an invalid Preview compatibility setting.')
        online_presence = manifest.get('xboxPresence', True)
        if not isinstance(online_presence, bool):
            raise RuntimeError('The archive contains an invalid Xbox presence setting.')
        # Validate every payload path before publishing a profile. Only the
        # account-aware com.mojang roots have a destination in a new prefix.
        output = staging / 'profile'
        output.mkdir(mode=0o700)
        paths = sorted(payload.rglob('*'), key=lambda p: (len(p.parts), p.as_posix()))
        for path in paths:
            parts = path.relative_to(payload).parts
            if parts == ('profile.json',):
                continue
            # Container directories carry no payload and are not published.
            if path.is_dir() and len(parts) < 4:
                continue
            namespaces = ('data',) if manifest['version'] == 1 else ('data', 'data-preview', 'data-uwp')
            if (len(parts) < 4 or path.is_file() and len(parts) < 5 or parts[0] not in namespaces or parts[1] not in profiles.ENGINES
                    or parts[2].casefold() in ('public', 'default', 'default user')):
                raise RuntimeError('The archive contains unsupported profile data.')
            engine, wine_user, account = parts[1:4]
            if manifest['version'] == 1 and not (account == 'Shared' or account.isascii() and account.isdigit()):
                raise RuntimeError('The archive contains unsupported profile data.')
            user_root = output / 'prefixes' / engine / 'drive_c/users' / wine_user / 'AppData'
            if parts[0] == 'data-uwp':
                if not account.startswith(('Microsoft.MinecraftUWP_', 'Microsoft.MinecraftWindowsBeta_')):
                    raise RuntimeError('The archive contains an unsupported legacy package.')
                target = user_root / 'Local/Packages' / account / 'LocalState/games/com.mojang'
            else:
                edition = 'Minecraft Bedrock Preview' if parts[0] == 'data-preview' else 'Minecraft Bedrock'
                target = user_root / 'Roaming' / edition / 'Users' / account / 'games/com.mojang'
            target = target.joinpath(*parts[4:])
            if path.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                path.rename(target)
        profiles.atomic_json(output / 'profile.json', {'id': identifier, 'name': restored_name})
        profiles.atomic_json(output / 'launch-settings.json', {'graphicsBackend': backend,
            'xboxPresence': online_presence, 'highDPI': high_dpi, 'videoSettings': frame_pacing,
            **({'metal3Fallback': metal3} if metal3 is not None else {})})
        # Never import credential references or silently inherit the selected
        # account. Save Offline before publication; roll it back on failure.
        previous = accounts.state()
        updated = json.loads(json.dumps(previous))
        updated['profiles'][identifier] = 'offline'
        updated.setdefault('storeProfiles', {})[identifier] = identifier
        accounts.save(updated)
        try:
            output.rename(destination)
        except BaseException:
            accounts.save(previous)
            raise
    return profiles.find_profile(identifier)


def removed_profiles():
    output = []
    parent = local_folder(profiles.DATA / 'removed-profiles', profiles.DATA)
    for path in sorted(parent.glob('*/profile.json')):
        try:
            local_folder(path, profiles.DATA)
            value = json.loads(path.read_text())
            identifier = path.parent.name
            if str(uuid.UUID(identifier)) != identifier or value['id'] != identifier:
                continue
            output.append({'id': identifier, 'name': profiles.profile_name(value['name'])})
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            continue
    return output


def remove_profile(identifier):
    source = managed_folder(identifier)
    destination = local_folder(profiles.DATA / 'removed-profiles' / identifier, profiles.DATA)
    if destination.exists():
        raise RuntimeError('A removed copy of this profile already exists. Recover it first.')
    # Persist discovered legacy account references before taking the profile
    # out of discovery; Keychain services and global accounts stay untouched.
    accounts.save(accounts.state())
    record = profiles.find_profile(identifier)
    for path in record['prefixes'].values():
        local_folder(path, profiles.DATA)
    stop_profile(record)
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    source.rename(destination)
    return {'id': identifier, 'name': record['name']}


def recover_profile(identifier):
    if not any(p['id'] == identifier for p in removed_profiles()):
        raise RuntimeError('The removed profile was not found.')
    source = local_folder(profiles.DATA / 'removed-profiles' / identifier, profiles.DATA)
    destination = local_folder(profiles.DATA / 'profiles' / identifier, profiles.DATA)
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('This profile already exists; recovery will not overwrite it.')
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    source.rename(destination)
    return profiles.find_profile(identifier)


def delete_profile(identifier, *, removed=False):
    """Erase one managed profile and its local backups, preserving shared accounts.

    The service holds operation.lock and checks the game is closed. Validate
    every deletion root before stopping Wine or removing any files.
    """
    if removed:
        record = next((p for p in removed_profiles() if p['id'] == identifier), None)
        if record is None:
            raise RuntimeError('The archived profile was not found.')
        source = local_folder(profiles.DATA / 'removed-profiles' / identifier, profiles.DATA)
    else:
        source = managed_folder(identifier)
        record = profiles.find_profile(identifier)
        for path in record['prefixes'].values():
            local_folder(path, profiles.DATA)
    backups = local_folder(profiles.DATA / 'backups' / identifier, profiles.DATA)
    # Preserve discovered legacy accounts as global accounts before removing
    # the profile identity. Account credentials belong to Accounts, not here.
    value = accounts.state()
    value['profiles'].pop(identifier, None)
    value.setdefault('storeProfiles', {}).pop(identifier, None)
    if not removed:
        stop_profile(record)
    accounts.save(value)
    if backups.exists():
        remove_local(backups)
    remove_local(source)
    return {'id': identifier, 'name': record['name']}


def repair_backup(identifier, *, prefix_override=None, engine=None):
    destination = profiles.DATA / 'backups' / identifier / ('before-runtime-repair-' + str(uuid.uuid4()) + EXTENSION)
    return archive_profile(identifier, destination, prefix_override=prefix_override, engine=engine)


def remove_local(path):
    path = local_folder(path, profiles.DATA)  # Refuses links and paths outside DATA.
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def scrub_prefix(prefix):
    """Delete a Wine prefix's runtime state, keeping its Minecraft content.

    The worlds, add-ons and skins are moved aside, the prefix is deleted, and
    the content is restored at its original location so the next launch
    rebuilds the runtime around it. If restoring fails, the content stays in
    the reported staging directory instead of being deleted.
    """
    prefix = Path(prefix)
    if not prefix.absolute().is_relative_to(profiles.DATA):
        return False  # Development prefixes live in the source workspace.
    prefix = local_folder(prefix, profiles.DATA)
    if prefix.is_symlink() or not prefix.is_dir():
        return False
    scope = shared_content.context(prefix)
    if scope and (scope[0] / shared_content.JOURNAL).exists():
        raise RuntimeError('Retry launching this profile to finish its saved-data recovery before resetting it. All backups were kept.')
    resolved = prefix.resolve()
    staging = prefix.parent / ('.reset-' + uuid.uuid4().hex)
    staging.mkdir(mode=0o700)
    held = []
    try:
        for index, root in enumerate(content.content_roots(prefix, include_migrated=True)):
            if shared_content.managed_path(root, prefix):
                continue  # Reset removes aliases, never the shared player library.
            if not root.is_relative_to(resolved):
                continue
            destination = staging / str(index)
            root.rename(destination)
            held.append((destination, root.relative_to(resolved)))
        # Retain snapshots from the older per-Wine-user recovery too.
        legacy_backups = local_folder(prefix / '.blockintosh-content-backups', prefix)
        if legacy_backups.is_dir():
            destination = staging / 'legacy-content-backups'
            legacy_backups.rename(destination)
            held.append((destination, Path('.blockintosh-content-backups')))
        shutil.rmtree(prefix)
        prefix.mkdir(parents=True, mode=0o700)
        for source, relative in held:
            destination = prefix / relative
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            source.rename(destination)
    except BaseException as error:
        if any(staging.iterdir()):
            raise RuntimeError('The reset stopped partway. Your Minecraft worlds and '
                               'add-ons were kept in ' + str(staging) + '.') from error
        raise
    staging.rmdir()
    return True


def reset_launcher():
    """Reset the launcher to a first-run state, keeping the player's content.

    Every saved Xbox identity is signed out (Keychain entry, pre-auth cache and
    the refresh tokens left in each prefix), the saved Microsoft Store
    credentials are deleted per namespace (pre-0.7.0 Keychain items too), the
    Microsoft sign-in window's cookies are cleared, each Wine prefix is reduced to its
    Minecraft worlds, add-ons and skins, and everything else in the launcher's
    Application Support directory is deleted except the profile identities, the
    archives in backups and the downloaded runtimes.
    """
    import launcher_xbox as xbox
    value = accounts.state()
    records = profiles.profiles()
    # Collect credential namespaces before sign-out rewrites the selection.
    scopes = {record['id'] for record in records}
    scopes.update(account['storeScope'] for account in value['accounts'])
    scopes.update(value.get('storeProfiles', {}).values())
    if value.get('storeGlobal'):
        scopes.add(value['storeGlobal'])
    signed_out = []
    for account in list(value['accounts']):
        xbox.sign_out(account['id'])
        signed_out.append(account['id'])
    cleared = sorted(scope for scope in scopes if accounts.store_forget(scope))
    legacy_kept = forget_legacy_sign_ins(signed_out, sorted(scopes))
    web_data, web_kept = clear_sign_in_web_data()
    prefixes = 0
    for record in records:
        stop_profile(record)  # Stop Wine and scrub prefix refresh tokens first.
        for path in record['prefixes'].values():
            prefixes += scrub_prefix(path)
        folder = profiles.DATA / ('profiles/' + record['id'] if record['managed'] else 'default')
        for entry in sorted(folder.glob('*')) if folder.is_dir() else ():
            if entry.name not in PROFILE_KEEP:
                remove_local(entry)
    # Recoverable profiles keep their content on the same terms.
    for prefix in sorted((profiles.DATA / 'removed-profiles').glob('*/prefixes/*')):
        prefixes += scrub_prefix(prefix)
    for entry in sorted(profiles.DATA.iterdir()):
        if entry.name not in RESET_KEEP:
            remove_local(entry)
    return {'accounts': signed_out, 'storeScopes': cleared, 'prefixes': prefixes,
            'profiles': [record['name'] for record in records],
            'signInWebData': web_data, 'signInWebDataKept': web_kept, 'legacySignInsKept': legacy_kept}


# Blockintosh signs in to Microsoft in its own WebKit window (the engine's webview), never in
# the default browser. WebKit keeps that window's cookies and site data under the signing-in
# executable's name: blockintosh-engine from 0.7.0, xodus-cli before. Browsers are untouched.
SIGN_IN_WEB_DATA = ('blockintosh-engine', 'xodus-cli')


def sign_in_web_data_paths(library):
    for name in SIGN_IN_WEB_DATA:
        yield library / 'WebKit' / name
        yield library / 'HTTPStorages' / name
        yield library / 'HTTPStorages' / (name + '.binarycookies')
        yield library / 'Caches' / name


def clear_sign_in_web_data(library=None):
    """Sign the sign-in window out of Microsoft; returns (removed, kept) path counts."""
    library = Path(library) if library is not None else Path.home() / 'Library'
    removed = kept = 0
    for path in sign_in_web_data_paths(library):
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()  # A link itself, never what it points to.
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                continue
            removed += 1
        except OSError:
            kept += 1
    return removed, kept


def forget_legacy_sign_ins(account_ids, scopes):
    """Delete pre-0.7.0 Keychain sign-ins, which unified sign-out doesn't read.

    Before 0.7.0, Xbox refresh tokens and Store credentials lived in BedrockCredentials'
    Keychain items; sign-out and store_forget already delete those when unified sign-in is
    off. Returns how many could not be deleted (Keychain access refused or helper missing).
    """
    import launcher_auth
    if not launcher_auth.enabled():
        return 0
    import subprocess
    import launcher_xbox as xbox
    helper = Path(os.environ.get('BOM_CREDENTIAL_HELPER',
                                 profiles.ROOT / 'artifacts/BedrockOnMacOS.app/Contents/MacOS/BedrockCredentials'))
    requests = [{'action': 'delete', 'account': xbox.credential_account(identifier)} for identifier in account_ids]
    requests += [{'action': 'store-delete', 'account': scope} for scope in scopes]
    if not helper.is_file():
        return len(requests)
    failed = 0
    for request in requests:
        try:
            result = subprocess.run([str(helper)], input=json.dumps(request), capture_output=True,
                                    text=True, timeout=90)
            failed += result.returncode != 0
        except (OSError, subprocess.TimeoutExpired):
            failed += 1
    return failed
