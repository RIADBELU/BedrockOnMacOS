"""Launcher-owned Discord Rich Presence over the desktop client's local IPC.

No Discord login, token, network request, or game injection is required.
The native launcher sends bounded JSON snapshots on stdin; EOF clears presence.
Protocol: https://discord.com/developers/docs/topics/rpc#rpc-over-ipc
"""
import json
import math
import os
from pathlib import Path
import select
import socket
import struct
import sys
import time
import uuid

APPLICATION_ID = '1558843816000360539'
UPDATE_SECONDS = 15
RETRY_SECONDS = 30
LEASE_SECONDS = 30
MAX_FRAME = 64 * 1024
MAX_SNAPSHOT = 16 * 1024


def text(value, limit=128):
    # Discord limits these fields by UTF-8 bytes, rather than Python characters.
    value = ''.join(c for c in value if c.isprintable()).strip() if isinstance(value, str) else ''
    return value.encode('utf-8')[:limit].decode('utf-8', errors='ignore')


def application_id(snapshot):
    value = snapshot.get('applicationID', APPLICATION_ID)
    return value if isinstance(value, str) and value.isascii() and value.isdigit() and 17 <= len(value) <= 20 else None


def timestamp(value, fallback):
    return int(value) if (isinstance(value, (int, float)) and not isinstance(value, bool)
                          and math.isfinite(value) and 0 < value <= time.time()) else int(fallback)


BLOCKINTOSH_TEXT = 'Blockintosh · Minecraft on macOS'
# Each title Blockintosh plays: its full name, the short name the details line uses, and its Rich Presence art
# (asset keys uploaded to the Discord application; docs/discord-presence.md).
GAMES = {
    'bedrock': ('Minecraft: Bedrock Edition', 'Bedrock Edition', 'minecraft'),
    'preview': ('Minecraft Preview', 'Bedrock Preview', 'minecraft_preview'),
    'java': ('Minecraft: Java Edition', 'Java Edition', 'minecraft'),
    'dungeons': ('Minecraft Dungeons', 'Minecraft Dungeons', 'dungeons'),
    'dungeons2': ('Minecraft Dungeons II', 'Minecraft Dungeons II', 'dungeons2'),
    'legends': ('Minecraft Legends', 'Minecraft Legends', 'legends'),
}
# How a Bedrock build runs, when it is not the usual Windows build in Wine
BEDROCK_VARIANTS = {'ios': 'iOS app', 'uwp': 'Windows 10 Edition'}
JAVA_LOADERS = {'vanilla': 'Vanilla', 'fabric': 'Fabric', 'quilt': 'Quilt', 'forge': 'Forge', 'neoforge': 'NeoForge'}


def joined(*parts, limit=128):
    return text(' · '.join(part for part in parts if part), limit)


def game_key(snapshot):
    """The title an activity is about: the running, starting or installing game, else the sidebar's."""
    game = snapshot.get('game')
    if game not in GAMES or game == 'preview':
        game = 'bedrock'
    if game == 'bedrock' and snapshot.get('edition') == 'preview':
        return 'preview'
    return game


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10000 else 0


def java_loader(snapshot):
    loader = snapshot.get('loader')
    name = JAVA_LOADERS.get(loader) if isinstance(loader, str) else None
    if name is None:
        name = text(loader, 24).capitalize() if isinstance(loader, str) else ''
    if not name or loader == 'vanilla':
        return name
    return joined(name + ' ' + text(snapshot.get('loaderVersion'), 32), limit=60)


def playing(snapshot, phase, game, share):
    """details, state and the large image's hover text while a title starts or runs."""
    title, short, _ = GAMES[game]
    version = text(snapshot.get('version'), 40)
    launching = phase == 'launching'
    if game in ('bedrock', 'preview'):
        variant = BEDROCK_VARIANTS.get(snapshot.get('edition'))
        details = joined(short + (' ' + version if version else ''), variant)
        if snapshot.get('editor') is True:
            state = 'Starting The Editor' if launching else 'Using The Editor'
        elif launching:
            state = 'Starting the game'
        elif phase == 'world' and share and text(snapshot.get('label')):
            state = joined(text(snapshot.get('label')), text(snapshot.get('detail'), 60))
        else:
            state = 'Playing'
        return details, state, joined(title + (' ' + version if version else ''), variant)
    if game == 'java':
        details = short + (' ' + version if version else '')
        loader = java_loader(snapshot)
        # The installation's own name (or its modpack's) is the player's choice: shared with game activity only.
        name = (text(snapshot.get('modpack'), 60) or text(snapshot.get('installation'), 60)) if share else ''
        if name and name.casefold() in (version.casefold(), loader.casefold(), details.casefold()):
            name = ''
        state = joined('Starting' if launching else '', loader, name) or 'Playing'
        return details, state, title + (' ' + version if version else '')
    mods = count(snapshot.get('mods'))
    state = 'Starting the game' if launching else ('Playing with ' + str(mods) + (' mod' if mods == 1 else ' mods')
                                                   if mods else 'Playing')
    return title, state, title


