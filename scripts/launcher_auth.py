"""Blockintosh Microsoft account broker; never falls back to Xodus auth.

The forked Store engine sees only an in-memory Store snapshot on private pipes.
Only BlockintoshAuth touches the new Keychain service. Legacy credentials are
left in place until an account is deliberately reauthorized in this mode.
"""
import base64
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import uuid

from launcher_profiles import ROOT, DATA, atomic_json
from launcher_paths import PACKAGED_UNIFIED_AUTH

LIMIT = 1048576
STORE_KEYS = {'dev_license', 'device-tokens', 'user-tokens', 'user-DA'}
REDIRECT = 'https://login.live.com/oauth20_desktop.srf'
DEVICE_KEYS = ('dev_license', 'device-tokens')
# Store refusals the engine reports on stderr, shown as what the player can do.
# The launcher's alert recognises DEVICE_GROUP_FULL's words and offers the page as a button (FailureAdvice.swift).
DEVICE_GROUP_MARKER = 'Device group is full'
DEVICE_GROUP_FULL = ('Too many devices are linked to this Microsoft account, so Microsoft will not license the game '
                     'to this Mac. Remove a device you no longer use at https://account.microsoft.com/devices/content, '
                     'then try again.')
NOT_ENTITLED_MARKER = 'not entitled to this content'
# The same refusal for a download, where there is no Play to press again
NOT_ENTITLED_DOWNLOAD = ('This Microsoft account doesn’t own Minecraft for Windows, so it can’t be downloaded.\n\n'
                         'If you bought it with a different account, sign in again with that one. Otherwise, buy '
                         'Minecraft: Java & Bedrock Edition for PC at minecraft.net, then try again. Minecraft bought '
                         'for a phone, tablet or console doesn’t include the Windows version.')
STORE_FAILURES = (
    (DEVICE_GROUP_MARKER, DEVICE_GROUP_FULL),
    (NOT_ENTITLED_MARKER, 'Microsoft found no Minecraft for Windows license this account can use here. '
     'Check that this account owns Minecraft for Windows, then press Play again.'),
)
# Anything shaped like a token, ticket or key never reaches a log.
_SECRET = re.compile(r'(?:XBL3\.0 x=|Bearer )[^\s"]+'
                     r'|(?<![A-Za-z0-9_])(?:t|access_token|refresh_token|code|token)=[^\s;"&]{16,}'
                     r'|eyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)*'
                     r'|[A-Za-z0-9+=_.-]{80,}')


def redact(line):
    return _SECRET.sub('[redacted]', line)


def store_failure(lines):
    text = '\n'.join(lines)
    return next((message for marker, message in STORE_FAILURES if marker in text), None)


def enabled():
    return PACKAGED_UNIFIED_AUTH or os.environ.get('BOM_UNIFIED_AUTH') == '1'


def unified_sign_in_enabled(environ=None):
    if not enabled():
        return False
    mode = (os.environ if environ is None else environ).get('BOM_SIGN_IN_MODE', 'unified')
    if mode not in ('unified', 'separate'):
        raise RuntimeError('Invalid Microsoft sign-in mode.')
    return mode == 'unified'


def core_path():
    return ROOT / 'artifacts/unified-auth/blockintosh-core'


def engine_path():
    return ROOT / 'artifacts/unified-auth/blockintosh-engine'


def helper_path():
    return ROOT / 'artifacts/unified-auth/BlockintoshAuth'


def account_key(scope):
    from launcher_accounts import valid_id
    return valid_id(scope) + '@' + hashlib.sha256(str(DATA).encode()).hexdigest()[:16]


def device_key():
    return 'device@' + hashlib.sha256(str(DATA).encode()).hexdigest()[:16]


def vault(action, scope, value=None, *, device=False):
    request = {'action': action, 'account': device_key() if device else account_key(scope)}
    if value is not None:
        request['value'] = value
    raw = json.dumps(request).encode()
    if len(raw) > LIMIT:
        raise RuntimeError('Account credentials exceed the storage limit.')
    try:
        result = subprocess.run([str(helper_path())], input=raw, capture_output=True, timeout=90)
        if result.returncode or len(result.stdout) > LIMIT:
            raise ValueError
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise ValueError
        return payload
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise RuntimeError('Blockintosh could not access its account vault. Check Keychain access and try again.') from None


def valid_store(value, complete=False):
    if not isinstance(value, dict) or not set(value).issubset(STORE_KEYS):
        return False
    if complete and set(value) != STORE_KEYS:
        return False
    for text in value.values():
        if not isinstance(text, str) or len(text.encode()) > 262144:
            return False
        try:
            if not isinstance(json.loads(text), dict): return False
        except (ValueError, TypeError):
            return False
    return len(json.dumps(value).encode()) <= LIMIT


