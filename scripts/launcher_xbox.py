"""Global Xbox device sign-in, native Keychain and WineGDK handoff.

The Store/Xodus credential format remains separate. Profiles resolve the saved
account selected globally or explicitly pinned. Secrets never enter argument arrays or Activity.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from launcher_profiles import DATA, ROOT, atomic_json, find_profile
from launcher_paths import ENGINE, engine_root
from offline_registry import reg_delete, reg_dword, reg_sz, update_prefix_registry
import xbox_preauth as preauth
from threading_runtime import verify_delegate
import launcher_accounts as accounts
import launcher_pictures as pictures

CLIENT = '0000000048183522'  # Exact client expected by pinned WineGDK XUser.c.
SCOPE = 'service::user.auth.xboxlive.com::MBI_SSL'
CONNECT = 'https://login.live.com/oauth20_connect.srf'
TOKEN = 'https://login.live.com/oauth20_token.srf'
GDK_KEY = r'Software\Wine\WineGDK'
# Legacy IDs are retained only to stop/scrub old prefixes during sign-out,
# archive, and recovery. Launcher dispatch accepts SUPPORTED_ENGINES only.


def account_folder(profile):
    accounts.valid_id(profile)
    folder = DATA / 'accounts' / profile
    if folder.is_symlink() or (folder / 'account.json').is_symlink():
        raise RuntimeError('Account storage must be a local directory.')
    return folder


def credential_account(profile):
    accounts.valid_id(profile)
    return profile + '@' + hashlib.sha256(str(DATA).encode()).hexdigest()[:16]


def credential(action, profile, value=None):
    import launcher_auth
    if launcher_auth.enabled():
        return launcher_auth.xbox_credential(action, profile, value)
    helper = Path(os.environ.get('BOM_CREDENTIAL_HELPER', ROOT / 'artifacts/BedrockOnMacOS.app/Contents/MacOS/BedrockCredentials'))
    if not helper.is_file():
        raise RuntimeError('Rebuild the native launcher to enable Xbox Keychain storage.')
    request = {'action': action, 'account': credential_account(profile)}
    if value is not None:
        request['value'] = value
    try:
        result = subprocess.run([str(helper)], input=json.dumps(request), capture_output=True,
                                text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('The Xbox Keychain operation did not complete. Try again.') from None
    if result.returncode:
        # Never surface helper input/output or arbitrary OS errors with credentials.
        raise RuntimeError('Could not access the Xbox Keychain entry. Allow access in the Keychain prompt and try again.')
    try:
        payload = json.loads(result.stdout)
        return payload.get('value') if isinstance(payload, dict) else None
    except (ValueError, TypeError):
        raise RuntimeError('The Xbox Keychain helper returned an invalid response.') from None


def account_status(profile):
    # Polling checks local cache expiry and never accesses Keychain or the network.
    path = account_folder(profile) / 'account.json'
    try:
        record = json.loads(path.read_text())
        linked = record.get('linked') is True
        tag = record.get('gamertag')
        if not isinstance(tag, str) or len(tag) > 64:
            tag = None
        return {'linked': linked, 'gamertag': tag, 'prepared': record.get('prepared') is True and accounts.online_ready(path.parent)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'linked': False, 'gamertag': None, 'prepared': False}


def post_form(url, values):
    request = urllib.request.Request(url, data=urllib.parse.urlencode(values).encode(),
                                    headers={'Content-Type': 'application/x-www-form-urlencoded',
                                             'User-Agent': 'BedrockOnMacOS/0.3'})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(1048577)
    except urllib.error.HTTPError as error:
        raw = error.read(1048577)
    except OSError:
        raise RuntimeError('Microsoft sign-in could not be reached. Check your connection and try again.') from None
    try:
        if len(raw) > 1048576:
            raise ValueError
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError
        return payload
    except (ValueError, TypeError):
        raise RuntimeError('Microsoft sign-in returned an unexpected response. Try again.') from None


def token_response(payload):
    refresh = payload.get('refresh_token')
    access = payload.get('access_token')
    if any(not isinstance(v, str) or not v or len(v) > 32767 or '\0' in v for v in (refresh, access)):
        raise RuntimeError('Microsoft did not authorize this account. Sign out and try again.')
    return refresh, access


def device_challenge(payload, now=None):
    device = payload.get('device_code')
    code = payload.get('user_code')
    url = payload.get('verification_uri') or 'https://www.microsoft.com/link'
    try:
        parsed = urllib.parse.urlparse(url)
        expires = int(payload.get('expires_in', 900))
        interval = max(1, int(payload.get('interval', 5)))
        if (parsed.scheme != 'https' or parsed.hostname not in
                {'microsoft.com', 'www.microsoft.com', 'login.live.com', 'account.live.com'}
                or parsed.username or parsed.password or parsed.port not in (None, 443)
                or not isinstance(device, str) or not device or len(device) > 32767
                or not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9-]{4,32}', code)
                or not 1 <= expires <= 3600 or interval > 60):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise RuntimeError('Microsoft did not provide a valid sign-in code. Try again.') from None
    return device, {'type': 'device', 'code': code, 'url': url,
                    'expiresAt': (time.time() if now is None else now) + expires}, interval


def poll_device(device, deadline, interval, cancelled, emit, post=post_form, clock=time.time, client=CLIENT):
    while clock() < deadline:
        if cancelled.wait(min(interval, max(0, deadline - clock()))):
            raise InterruptedError('Sign-in cancelled.')
        if clock() >= deadline:
            break
        response = post(TOKEN, {'client_id': client, 'grant_type': 'device_code', 'device_code': device})
        if cancelled.is_set():
            raise InterruptedError('Sign-in cancelled.')
        error = response.get('error')
        if error == 'authorization_pending':
            continue
        if error == 'slow_down':
            interval += 5
            continue
        if error in ('authorization_declined', 'access_denied'):
            raise RuntimeError('Microsoft sign-in was declined. Start again when ready.')
        if error:
            raise RuntimeError('Microsoft sign-in expired or was rejected. Start again.')
        return token_response(response)
    raise RuntimeError('The Microsoft sign-in code expired. Start again for a new code.')


def prepare_tokens(profile, refresh, access=None, emit=lambda event: None,
                   require_event_tickets=False):
    folder = account_folder(profile)
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.mkdir(exist_ok=True, mode=0o700)
    folder.parent.chmod(0o700)
    folder.chmod(0o700)
    preauth.DATA = folder
    preauth.logger = lambda message: emit({'type': 'progress', 'message': message})
    microsoft_expiry = None
    if access is None:
        response = post_form(TOKEN, {'client_id': CLIENT, 'scope': SCOPE,
                                    'grant_type': 'refresh_token', 'refresh_token': refresh})
        refresh, access = token_response(response)
        credential('write', profile, refresh)
        try:
            lifetime = int(response.get('expires_in', 0))
            if 60 < lifetime <= 86400:
                microsoft_expiry = str(int(time.time()) + lifetime)
        except (ValueError, TypeError, OverflowError):
            pass
    message = 'Preparing Xbox profile, multiplayer and Realms credentials…'
    if require_event_tickets:
        message = 'Preparing Xbox profile, multiplayer, Realms and achievement credentials…'
    emit({'type': 'progress', 'message': message})
    prepared = (preauth.xbl_preauth(access, require_event_tickets=True)
                if require_event_tickets else preauth.xbl_preauth(access))
    if not prepared:
        record = account_status(profile)
        atomic_json(folder / 'account.json', {**record, 'linked': True, 'prepared': False})
        raise RuntimeError(preauth.xbl_preauth_error_message() or 'Xbox could not prepare online credentials. Retry sign-in.')
    payload = preauth._load_online_preauth(folder / 'winegdk-preauth/device.json')
    # Pass the short-lived host OAuth token through the private account cache.
    # The rotated refresh token stays in Keychain and the registry handoff.
    for field in ('msa_access_token', 'msa_refresh_token', 'msa_expiry_epoch'):
        payload.pop(field, None)
    if microsoft_expiry is not None:
        payload.update(msa_access_token=access, msa_expiry_epoch=microsoft_expiry)
    if not preauth._store_online_preauth(folder / 'winegdk-preauth/device.json',
            payload, expected_epoch=payload.get('_account_epoch')):
        raise RuntimeError('Xbox credentials changed during preparation. Press Play again.')
    atomic_json(folder / 'account.json', {'linked': True, 'prepared': True,
                                        'gamertag': payload.get('xbl_gamertag'),
                                        'xuid': payload.get('xbl_xuid')})
    pictures.fetch_gamerpic(folder, payload)
    emit({'type': 'ready', 'message': 'Xbox credentials prepared.',
          'gamertag': payload.get('xbl_gamertag'),
                                        'xuid': payload.get('xbl_xuid')})
    return refresh, folder / 'winegdk-preauth/device.json'


def sign_in(profile, emit):
    import launcher_auth
    cancelled = threading.Event()
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in previous:
        signal.signal(sig, lambda _sig, _frame: cancelled.set())
    original_emit = emit
    def emit(event):
        if cancelled.is_set():
            raise InterruptedError('Sign-in cancelled.')
        original_emit(event)
    try:
        if account_status(profile)['linked']:
            refresh = credential('read', profile)
            if refresh:
                prepare_tokens(profile, refresh, emit=emit)
                return
            if not launcher_auth.enabled():
                raise RuntimeError('The Xbox Keychain entry is missing. Sign out and sign in again.')
        device, challenge, interval = device_challenge(post_form(CONNECT, {
            'client_id': CLIENT, 'scope': SCOPE, 'response_type': 'device_code'}))
        emit(challenge)
        refresh, access = poll_device(device, challenge['expiresAt'], interval, cancelled, emit)
        if cancelled.is_set():
            raise InterruptedError('Sign-in cancelled.')
        # The service holds the same operation lock as logout and game launch.
        preauth.DATA = account_folder(profile)
        preauth._purge_account_preauth()
        credential('write', profile, refresh)
        atomic_json(account_folder(profile) / 'account.json', {'linked': True, 'prepared': False})
        emit({'type': 'linked', 'message': 'Microsoft authorized Xbox sign-in. Preparing online credentials…'})
        prepare_tokens(profile, refresh, access, emit)
    except InterruptedError:
        original_emit({'type': 'cancelled', 'message': 'Sign-in cancelled. Use Sign out to remove an account already authorized.'})
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def stop_prefix(prefix, engine):
    # Scope both server commands to this exact prefix; never global killall.
    prefix = Path(prefix).resolve()
    if not (prefix / 'system.reg').is_file():
        return False
    server = engine_root(engine) / 'bin/wineserver'
    if not server.is_file():
        raise RuntimeError('The selected runtime cannot stop its prefix for a safe credential update.')
    from launcher_wine_paths import wine_prefix
    env = dict(os.environ, WINEPREFIX=str(wine_prefix(prefix)), WINEDEBUG='-all')
    try:
        for flag in ('-k', '-w'):
            result = subprocess.run([str(server), flag], env=env, capture_output=True, timeout=25)
            # Wine returns 1 from -k when no server is running. Always
            # follow with -w; only its successful exit confirms quiescence.
            if result.returncode and not (flag == '-k' and result.returncode == 1):
                raise RuntimeError('The selected Wine prefix did not stop; credentials were not changed.')
    except subprocess.TimeoutExpired:
        raise RuntimeError('The selected Wine prefix did not stop in time; credentials were not changed.') from None
    return True


def clear_registry(prefix, engine):
    if stop_prefix(prefix, engine):
        update_prefix_registry(prefix, machine=[reg_delete(GDK_KEY, 'RefreshToken')], offline_confirmed=True)


def sign_out(identifier):
    accounts.find_account(identifier)
    # Remove stale refresh tokens from every prefix that could have used this
    # global identity. Do not touch game data or Xodus Store credentials.
    for record in accounts.profiles():
        for engine, path in record['prefixes'].items():
            clear_registry(Path(path), engine)
    import launcher_dungeons
    import launcher_uwp
    for path, engine in launcher_uwp.prefixes_with_engines() + launcher_dungeons.prefixes_with_engines():
        clear_registry(path, engine)
    accounts.save(accounts.state())  # Adopt legacy references before changing metadata.
    preauth.DATA = account_folder(identifier)
    preauth._purge_account_preauth()
    credential('delete', identifier)
    atomic_json(account_folder(identifier) / 'account.json', {'linked': False, 'prepared': False})
    accounts.forget(identifier)
    import launcher_auth
    print('Microsoft account removed from the launcher.' if launcher_auth.enabled()
          else 'Xbox account removed from the launcher. Store credentials remain saved.', flush=True)


def add_account(emit):
    import launcher_auth
    if launcher_auth.enabled() and launcher_auth.unified_sign_in_enabled():
        return launcher_auth.add_account(emit)
    identifier = accounts.add()
    try:
        sign_in(identifier, emit)
    finally:
        if not account_status(identifier)['linked']:
            accounts.forget(identifier)
    if account_status(identifier)['linked']:
        # Signing in twice does not create two selectable copies of one XUID.
        identity = accounts.metadata(identifier)['xuid']
        def same_identity(account):
            if not identity or account['id'] == identifier: return False
            previous = account['xuid']
            if previous is None:  # Older account.json omitted XUID; read privately once.
                cached = preauth._load_online_preauth(account_folder(account['id']) / 'winegdk-preauth/device.json')
                previous = cached.get('xbl_xuid') if isinstance(cached, dict) else None
            return previous == identity
        existing = next((a for a in accounts.accounts() if same_identity(a)), None)
        if existing:
            credential('delete', identifier)
            preauth.DATA = account_folder(identifier); preauth._purge_account_preauth()
            atomic_json(account_folder(identifier) / 'account.json', {'linked': False, 'prepared': False})
            accounts.forget(identifier)
            identifier = existing['id']
        accounts.select(identifier)
        emit({'type': 'ready', 'message': 'Xbox account saved and selected globally.'})


def event_uploader(profile, env, session):
    """Send this session's recorded events, or None (with the reason in the log)."""
    import launcher_auth
    import launcher_xbox_events as uploads
    path = env.get('WINEGDK_PREAUTH_DEVICE', '')
    identifier = accounts.resolve(profile)
    if not session.active or not identifier or not path.startswith('Z:'):
        print('Xbox achievements: not sending this launch (no active Xbox event session).', flush=True)
        return None
    local = Path(path[2:].replace('\\', '/'))
    xuid = accounts.metadata(identifier).get('xuid')
    payload = preauth._load_online_preauth(local)
    if not xuid or payload.get('xbl_xuid') != xuid:
        print('Xbox achievements: not sending this launch (the selected Xbox account could not be verified).',
              flush=True)
        return None
    try:
        launcher_auth.event_tickets(identifier)
    except RuntimeError as error:
        print('Xbox achievements: not sending this launch (' + str(error).rstrip('.') + ').', flush=True)
        return None
    uploads.mark_eligible(session.path)
    print('Xbox achievements: on. The game\'s own Xbox events are sent to the selected Xbox account.',
          flush=True)
    def auth():
        # Read the selected Xbox account's profile token fresh for each unlock check.
        current = preauth._load_online_preauth(local)
        return current['xbl_uhs'], current['xbl_token']
    emit = lambda line: print(line, flush=True)
    unlocks = uploads.UnlockWatcher(xuid, auth, account_folder(identifier) / 'achievement-icons', emit=emit) if xuid else None
    return uploads.Uploader(
        session.path, lambda: launcher_auth.event_tickets(identifier),
        expected_xuid=xuid, emit=emit,
        dry_run=os.environ.get('BOM_XBOX_EVENTS_DRY_RUN') == '1',
        unlocks=unlocks).start()


