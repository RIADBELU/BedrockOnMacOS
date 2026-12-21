"""Read-only local world detection, scoped to the actual Minecraft process.

A running executable or recent save is not evidence of being inside a world.
Only a world database LOCK held open by Minecraft establishes a local session.
Multiplayer-capable worlds stay 'Local world' unless a more precise mode is
known. Recent-player and split-screen appearance caches are not live state.
"""
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time

from launcher_profiles import DATA, atomic_json


def rich_activity(payload):
    """Use only active Windows Bedrock rich presence, never mobile/console state."""
    if not isinstance(payload, dict) or str(payload.get('state', '')).lower() not in ('online', 'away'):
        return None
    for device in payload.get('devices', []) if isinstance(payload.get('devices'), list) else []:
        if not isinstance(device, dict) or str(device.get('type', '')).lower() not in ('w8', 'win32', 'windows', 'pc'):
            continue
        for title in device.get('titles', []) if isinstance(device.get('titles'), list) else []:
            if not isinstance(title, dict) or str(title.get('state', '')).lower() != 'active':
                continue
            try:
                title_id = int(title.get('id'))
            except (TypeError, ValueError):
                continue
            if title_id not in (0x35760C07, 0x717D695F):
                continue
            activity = title.get('activity')
            value = activity.get('richPresence') if isinstance(activity, dict) else None
            if not isinstance(value, str):
                continue
            value = ''.join(c for c in value if c.isprintable())[:200].strip()
            value = re.sub(r'^Minecraft(?: Preview)?\s*[-·:]\s*', '', value, flags=re.I)
            value = re.sub(r'\s*[-·]\s*(?:Survival|Creative|Adventure|Spectator) Mode$', '', value, flags=re.I)
            lower = value.casefold()
            if lower in ('minecraft', 'minecraft preview', 'playing minecraft', 'playing minecraft preview') or re.search(r'\b(menu|menus|browsing|dressing room)\b', lower):
                continue
            label, detail = None, None
            if 'split screen' in lower or 'split-screen' in lower or 'splitscreen' in lower:
                label = 'Split screen'
            elif 'lan world' in lower or 'hosting lan' in lower:
                label = 'LAN world'
                detail = 'Hosting LAN' if 'host' in lower else 'LAN multiplayer'
            elif re.search(r'\b(singleplayer|single player|single-player)\b', lower):
                label = 'Singleplayer'
            elif re.search(r'\bwith friends\b', lower):
                label = 'With friends'
            elif lower.startswith('playing with '):
                label = 'With ' + value[len('playing with '):].strip()
            elif lower.startswith('playing on '):
                label = value[len('playing on '):].strip()
                if label.casefold() in ('a realm', 'realm', 'realms'):
                    label = 'Realm'
                elif label.casefold() in ('a server', 'server'):
                    label = 'Server'
            elif lower.startswith('playing ') and len(value) > len('playing '):
                # Preserve the game's advertised name without guessing its mode.
                label = value[len('playing '):].strip()
            if label:
                return {'label': label[:80], 'detail': detail, 'titleID': title_id}
    return None


def game_pids():
    try:
        result = subprocess.run(['/usr/bin/pgrep', '-f', r'/BedrockOnMacOS/Minecraft\.Windows\.exe'],
                                capture_output=True, text=True, timeout=2)
        return [int(value) for value in result.stdout.split() if value.isdigit()][:8]
    except (OSError, subprocess.TimeoutExpired):
        return []


def level_settings(folder):
    """Bounded little-endian NBT reader for Bedrock's level.dat header flags."""
    path = Path(folder) / 'level.dat'
    try:
        with path.open('rb') as source:
            data = source.read(2 * 1024 * 1024 + 1)
        if len(data) < 9 or len(data) > 2 * 1024 * 1024:
            return {}
        offset = 8
        remaining = 10000
        def take(size):
            nonlocal offset
            if size < 0 or offset + size > len(data):
                raise ValueError('Truncated NBT')
            value = data[offset:offset + size]
            offset += size
            return value
        def number(fmt):
            return struct.unpack('<' + fmt, take(struct.calcsize('<' + fmt)))[0]
        def string():
            return take(number('H')).decode('utf-8', errors='replace')
        def tag(kind, depth=0):
            nonlocal remaining
            remaining -= 1
            if depth > 24 or remaining < 0:
                raise ValueError('NBT nesting limit')
            if kind in (1, 2, 3, 4, 5, 6):
                return number({1: 'b', 2: 'h', 3: 'i', 4: 'q', 5: 'f', 6: 'd'}[kind])
            if kind == 8:
                return string()
            if kind in (7, 11, 12):
                take(number('i') * {7: 1, 11: 4, 12: 8}[kind])
                return None
            if kind == 9:
                child, count = number('B'), number('i')
                if not 0 <= count <= remaining:
                    raise ValueError('NBT list limit')
                for _ in range(count):
                    tag(child, depth + 1)
                return None
            if kind == 10:
                value = {}
                while (child := number('B')) != 0:
                    name = string()
                    value[name] = tag(child, depth + 1)
                return value
            raise ValueError('Unsupported NBT tag')
        if number('B') != 10:
            return {}
        string()
        root = tag(10)
        return {key: root.get(key) for key in ('MultiplayerGame', 'LANBroadcast')}
    except (OSError, ValueError, struct.error):
        return {}