def checked_vault(value, *, require_store=False, require_xbox=False):
    if not isinstance(value, dict) or value.get('version') != 1:
        raise RuntimeError('Saved Microsoft credentials could not be read. Sign in again in Accounts.')
    store = value.get('store')
    refresh = value.get('xboxRefresh')
    xuid = value.get('xuid')
    valid_xbox = isinstance(refresh, str) and 0 < len(refresh) < 32768 and '\0' not in refresh
    if (store is not None and not valid_store(store, complete=True)
            or refresh is not None and not valid_xbox
            or xuid is not None and (not isinstance(xuid, str) or not re.fullmatch(r'[0-9]{1,20}', xuid))
            or store is None and refresh is None
            or require_store and store is None
            or require_xbox and not valid_xbox):
        raise RuntimeError('Saved Microsoft credentials could not be read. Sign in again in Accounts.')
    return value


def stored_vault(scope):
    value = vault('read', scope).get('value')
    return checked_vault(value) if value is not None else {'version': 1}


def save_store(scope, store):
    if not valid_store(store, complete=True):
        raise RuntimeError('Microsoft Store sign-in did not return valid credentials.')
    value = stored_vault(scope)
    value['store'] = store
    vault('write', scope, checked_vault(value, require_store=True))


def save_xbox(scope, refresh, xuid):
    value = stored_vault(scope)
    value['xboxRefresh'] = refresh
    if isinstance(xuid, str) and re.fullmatch(r'[0-9]{1,20}', xuid):
        value['xuid'] = xuid
    else:
        value.pop('xuid', None)
    vault('write', scope, checked_vault(value, require_xbox=True))


def capabilities(engine=None):
    try:
        result = subprocess.run([str(engine or engine_path()), 'capabilities'], capture_output=True, timeout=15)
        value = json.loads(result.stdout) if result.returncode == 0 and len(result.stdout) < 4096 else {}
        if (value.get('protocol') != 1 or value.get('credentialTransport') != 'private-snapshot-v1'
                or value.get('sharedSession') is not True): raise ValueError
        return value
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        raise RuntimeError('The unified Microsoft engine is missing or incompatible. Build the experimental core first.') from None


def stop(process):
    if process.poll() is None:
        process.terminate()
        try: process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


class GameExited(RuntimeError):
    """The game a run started exited with a status of its own (its handoff ran): not a Store failure."""
    def __init__(self, code):
        super().__init__('The game exited with status ' + str(code) + '.')
        self.code = code


def run_engine(arguments, store, *, link_fd=None, capture=False, timeout=None, engine=None, environment=None):
    """Run the internal fork with bounded private input and output snapshots."""
    if not valid_store(store):
        raise RuntimeError('Invalid Store credential snapshot.')
    input_r, input_w = os.pipe()
    output_r, output_w = os.pipe()
    raw = json.dumps(store).encode()
    env = dict(os.environ, **(environment or {}), BLOCKINTOSH_STORE_INPUT_FD=str(input_r),
               BLOCKINTOSH_STORE_OUTPUT_FD=str(output_w))
    # These variables belong to the old credential owner, not this fork.
    env.pop('BOM_XODUS_PROFILE', None)
    env.pop('XODUS_LOG', None)
    descriptors = (input_r, output_w) + (() if link_fd is None else (link_fd,))
    try:
        process = subprocess.Popen([str(engine or engine_path()), *arguments], env=env, pass_fds=descriptors,
                                   stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE)
    except OSError:
        os.close(input_w); os.close(output_r)
        raise RuntimeError('The unified Microsoft engine could not start.') from None
    finally:
        os.close(input_r); os.close(output_w)
    output = {}; errors = []
    def feed():
        try:
            with os.fdopen(input_w, 'wb') as stream: stream.write(raw)
        except OSError: errors.append(True)
    def receive():
        try:
            with os.fdopen(output_r, 'rb') as stream: output['store'] = stream.read(LIMIT + 1)
        except OSError: errors.append(True)
    def read_stdout():
        try:
            with process.stdout: output['stdout'] = process.stdout.read(65537)
        except OSError: errors.append(True)
    tail = collections.deque(maxlen=200)
    def read_stderr():
        # Sign-in (capture) stays quiet; a game run keeps its output in the
        # launch log, as the old Store engine did, with secrets redacted.
        try:
            with process.stderr:
                for raw_line in process.stderr:
                    line = redact(raw_line[:8192].decode('utf-8', 'replace').rstrip('\n'))
                    tail.append(line)
                    if not capture:
                        print(line, file=sys.stderr, flush=True)
        except (OSError, ValueError): pass
    threads = [threading.Thread(target=feed, daemon=True), threading.Thread(target=receive, daemon=True)]
    if capture: threads.append(threading.Thread(target=read_stdout, daemon=True))
    # Wine processes the game leaves running (wineserver) can hold stderr open
    # after the engine exits, so this reader never decides the outcome.
    diagnostics = threading.Thread(target=read_stderr, daemon=True)
    for thread in (*threads, diagnostics): thread.start()
    try:
        result = process.wait(timeout=timeout)
        for thread in threads: thread.join(timeout=5)
        diagnostics.join(timeout=1)
        if any(t.is_alive() for t in threads) or errors:
            raise RuntimeError('The private credential exchange did not finish.')
        snapshot = output.get('store', b'')
        stdout = output.get('stdout', b'')
        if len(snapshot) > LIMIT or len(stdout) > 65536:
            raise RuntimeError('The engine returned an oversized response.')
        # On a failed operation do not decode/publish arbitrary output or secrets.
        if result and arguments[:1] == ['run'] and any(line.startswith('BOM_XODUS_HANDOFF_EXIT') for line in tail):
            raise GameExited(result)
        if result:
            raise RuntimeError(store_failure(tail) or
                               'The Microsoft Store operation could not complete. Retry unified sign-in if needed.')
        try: updated = json.loads(snapshot)
        except (ValueError, TypeError): raise RuntimeError('The engine did not return a valid credential snapshot.') from None
        if not valid_store(updated): raise RuntimeError('The engine returned invalid Store credentials.')
        return updated, stdout
    except subprocess.TimeoutExpired:
        raise RuntimeError('Microsoft sign-in timed out. Start again when ready.') from None
    finally:
        stop(process)
        for thread in threads: thread.join(timeout=1)


