"""Bedrock Edition's servers for Join Server: the ones played lately, the ones added in Minecraft, and the featured ones.

What Minecraft itself writes in the profile's com.mojang folders, read only:
- minecraftpe/recentlyPlayed/<xuid>.json: {"entries": [{"displayName", "lastSuccessfulJoinTimeEpochSeconds", "target"}]}.
  A featured server's target is its experience ID ({"type": "Experience"}), which has no address: it is matched to the
  featured list below by name. A target with an address joins it.
- minecraftpe/external_servers.txt: the servers added on the Servers tab, one per line, "<id>:<name>:<host>:<port>:<time>".
"""
import json
from pathlib import Path

import launcher_content

DEFAULT_PORT = 19132
# Minecraft's featured servers, by their public Bedrock addresses
FEATURED = (
    {'name': 'The Hive', 'address': 'geo.hivebedrock.network'},
    {'name': 'CubeCraft', 'address': 'mco.cubecraft.net'},
    {'name': 'Lifeboat', 'address': 'mco.lbsg.net'},
    {'name': 'Mineville', 'address': 'play.inpvp.net'},
    {'name': 'Galaxite', 'address': 'play.galaxite.net'},
    {'name': 'Pixel Paradise', 'address': 'play.pixelparadise.gg'},
)
RECENT_BYTES = 1024 * 1024


def _address(host, port=None):
    host = str(host or '').strip().lower().rstrip('.')
    try:
        port = int(port) if port not in (None, '') else DEFAULT_PORT
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    return host if port == DEFAULT_PORT else host + ':' + str(port)


def _featured(name):
    """The featured server a display name is ('The Hive 3PP' is The Hive)"""
    name = (name or '').casefold()
    return next((server for server in FEATURED if name.startswith(server['name'].casefold())), None)


def _target_address(target):
    for host_key, port_key in (('address', 'port'), ('ip', 'port'), ('host', 'port'), ('serverAddress', 'serverPort')):
        if isinstance(target.get(host_key), str) and target[host_key].strip():
            return _address(target[host_key], target.get(port_key))
    return None


def recent(folder):
    result = []
    for path in sorted(Path(folder, 'recentlyPlayed').glob('*.json')):
        try:
            with path.open('rb') as file:
                entries = json.loads(file.read(RECENT_BYTES)).get('entries') or []
        except (OSError, ValueError, AttributeError):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            target = entry.get('target') if isinstance(entry.get('target'), dict) else {}
            name = str(entry.get('displayName') or '').strip()
            featured = _featured(name) if target.get('type') == 'Experience' else None
            address = _target_address(target) or (featured or {}).get('address')
            played = entry.get('lastSuccessfulJoinTimeEpochSeconds')
            result.append({'name': (featured or {}).get('name') or name or address or 'Server', 'address': address,
                           'lastPlayed': int(played) if isinstance(played, (int, float)) and played > 0 else None,
                           'featured': featured is not None})
    return result


def saved(folder):
    try:
        lines = Path(folder, 'external_servers.txt').read_text(errors='replace').splitlines()
    except OSError:
        return []
    result = []
    for line in lines:
        parts = line.strip().split(':')
        if len(parts) < 5:
            continue
        name, host, port, played = ':'.join(parts[1:-3]), parts[-3], parts[-2], parts[-1]
        if not host.strip():
            continue
        result.append({'name': name.strip() or host.strip(), 'address': _address(host, port),
                       'lastPlayed': int(played) if played.isdigit() and int(played) > 0 else None, 'featured': False})
    return result


def listing(prefix):
    """{'recent': played lately, newest first; 'saved': added in Minecraft; 'featured': Minecraft's featured servers}"""
    recent_servers, saved_servers = {}, {}
    for root in launcher_content.content_roots(prefix):
        folder = Path(root) / 'minecraftpe'
        for server in recent(folder) + [s for s in saved(folder) if s['lastPlayed']]:
            key = server['address'] or server['name']
            current = recent_servers.get(key)
            if current is None or (server['lastPlayed'] or 0) > (current['lastPlayed'] or 0):
                recent_servers[key] = server
        for server in saved(folder):
            saved_servers.setdefault(server['address'], server)
    ordered = sorted(recent_servers.values(), key=lambda s: s['lastPlayed'] or 0, reverse=True)
    return {'recent': ordered[:12], 'saved': list(saved_servers.values()),
            'featured': [dict(server, lastPlayed=None, featured=True) for server in FEATURED]}