# How long one look at the game's open files answers for, while the same game processes run
INSPECTION_SECONDS = 30


def open_world(pids, saves):
    """(pid, save) for the world whose LevelDB LOCK the game holds open, or None. Raises OSError or TimeoutExpired."""
    # Paths only; no process environments, command arguments or credentials.
    result = subprocess.run(['/usr/sbin/lsof', '-nP', '-p', ','.join(map(str, pids)), '-Fpn'],
                            capture_output=True, text=True, timeout=3)
    pid = None
    opened = {}
    for line in result.stdout.splitlines():
        if line.startswith('p') and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith('n') and pid:
            opened.setdefault(pid, set()).add(line[1:])
    for save in saves:
        lock = str(Path(save['path']) / 'db/LOCK')
        holder = next((pid for pid, files in opened.items() if lock in files), None)
        if holder:
            return holder, save
    return None


def open_world_throttled(pids, saves, path, now=None):
    """open_world, asked at most every INSPECTION_SECONDS for the same game processes: lsof lists every file the
    game has open or mapped, which grows through a session, and the launcher asks every few seconds. Entering or
    leaving a world shows that much later."""
    now = time.time() if now is None else now
    try:
        cached = json.loads(path.read_text())
    except (OSError, ValueError):
        cached = None
    if (isinstance(cached, dict) and cached.get('pids') == pids and isinstance(cached.get('checkedAt'), (int, float))
            and 0 <= now - cached['checkedAt'] < INSPECTION_SECONDS):
        world = cached.get('world')
        save = next((save for save in saves if save['id'] == world), None) if world else None
        return (cached['pid'], save) if save and isinstance(cached.get('pid'), int) else None
    current = open_world(pids, saves)
    try:
        atomic_json(path, {'pids': pids, 'checkedAt': now, 'pid': current[0] if current else None,
                           'world': current[1]['id'] if current else None})
    except OSError:
        pass
    return current


def snapshot(prefix, saves):
    pids = game_pids()
    idle = {'running': bool(pids), 'inGame': False, 'label': 'Minecraft',
            'detail': None, 'startedAt': None, 'iconPath': None}
    scope = hashlib.sha256(str(Path(prefix).resolve()).encode()).hexdigest()
    path = DATA / 'game-sessions' / (scope + '.json')
    current = None
    if pids:
        try:
            current = open_world_throttled(pids, saves, DATA / 'game-sessions' / (scope + '.inspection.json'))
        except (OSError, subprocess.TimeoutExpired):
            idle['inspectionAvailable'] = False
            return idle
    if current is None:
        try:
            if path.exists():
                atomic_json(path, {})
        except OSError:
            pass
        return idle
    pid, world = current
    key = str(pid) + ':' + world['id']
    try:
        previous = json.loads(path.read_text())
    except (OSError, ValueError):
        previous = {}
    started = previous.get('startedAt') if isinstance(previous, dict) and previous.get('key') == key else None
    if not isinstance(started, (int, float)) or not 0 < started <= time.time():
        started = time.time()
        try:
            atomic_json(path, {'key': key, 'startedAt': started})
        except OSError:
            pass
    settings = level_settings(world['path'])
    multiplayer = settings.get('MultiplayerGame')
    label = 'Singleplayer' if multiplayer == 0 else 'Local world'
    detail = None if multiplayer == 0 else 'Multiplayer enabled' if multiplayer == 1 else None
    if multiplayer == 1 and settings.get('LANBroadcast') == 1:
        try:
            sockets = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(pid), '-iUDP', '-Fn'],
                                     capture_output=True, text=True, timeout=2)
            if any(re.fullmatch(r'n(?!.*->).+:(19132|19133)', line) for line in sockets.stdout.splitlines()):
                label, detail = 'LAN world', 'Hosting LAN'
        except (OSError, subprocess.TimeoutExpired):
            pass
    icon = Path(world['path']) / 'world_icon.jpeg'
    return {'running': True, 'inGame': True, 'label': label, 'detail': detail,
            'startedAt': started, 'iconPath': str(icon) if icon.is_file() else None}