def pkce_pair():
    def encoded(value): return base64.urlsafe_b64encode(value).rstrip(b'=').decode()
    verifier = encoded(os.urandom(48))
    return verifier, encoded(hashlib.sha256(verifier.encode()).digest()), encoded(os.urandom(32))


def device_seed(replace=None):
    """Reuse a Store device this data folder already registered.

    Each new device takes one of the account's limited Store device slots, so
    a re-sign-in keeps the account's own device; otherwise every account
    uses this Mac's device (its own Keychain item, kept when accounts are
    removed), as one Windows PC is one device for all of its users. Only
    device credentials are copied, never a user's tokens.
    """
    import launcher_accounts as accounts
    def usable(store):
        seed = {key: store[key] for key in DEVICE_KEYS if isinstance(store, dict) and key in store}
        return seed if set(seed) == set(DEVICE_KEYS) and valid_store(seed) else None
    entries = accounts.state()['accounts']
    candidates = [a for a in entries if replace is not None and a['id'] == replace]
    sources = [lambda a=a: checked_vault(vault('read', a['storeScope']).get('value'))['store'] for a in candidates]
    sources.append(lambda: (vault('read', None, device=True).get('value') or {}).get('store'))
    sources += [lambda a=a: checked_vault(vault('read', a['storeScope']).get('value'))['store']
                for a in entries if a not in candidates and a.get('authProvider') == 'blockintosh-v1']
    for source in sources:
        try:
            seed = usable(source())
        except (RuntimeError, KeyError, TypeError, AttributeError):
            continue
        if seed:
            return seed
    return {}


def save_device(store):
    """Keep this Mac's Store device for later sign-ins; never fails a sign-in."""
    seed = {key: store[key] for key in DEVICE_KEYS if isinstance(store, dict) and key in store}
    if set(seed) != set(DEVICE_KEYS) or not valid_store(seed):
        return False
    try:
        vault('write', None, {'version': 1, 'store': seed}, device=True)
        return True
    except RuntimeError:
        return False


