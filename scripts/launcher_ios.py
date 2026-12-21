"""iOS edition (Blockintosh Native): the launcher's backend for getting, keeping and playing Minecraft for iOS.

Separate from launcher_service.py so the Windows editions' operation lock, running-game checks and profiles are not
touched; launcher_service.py only lists kept copies as builds (builds(), record()) and removes them (delete()). The
Swift launcher runs this the same way (IOSEdition.swift), one command per process:

  status                       JSON: the setting, setup progress, the build list and whether the game is running
  setting --enabled on|off     the experiment switch (launcher-settings.json iosExperimental)
  install-ipsw                 brew trust + brew install blacktop/tap/ipsw, after the player chose to
  authorize                    exports this Mac's App Store authorization; macOS asks for the administrator password
  signin                       signs ipsw in to the player's Apple Account, answering its prompts from the launcher
  terminal --step authorize|signin   the same two steps in Terminal, as a fallback
  acquire [--store-front XX]   ipsw download, decrypt, check and keep, with JSON-line progress events
  import --file IPA            keep a decrypted Minecraft IPA the player already has
  delete --version V           remove a kept IPA and its prepared app (the game's own data stays)
  frame-pacing --vsync on|off --fps N   VSync and the frame limit (0: unlimited); applies on the next launch
  play [--version V]           prepare (first time) and start the game
  stop [--force]               end the game (the launcher first asks it to quit like Cmd+Q)

Progress events are single JSON lines: {"type": "ios-stage", "stage": ...}, {"type": "ios-progress", "done": n,
"total": n}, {"type": "ios-signin", "need": "code"}, {"type": "ios-error", "message": ..., "reason": ...}. Everything
else is plain output for Activity.

Credentials: the administrator password goes to macOS's own dialog, never here. The Apple Account and its password
and verification code reach `signin` on standard input, are typed into ipsw's prompts in a private pseudo-terminal,
and are never printed, logged, stored or put on a command line; ipsw keeps its sign-in in its own Keychain item.
"""
import argparse
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import launcher_ios_acquire as acquire
import ios_native_poc as native
from launcher_paths import DATA, PACKAGED

EDITION = 'ios'
SETTINGS = DATA / 'launcher-settings.json'
SETTING = 'iosExperimental'
# ipsw's own Keychain item for its App Store sign-in; only its presence is checked, never its contents.
IPSW_KEYCHAIN_SERVICE = 'ipsw-auth.service'
IPSW_PREPARED = Path.home() / '.config/ipsw/fairplay/prepared'
BREW_CANDIDATES = (Path('/opt/homebrew/bin/brew'), Path('/usr/local/bin/brew'))
AUTHORIZATION_MAX_BYTES = 1 << 20
SIGNIN_TIMEOUT = 15 * 60
ANSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')


def emit(kind, **fields):
    print(json.dumps(dict(type=kind, **fields)), flush=True)


