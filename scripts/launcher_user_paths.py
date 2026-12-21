"""Keep Minecraft's AppData location stable across Wine runner changes."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import launcher_setup

from launcher_content_migration import MARKER, local_path
from prefix_setup import configure_registry


def user_directory(prefix):
    prefix = Path(prefix).resolve()
    users = prefix / 'drive_c/users'
    # Follow the last successful recovery, including a previously retained
    # steamuser profile. Never infer the active data tree from Wine's username.
    markers = []
    for marker in users.glob('*/AppData/Roaming/*/' + MARKER):
        local_path(marker, prefix)
        record = json.loads(marker.read_text())
        if record.get('version') in (1, 2) and record.get('target') == marker.parent.relative_to(prefix).as_posix():
            markers.append(marker)
    if markers:
        return max(markers, key=lambda p: p.stat().st_mtime_ns).parents[3]
    # Honor the persisted AppData binding, including runners that used the
    # macOS login name. Do not let an empty, newly created user win selection.
    registry = prefix / 'user.reg'
    if registry.is_file():
        match = re.search(r'^"AppData"="C:\\\\users\\\\([^"\\]+)\\\\AppData\\\\Roaming"$',
                          registry.read_text(errors='replace'), re.M | re.I)
        if match:
            candidate = local_path(users / match[1], prefix)
            if candidate.is_dir():
                return candidate
    populated = []
    for candidate in users.glob('*'):
        if candidate.name.lower() in ('public', 'default', 'default user') or not candidate.is_dir():
            continue
        for edition in ('Minecraft Bedrock', 'Minecraft Bedrock Preview'):
            data = candidate / 'AppData/Roaming' / edition
            if data.is_dir():
                local_path(data, prefix)
                populated.append((data.stat().st_mtime_ns, candidate))
    if populated:
        return max(populated, key=lambda item: item[0])[1]
    for name in ('crossover', 'steamuser'):
        candidate = users / name
        if candidate.exists() or candidate.is_symlink():
            return local_path(candidate, prefix)
    return local_path(users / 'crossover', prefix)


def ensure_access(path, prefix, *, recursive=False):
    """Restore owner access only to local player data owned by this user."""
    from launcher_shared_content import managed_path
    path = local_path(path, prefix)
    pending = [path.resolve() if managed_path(path, prefix) else path]
    repaired = 0
    while pending:
        current = pending.pop()
        metadata = current.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            continue  # A linked add-on does not authorize editing its target.
        directory = stat.S_ISDIR(metadata.st_mode)
        if not directory and not stat.S_ISREG(metadata.st_mode):
            raise RuntimeError('Unexpected player data file: ' + str(current))
        required = stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if directory else 0)
        if metadata.st_uid == os.getuid() and metadata.st_mode & required != required:
            current.chmod(stat.S_IMODE(metadata.st_mode) | required)
            repaired += 1
        access = os.R_OK | os.W_OK | (os.X_OK if directory else 0)
        if not os.access(current, access):
            raise RuntimeError('Blockintosh cannot read/write this profile’s data: ' + str(current))
        if directory and recursive:
            pending.extend(current.iterdir())
    return repaired


SID_CACHE = '.blockintosh-user-sid.json'
SID = re.compile(r'S-1-5-21-\d+-\d+-\d+-\d+', re.I)


def runner_identity(wine):
    """What decides the runner's token SID: its wine and wineserver binaries, exactly."""
    identity = []
    for binary in (Path(wine).resolve(), Path(wine).resolve().parent / 'wineserver'):
        info = binary.stat()
        identity.append([str(binary), info.st_size, info.st_mtime_ns, info.st_ino])
    return identity


def profile_sid(wine, env):
    # The ProfileList binding overrides USERPROFILE during Wine startup. Ask
    # the selected runner for its token SID; never change other users' entries.
    # Asking boots Wine (whoami.exe, about a second), so the answer is kept in
    # the prefix for this exact runner; another runner, or a changed one, asks again.
    cache = Path(env['WINEPREFIX']) / SID_CACHE if env.get('WINEPREFIX') else None
    try:
        identity = runner_identity(wine)
    except OSError:
        identity, cache = None, None
    if cache is not None:
        try:
            record = json.loads(cache.read_text())
            if record.get('runner') == identity and SID.fullmatch(str(record.get('sid'))):
                return record['sid']
        except (OSError, ValueError, AttributeError):
            pass
    sid = ask_profile_sid(wine, env)
    if cache is not None:
        try:
            temporary = cache.with_name(cache.name + '.tmp')
            temporary.write_text(json.dumps({'runner': identity, 'sid': sid}) + '\n')
            temporary.replace(cache)
        except OSError:
            pass  # asked again next launch
    return sid