def sign_in_store(seed=None):
    verifier, challenge, state = pkce_pair()
    read_fd, write_fd = os.pipe()
    result = {}; errors = []
    def receive():
        try:
            with os.fdopen(read_fd, 'rb') as stream: result['raw'] = stream.read(65537)
        except OSError: errors.append(True)
    reader = threading.Thread(target=receive, daemon=True)
    reader.start()
    try:
        store, _ = run_engine(['login', '--xbox-link-fd', str(write_fd), '--xbox-code-challenge', challenge,
                               '--xbox-state', state], seed or {}, link_fd=write_fd, capture=True, timeout=900)
    finally:
        os.close(write_fd)
        reader.join(timeout=5)
    if errors or reader.is_alive(): raise RuntimeError('The Xbox sign-in handoff did not finish.')
    try:
        raw = result.get('raw', b'')
        if len(raw) > 65536: raise ValueError
        link = json.loads(raw)
        if (link.get('status') != 'code' or link.get('state') != state
                or not isinstance(link.get('code'), str) or not 0 < len(link['code']) <= 4096
                or '\0' in link['code']): raise ValueError
    except (ValueError, AttributeError, TypeError):
        raise RuntimeError('Microsoft could not finish the combined Store and Xbox sign-in. Try again in the Microsoft window.') from None
    if not valid_store(store, complete=True): raise RuntimeError('Microsoft Store sign-in did not complete.')
    return store, link['code'], verifier, link.get('interactive') is True


def sign_in_store_only(scope, emit=lambda _event: None):
    """Sign the selected profile into the Store without authorizing Xbox."""
    capabilities()
    emit({'type': 'progress', 'message': 'Opening Microsoft Store sign-in…'})
    store, _ = run_engine(['login'], device_seed(), capture=True, timeout=900)
    if not valid_store(store, complete=True):
        raise RuntimeError('Microsoft Store sign-in did not complete.')
    save_store(scope, store)
    save_device(store)
    emit({'type': 'ready', 'message': 'Microsoft Store account saved independently of Xbox.'})


def store_identity(store):
    store, raw = run_engine(['xbox-identity'], store, capture=True, timeout=90)
    try:
        value = json.loads(raw)
        xuid = value.get('xuid')
        if not isinstance(xuid, str) or not re.fullmatch(r'[0-9]{1,20}', xuid): raise ValueError
    except (ValueError, AttributeError, TypeError):
        raise RuntimeError('The Store account identity could not be verified. No combined account was saved.') from None
    return store, xuid


def publish_account(identifier, xuid, replace=None):
    """Publish the new verified scope and redirect existing bindings atomically."""
    import launcher_accounts as accounts
    value = accounts.state()
    existing = next((a for a in accounts.accounts() if a.get('xuid') == xuid), None)
    if existing is None and replace is not None and accounts.metadata(replace).get('xuid') is None:
        # An entry saved before 0.7.0 whose Xbox record never stored a XUID:
        # the player chose to sign this entry in again, so it takes its place.
        existing = next((a for a in value['accounts'] if a['id'] == replace), None)
    if existing:
        old = existing['id']; old_scope = existing['storeScope']
        value['accounts'] = [a for a in value['accounts'] if a['id'] != old]
        value['profiles'] = {p: identifier if a == old else a for p, a in value['profiles'].items()}
        value['storeProfiles'] = {p: identifier if s == old_scope else s for p, s in value.get('storeProfiles', {}).items()}
        if value.get('storeGlobal') == old_scope: value['storeGlobal'] = identifier
        value.setdefault('removed', []).append(old)
    value['accounts'].append({'id': identifier, 'storeScope': identifier, 'authProvider': 'blockintosh-v1'})
    value['selected'] = identifier
    value['storeGlobal'] = identifier
    accounts.save(value)
    return existing


def transaction_folder():
    folder = DATA / 'auth-transactions'
    if folder.is_symlink(): raise RuntimeError('Account transactions must be stored locally.')
    return folder


def published(identifier):
    import launcher_accounts as accounts
    value = accounts.state()
    return any(identifier in (a['id'], a['storeScope']) for a in value['accounts'])


def discard_cache(identifier):
    import launcher_xbox as xbox
    folder = xbox.account_folder(identifier)
    if folder.exists() and not folder.is_symlink(): shutil.rmtree(folder)


def recover_pending():
    """Called under the service operation lock, never by metadata polling."""
    folder = transaction_folder()
    for marker in sorted(folder.glob('*.json')):
        try:
            value = json.loads(marker.read_text()) if not marker.is_symlink() else None
            identifier = str(uuid.UUID(marker.stem))
            if identifier != marker.stem or value != {'version': 1, 'id': identifier}: raise ValueError
        except (OSError, ValueError, TypeError, AttributeError):
            raise RuntimeError('A pending account transaction needs review before signing in again.') from None
        if not published(identifier):
            vault('delete', identifier)
            discard_cache(identifier)
        marker.unlink()