def activity(snapshot, now=None):
    """Only explicitly allowlisted, public game information leaves the launcher."""
    now = time.time() if now is None else now
    if snapshot.get('enabled') is not True or application_id(snapshot) is None:
        return None
    phase = snapshot.get('phase', 'launcher')
    if phase not in ('launcher', 'installing', 'launching', 'game', 'world'):
        phase = 'launcher'
    is_playing = phase in ('game', 'world', 'launching')
    if not is_playing and snapshot.get('showLauncher') is not True:
        return None
    share = snapshot.get('shareActivity') is True
    game = game_key(snapshot)
    if phase == 'world' and game not in ('bedrock', 'preview'):
        phase = 'game'
    page = text(snapshot.get('page'), 40)
    if is_playing:
        details, state, large_text = playing(snapshot, phase, game, share)
        assets = {'large_image': GAMES[game][2], 'large_text': text(large_text),
                  'small_image': 'blockintosh', 'small_text': BLOCKINTOSH_TEXT}
    elif phase == 'installing':
        # Java Edition installs the installation's own version; a Bedrock download's version is not the selected build's
        version = text(snapshot.get('version'), 40) if game == 'java' else ''
        details, state = 'Installing ' + GAMES[game][1] + (' ' + version if version else ''), 'Downloading game files'
        assets = {'large_image': GAMES[game][2], 'large_text': GAMES[game][0],
                  'small_image': 'blockintosh', 'small_text': BLOCKINTOSH_TEXT}
    else:
        browsing = snapshot.get('browsing')
        details = 'In the launcher'
        state = joined(GAMES[browsing][1] if browsing in GAMES else '', page) or 'Ready to play'
        assets = {'large_image': 'blockintosh', 'large_text': BLOCKINTOSH_TEXT}
    started = snapshot.get('startedAt') if phase == 'world' and share else None
    started = started or snapshot.get('gameStartedAt' if is_playing else 'launcherStartedAt')
    result = {'details': text(details), 'state': text(state), 'timestamps': {'start': timestamp(started, now)},
              'assets': assets,
              'buttons': [{'label': 'Get Blockintosh', 'url': 'https://github.com/multision/BedrockOnMacOS'}],
              'instance': False}
    # No fabricated party sizes, join secrets, server addresses, account names,
    # world names, file paths, or local world images.
    return result


def socket_paths(environment=None):
    environment = os.environ if environment is None else environment
    directories = [environment.get(key) for key in ('XDG_RUNTIME_DIR', 'TMPDIR', 'TMP', 'TEMP')]
    directories.append('/tmp')
    seen = set()
    for directory in directories:
        if not directory or not os.path.isabs(directory):
            continue
        for index in range(10):
            path = str(Path(directory) / ('discord-ipc-' + str(index)))
            if path not in seen:
                seen.add(path)
                yield path


def frame(opcode, payload):
    data = json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return struct.pack('<II', opcode, len(data)) + data