def title_renewal(profile, env):
    """Renew a running Windows-title session's tokens, or None when it isn't one."""
    import launcher_auth
    path = env.get('WINEGDK_PREAUTH_DEVICE', '')
    identifier = accounts.resolve(profile)
    if not identifier or not path.startswith('Z:') or not launcher_auth.windows_title_enabled():
        return None
    local = Path(path[2:].replace('\\', '/'))
    if not launcher_auth.windows_title_session(preauth._load_online_preauth(local)):
        return None
    return launcher_auth.WindowsTitleRenewal(identifier, local,
        emit=lambda message: print(message, flush=True), store_scope=accounts.store_scope(profile)).start()


class TitlePrefetch:
    """The game's Windows-title Xbox tokens, minted in the background while the launch gets ready.

    Minting is a few seconds on the network (the Store engine's xbox-title). Play starts it before verifying the
    installation, and prepare_launch takes the result where it used to ask. The thread isn't a daemon: the engine
    hands back refreshed Store credentials, which are written to the vault even if this launch stops early.
    """

    def __init__(self, identifier, title, store_scope=None):
        self.identifier, self.title, self.store_scope = identifier, title, store_scope
        self._done = threading.Event()
        self._result = self._error = None
        threading.Thread(target=self._mint, name='xbox-title-prefetch').start()

    def _mint(self):
        import launcher_auth
        try:
            self._result = launcher_auth.windows_title_tokens(self.identifier, title=self.title,
                                                              store_scope=self.store_scope)
        except BaseException as error:  # handed to the launch, as the call itself would raise it
            self._error = error
        finally:
            self._done.set()

    def result(self):
        self._done.wait()
        if self._error is not None:
            raise self._error
        return self._result