def _settings():
    try:
        value = json.loads(SETTINGS.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_settings(settings):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS.with_name('.launcher-settings.json.tmp')
    temporary.write_text(json.dumps(settings, indent=2) + '\n')
    os.chmod(temporary, 0o600)
    temporary.replace(SETTINGS)


def enabled():
    return os.environ.get('BOM_IOS_EDITION') == '1' or _settings().get(SETTING) is True


def set_enabled(value):
    settings = _settings()
    settings[SETTING] = bool(value)
    _save_settings(settings)


FRAME_LIMITS = (0, 30, 60, 90, 120, 144, 165, 240)


def vsync():
    """VSync (launcher-settings.json iosVSync), from Settings → Display & performance: on unless the player turned it
    off. Off runs the game's frames uncapped or at the frame limit (native/ios_runtime/BlockintoshFramePacing.mm)."""
    return _settings().get('iosVSync') is not False


def frame_limit():
    """The frame limit (launcher-settings.json iosFrameLimit), frames a second; 0 for unlimited."""
    value = _settings().get('iosFrameLimit', 0)
    return value if isinstance(value, int) and value in FRAME_LIMITS else 0


def set_frame_pacing(vsync_on, fps):
    if fps not in FRAME_LIMITS:
        raise RuntimeError('That frame limit is not offered.')
    settings = _settings()
    settings.update(iosVSync=bool(vsync_on), iosFrameLimit=fps)
    _save_settings(settings)


def save_store_front(store_front):
    settings = _settings()
    settings['iosStoreFront'] = store_front
    _save_settings(settings)


def brew():
    return next((path for path in BREW_CANDIDATES if path.is_file()), None)


def signed_in():
    """Whether ipsw has an App Store sign-in saved: its Keychain item exists (nothing is read from it)."""
    try:
        return subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', IPSW_KEYCHAIN_SERVICE],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# Builds: each kept, decrypted IPA is a build in the launcher's library


def record(path):
    """The build record for a kept copy's folder (DATA/ios/ipas/<version>), or None."""
    try:
        folder = Path(path).resolve()
    except OSError:
        return None
    if folder.parent != acquire.IPAS.resolve() or folder.name.startswith('.'):
        return None
    if not (folder / acquire.IPA_NAME).is_file() or not (folder / acquire.RECEIPT).is_file():
        return None
    try:
        receipt = json.loads((folder / acquire.RECEIPT).read_text())
    except (OSError, ValueError):
        return None
    if receipt.get('version') != folder.name:
        return None
    return {'path': str(folder), 'version': folder.name, 'edition': EDITION}


def builds():
    if not acquire.IPAS.is_dir():
        return []
    found = [entry for folder in acquire.IPAS.iterdir() if (entry := record(folder))]
    return sorted(found, key=lambda entry: [int(part) for part in entry['version'].split('.')], reverse=True)


# The game process


def game_pid(profile='poc'):
    pid_file = native.HOMES / profile / 'game.pid'
    try:
        pid = int(pid_file.read_text())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return None
    # The pid must still be the prepared game, not a reused number.
    command = subprocess.run(['/bin/ps', '-o', 'comm=', '-p', str(pid)], capture_output=True, text=True).stdout
    return pid if str(native.APPS) in command else None


def prepared_versions():
    found = {}
    if native.APPS.is_dir():
        for folder in native.APPS.iterdir():
            prepared = folder / 'prepared.json'
            if folder.name.startswith('.') or not prepared.is_file():
                continue
            try:
                found[folder.name] = json.loads(prepared.read_text()).get('ipaSHA256')
            except (OSError, ValueError):
                continue
    return found


def status():
    setup = acquire.status()
    steps = {step['id']: step for step in setup['steps']}
    ipsw_ready = setup['ipsw'] is not None and not ({'install', 'update', 'tap'} & set(steps))
    authorized = setup['authorization']
    logged_in = signed_in() and IPSW_PREPARED.is_dir()
    step = ('install' if not ipsw_ready else 'authorize' if not authorized else 'signin' if not logged_in else None)
    # Development only: show a setup step without undoing a finished setup, to check the launcher's guidance.
    preview = os.environ.get('BOM_IOS_PREVIEW_STEP')
    if preview in ('install', 'authorize', 'signin') and not PACKAGED:
        step = preview
    pid = game_pid()
    return {
        'enabled': enabled(),
        'brew': str(brew()) if brew() else None,
        'ipsw': setup['ipsw'], 'ipswVersion': setup['ipswVersion'], 'ipswTap': setup['ipswTap'],
        'ipswReady': ipsw_ready,
        'ipswStep': next((step_id for step_id in ('install', 'update', 'tap') if step_id in steps), None),
        'authorized': authorized,
        'signedIn': logged_in,
        'setupStep': step,
        'builds': builds(),
        'runtimeReady': (native.RUNTIME / 'libPearRuntime.dylib').is_file(),
        'running': pid is not None,
        'pid': pid,
        'storeFront': _settings().get('iosStoreFront', acquire.DEFAULT_STORE_FRONT),
        'vsync': vsync(),
        'frameLimit': frame_limit(),
    }


# Setup step 1: ipsw


def install_ipsw():
    """Trust blacktop/tap and install ipsw from it, as the player chose in the launcher."""
    homebrew = brew()
    if homebrew is None:
        raise RuntimeError('Homebrew is not installed. Install it from brew.sh, then try again.')
    env = dict(os.environ, HOMEBREW_NO_AUTO_UPDATE='1', HOMEBREW_NO_ENV_HINTS='1', NONINTERACTIVE='1')
    current = acquire.find_ipsw()
    steps = []
    if current and acquire.ipsw_tap(current) not in (None, acquire.IPSW_TAP):
        steps.append([homebrew, 'uninstall', 'ipsw'])  # homebrew-core's build can't decrypt
    steps += [[homebrew, 'trust', '--formula', 'blacktop/tap/ipsw'],
              [homebrew, 'upgrade' if current and acquire.ipsw_tap(current) == acquire.IPSW_TAP else 'install',
               'blacktop/tap/ipsw']]
    for command in steps:
        print('$ brew ' + ' '.join(shlex.quote(str(part)) for part in command[1:]), flush=True)
        if subprocess.run([str(part) for part in command], stdin=subprocess.DEVNULL, env=env).returncode:
            raise RuntimeError('Homebrew could not install ipsw. Activity shows its output.')
    if not acquire.status()['ipsw']:
        raise RuntimeError('Homebrew finished, but ipsw was not found.')


# Setup step 2: this Mac's App Store authorization


class StepError(RuntimeError):
    """A setup step failed for a reason the launcher explains with its own guidance (reason)."""

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


def authorize():
    """Export this Mac's App Store authorization for ipsw, as `ipsw macho export-auth` does.

    ipsw's privileged helper reads the authorization; macOS's own administrator dialog approves it, so the password
    never reaches Blockintosh. Its output is saved byte for byte, like export-auth does: authorization.fpauth, mode
    0600, in a 0700 folder owned by the player.
    """
    ipsw = acquire.find_ipsw()
    if ipsw is None:
        raise RuntimeError('Install ipsw first.')
    if acquire.AUTHORIZATION.is_file():
        print('This Mac\'s App Store authorization is already saved.', flush=True)
        return
    folder = acquire.AUTHORIZATION.parent
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(folder, 0o700)
    os.chmod(folder.parent, 0o700)
    work = Path(tempfile.mkdtemp(prefix='.authorize-', dir=_ensure(DATA / 'ios')))
    try:
        snapshot, errors = work / 'snapshot', work / 'errors'
        # The helper insists on a pipe for its output; cat writes it to the file. Both files go back to the player.
        script = ('umask 077; set -o pipefail; {ipsw} --config-quiet macho _export-auth-helper 2>{errors} '
                  '| /bin/cat > {snapshot}; status=$?; /usr/sbin/chown {uid} {snapshot} {errors}; exit $status'
                  .format(ipsw=shlex.quote(str(ipsw)), errors=shlex.quote(str(errors)),
                          snapshot=shlex.quote(str(snapshot)), uid=os.getuid()))
        prompt = ('Blockintosh needs your permission to export this Mac\'s App Store authorization for ipsw, so it '
                  'can decrypt the copy of Minecraft your Apple Account owns.')
        result = subprocess.run(
            ['/usr/bin/osascript', '-e', 'on run argv', '-e',
             'do shell script (item 1 of argv) with prompt (item 2 of argv) with administrator privileges',
             '-e', 'end run', script, prompt],
            stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if result.returncode:
            if '-128' in result.stderr or 'canceled' in result.stderr.lower():
                raise StepError('Authorization was cancelled.', 'cancelled')
            reason = _helper_error(errors)
            if 'could not read or write its files' in reason:
                raise StepError('This Mac has no App Store authorization to export yet. Open the App Store, sign '
                                'in with the Apple Account that owns Minecraft, download any free app once, then try '
                                'again.', 'app-store')
            raise StepError('ipsw could not export the authorization' + (': ' + reason if reason else '.'), 'failed')
        size = snapshot.stat().st_size if snapshot.is_file() else 0
        if not 0 < size <= AUTHORIZATION_MAX_BYTES:
            raise StepError('ipsw returned no authorization.', 'failed')
        payload = snapshot.read_bytes()
        descriptor = os.open(acquire.AUTHORIZATION, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        print('Saved this Mac\'s App Store authorization for ipsw.', flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _helper_error(path):
    """ipsw's own one-line error from the helper ("⨯ ..."), never anything longer that could carry its data."""
    try:
        text = ANSI.sub('', path.read_text(errors='replace'))
    except OSError:
        return ''
    for line in text.splitlines():
        line = line.strip().lstrip('⨯').strip()
        if line and len(line) < 200 and not re.search(r'[A-Za-z0-9+/=]{40,}', line):
            return line
    return ''


def _ensure(folder):
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# Setup step 3: the Apple Account sign-in for downloads

PROMPTS = (('account', re.compile(r'(Apple ID|username)[^:\n]*:\s*$', re.I)),
           ('password', re.compile(r'password[^:\n]*:\s*$', re.I)),
           ('code', re.compile(r'(verification|two-factor|2fa)[^:\n]*code[^:\n]*:\s*$|code[^:\n]*\(hidden\):\s*$', re.I)))


def _read_answer(timeout):
    """One JSON object from the launcher on standard input, or None when it gave up or closed."""
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    line = sys.stdin.readline()
    if not line:
        return None
    try:
        value = json.loads(line)
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


def _wait_for_hidden_input(descriptor, timeout=2.0):
    """Wait until the program has turned terminal echo off for a hidden prompt, so what is typed isn't echoed."""
    import termios
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if not termios.tcgetattr(descriptor)[3] & termios.ECHO:
                return
        except termios.error:
            return
        time.sleep(0.02)


def signin(answers=None, answer_timeout=300):
    """Sign ipsw in, typing the launcher's answers into its prompts in a private pseudo-terminal.

    The first line on standard input is {"account": ..., "password": ...}; when Apple asks for a verification code
    this emits {"type": "ios-signin", "need": "code"} and reads {"code": ...}. Nothing typed is echoed or logged.
    """
    import pty
    ipsw = acquire.find_ipsw()
    if ipsw is None:
        raise RuntimeError('Install ipsw first.')
    read = answers or (lambda: _read_answer(answer_timeout))
    first = read() or {}
    values = {key: str(first.get(key) or '') for key in ('account', 'password')}
    if not values['account'] or not values['password']:
        raise StepError('Enter your Apple Account and its password.', 'missing')
    emit('ios-stage', stage='signin')
    env = {key: value for key, value in os.environ.items() if not key.startswith(('IPSW_', 'BOM_'))}
    env.update(NO_COLOR='1', TERM='dumb')
    pid, descriptor = pty.fork()
    if pid == 0:
        try:
            os.execve(str(ipsw), [str(ipsw), 'download', 'ipa', 'signin'], env)
        finally:
            os._exit(127)
    output, tail, answered, lines, typed = b'', '', set(), [], []
    deadline = time.monotonic() + SIGNIN_TIMEOUT
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([descriptor], [], [], 1.0)
            if not ready:
                if os.waitpid(pid, os.WNOHANG)[0]:
                    break
                continue
            try:
                chunk = os.read(descriptor, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
            parts = re.split(rb'[\r\n]', output)
            output = parts.pop()
            for part in parts:
                line = acquire.redact(ANSI.sub('', part.decode('utf-8', errors='replace')).strip())
                if values['account']:
                    line = line.replace(values['account'], '<apple-account>')
                # Whatever was typed never reaches the output, even if the terminal echoed it.
                for secret in typed:
                    line = line.replace(secret, '<redacted>')
                if line == '<redacted>':
                    continue
                if line and not acquire.progress_of(line):
                    lines.append(line)
                    print(line, flush=True)
            tail = ANSI.sub('', output.decode('utf-8', errors='replace'))
            for field, pattern in PROMPTS:
                if not pattern.search(tail):
                    continue
                if field == 'code':
                    emit('ios-signin', need='code')
                    answer = read() or {}
                    value = str(answer.get('code') or '')
                    if not value:
                        raise StepError('The verification code was not entered in time.', 'code-timeout')
                elif field in answered:
                    # The same prompt again means Apple refused what was typed.
                    raise StepError('Apple did not accept the Apple Account or password.', 'credentials')
                else:
                    value = values[field]
                answered.add(field)
                if field != 'account':
                    typed.append(value)
                    _wait_for_hidden_input(descriptor)
                os.write(descriptor, value.encode() + b'\r')
                output, tail = b'', ''
                break
        else:
            raise StepError('Signing in took too long.', 'timeout')
    finally:
        values.clear()
        typed.clear()
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        _, code = os.waitpid(pid, 0)
        os.close(descriptor)
    text = '\n'.join(lines).lower()
    if os.waitstatus_to_exitcode(code) not in (0, -signal.SIGTERM) or 'did not accept' in text:
        if 'did not accept' in text or 'password' in text and 'incorrect' in text:
            raise StepError('Apple did not accept the Apple Account or password.', 'credentials')
        raise StepError('ipsw could not sign in. Activity shows its output.', 'failed')
    if not signed_in():
        raise StepError('ipsw finished without saving a sign-in. Activity shows its output.', 'failed')
    print('Signed in to your Apple Account for downloads.', flush=True)


TERMINAL_STEPS = {
    'authorize': ('Export this Mac\'s App Store authorization',
                  'This Mac must be signed in to the App Store with the Apple Account that owns Minecraft, and must '
                  'have downloaded at least one app from it. macOS asks for your administrator password.',
                  ['macho', 'export-auth']),
    'signin': ('Sign in to your Apple Account for downloads',
               'ipsw asks for your Apple Account, its password and a verification code, and keeps the sign-in in '
               'its own Keychain item.',
               ['download', 'ipa', 'signin']),
}


def open_terminal(step, store_front):
    """Open Terminal with a small script for a setup step, as a fallback to doing it in the launcher."""
    ipsw = acquire.find_ipsw()
    if ipsw is None:
        raise RuntimeError('Install ipsw first.')
    title, explanation, arguments = TERMINAL_STEPS[step]
    folder = _ensure(DATA / 'ios')
    script = folder / ('%s.command' % step)
    script.write_text('#!/bin/zsh\n'
                      'clear\n'
                      'echo %s\n'
                      'echo %s\n'
                      'echo\n'
                      '%s\n'
                      'status=$?\n'
                      'echo\n'
                      'if [ $status -eq 0 ]; then echo "Done. Return to Blockintosh."; '
                      'else echo "ipsw stopped with an error (exit $status)."; fi\n'
                      % (shlex.quote('Blockintosh · ' + title), shlex.quote(explanation),
                         ' '.join(shlex.quote(part) for part in [str(ipsw)] + arguments)))
    os.chmod(script, 0o700)
    subprocess.run(['/usr/bin/open', '-a', 'Terminal', str(script)], check=True)
    print('Opened Terminal: ' + title + '.', flush=True)


# Builds: remove, play, stop


def delete(version):
    """Remove a kept copy and its prepared app. Returns the build record with the bytes freed."""
    if not re.fullmatch(r'\d+(\.\d+){1,3}', version):
        raise RuntimeError('That is not a Minecraft version.')
    if game_pid() is not None:
        raise RuntimeError('Close Minecraft first.')
    folders = [folder for folder in (acquire.IPAS / version, native.APPS / version) if folder.is_dir()]
    if not folders:
        raise RuntimeError('Minecraft %s for iOS is not kept.' % version)
    freed = sum(path.stat().st_size for folder in folders for path in folder.rglob('*')
                if path.is_file() and not path.is_symlink())
    for folder in folders:
        hidden = folder.with_name('.deleting-' + folder.name)
        if hidden.exists():
            shutil.rmtree(hidden)
        folder.rename(hidden)
        shutil.rmtree(hidden, ignore_errors=True)
    return {'path': str(acquire.IPAS / version), 'version': version, 'edition': EDITION, 'freedBytes': freed}


def play(version=None):
    if game_pid() is not None:
        raise RuntimeError('Minecraft for iOS is already running.')
    kept = acquire.installed()
    if not kept:
        raise RuntimeError('Get Minecraft for iOS first.')
    entry = next((item for item in kept if item['version'] == version), None) if version else \
        max(kept, key=lambda item: [int(part) for part in item['version'].split('.')])
    if entry is None:
        raise RuntimeError('Minecraft %s for iOS is not kept.' % version)
    if not (native.RUNTIME / 'libPearRuntime.dylib').is_file():
        raise RuntimeError('PearRuntime is not built yet. Run scripts/ios_native_poc.py build.')
    app = native.APPS / entry['version'] / 'Payload' / 'minecraftpe.app'
    if prepared_versions().get(entry['version']) != entry['sha256'] or not app.is_dir():
        emit('ios-stage', stage='prepare')
        print('Preparing Minecraft %s to run on this Mac…' % entry['version'], flush=True)
        app = native.prepare(entry['path'])
    emit('ios-stage', stage='launch')
    result = native.launch(app, wait=5, extra=[('BOM_VSYNC', 'on' if vsync() else 'off'),
                                               ('BOM_FRAME_LIMIT', str(frame_limit())),
                                               ('BOM_BACKGROUND_FPS', os.environ.get('BOM_BACKGROUND_FPS', '30'))])
    if not result['running']:
        raise RuntimeError('Minecraft for iOS closed while starting (exit %s). The launch log is %s.'
                           % (result['returncode'], result['log']))
    print('Minecraft %s for iOS is running. Its log is %s.' % (entry['version'], result['log']), flush=True)


def stop(force=False, wait=10):
    """End the game. The launcher first asks it to quit as Cmd+Q does (it saves); this is the fallback."""
    pid = game_pid()
    if pid is None:
        print('Minecraft for iOS is not running.', flush=True)
        return
    os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and game_pid() is not None:
        time.sleep(0.25)
    if game_pid() is not None and not force:
        os.kill(pid, signal.SIGKILL)
        print('Minecraft for iOS did not close; it was ended.', flush=True)
    else:
        print('Minecraft for iOS closed.', flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # Accepted for symmetry with launcher_service.py, which the launcher calls the same way.
    parser.add_argument('--profile', default='default')
    parser.add_argument('--runtime')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    setting = commands.add_parser('setting')
    setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    commands.add_parser('install-ipsw')
    commands.add_parser('authorize')
    commands.add_parser('signin')
    terminal = commands.add_parser('terminal')
    terminal.add_argument('--step', choices=tuple(TERMINAL_STEPS), required=True)
    terminal.add_argument('--store-front', default=None, type=str.upper)
    get = commands.add_parser('acquire')
    get.add_argument('--store-front', default=None, type=str.upper)
    keep = commands.add_parser('import')
    keep.add_argument('--file', type=Path, required=True)
    remove = commands.add_parser('delete')
    remove.add_argument('--version', required=True)
    start = commands.add_parser('play')
    start.add_argument('--version')
    frames = commands.add_parser('frame-pacing')
    frames.add_argument('--vsync', choices=('on', 'off'), required=True)
    frames.add_argument('--fps', type=int, choices=FRAME_LIMITS, required=True)
    end = commands.add_parser('stop')
    end.add_argument('--force', action='store_true')
    arguments = parser.parse_args(argv)
    store_front = getattr(arguments, 'store_front', None) or _settings().get('iosStoreFront') or \
        acquire.DEFAULT_STORE_FRONT
    try:
        if not acquire.STORE_FRONT.fullmatch(store_front):
            raise RuntimeError('The App Store country must be a two-letter code, such as US or GB.')
        if arguments.command == 'status':
            print(json.dumps(status()))
        elif arguments.command == 'setting':
            set_enabled(arguments.enabled == 'on')
            print('The iOS edition is ' + ('on: choose iOS under Install a build.' if arguments.enabled == 'on'
                                           else 'off. Kept copies and their worlds stay.'), flush=True)
        elif arguments.command == 'install-ipsw':
            emit('ios-stage', stage='install')
            install_ipsw()
        elif arguments.command == 'authorize':
            emit('ios-stage', stage='authorize')
            authorize()
        elif arguments.command == 'signin':
            signin()
        elif arguments.command == 'terminal':
            open_terminal(arguments.step, store_front)
        elif arguments.command == 'acquire':
            if getattr(arguments, 'store_front', None):
                save_store_front(store_front)
            kept = acquire.acquire(store_front, on_stage=lambda stage: emit('ios-stage', stage=stage),
                                   on_progress=lambda done, total: emit('ios-progress', done=done, total=total))
            emit('ios-kept', version=kept['version'])
            print('Kept Minecraft %s for iOS.' % kept['version'], flush=True)
        elif arguments.command == 'import':
            kept = acquire.import_ipa(arguments.file)
            emit('ios-kept', version=kept['version'])
            print('Kept Minecraft %s for iOS.' % kept['version'], flush=True)
        elif arguments.command == 'delete':
            print(json.dumps(delete(arguments.version)))
        elif arguments.command == 'play':
            play(arguments.version)
        elif arguments.command == 'frame-pacing':
            set_frame_pacing(arguments.vsync == 'on', arguments.fps)
            print('Minecraft for iOS: VSync ' + arguments.vsync + ', frame limit ' +
                  (str(arguments.fps) + ' FPS' if arguments.fps else 'unlimited') + '. Applies on the next launch.',
                  flush=True)
        elif arguments.command == 'stop':
            stop(arguments.force)
    except StepError as error:
        emit('ios-error', message=str(error), reason=error.reason)
        print(str(error), file=sys.stderr, flush=True)
        return 1
    except (acquire.AcquireError, RuntimeError) as error:
        emit('ios-error', message=str(error))
        print(str(error), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