class Worker:
    def __init__(self, input_fd, emit, paths=None, pid=None):
        self.input_fd, self.emit = input_fd, emit
        self.paths = list(socket_paths() if paths is None else paths)
        self.pid = os.getppid() if pid is None else pid
        self.connection = None
        self.buffer = b''
        self.input_buffer = b''
        self.snapshot = {}
        self.received = 0
        self.client_id = None
        self.ready = False
        self.deadline = 0
        self.retry_at = 0
        self.sent_at = -UPDATE_SECONDS
        self.published = None
        self.pending = None
        self.last_status = None
        self.privacy_reset = False

    def status(self, message):
        if self.last_status != message:
            self.last_status = message
            self.emit({'status': message})

    def disconnect(self):
        if self.connection is not None:
            self.connection.close()
        self.connection = None
        self.ready = False
        self.buffer = b''
        self.published = None
        self.pending = None

    def send_activity(self, value):
        nonce = str(uuid.uuid4())
        self.connection.sendall(frame(1, {'cmd': 'SET_ACTIVITY', 'args': {'pid': self.pid, 'activity': value}, 'nonce': nonce}))
        self.pending = (nonce, value)
        self.sent_at = time.monotonic()
        self.deadline = self.sent_at + 10

    def connect(self, identifier):
        for path in self.paths:
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(0.25)
            try:
                connection.connect(path)
                connection.sendall(frame(0, {'v': 1, 'client_id': identifier}))
            except OSError:
                connection.close()
                continue
            self.connection = connection
            self.client_id = identifier
            self.deadline = time.monotonic() + 10
            self.status('Connecting to Discord…')
            return
        self.retry_at = time.monotonic() + RETRY_SECONDS
        self.status('Waiting for Discord desktop')

    def receive(self):
        chunk = self.connection.recv(8192)
        if not chunk:
            raise OSError('Discord disconnected')
        self.buffer += chunk
        while len(self.buffer) >= 8:
            opcode, size = struct.unpack('<II', self.buffer[:8])
            if size > MAX_FRAME:
                raise ValueError('Oversized Discord frame')
            if len(self.buffer) < 8 + size:
                return
            payload = self.buffer[8:8 + size]
            self.buffer = self.buffer[8 + size:]
            if opcode == 3:
                self.connection.sendall(struct.pack('<II', 4, size) + payload)
                continue
            if opcode == 4:
                continue
            if opcode != 1:
                raise OSError('Discord closed the session')
            response = json.loads(payload)
            if not isinstance(response, dict):
                raise ValueError('Invalid Discord response')
            if response.get('evt') == 'ERROR':
                # Never echo Discord's arbitrary response/user data to logs.
                raise ValueError('Discord rejected the activity; check Application ID and artwork')
            if not self.ready and response.get('evt') == 'READY':
                self.ready = True
                self.sent_at = -UPDATE_SECONDS
            elif self.pending and response.get('nonce') == self.pending[0] and response.get('cmd') == 'SET_ACTIVITY':
                self.published = self.pending[1]
                self.pending = None
                self.status('Connected to Discord' if self.published is not None else 'Discord presence hidden')

    def read_input(self):
        chunk = os.read(self.input_fd, 8192)
        if not chunk:
            return False
        self.input_buffer += chunk
        while b'\n' in self.input_buffer:
            line, self.input_buffer = self.input_buffer.split(b'\n', 1)
            if len(line) > MAX_SNAPSHOT:
                raise ValueError('Oversized launcher snapshot')
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError('Invalid launcher snapshot')
            if self.snapshot.get('shareActivity') is True and value.get('shareActivity') is not True:
                self.privacy_reset = True
            self.snapshot = value
            self.received = time.monotonic()
        if len(self.input_buffer) > MAX_SNAPSHOT:
            raise ValueError('Oversized launcher snapshot')
        return True

    def clear(self):
        if self.ready:
            try:
                self.send_activity(None)
            except OSError:
                pass
        self.disconnect()

    def tick(self):
        now = time.monotonic()
        if self.privacy_reset:
            # Remove previously shared details even while a command is awaiting
            # its acknowledgement or the normal update window has not elapsed.
            self.clear()
            self.retry_at = 0
            self.privacy_reset = False
        identifier = application_id(self.snapshot)
        desired = activity(self.snapshot) if now - self.received < LEASE_SECONDS else None
        if desired is None:
            if self.connection is not None:
                self.clear()
            self.status('Discord presence off' if self.snapshot.get('enabled') is not True else
                        'Enter a valid Discord Application ID' if identifier is None else 'Discord presence hidden')
            return
        if self.connection is not None and identifier != self.client_id:
            self.clear()
            self.retry_at = 0
        if self.connection is None:
            if now >= self.retry_at:
                self.connect(identifier)
            return
        if (not self.ready or self.pending) and now >= self.deadline:
            raise OSError('Discord response timed out')
        if self.ready and self.pending is None and desired != self.published and now - self.sent_at >= UPDATE_SECONDS:
            self.send_activity(desired)

    def run(self):
        try:
            while True:
                readers = [self.input_fd] + ([self.connection] if self.connection is not None else [])
                readable, _, _ = select.select(readers, [], [], 0.5)
                if self.input_fd in readable and not self.read_input():
                    break
                try:
                    if self.connection is not None and self.connection in readable:
                        self.receive()
                    self.tick()
                except (OSError, ValueError, TypeError):
                    self.disconnect()
                    self.retry_at = time.monotonic() + RETRY_SECONDS
                    self.status('Discord unavailable; retrying automatically')
        except (OSError, ValueError, TypeError):
            self.status('Discord worker stopped')
        finally:
            self.clear()


def main():
    def emit(value):
        print(json.dumps(value), flush=True)
    Worker(sys.stdin.fileno(), emit).run()


if __name__ == '__main__':
    main()