_prefetched = {}


def prefetch_title(profile, title='minecraft'):
    """Start minting the profile's Windows-title tokens now, when this launch will ask for them.

    prepare_launch takes them for the same account and title; a launch that never gets there leaves them unused."""
    import launcher_auth
    identifier = accounts.resolve(profile)
    if identifier is None or not launcher_auth.windows_title_enabled() or not account_status(identifier)['linked']:
        return None
    scope = accounts.store_scope(profile)
    prefetch = _prefetched[identifier, title, scope] = TitlePrefetch(identifier, title, scope)
    return prefetch


def _apply_title(identifier, title, payload, store_scope=None):
    """Put the game's Windows-title tokens in its sign-in file, or say why this launch keeps the previous sign-in."""
    import launcher_auth
    name = launcher_auth.XBOX_TITLES[title][2]
    current = preauth._load_online_preauth(payload)
    try:
        prefetched = _prefetched.pop((identifier, title, store_scope), None)
        if prefetched is not None:
            tokens = prefetched.result()
        else:
            tokens = launcher_auth.windows_title_tokens(identifier, title=title, store_scope=store_scope)
        windows = launcher_auth.windows_title_preauth(current, tokens)
        if not preauth._store_online_preauth(payload, windows, expected_epoch=current.get('_account_epoch')):
            raise RuntimeError('the credentials changed while they were prepared')
        print('Xbox sign-in: ' + name + ' title.', flush=True)
    except RuntimeError as error:
        # Play on the whole Android-title set this launch, never a mix.
        # Achievement tickets are separately minted for the selected Xbox account.
        print('Xbox sign-in: ' + name + ' tokens unavailable (' + str(error).rstrip('.') +
              '); using the previous sign-in for this launch.', flush=True)


