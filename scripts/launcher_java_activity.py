"""Java Edition's Play page: playtime by day, and the servers its installations joined most recently.

Both come from what Minecraft itself writes in an installation's game folder, so they cover every game played there,
from Blockintosh or another launcher (Prism, MultiMC, CurseForge…), and read nothing else:

- Playtime by day: each game writes one log (logs/latest.log, archived as logs/<date>-<n>.log.gz at the next start).
  Its first and last timestamps are when that game started and stopped, and the file's modification time anchors them
  to a date. A game across midnight counts on both days.
- Recent servers: the multiplayer list (servers.dat, uncompressed NBT) gives each server's name, address and icon; the
  logs say when the game last connected to one ("Connecting to <host>, <port>"). Newest first; a server joined by
  Direct Connect appears by its address. The full list adds every saved server not joined lately.
- The icon Minecraft draws for a server without one comes from a client jar already installed (no game art is shipped).
"""
import base64
import datetime
import gzip
from pathlib import Path
import re
import struct
import time
import zipfile

# Logs read per installation (newest first), and none older than this
LOGS_PER_INSTANCE = 30
LOG_DAYS = 120
LOG_BYTES = 8 * 1024 * 1024
CONNECTING = re.compile(r'^\[(?:[^\]]*?\s)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?\].*?Connecting to ([^\s,]+), ?(\d{1,5})')
DATED_LOG = re.compile(r'^(\d{4})-(\d{2})-(\d{2})-\d+\.log\.gz$')
DEFAULT_PORT = 25565
ICON_BYTES = 64 * 1024


def _split(started, ended, days):
    """Add a game that ran from started to ended (Unix times) to days ({'YYYY-MM-DD': seconds}), by local day."""
    moment = started
    while moment < ended:
        day = datetime.date.fromtimestamp(moment)
        midnight = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time()).timestamp()
        part_end = min(ended, midnight)
        days[day.isoformat()] = days.get(day.isoformat(), 0) + int(round(part_end - moment))
        moment = part_end