def add_account(emit, *, replace=None):
    """Authorize both clients and publish only after a verified identity match."""
    import launcher_accounts as accounts
    import launcher_xbox as xbox
    capabilities()
    recover_pending()
    identifier = str(uuid.uuid4())
    marker = transaction_folder() / (identifier + '.json')
    atomic_json(marker, {'version': 1, 'id': identifier})
    committed = False
    vault_written = False
    try:
        emit({'type': 'progress', 'message': 'Opening Microsoft sign-in for Store and Xbox…'})
        store, code, verifier, interactive = sign_in_store(device_seed(replace))
        emit({'type': 'progress', 'message': 'Verifying the Microsoft Store account…'})
        store, store_xuid = store_identity(store)
        saved_xuid = accounts.metadata(replace).get('xuid') if replace is not None else None
        if saved_xuid is not None and saved_xuid != store_xuid:
            raise RuntimeError('Use the Microsoft account already saved in this account entry.')
        response = xbox.post_form(xbox.TOKEN, {'client_id': xbox.CLIENT, 'scope': xbox.SCOPE,
                    'grant_type': 'authorization_code', 'code': code, 'redirect_uri': REDIRECT, 'code_verifier': verifier})
        refresh, access = xbox.token_response(response)
        # No reusable credential is persisted during preparation. Cache/metadata
        # live in an unpublished UUID and are removed on failure or cancellation.
        def preparing(event):
            if event.get('type') != 'ready': emit(event)
        xbox.prepare_tokens(identifier, refresh, access, preparing)
        metadata = accounts.metadata(identifier)
        if metadata.get('xuid') != store_xuid or not metadata.get('prepared'):
            raise RuntimeError('Store and Xbox identities could not be verified as the same account. No combined account was saved.')
        value = checked_vault({'version': 1, 'store': store, 'xboxRefresh': refresh, 'xuid': store_xuid})
        vault_written = True
        vault('write', identifier, value)
        existing = publish_account(identifier, store_xuid, replace)
        committed = True
        save_device(store)
        # Legacy entries are intentionally retained for rollback; the new path
        # never reads them. Broker-owned replaced entries can be deleted safely.
        if existing and existing.get('authProvider') == 'blockintosh-v1':
            try: vault('delete', existing['storeScope'])
            except RuntimeError:
                emit({'type': 'progress', 'message': 'The new account is ready. Previous account vault cleanup needs a retry.'})
        if existing:
            # Account/profile references already point at the verified new scope.
            # Remove obsolete online caches without reading legacy Keychain items.
            xbox.preauth.DATA = xbox.account_folder(existing['id'])
            xbox.preauth._purge_account_preauth()
            atomic_json(xbox.account_folder(existing['id']) / 'account.json', {'linked': False, 'prepared': False})
        emit({'type': 'ready', 'message': 'Microsoft account saved for Store and Xbox.', 'interactive': interactive})
        return identifier
    finally:
        if vault_written and not committed:
            # A signal can arrive after atomic registry publication but before
            # publish_account returns. Never roll back a now-referenced vault.
            committed = published(identifier)
        if not committed:
            try:
                if vault_written: vault('delete', identifier)
            finally:
                discard_cache(identifier)
        marker.unlink(missing_ok=True)


# Minecraft for Windows (MicrosoftGame.Config: MSAAppId 0000000040159362,
# TitleId 35760C07). The game sends its Xbox Live events under this title, so
# its tokens should vouch for this title too, not the Android client.
WINDOWS_TITLE_ID = 896928775
WINDOWS_CLIENT_ID = '0000000040159362'
WINDOWS_TITLE_RELYING_PARTIES = {
    'xbl': 'http://xboxlive.com',
    'sisu': 'https://b980a380.minecraft.playfabapi.com/',
    'mp': 'https://multiplayer.minecraft.net/',
    'realms': 'https://pocket.realms.minecraft.net/',
    'lic': 'http://licensing.xboxlive.com',
}


# The Microsoft games whose own Xbox title the launcher signs in as: (MSA app ID, title ID, name). Minecraft for
# Windows is the default. Minecraft Dungeons II's Xbox PC build (MicrosoftGame.config TitleId 6B9DE498) needs its own:
# Minecraft's services refuse its PlayFab login with tokens minted for another title (error 0064).
XBOX_TITLES = {
    'minecraft': (WINDOWS_CLIENT_ID, WINDOWS_TITLE_ID, 'Minecraft for Windows'),
    'dungeons2': ('00000000497C1B94', 0x6B9DE498, 'Minecraft Dungeons II'),
}


# The relying parties each title's pre-auth file carries, by WineGDK slot (sisu, mp, realms, lic). Dungeons II has
# no multiplayer.minecraft.net; its mp slot carries Minecraft's services, which its login there needs
# (WINEGDK_MINECRAFT_SERVICES_RP, patches/gdk/0012).
MINECRAFT_SERVICES_RP = 'rp://api.minecraftservices.com/'
TITLE_RELYING_PARTIES = {
    'minecraft': WINDOWS_TITLE_RELYING_PARTIES,
    'dungeons2': {**WINDOWS_TITLE_RELYING_PARTIES, 'mp': MINECRAFT_SERVICES_RP},
}