_deferred = {}


def finish_title(profile, title='minecraft'):
    """The Windows-title tokens prepare_launch(defer_title=True) left minting: in the sign-in file before the game
    starts. Nothing to do when none were deferred."""
    pending = _deferred.pop((profile, title), None)
    if pending is not None:
        _apply_title(*pending)


def prepare_launch(profile, prefix, engine, env, title='minecraft', defer_title=False, achievements=False):
    """defer_title: mint the Windows-title tokens in the background and leave them for finish_title, for a launch
    that has other waiting to do before its game starts (a Steam edition starting Steam)."""
    env = dict(env)
    env.pop('WINEGDK_PREAUTH_DEVICE', None)
    identifier = accounts.resolve(profile)
    if identifier is None:
        # A crash can leave the previous session's registry copy behind.
        # Offline must stop that prefix and scrub it before Wine restarts.
        clear_registry(prefix, engine)
        return env, False
    if not account_status(identifier)['linked']:
        raise RuntimeError('The selected Xbox account needs sign-in. Open Accounts to prepare it.')
    verify_delegate()
    refresh = credential('read', identifier)
    if not refresh:
        raise RuntimeError('Xbox credentials are missing. Remove and add the account again in Accounts.')
    prepare_options = {}
    if achievements:
        prepare_options['require_event_tickets'] = True
    refresh, payload = prepare_tokens(identifier, refresh,
        emit=lambda event: print(event.get('message', ''), flush=True),
        **prepare_options)
    import launcher_auth
    if launcher_auth.windows_title_enabled():
        # The game's Xbox tokens vouch for its own Windows title (Minecraft for Windows unless another is named).
        name = launcher_auth.XBOX_TITLES[title][2]
        print('Preparing ' + name + ' Xbox sign-in…', flush=True)
        scope = accounts.store_scope(profile)
        if defer_title:
            if (identifier, title, scope) not in _prefetched:
                _prefetched[identifier, title, scope] = TitlePrefetch(identifier, title, scope)
            _deferred[profile, title] = (identifier, title, payload, scope)
        else:
            _apply_title(identifier, title, payload, scope)
    if not stop_prefix(prefix, engine):
        raise RuntimeError('Prepare the selected runtime before launching with Xbox sign-in.')
    changes = [reg_sz(GDK_KEY, 'RefreshToken', refresh),
        reg_dword(r'Software\Microsoft\Windows\CurrentVersion\Internet Settings\WinHttp', 'DefaultSecureProtocols', 2560),
        reg_dword(r'Software\Microsoft\SchannelTLS\Protocols\TLS 1.3\Client', 'DisabledByDefault', 1)]
    update_prefix_registry(prefix, machine=changes, offline_confirmed=True)
    env['WINEGDK_PREAUTH_DEVICE'] = 'Z:' + str(payload).replace('/', '\\')
    return env, True