def week(listing, now=None):
    """The past seven days, oldest first: [{'day': 'YYYY-MM-DD', 'minutes': n}], from every installation's logs."""
    now = now if now is not None else time.time()
    today = datetime.date.fromtimestamp(now)
    first = datetime.datetime.combine(today - datetime.timedelta(days=6), datetime.time()).timestamp()
    days = {}
    for instance in listing:
        if instance.get('gameDirectory'):
            for started, ended in sessions(instance['gameDirectory'], now, since=first):
                _split(max(started, first), ended, days)
    result = []
    for back in range(6, -1, -1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        result.append({'day': day, 'minutes': days.get(day, 0) // 60})
    return result


# MARK: servers.dat

class _NBT:
    """Just enough of Java Edition's NBT for servers.dat: big-endian, uncompressed."""
    def __init__(self, data):
        self.data, self.offset = data, 0

    def take(self, count):
        if self.offset + count > len(self.data):
            raise ValueError('truncated NBT')
        chunk = self.data[self.offset:self.offset + count]
        self.offset += count
        return chunk

    def unpack(self, form):
        return struct.unpack('>' + form, self.take(struct.calcsize('>' + form)))[0]

    def string(self):
        return self.take(self.unpack('H')).decode('utf-8', 'replace')

    def payload(self, tag, depth=0):
        if depth > 32:
            raise ValueError('NBT nested too deeply')
        if tag == 1: return self.unpack('b')
        if tag == 2: return self.unpack('h')
        if tag == 3: return self.unpack('i')
        if tag == 4: return self.unpack('q')
        if tag == 5: return self.unpack('f')
        if tag == 6: return self.unpack('d')
        if tag == 7: return self.take(max(0, self.unpack('i')))
        if tag == 8: return self.string()
        if tag == 9:
            kind, count = self.unpack('b'), self.unpack('i')
            if count < 0 or count > 100000:
                raise ValueError('NBT list too long')
            return [self.payload(kind, depth + 1) for _ in range(count)]
        if tag == 10:
            values = {}
            while True:
                kind = self.unpack('b')
                if kind == 0:
                    return values
                name = self.string()
                values[name] = self.payload(kind, depth + 1)
        if tag == 11:
            count = self.unpack('i')
            return [self.unpack('i') for _ in range(max(0, count))]
        if tag == 12:
            count = self.unpack('i')
            return [self.unpack('q') for _ in range(max(0, count))]
        raise ValueError('unknown NBT tag ' + str(tag))

    def root(self):
        if self.unpack('b') != 10:
            raise ValueError('servers.dat is not a compound')
        self.string()
        return self.payload(10)


def _address(host, port=None):
    """'Play.Example.net:25565' and ('play.example.net', 25565) both become 'play.example.net'."""
    host = (host or '').strip().lower().rstrip('.')
    if port is None and host.count(':') == 1:
        host, _, text = host.partition(':')
        port = int(text) if text.isdigit() else DEFAULT_PORT
    return host if not port or int(port) == DEFAULT_PORT else host + ':' + str(int(port))


def saved_servers(game_directory):
    """The multiplayer list, in the game's order: [{'name', 'address', 'icon'}] (icon: base64 PNG or None)."""
    path = Path(game_directory) / 'servers.dat'
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return []
        listed = _NBT(path.read_bytes()).root().get('servers')
    except (OSError, ValueError, struct.error, UnicodeError):
        return []
    result = []
    for entry in listed if isinstance(listed, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get('ip'), str) or not entry['ip'].strip():
            continue
        if entry.get('hidden'):
            continue
        icon = entry.get('icon') if isinstance(entry.get('icon'), str) else None
        if icon:
            try:
                decoded = base64.b64decode(icon, validate=True)
            except ValueError:
                decoded = b''
            icon = icon if decoded.startswith(b'\x89PNG') and len(decoded) <= ICON_BYTES else None
        result.append({'name': entry.get('name') if isinstance(entry.get('name'), str) and entry['name'].strip()
                       else entry['ip'], 'address': _address(entry['ip']), 'icon': icon})
    return result


# MARK: logs

def _log_lines(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rb') as handle:
        data = handle.read(LOG_BYTES)
    return data.decode('utf-8', 'replace').splitlines()


TIMESTAMP = re.compile(r'^\[(?:[^\]]*?\s)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?\]')


def _logs(game_directory, now, since=None):
    """The installation's logs, newest first: (modified, day, path), none older than LOG_DAYS (or since)."""
    logs = Path(game_directory) / 'logs'
    try:
        candidates = [path for path in logs.iterdir() if path.name == 'latest.log' or DATED_LOG.match(path.name)]
    except OSError:
        return []
    dated = []
    for path in candidates:
        try:
            modified = path.stat().st_mtime
        except OSError:
            continue
        if now - modified > LOG_DAYS * 86400 or (since is not None and modified < since):
            continue
        match = DATED_LOG.match(path.name)
        day = datetime.date(*map(int, match.groups())) if match else datetime.date.fromtimestamp(modified)
        dated.append((modified, day, path))
    return sorted(dated, reverse=True)[:LOGS_PER_INSTANCE]


def sessions(game_directory, now=None, since=None):
    """[(started, ended)] for each game whose log was written since then: the log's first and last timestamps, ending
    when the file was last written."""
    now = now if now is not None else time.time()
    result = []
    for modified, _, path in _logs(game_directory, now, since):
        try:
            lines = _log_lines(path)
        except (OSError, EOFError, gzip.BadGzipFile):
            continue
        seconds = []
        for line in lines:
            match = TIMESTAMP.match(line)
            if match:
                hour, minute, second = map(int, match.groups())
                seconds.append((hour % 24) * 3600 + minute * 60 + second)
        if not seconds:
            continue
        # the clock runs forward through the log; a drop of more than half a day is a midnight passed, a smaller one
        # is threads' lines landing out of order
        elapsed, latest = 0, seconds[0]
        for moment in seconds[1:]:
            if moment >= latest:
                elapsed, latest = elapsed + moment - latest, moment
            elif latest - moment > 43200:
                elapsed, latest = elapsed + moment + 86400 - latest, moment
        if 0 < elapsed <= 7 * 86400:
            result.append((modified - elapsed, modified))
    return result


def connections(game_directory, now=None):
    """{address: last connected (Unix time)} from the installation's logs."""
    now = now if now is not None else time.time()
    found = {}
    for modified, day, path in _logs(game_directory, now):
        try:
            lines = _log_lines(path)
        except (OSError, EOFError, gzip.BadGzipFile):
            continue
        for line in lines:
            match = CONNECTING.match(line)
            if not match:
                continue
            hour, minute, second, host, port = match.groups()
            moment = datetime.datetime.combine(day, datetime.time(int(hour) % 24, int(minute), int(second))).timestamp()
            # latest.log is dated by when it was last written: a line after that is from the day before
            if moment > modified + 60:
                moment -= 86400
            address = _address(host, int(port))
            found[address] = max(found.get(address, 0), moment)
    return found


def _gathered(listing, now=None):
    """Every server any installation saved or joined, merged by address: the saved name and icon, when it was last
    joined (None if not lately) and from which installation (the last to join it, else the first to save it)."""
    servers = {}
    for instance in listing:
        directory = instance.get('gameDirectory')
        if not directory:
            continue
        for server in saved_servers(directory):
            current = servers.get(server['address'])
            if current is None:
                servers[server['address']] = dict(server, lastPlayed=None, instance=instance.get('id'))
                continue
            if current['name'] == current['address']:
                current['name'] = server['name']
            if not current.get('icon') and server.get('icon'):
                current['icon'] = server['icon']
        for address, moment in connections(directory, now).items():
            current = servers.setdefault(address, {'name': address, 'address': address, 'icon': None,
                                                   'lastPlayed': None, 'instance': instance.get('id')})
            if current['lastPlayed'] is None or moment > current['lastPlayed']:
                current['lastPlayed'], current['instance'] = int(moment), instance.get('id')
    return list(servers.values())


def recent_servers(listing, limit=12, now=None):
    """The servers joined most recently from any installation, newest first; each names its installation."""
    joined = [server for server in _gathered(listing, now) if server['lastPlayed'] is not None]
    return sorted(joined, key=lambda server: server['lastPlayed'], reverse=True)[:limit]


def all_servers(listing, now=None):
    """Every server: those joined lately, newest first, then the rest of the multiplayer lists by name."""
    servers = _gathered(listing, now)
    joined = sorted((s for s in servers if s['lastPlayed'] is not None), key=lambda s: s['lastPlayed'], reverse=True)
    rest = sorted((s for s in servers if s['lastPlayed'] is None), key=lambda s: (s['name'].casefold(), s['address']))
    return joined + rest


# MARK: singleplayer worlds

GAME_MODES = {0: 'survival', 1: 'creative', 2: 'adventure', 3: 'spectator'}
LEVEL_BYTES = 4 * 1024 * 1024
WORLDS_PER_INSTANCE = 50


def saved_worlds(game_directory):
    """The installation's singleplayer worlds (saves/*/level.dat, gzipped NBT): [{'name', 'folder', 'lastPlayed' (Unix
    time or None), 'mode', 'hardcore', 'icon' (base64 PNG or None)}], newest first."""
    saves = Path(game_directory) / 'saves'
    try:
        folders = [path for path in saves.iterdir() if (path / 'level.dat').is_file()]
    except OSError:
        return []
    folders.sort(key=lambda path: (path / 'level.dat').stat().st_mtime, reverse=True)
    result = []
    for path in folders[:WORLDS_PER_INSTANCE]:
        try:
            with gzip.open(path / 'level.dat') as level:
                data = (_NBT(level.read(LEVEL_BYTES)).root() or {}).get('Data') or {}
        except (OSError, EOFError, ValueError, struct.error):
            continue
        played = data.get('LastPlayed')
        icon = None
        try:
            png = (path / 'icon.png').read_bytes()
            if len(png) <= ICON_BYTES:
                icon = base64.b64encode(png).decode('ascii')
        except OSError:
            pass
        result.append({'name': str(data.get('LevelName') or path.name), 'folder': path.name,
                       'lastPlayed': int(played / 1000) if isinstance(played, int) and played > 0 else None,
                       'mode': GAME_MODES.get(data.get('GameType'), 'survival'), 'hardcore': bool(data.get('hardcore')),
                       'icon': icon})
    return result


def recent_worlds(listing, limit=12):
    """The singleplayer worlds played most recently in any installation, newest first; each names its installation."""
    worlds = []
    for instance in listing:
        directory = instance.get('gameDirectory')
        if directory:
            worlds += [dict(world, instance=instance.get('id')) for world in saved_worlds(directory)]
    worlds.sort(key=lambda world: world['lastPlayed'] or 0, reverse=True)
    return worlds[:limit]


# MARK: Minecraft's default server icon

UNKNOWN_SERVER = 'assets/minecraft/textures/misc/unknown_server.png'
# client jars other launchers keep (newest first is tried first): the Minecraft Launcher's and Prism's / MultiMC's
OTHER_JARS = ('Library/Application Support/minecraft/versions/*/*.jar',
              'Library/Application Support/PrismLauncher/libraries/com/mojang/minecraft/*/minecraft-*-client.jar',
              'Library/Application Support/multimc/libraries/com/mojang/minecraft/*/minecraft-*-client.jar')


def default_server_icon(jars=(), home=None):
    """The icon Minecraft shows for a server without one, read from a Minecraft client jar already on this Mac
    (base64 PNG), or None without one: Blockintosh ships none of the game's own art."""
    home = Path(home) if home is not None else Path.home()
    candidates = list(jars)
    for pattern in OTHER_JARS:
        candidates += home.glob(pattern)
    dated = []
    for path in candidates:
        try:
            dated.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, path in sorted(dated, reverse=True)[:8]:
        try:
            with zipfile.ZipFile(path) as archive:
                if archive.getinfo(UNKNOWN_SERVER).file_size > ICON_BYTES:
                    continue
                data = archive.read(UNKNOWN_SERVER)
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
        if data.startswith(b'\x89PNG'):
            return base64.b64encode(data).decode()
    return None