# Xbox's default relying party for PlayFab (title.mgt.xboxlive.com's default endpoints), which Minecraft Legends' own
# PlayFab title logs in with; Minecraft has its own (WINDOWS_TITLE_RELYING_PARTIES['sisu'])
PLAYFAB_RP = 'http://playfab.xboxlive.com/'


def register_title(key, client_id, title_id, name, relying_parties=None):
    """Another GDK game's own Xbox app and title, read from its MicrosoftGame.config (Minecraft Legends), for this
    process: its sign-in and renewal then vouch for that title. Minecraft's relying parties unless others are named."""
    if (not isinstance(client_id, str) or len(client_id) != 16 or not all(c in '0123456789abcdefABCDEF' for c in client_id)
            or not isinstance(title_id, int) or not 0 < title_id <= 0xFFFFFFFF):
        raise RuntimeError(name + ' names no valid Xbox app and title in its MicrosoftGame.config.')
    XBOX_TITLES[key] = (client_id.upper(), title_id, name)
    TITLE_RELYING_PARTIES[key] = dict(relying_parties or WINDOWS_TITLE_RELYING_PARTIES)
    return key


def xbox_title_for(title_id):
    """The XBOX_TITLES key for a title ID (Minecraft for Windows when it isn't one of them)."""
    return next((key for key, value in XBOX_TITLES.items() if value[1] == title_id), 'minecraft')


def windows_title_enabled(environ=None):
    """On with unified sign-in (0.7.0); BOM_XBOX_TITLE=android keeps the old title."""
    return enabled() and (os.environ if environ is None else environ).get('BOM_XBOX_TITLE') != 'android'


def windows_title_session(payload):
    return isinstance(payload, dict) and payload.get('xbox_title') == 'windows-' + str(WINDOWS_TITLE_ID)


class WindowsTitleRenewal:
    """Keep a running game's Windows-title tokens fresh in its pre-auth file.

    Multiplayer tokens last about four hours. The runtime (GDK patch 0007)
    rereads the file when a cached token runs out instead of minting an
    Android-title one, so the launcher renews it every half hour. A failed
    renewal leaves the current tokens in place and is reported once.
    """
    INTERVAL = 1800

    def __init__(self, identifier, path, emit=print, renew=None, store_scope=None):
        self.identifier, self.path, self.emit = identifier, Path(path), emit
        self.store_scope = store_scope
        self._renew = renew or self.renew_once
        self._stop = threading.Event()
        self._thread = None
        self._reported = False

    def renew_once(self):
        import xbox_preauth as preauth
        current = preauth._load_online_preauth(self.path)
        if not windows_title_session(current):
            return False
        title = xbox_title_for(current.get('xbox_title_id', WINDOWS_TITLE_ID))
        updated = windows_title_preauth(current, windows_title_tokens(
            self.identifier, title=title, store_scope=self.store_scope))
        return preauth._store_online_preauth(self.path, updated, expected_epoch=current.get('_account_epoch'))

    def _run(self):
        while not self._stop.wait(self.INTERVAL):
            try:
                if not self._renew() and not self._reported:
                    self._reported = True
                    self.emit('Minecraft for Windows Xbox tokens could not be renewed; the game keeps its current ones.')
            except Exception:
                if not self._reported:
                    self._reported = True
                    self.emit('Minecraft for Windows Xbox tokens could not be renewed; the game keeps its current ones.')

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name='xbox-title-renewal', daemon=True)
            self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


def windows_title_tokens(identifier, relying_parties=None, title='minecraft', store_scope=None):
    """Mint Windows-title Xbox tokens from the selected profile's Store sign-in.

    The engine asks the Live token broker for the Store device and a silent
    user ticket for Minecraft for Windows, authorizes with SISU as a Win32
    device and mints one XSTS token per relying party. Refreshed Store
    credentials go back to the vault. The result holds secrets; never log it.
    """
    import launcher_accounts as accounts
    scope = store_scope or accounts.find_account(identifier)['storeScope']
    account = checked_vault(vault('read', scope).get('value'), require_store=True)
    arguments = ['xbox-title'] + [part for rp in (relying_parties or TITLE_RELYING_PARTIES[title].values())
                                  for part in ('--relying-party', rp)]
    client_id, title_id, name = XBOX_TITLES[title]
    # another game's own app and title (native/BlockintoshCore/xbox_title.rs); none for Minecraft, as before
    environment = {} if title == 'minecraft' else {'BLOCKINTOSH_XBOX_TITLE': client_id + ':' + str(title_id)}
    store, raw = run_engine(arguments, account['store'], capture=True, timeout=180, environment=environment)
    account['store'] = store
    vault('write', scope, checked_vault(account, require_store=True))
    try:
        result = json.loads(raw)
        if (result.get('protocol') != 1 or result.get('titleId') != title_id
                or str(result.get('clientId')).upper() != client_id.upper() or result.get('deviceType') != 'Win32'):
            raise ValueError
        if result['secretTitleToken']['DisplayClaims']['xti']['tid'] != str(title_id):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise RuntimeError('Xbox Live did not issue ' + name + ' sign-in tokens.') from None
    return result


