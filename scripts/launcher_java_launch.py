"""Launch a Java Edition instance: Mojang's argument rules, the classpath, the renderer, and the running game.

The command follows Mojang's version JSON as the Modrinth App does (packages/app-lib/src/launcher/args.rs), with
the renderer's LWJGL properties (launcher_java_glue.py) and the instance's memory and Java arguments. The game's
output goes to the launcher's Activity and to <game directory>/logs/blockintosh-launch.log; its access token is never
written there. The running game is recorded in DATA/java/running.json so Stop can end it.
"""
import json
import os
import re
import shlex
import signal
import subprocess
import time
from pathlib import Path

from launcher_paths import DATA
from launcher_profiles import atomic_json
import launcher_java_glue as glue
import launcher_java_http as http
import launcher_java_install as install
import launcher_java_instances as instances
import launcher_java_meta as meta
import launcher_java_runtime as runtime
import launcher_java_settings as settings_

LAUNCHER_NAME = 'Blockintosh'
RUNNING = meta.JAVA / 'running.json'
PLACEHOLDER = re.compile(r'\$\{([A-Za-z0-9_.]+)\}')
# a server to join on start: a host name or IPv4 address, and a port if not Minecraft's
SERVER = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})(?::\d{1,5})?')
SECRET_KEYS = ('auth_access_token', 'accessToken', 'auth_session')


class GameLog:
    """Minecraft's console output as plain lines.

    With Mojang's log config (client-1.12.xml and later), the console gets log4j's XML layout: one <log4j:Event> per
    message with the text in CDATA. This turns each event into "[HH:MM:SS] [thread/LEVEL]: message" (with its stack
    trace, if any), as the official launcher shows it; anything else passes through.
    """
    EVENT = re.compile(r'<log4j:Event\b([^>]*)>')
    ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')

    def __init__(self):
        self.event = None
        self.text = None

    def feed(self, line):
        """Plain lines for one line of output (possibly none, while an event is open)."""
        if self.event is None:
            match = self.EVENT.search(line)
            if not match:
                return [line]
            self.event = dict(self.ATTRIBUTE.findall(match.group(1)))
            self.event['parts'] = []
            line = line[match.end():]
        output = []
        while line:
            if self.text is not None:
                end = line.find(']]>')
                if end < 0:
                    self.text.append(line)
                    return output
                self.text.append(line[:end])
                self.event['parts'].append(''.join(self.text))
                self.text = None
                line = line[end + 3:]
                continue
            start = line.find('<![CDATA[')
            close = line.find('</log4j:Event>')
            if 0 <= close and (start < 0 or close < start):
                output.append(self._finish())
                rest = line[close + len('</log4j:Event>'):]
                return output + (self.feed(rest) if rest.strip() else [])
            if start < 0:
                return output
            self.text = []
            line = line[start + len('<![CDATA['):]
        return output

    def _finish(self):
        event, self.event = self.event, None
        try:
            stamp = time.strftime('%H:%M:%S', time.localtime(int(event.get('timestamp', '0')) / 1000))
        except (ValueError, OverflowError):
            stamp = '--:--:--'
        text = '\n'.join(part.rstrip('\n') for part in event['parts'] if part.strip())
        return '[' + stamp + '] [' + event.get('thread', '?') + '/' + event.get('level', 'INFO') + ']: ' + text + '\n'


def launcher_version():
    try:
        return json.loads((Path(__file__).resolve().parents[1] / 'release.json').read_text())['version']
    except (OSError, ValueError, KeyError):
        return 'development'


def _arguments(entries, values, features):
    """Mojang's argument list: strings, and {rules, value} objects kept when their rules allow."""
    result = []
    for entry in entries or []:
        if isinstance(entry, str):
            parts = [entry]
        elif isinstance(entry, dict) and meta.allowed(entry.get('rules'), base_match=True, features=features):
            value = entry.get('value')
            parts = [value] if isinstance(value, str) else list(value or [])
        else:
            continue
        for part in parts:
            result.append(PLACEHOLDER.sub(lambda match: str(values.get(match.group(1), match.group(0))), part))
    return result


def _strip_unresolved(arguments):
    """Arguments whose placeholder has no value (a feature Blockintosh doesn't use), with the flag before them."""
    result = []
    for argument in arguments:
        if PLACEHOLDER.search(argument):
            if result and result[-1].startswith('--'):
                result.pop()
            continue
        result.append(argument)
    return result


def server_address(address):
    """'host' or 'host:port' checked for the command line; anything else is refused."""
    address = (address or '').strip()
    if not SERVER.fullmatch(address) or (':' in address and not 0 < int(address.rsplit(':', 1)[1]) < 65536):
        raise RuntimeError('That server address can\'t be joined: ' + address)
    return address