def ask_profile_sid(wine, env):
    with tempfile.TemporaryFile(mode='w+t') as output:
        launcher_setup.run([str(wine), 'whoami.exe', '/user', '/fo', 'csv', '/nh'],
                           env=env, stdout=output, timeout=30,
                           stage='Wine user identification (whoami.exe)')
        output.seek(0)
        matches = set(SID.findall(output.read()))
    if len(matches) != 1:
        raise RuntimeError('Could not identify the selected Wine profile’s user SID.')
    return matches.pop()


def apply(wine, prefix, env, *, user=None):
    prefix = Path(prefix).resolve()
    user = user_directory(prefix) if user is None else local_path(user, prefix)
    if user.parent != prefix / 'drive_c/users':
        raise RuntimeError('The selected user must be inside this profile’s users directory.')
    windows_user = 'C:\\users\\' + user.name
    windows = windows_user + '\\AppData\\'
    # Both environment-based and Known Folder callers must use this profile.
    environment = {'USERPROFILE': windows_user, 'HOMEDRIVE': 'C:',
                   'HOMEPATH': '\\users\\' + user.name,
                   'APPDATA': windows + 'Roaming', 'LOCALAPPDATA': windows + 'Local',
                   'TEMP': windows + 'Local\\Temp', 'TMP': windows + 'Local\\Temp'}
    # Prepare/validate disk access before changing registry or launch values.
    local_path(user, prefix).mkdir(parents=True, exist_ok=True, mode=0o700)
    repaired = ensure_access(user, prefix)
    appdata = local_path(user / 'AppData', prefix)
    appdata.mkdir(exist_ok=True, mode=0o700)
    repaired += ensure_access(appdata, prefix)
    for relative in ('Roaming', 'Local', 'Local/Temp', 'LocalLow'):
        folder = local_path(appdata / relative, prefix)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        repaired += ensure_access(folder, prefix)
        with tempfile.TemporaryFile(dir=folder):
            pass  # Also catches ACL/volume restrictions that mode bits miss.
    for candidate in (prefix / 'drive_c/users').glob('*'):
        if not candidate.is_dir() or candidate.name.lower() in ('public', 'default', 'default user'):
            continue
        for edition in ('Minecraft Bedrock', 'Minecraft Bedrock Preview'):
            data = candidate / 'AppData/Roaming' / edition
            if data.exists():
                repaired += ensure_access(data, prefix, recursive=True)
    entries = {'Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\' + folder:
               {'AppData': windows + 'Roaming', 'Local AppData': windows + 'Local',
                '{5E6C858F-0E22-4760-9AFE-EA3317B67173}': windows_user,
                '{A520A1A4-1780-4FF6-BD18-167343C5AF16}': windows + 'LocalLow'}
               for folder in ('Shell Folders', 'User Shell Folders')}
    entries['Volatile Environment'] = environment
    sid = profile_sid(wine, env)
    machine_entries = {'Software\\Microsoft\\Windows NT\\CurrentVersion\\ProfileList\\' + sid:
                       {'ProfileImagePath': windows_user}}
    machine_changed = configure_registry(wine, prefix, env, machine_entries)
    changed = configure_registry(wine, prefix, env, entries, hive='HKEY_CURRENT_USER')
    if changed or machine_changed:
        for flag in ('-k', '-w'):
            result = subprocess.run([str(Path(wine).parent / 'wineserver'), flag],
                                    env=env, capture_output=True, timeout=25)
            if result.returncode and not (flag == '-k' and result.returncode == 1):
                raise RuntimeError('The selected Wine session could not restart for its user paths.')
    env.update(environment)
    print('Wine user paths: ' + windows_user + '; AppData, Local AppData and Temp access verified.' +
          (f' Restored owner access on {repaired} data entries.' if repaired else ''), flush=True)
    return user / 'AppData/Roaming'