STORE_PRODUCT = re.compile(r'[A-Z0-9]{12}')


def license_token(identifier, parent, products, custom='', store_scope=None):
    """A Microsoft Store licence token for a running game (XStoreQueryLicenseTokenAsync): which of products the
    account is entitled to, tied to the game's custom string. The engine asks licensing.mp.microsoft.com with the
    account's Store sign-in; Microsoft decides what it lists. The result is a credential; never log it."""
    import launcher_accounts as accounts
    products = [str(product).upper() for product in products]
    parent = str(parent).upper()
    if (not STORE_PRODUCT.fullmatch(parent) or not 1 <= len(products) <= 32
            or not all(STORE_PRODUCT.fullmatch(product) for product in products)
            or not isinstance(custom, str) or len(custom.encode()) > 1024):
        raise RuntimeError('The game asked for a licence token Blockintosh cannot request.')
    scope = store_scope or accounts.find_account(identifier)['storeScope']
    account = checked_vault(vault('read', scope).get('value'), require_store=True)
    arguments = ['license-token', '--parent', parent, '--custom', custom]
    for product in products:
        arguments += ['--product', product]
    store, raw = run_engine(arguments, account['store'], capture=True, timeout=60)
    account['store'] = store
    vault('write', scope, checked_vault(account, require_store=True))
    try:
        result = json.loads(raw)
        value = result['licenseToken']
        if result.get('protocol') != 1 or not isinstance(value, str) or not value or len(value) > 65536:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise RuntimeError('Microsoft did not issue a licence token.') from None
    return value


def event_tickets(identifier):
    """Return event tickets minted for this Xbox account, independent of Store sign-in."""
    import launcher_accounts as accounts
    import launcher_xbox as xbox
    import xbox_preauth as preauth
    xuid = accounts.metadata(identifier).get('xuid')
    if not xuid:
        raise RuntimeError('The selected Xbox account has no verified XUID.')
    device_file = xbox.account_folder(identifier) / 'winegdk-preauth' / 'device.json'
    payload = preauth._load_online_preauth(device_file)
    cache = device_file.parent
    epoch = preauth._account_cache_epoch(cache)
    if (payload.get('xbl_xuid') != xuid
            or not preauth._cached_account_matches(payload, epoch)):
        raise RuntimeError('Xbox event tickets do not match the selected Xbox account. Sign in again.')
    valid = preauth._validated_event_ticket_fields(
        payload, min_ttl=300, expected_xuid=xuid)
    if not valid:
        raise RuntimeError('Xbox Live has not issued event tickets for this Xbox account yet. Try again.')
    tickets = {}
    for name in ('device', 'user'):
        stamp = preauth._parse_xbox_expiry(valid[f'event_{name}_expiry'])
        if stamp.tzinfo is None:
            import datetime
            stamp = stamp.replace(tzinfo=datetime.timezone.utc)
        tickets[name] = (
            valid[f'event_{name}_uhs'],
            valid[f'event_{name}_token'],
            stamp.timestamp(),
        )
    return tickets


def _token_fields(token):
    if not isinstance(token, dict) or not isinstance(token.get('Token'), str) or not token['Token']:
        raise RuntimeError('Xbox Live refused a Minecraft for Windows token. Try Play again.')
    claims = ((token.get('DisplayClaims') or {}).get('xui') or [{}])[0]
    return token['Token'], token.get('NotAfter', ''), claims