def world_folder(name):
    """A world's folder name in saves/, checked for the command line; anything else is refused."""
    name = (name or '').strip()
    if not name or name in ('.', '..') or '/' in name or '\\' in name or '\0' in name or len(name) > 255:
        raise RuntimeError('That world can\'t be opened: ' + name)
    return name


def _join_arguments(game, address):
    """Join address on start: Mojang's quick play (1.20 and later, already in game) or the older --server and --port."""
    if '--quickPlayMultiplayer' in game:
        return game
    host, _, port = address.partition(':')
    return game + ['--server', host, '--port', port or '25565']


def wrapper(text):
    """A wrapper command's words (Prism's and Modrinth's: the game starts as its arguments), or none."""
    try:
        words = shlex.split(text or '')
    except ValueError:
        raise RuntimeError('The wrapper command could not be read: check its quotes.') from None
    return words


def hook(text, title, environment, cwd, emit):
    """Run a pre-launch or post-exit command as Prism and the Modrinth App do: in a shell, with the instance's
    variables, its output in the game's log. Returns its exit status."""
    if not text:
        return 0
    emit({'type': 'progress', 'message': 'Running the ' + title + ' command…'})
    print('› ' + title.capitalize() + ' command: ' + text, flush=True)
    try:
        result = subprocess.run(['/bin/sh', '-c', text], cwd=cwd, env=environment, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    except subprocess.TimeoutExpired:
        print('The ' + title + ' command was still running after 10 minutes and was stopped.', flush=True)
        return 124
    output = result.stdout.decode('utf-8', 'replace').rstrip()
    if output:
        print(output, flush=True)
    return result.returncode


COLLECTOR = re.compile(r'-XX:[+-]Use\w*GC')


def _java_release(java):
    """The major version of the Java at this path, from its release file, or None."""
    try:
        text = (Path(java).resolve().parents[1] / 'release').read_text(errors='replace')
    except OSError:
        return None
    found = re.search(r'^JAVA_VERSION="(\d+)', text, re.M)
    return int(found.group(1)) if found else None


def _has_distant_horizons(game_dir):
    try:
        return any(item.name.lower().startswith('distanthorizons') and item.suffix == '.jar'
                   for item in (Path(game_dir) / 'mods').iterdir())
    except OSError:
        return False


def collector_arguments(info, java, game_dir, arguments):
    """ZGC instead of Java's default G1, whose pauses Distant Horizons warns about in chat: for installations with that
    mod on Java 21 or later (older ones lack generational ZGC). A collector the player or the version chose stays."""
    if any(COLLECTOR.fullmatch(str(argument)) for argument in arguments) or not _has_distant_horizons(game_dir):
        return []
    major = _java_release(java)
    if major is None or major < 21:
        return []
    # generational is the default from Java 23 on, and the option is gone from 24
    return ['-XX:+UseZGC'] + (['-XX:+ZGenerational'] if major < 23 else [])


def command(record, info, java, credentials, renderer, server=None, options=None, world=None):
    """(arguments, the arguments with the token redacted) for this instance; with server, it joins that on start, and
    with world (a folder in saves/) it opens that singleplayer world (Mojang's quick play: 1.20 and later).
    options are Java settings (launcher_java_settings): what the instance doesn't set itself comes from them."""
    options = options if options is not None else settings_.read()
    version_id = info['id']
    game_dir = instances.game_directory(record['id'])
    game_dir.mkdir(parents=True, exist_ok=True)
    natives = meta.NATIVES / version_id
    natives.mkdir(parents=True, exist_ok=True)
    classpath_files, _ = meta.resolve_libraries(info)
    jar_id = info.get('inheritsFrom') or version_id
    classpath = [str(meta.LIBRARIES / file['path']) for file in classpath_files]
    classpath.append(str(meta.VERSIONS / jar_id / (jar_id + '.jar')))
    # Forge's and NeoForge's module launcher leaves out the jars its -DignoreList names, ${version_name}.jar among
    # them: the game jar here is named for the game version, so that is the version name it must see
    version_name = jar_id if any('-DignoreList=' in str(a) for a in (info.get('arguments') or {}).get('jvm') or []) else version_id
    missing = [path for path in classpath if not Path(path).is_file()]
    if missing:
        raise RuntimeError('This instance is missing game files. Repair it and try again.')
    index = (info.get('assetIndex') or {}).get('id') or info.get('assets') or 'legacy'
    assets_root = meta.ASSETS
    legacy_assets = meta.ASSETS / 'virtual' / index if (meta.ASSETS / 'virtual' / index).is_dir() else game_dir / 'resources'
    own_size = bool(record.get('width') and record.get('height'))
    width, height = (record['width'], record['height']) if own_size else (options.get('width'), options.get('height'))
    values = {
        'natives_directory': str(natives), 'launcher_name': LAUNCHER_NAME, 'launcher_version': launcher_version(),
        'classpath': ':'.join(classpath), 'classpath_separator': ':', 'library_directory': str(meta.LIBRARIES),
        'version_name': version_name, 'game_directory': str(game_dir), 'assets_root': str(assets_root),
        'game_assets': str(legacy_assets), 'assets_index_name': index, 'auth_player_name': credentials['name'],
        'auth_uuid': credentials['uuid'].replace('-', ''), 'uuid': credentials['uuid'].replace('-', ''),
        'auth_access_token': credentials['accessToken'], 'accessToken': credentials['accessToken'],
        'auth_session': credentials['accessToken'], 'auth_xuid': credentials.get('xuid') or '0',
        'clientid': credentials.get('clientId') or '', 'user_type': credentials.get('userType') or 'msa',
        'user_properties': '{}',
        'version_type': info.get('type') or 'release',
    }
    features = {'has_custom_resolution': bool(width and height), 'is_demo_user': False,
                'is_quick_play_multiplayer': bool(server), 'is_quick_play_singleplayer': bool(world and not server)}
    if server:
        values['quickPlayMultiplayer'] = server
    elif world:
        values['quickPlaySingleplayer'] = world
    if width and height:
        values.update(resolution_width=str(width), resolution_height=str(height))
    if 'arguments' in info and info['arguments'].get('jvm'):
        jvm = _arguments(info['arguments']['jvm'], values, features)
    else:
        jvm = ['-Djava.library.path=' + str(natives), '-cp', values['classpath']]
    if 'arguments' in info and info['arguments'].get('game'):
        game = _arguments(info['arguments']['game'], values, features)
    else:
        game = _arguments((info.get('minecraftArguments') or '').split(), values, features)
        if width and height:
            game += ['--width', str(width), '--height', str(height)]
    game = _strip_unresolved(game)
    if '--graphicsBackend' not in game:
        game += glue.game_arguments(info, renderer)
    if server:
        game = _join_arguments(game, server)
    if options.get('fullscreen') and not own_size and '--fullscreen' not in game:
        game.append('--fullscreen')
    logging = (info.get('logging') or {}).get('client') or {}
    extra = ['-Xmx' + str(record.get('memory') or options['memory']) + 'M', '-Xdock:name=Minecraft']
    if logging.get('argument') and (logging.get('file') or {}).get('id'):
        config = meta.LOG_CONFIGS / meta.checked_version_id(logging['file']['id'])
        if config.is_file():
            extra.append(logging['argument'].replace('${path}', str(config)))
    extra += glue.jvm_arguments(info, renderer, java)
    # every installation's Java arguments, then this one's (a later argument wins)
    own = list(options.get('jvmArguments') or []) + list(record.get('jvmArguments') or [])
    extra += collector_arguments(info, java, game_dir, jvm + own) + own
    # the launcher's own JVM arguments before the classpath and main class that end Mojang's list
    split = jvm.index('-cp') if '-cp' in jvm else len(jvm)
    arguments = [str(java)] + jvm[:split] + extra + jvm[split:] + [info['mainClass']] + game
    if '-cp' not in arguments:
        arguments[-len(game) - 1:-len(game) - 1] = ['-cp', values['classpath']]
    arguments = wrapper(options.get('wrapper')) + arguments
    secret = credentials['accessToken'] if len(credentials['accessToken']) >= 8 else None
    redacted = ['[redacted]' if secret and secret in argument else argument for argument in arguments]
    return arguments, redacted


def running():
    """The running Java Edition game, or None."""
    if not RUNNING.is_file():
        return None
    try:
        value = json.loads(RUNNING.read_text())
        os.kill(int(value['pid']), 0)
        return value
    except (ValueError, KeyError, OSError):
        RUNNING.unlink(missing_ok=True)
        return None


def java_for(info, emit):
    """The Java the version plays with: the player's own for its major version, else Blockintosh's."""
    major = meta.java_major(info)
    chosen = settings_.java_for(major)
    if chosen:
        emit({'type': 'progress', 'message': 'Using your Java ' + str(major) + ' at ' + str(chosen) + '.'})
        return chosen
    return runtime.install(major, emit)


def prepare(record, emit):
    """Install anything the instance is missing; returns (version info, java). Java comes first: Forge's and
    NeoForge's installer steps run with it."""
    info = instances.version_info(record)
    java = java_for(info, emit)
    if not install.installed(info):
        install.install(info, emit, instances.game_directory(record['id']), java)
    return info, java


def play(identifier, credentials, emit=None, wait=True, server=None, world=None):
    emit = emit or (lambda event: print(json.dumps(event), flush=True))
    if running():
        raise RuntimeError('A Java Edition game is already running.')
    server = server_address(server) if server else None
    world = world_folder(world) if world and not server else None
    record = instances.read(identifier)
    if credentials.get('local'):
        emit({'type': 'progress', 'message': 'Playing as ' + credentials['name'] + ' (local profile).'})
    elif credentials.get('offline'):
        emit({'type': 'progress', 'message': 'Microsoft can\'t be reached, so ' + credentials['name'] +
              ' plays offline: singleplayer and LAN work, online servers don\'t.'})
    info, java = prepare(record, emit)
    import launcher_java_addons as addons
    try:
        addons.ensure(record.get('addons'), record['game'], record['loader'], instances.game_directory(record['id']), emit,
                      record.get('addonVersions'))
    except http.Unreachable:
        # offline: the Sodium and Iris already downloaded will do
        if not addons.present(record.get('addons'), instances.game_directory(record['id'])):
            raise RuntimeError('Sodium and Iris aren\'t downloaded yet, and Modrinth can\'t be reached.') from None
        emit({'type': 'progress', 'message': 'Modrinth can\'t be reached; playing with the Sodium and Iris already here.'})
    renderer = glue.effective(info, record.get('renderer') or glue.DEFAULT)
    options = settings_.read()
    arguments, redacted = command(record, info, java, credentials, renderer, server, options, world)
    if world and '--quickPlaySingleplayer' not in arguments:
        emit({'type': 'progress', 'message': 'Minecraft ' + info['id'] + ' can\'t open a world on start (1.20 and later can); '
              'choose it from Singleplayer.'})
    game_dir = instances.game_directory(record['id'])
    logs = game_dir / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(('PYTHON', 'DYLD_', 'BOM_', 'WINE', 'SSL_CERT'))}
    environment.update(options['environment'])
    environment.update(glue.environment(renderer, environment))
    environment['JAVA_HOME'] = str(Path(java).parents[1])
    # what Prism, MultiMC and the Modrinth App give their commands
    environment.update(INST_ID=record['id'], INST_NAME=record.get('name') or '', INST_DIR=str(game_dir.parent),
                       INST_MC_DIR=str(game_dir), INST_JAVA=str(java))
    code = hook(options['preLaunch'], 'pre-launch', environment, game_dir, emit)
    if code:
        raise RuntimeError('The pre-launch command in Java settings failed (exit ' + str(code) + '), so Minecraft '
                           'didn\'t start.')
    print('Minecraft ' + info['id'] + ' with ' + glue.NAMES[renderer] + ', Java at ' + str(java), flush=True)
    with (logs / 'blockintosh-launch.log').open('w') as log:
        log.write(' '.join(redacted) + '\n\n')
        log.flush()
        process = subprocess.Popen(arguments, cwd=game_dir, env=environment, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        atomic_json(RUNNING, {'pid': process.pid, 'instance': record['id'], 'started': int(time.time())})
        instances.edit(record['id'], lastPlayed=int(time.time()))
        started = time.time()
        if not wait:
            return process
        secret = credentials['accessToken'] if len(credentials['accessToken']) >= 8 else None
        game_log = GameLog()
        try:
            for raw in process.stdout:
                for line in game_log.feed(raw.decode('utf-8', 'replace')):
                    if secret and secret in line:
                        line = line.replace(secret, '[redacted]')
                    log.write(line)
                    print(line, end='', flush=True)
            code = process.wait()
        finally:
            RUNNING.unlink(missing_ok=True)
            try:
                current = instances.read(record['id'])
                instances.edit(record['id'], playtime=int(current.get('playtime') or 0) + int(time.time() - started))
            except RuntimeError:
                pass
    print('Minecraft exited with status ' + str(code) + '.', flush=True)
    status = hook(options['postExit'], 'post-exit', environment, game_dir, lambda event: None)
    if status:
        print('The post-exit command ended with status ' + str(status) + '.', flush=True)
    return code


def stop(timeout=10):
    """Ask the game to quit (SIGTERM, which Minecraft saves on), then end it if it hasn't after timeout."""
    current = running()
    if not current:
        return False
    pid = int(current['pid'])
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        os.kill(pid, signal.SIGTERM)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            break
        time.sleep(0.25)
    else:
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    RUNNING.unlink(missing_ok=True)
    return True