def windows_title_preauth(payload, result):
    """Replace a WineGDK pre-auth payload's Android-title Xbox fields.

    Keeps the Microsoft account fields; swaps the device key, device, user and
    every service token for the Windows-title ones, bound to the key the
    runtime will sign with. Refuses rather than mixing two Xbox users.
    """
    import xbox_preauth as preauth
    key = result['secretProofKey']
    d = base64.b64decode(key['d'], validate=True)
    point = base64.b64decode(key['publicSec1'], validate=True)
    if len(d) != 32 or len(point) != 65 or point[0] != 4 or key.get('curve') != 'P-256':
        raise RuntimeError('The Minecraft for Windows device key is invalid.')
    device_id = result.get('deviceId')
    if not isinstance(device_id, str) or not re.fullmatch(r'\{[0-9A-F-]{36}\}', device_id):
        raise RuntimeError('The Minecraft for Windows device id is invalid.')
    xsts = result['secretXsts']
    relying_parties = TITLE_RELYING_PARTIES[xbox_title_for(result.get('titleId', WINDOWS_TITLE_ID))]
    updated = dict(payload)
    token, expiry, claims = _token_fields(xsts[WINDOWS_TITLE_RELYING_PARTIES['xbl']])
    if not payload.get('xbl_xuid') or claims.get('xid') != payload.get('xbl_xuid'):
        raise RuntimeError('Minecraft for Windows signed in a different Xbox account. No tokens were changed.')
    updated.update({
        'device_id': device_id,
        'ecc_private_blob_b64': base64.b64encode(
            (0x32534345).to_bytes(4, 'little') + (32).to_bytes(4, 'little') + point[1:33] + point[33:] + d).decode(),
        'xbl_token': token, 'xbl_token_expiry': expiry, 'xbl_uhs': claims.get('uhs'),
        'xbl_gamertag': claims.get('gtg', payload.get('xbl_gamertag')),
        'xbl_age_group': claims.get('agg', payload.get('xbl_age_group')),
        # The title-bound token serves the achievements service too, now that
        # its title matches the game's Windows achievement set.
        'achievements_token': token, 'achievements_uhs': claims.get('uhs'), 'achievements_expiry': expiry,
        # The marker WineGDK patch 0007 reads: launcher-managed tokens, never Android-title ones minted in Wine. It
        # stays Minecraft's for every title (the runtime compares it exactly); xbox_title_id says which title it is.
        'xbox_title': 'windows-' + str(WINDOWS_TITLE_ID),
        'xbox_title_id': result.get('titleId', WINDOWS_TITLE_ID),
    })
    updated.update(preauth._xbl_gamertag_claims(claims))
    present, privileges = preauth._xbl_privilege_claim(claims)
    if present:
        updated['xbl_privileges'] = privileges
    for name in ('device', 'user'):
        value, when, _ = _token_fields(result['secret' + name.capitalize() + 'Token'])
        updated[name + '_token'], updated[name + '_token_expiry'] = value, when
    for prefix in ('sisu', 'mp', 'realms', 'lic'):
        rp = relying_parties[prefix]
        value, when, service = _token_fields(xsts[rp])
        updated.update({prefix + '_rp': rp, prefix + '_token': value, prefix + '_uhs': service.get('uhs'),
                        prefix + '_expiry': when})
    return updated


def xbox_credential(action, identifier, value=None):
    import launcher_accounts as accounts
    legacy_scope = accounts.find_account(identifier)['storeScope']
    if action == 'delete':
        vault('xbox-delete', identifier)
        if legacy_scope != identifier:
            vault('xbox-delete', legacy_scope)
        return None
    account = stored_vault(identifier)
    if not account.get('xboxRefresh') and legacy_scope != identifier:
        account = stored_vault(legacy_scope)
    if action == 'read': return account.get('xboxRefresh')
    if action == 'write':
        save_xbox(identifier, value, accounts.metadata(identifier).get('xuid'))
        return None
    raise RuntimeError('Invalid account credential operation.')


def core_main():
    arguments = sys.argv[1:]
    try:
        if not arguments: raise RuntimeError('Choose a Store operation.')
        capabilities()
        if arguments[0] == 'capabilities':
            print(json.dumps(capabilities()))
            return 0
        if arguments[0] == 'verify-install':
            return subprocess.run([str(engine_path()), *arguments]).returncode
        if arguments[0] not in ('streaming', 'download', 'run', 'extract', 'license'):
            raise RuntimeError('Use unified Microsoft sign-in in Accounts before running Store operations.')
        scope = os.environ.get('BOM_AUTH_SCOPE')
        account = checked_vault(vault('read', scope).get('value'), require_store=True)
        updated, _ = run_engine(arguments, account['store'])
        save_store(scope, updated)
        save_device(updated)
        return 0
    except GameExited as exited:
        return exited.code
    except (RuntimeError, KeyboardInterrupt) as error:
        print(str(error) if isinstance(error, RuntimeError) else 'Microsoft operation cancelled.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(core_main())
