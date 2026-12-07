"""Java Edition sign-in: a Microsoft account's Minecraft: Java Edition profile and the token a launch uses.

Mojang's services accept tokens only from launchers it registered, and refuse the Minecraft for Windows and Android
clients Bedrock signs in with (docs/java-edition.md). Java sign-in therefore uses the official Minecraft Launcher's
Microsoft client, as the Modrinth App and other launchers do, through Microsoft's device code (the player enters a
code at microsoft.com/link, as for Xbox sign-in):

  login.live.com device code -> Microsoft refresh and access tokens (client 00000000402b5328)
  user.auth.xboxlive.com     -> Xbox user token
  xsts.auth.xboxlive.com     -> XSTS for rp://api.minecraftservices.com/ (and http://xboxlive.com, for the XUID)
  api.minecraftservices.com  -> /authentication/login_with_xbox, /entitlements/mcstore, /minecraft/profile

Only the Microsoft refresh token is kept, in the Keychain (BedrockCredentials, service "Blockintosh Java Edition");
a launch mints the Minecraft token again, in memory. DATA/java/accounts.json holds what the launcher shows: the
Java profile's name and UUID, the gamertag and XUID, and the Bedrock account with the same XUID, if any.

A local profile (kind "local" in accounts.json) is the way in without any sign-in: a username of the player's own
and a skin PNG of their own. Its UUID is Minecraft's offline UUID for the name (UUIDv3 of "OfflinePlayer:<name>"),
its access token is the literal "0", and its skin is kept at DATA/java/skins/<id>.png for the launcher to show.
It plays wherever a signed-in account does — installations from other launchers, singleplayer and LAN; servers that
check accounts turn it away, and Mojang's texture servers know nothing of the skin, so the game shows it only where
skins come from local files (a skin mod, for instance).
"""
import hashlib
import json
import os
import re
import signal
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from launcher_paths import DATA, ROOT
from launcher_profiles import atomic_json
import launcher_java_meta as meta

CLIENT = '00000000402b5328'  # the official Minecraft Launcher's Microsoft client
SCOPE = 'service::user.auth.xboxlive.com::MBI_SSL'
CONNECT = 'https://login.live.com/oauth20_connect.srf'
TOKEN = 'https://login.live.com/oauth20_token.srf'
USER_AUTH = 'https://user.auth.xboxlive.com/user/authenticate'
XSTS = 'https://xsts.auth.xboxlive.com/xsts/authorize'
SERVICES = 'https://api.minecraftservices.com'
MINECRAFT_RP = 'rp://api.minecraftservices.com/'
XBOX_RP = 'http://xboxlive.com'
ACCOUNTS = meta.JAVA / 'accounts.json'
SKINS = meta.JAVA / 'skins'
PLAYER_NAME = re.compile(r'[A-Za-z0-9_]{1,16}')
HOSTS = ('login.live.com', 'user.auth.xboxlive.com', 'xsts.auth.xboxlive.com', 'api.minecraftservices.com')
LIMIT = 1024 * 1024
SKIN_LIMIT = 1024 * 1024
# XSTS refusals (XErr) the player can act on
XSTS_ERRORS = {
    2148916233: 'This Microsoft account has no Xbox profile yet. Sign in once at xbox.com to create one, then try again.',
    2148916235: 'Xbox Live is not available in this account\'s country or region.',
    2148916236: 'This account needs adult verification on xbox.com before it can play.',
    2148916237: 'This account needs adult verification on xbox.com before it can play.',
    2148916238: 'This is a child account. An adult must add it to a Microsoft family group before it can play.',
}


class Unreachable(RuntimeError):
    """Microsoft's or Minecraft's sign-in servers could not be reached at all."""


class HTTPFailure(RuntimeError):
    def __init__(self, status, payload):
        super().__init__('HTTP ' + str(status))
        self.status, self.payload = status, payload


def _request(url, body=None, headers=None, form=False, timeout=30):
    """JSON from one of the sign-in hosts. Bodies and responses carry secrets: they are never logged."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != 'https' or parts.hostname not in HOSTS:
        raise RuntimeError('Blockintosh does not sign in through ' + (parts.hostname or 'that address') + '.')
    data = None
    request_headers = {'User-Agent': 'Blockintosh', 'Accept': 'application/json'}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            request_headers['Content-Type'] = 'application/x-www-form-urlencoded'
        else:
            data = json.dumps(body).encode()
            request_headers['Content-Type'] = 'application/json'
    request_headers.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=request_headers, method='POST' if data else 'GET')
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read(LIMIT + 1)
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read(LIMIT + 1)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        raise Unreachable('Microsoft sign-in could not be reached. Check your connection and try again.') from None
    if len(raw) > LIMIT:
        raise RuntimeError('Microsoft sign-in returned an unexpected response.')
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    if status >= 400 and not (form and isinstance(payload, dict) and payload.get('error')):
        raise HTTPFailure(status, payload if isinstance(payload, dict) else {})
    if not isinstance(payload, dict):
        raise RuntimeError('Microsoft sign-in returned an unexpected response.')
    return payload


def _text(value, limit=32767):
    return isinstance(value, str) and 0 < len(value) <= limit and '\0' not in value


# ------------------------------------------------------------------ Keychain (BedrockCredentials, java-* actions)

def helper():
    return Path(os.environ.get('BOM_CREDENTIAL_HELPER',
                               ROOT / 'artifacts/BedrockOnMacOS.app/Contents/MacOS/BedrockCredentials'))


def credential_account(identifier):
    return str(uuid.UUID(str(identifier))) + '@' + hashlib.sha256(str(DATA).encode()).hexdigest()[:16]


def credential(action, identifier, value=None):
    path = helper()
    if not path.is_file():
        raise RuntimeError('Rebuild the native launcher to keep Java Edition sign-ins in the Keychain.')
    request = {'action': 'java-' + action, 'account': credential_account(identifier)}
    if value is not None:
        request['value'] = value
    try:
        result = subprocess.run([str(path)], input=json.dumps(request), capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('The Keychain did not answer. Try again.') from None
    if result.returncode:
        raise RuntimeError('Blockintosh could not use its Keychain item for Java Edition. Allow access and try again.')
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError('The Keychain helper returned an invalid response.') from None
    return payload.get('value') if isinstance(payload, dict) else None


# ------------------------------------------------------------------ accounts.json

def state():
    if ACCOUNTS.is_symlink():
        raise RuntimeError('Java Edition account storage must be a local file.')
    try:
        value = json.loads(ACCOUNTS.read_text())
        if value.get('version') != 1 or not isinstance(value.get('accounts'), list):
            raise ValueError
    except (OSError, ValueError, AttributeError):
        return {'version': 1, 'selected': None, 'accounts': [], 'offline': False}
    accounts = []
    for entry in value['accounts']:
        try:
            entry['id'] = str(uuid.UUID(entry['id']))
            clean = {key: entry.get(key) for key in ('id', 'name', 'uuid', 'xuid', 'gamertag', 'bedrockAccount',
                                                     'added', 'skin', 'kind')}
            clean['kind'] = 'local' if clean.get('kind') == 'local' else 'microsoft'
            accounts.append(clean)
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    selected = value.get('selected')
    if selected not in {entry['id'] for entry in accounts}:
        selected = accounts[0]['id'] if accounts else None
    # offline: play offline when Microsoft can't be reached (off unless the player turns it on)
    return {'version': 1, 'selected': selected, 'accounts': accounts, 'offline': value.get('offline') is True}


def save(value):
    meta.JAVA.mkdir(parents=True, exist_ok=True)
    atomic_json(ACCOUNTS, value)


def listing():
    value = state()
    return {'selected': value['selected'], 'accounts': value['accounts'], 'offline': value['offline']}


def set_offline(enabled):
    value = state()
    value['offline'] = bool(enabled)
    save(value)
    return listing()


def find(identifier):
    value = state()
    for entry in value['accounts']:
        if entry['id'] == identifier:
            return entry
    raise RuntimeError('That Java Edition account is not signed in.')


def select(identifier):
    value = state()
    find(identifier)
    value['selected'] = identifier
    save(value)
    return listing()


def bedrock_account(xuid):
    """The launcher's Bedrock account with this XUID, if any (the same Microsoft account)."""
    import launcher_accounts as accounts
    try:
        for entry in accounts.state()['accounts']:
            if xuid and accounts.metadata(entry['id']).get('xuid') == xuid:
                return entry['id']
    except (RuntimeError, OSError, KeyError, ValueError):
        pass
    return None


# ------------------------------------------------------------------ local profiles (no sign-in)
def offline_uuid(name):
    """Minecraft's offline UUID for a username: UUIDv3 of "OfflinePlayer:<name>", as the game itself makes it."""
    value = bytearray(hashlib.md5(('OfflinePlayer:' + name).encode('utf-8')).digest())
    value[6] = (value[6] & 0x0F) | 0x30
    value[8] = (value[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(value)))


def checked_name(value):
    value = str(value or '').strip()
    if not PLAYER_NAME.fullmatch(value):
        raise RuntimeError('A local profile name is 1–16 letters, numbers or underscores.')
    return value


def _skin_path(identifier):
    return SKINS / (str(uuid.UUID(str(identifier))) + '.png')


def _store_skin(identifier, source):
    """The player's PNG, copied into DATA/java/skins: a Minecraft skin (64–256 wide, square or the classic 64×32)."""
    source = Path(str(source)).expanduser()
    try:
        if not source.is_file() or source.stat().st_size > SKIN_LIMIT:
            raise OSError
        raw = source.read_bytes()
    except (OSError, ValueError):
        raise RuntimeError('That skin file could not be read (a PNG of at most 1 MB).') from None
    if raw[:8] != b'\x89PNG\r\n\x1a\n' or raw[12:16] != b'IHDR':
        raise RuntimeError('Choose a PNG skin file.')
    width, height = struct.unpack('>II', raw[16:24])
    if width not in (64, 128, 256) or height not in (width, width // 2):
        raise RuntimeError('A Minecraft skin is 64×64, 128×128 or 256×256 (or the classic 64×32) PNG.')
    SKINS.mkdir(parents=True, exist_ok=True)
    target = _skin_path(identifier)
    temporary = target.with_name('.' + target.name + '.tmp')
    try:
        temporary.write_bytes(raw)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)


def create_local(name, skin=None):
    """A local profile: a username and a skin, with no Microsoft sign-in. It becomes the selected Java account."""
    name = checked_name(name)
    value = state()
    if any(entry.get('kind') == 'local' and str(entry.get('name') or '').lower() == name.lower()
           for entry in value['accounts']):
        raise RuntimeError('A local profile named ' + name + ' already exists.')
    identifier = str(uuid.uuid4())
    entry = {'id': identifier, 'name': name, 'uuid': offline_uuid(name), 'xuid': None, 'gamertag': None,
             'bedrockAccount': None, 'added': int(time.time()),
             'skin': _store_skin(identifier, skin) if skin else None, 'kind': 'local'}
    value['accounts'] = value['accounts'] + [entry]
    value['selected'] = identifier
    save(value)
    return entry


def edit_local(identifier, name=None, skin=None, clear_skin=False):
    """A local profile's username and/or skin. The offline UUID follows the name, as it does in the game."""
    value = state()
    entry = find(identifier)
    if entry.get('kind') != 'local':
        raise RuntimeError('Only a local profile’s username and skin can be changed here.')
    changes = {}
    if name is not None and str(name).strip() and str(name).strip() != entry['name']:
        renamed = checked_name(name)
        if any(other.get('kind') == 'local' and str(other.get('name') or '').lower() == renamed.lower()
               and other['id'] != entry['id'] for other in value['accounts']):
            raise RuntimeError('A local profile named ' + renamed + ' already exists.')
        changes.update(name=renamed, uuid=offline_uuid(renamed))
    if clear_skin:
        _skin_path(identifier).unlink(missing_ok=True)
        changes['skin'] = None
    elif skin:
        changes['skin'] = _store_skin(identifier, skin)
    if changes:
        entry = dict(entry, **changes)
        value['accounts'] = [entry if other['id'] == identifier else other for other in value['accounts']]
        save(value)
    return entry


# ------------------------------------------------------------------ token chain

def microsoft_refresh(refresh):
    payload = _request(TOKEN, {'client_id': CLIENT, 'scope': SCOPE, 'grant_type': 'refresh_token',
                               'refresh_token': refresh}, form=True)
    if payload.get('error') in ('invalid_grant', 'interaction_required', 'consent_required'):
        raise RuntimeError('Microsoft ended this Java Edition sign-in. Sign in again in Accounts.')
    if payload.get('error') or not _text(payload.get('access_token')) or not _text(payload.get('refresh_token')):
        raise RuntimeError('Microsoft could not renew the Java Edition sign-in. Try again.')
    return payload['refresh_token'], payload['access_token']


def xbox_user_token(access):
    try:
        payload = _request(USER_AUTH, {
            'Properties': {'AuthMethod': 'RPS', 'SiteName': 'user.auth.xboxlive.com', 'RpsTicket': 't=' + access},
            'RelyingParty': 'http://auth.xboxlive.com', 'TokenType': 'JWT'}, headers={'x-xbl-contract-version': '1'})
    except HTTPFailure:
        raise RuntimeError('Xbox Live did not accept this Microsoft account. Try again.') from None
    if not _text(payload.get('Token')):
        raise RuntimeError('Xbox Live did not accept this Microsoft account. Try again.')
    return payload['Token']


def xsts(user_token, relying_party):
    try:
        payload = _request(XSTS, {'Properties': {'SandboxId': 'RETAIL', 'UserTokens': [user_token]},
                                  'RelyingParty': relying_party, 'TokenType': 'JWT'},
                           headers={'x-xbl-contract-version': '1'})
    except HTTPFailure as failure:
        code = failure.payload.get('XErr') if isinstance(failure.payload, dict) else None
        raise RuntimeError(XSTS_ERRORS.get(code, 'Xbox Live refused this account (' + str(code or failure.status) +
                                           ').')) from None
    claims = ((payload.get('DisplayClaims') or {}).get('xui') or [{}])[0]
    if not _text(payload.get('Token')) or not _text(claims.get('uhs'), 64):
        raise RuntimeError('Xbox Live returned an unexpected response.')
    return payload['Token'], claims


def minecraft_token(xsts_token, uhs):
    try:
        payload = _request(SERVICES + '/authentication/login_with_xbox',
                           {'identityToken': 'XBL3.0 x=' + uhs + ';' + xsts_token, 'ensureLegacyEnabled': True})
    except HTTPFailure as failure:
        if failure.status == 403:
            raise RuntimeError('Minecraft services refused this sign-in (HTTP 403). Blockintosh may need an update.') from None
        if failure.status == 429:
            raise RuntimeError('Minecraft services are limiting sign-ins. Wait a minute and try again.') from None
        raise RuntimeError('Minecraft services could not be reached (HTTP ' + str(failure.status) + ').') from None
    if not _text(payload.get('access_token')):
        raise RuntimeError('Minecraft services returned an unexpected response.')
    return payload['access_token'], int(payload.get('expires_in') or 86400)


def _bearer(token):
    return {'Authorization': 'Bearer ' + token}


def entitled(token):
    try:
        payload = _request(SERVICES + '/entitlements/mcstore', headers=_bearer(token))
    except HTTPFailure:
        return False
    names = {item.get('name') for item in payload.get('items') or [] if isinstance(item, dict)}
    return bool(names & {'product_minecraft', 'game_minecraft'})


def profile(token):
    """The Java profile: {'id', 'name', 'skin'}; None when the account has none."""
    try:
        payload = _request(SERVICES + '/minecraft/profile', headers=_bearer(token))
    except HTTPFailure as failure:
        if failure.status == 404:
            return None
        raise RuntimeError('Minecraft services could not load the Java profile (HTTP ' + str(failure.status) + ').') from None
    name, identifier = payload.get('name'), payload.get('id')
    if not (isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_]{1,16}', name)
            and isinstance(identifier, str) and re.fullmatch(r'[0-9a-fA-F]{32}', identifier)):
        raise RuntimeError('Minecraft services returned an unexpected Java profile.')
    skin = next((item.get('url') for item in payload.get('skins') or []
                 if isinstance(item, dict) and item.get('state') == 'ACTIVE'), None)
    return {'id': str(uuid.UUID(identifier)), 'name': name,
            'skin': skin if isinstance(skin, str) and skin.startswith('https://textures.minecraft.net/') else None}


def chain(access):
    """Microsoft access token -> (Minecraft token, expires_in, Xbox claims with xid and gamertag)."""
    user = xbox_user_token(access)
    token, claims = xsts(user, MINECRAFT_RP)
    try:
        _, xbox_claims = xsts(user, XBOX_RP)
    except RuntimeError:
        xbox_claims = {}
    minecraft, expires = minecraft_token(token, claims['uhs'])
    xuid = xbox_claims.get('xid')
    gamertag = xbox_claims.get('gtg')
    return minecraft, expires, {'xuid': xuid if isinstance(xuid, str) and xuid.isdigit() and len(xuid) <= 20 else None,
                                'gamertag': gamertag if isinstance(gamertag, str) and len(gamertag) <= 64 else None}


def checked_profile(token):
    found = profile(token)
    if found:
        return found
    if entitled(token):
        raise RuntimeError('This account owns Minecraft: Java Edition but has no profile name yet. Choose one at '
                           'minecraft.net, then sign in again.')
    raise RuntimeError('This Microsoft account does not own Minecraft: Java Edition.')


# ------------------------------------------------------------------ commands

def sign_in(emit):
    """Device-code sign-in; adds (or renews) the Java account and selects it."""
    import launcher_xbox as xbox
    cancelled = threading.Event()
    previous = {sig: signal.signal(sig, lambda *_: cancelled.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        emit({'type': 'progress', 'message': 'Contacting Microsoft for Java Edition sign-in…'})
        device, challenge, interval = xbox.device_challenge(_request(CONNECT, {
            'client_id': CLIENT, 'scope': SCOPE, 'response_type': 'device_code'}, form=True))
        emit(challenge)
        refresh, access = xbox.poll_device(device, challenge['expiresAt'], interval, cancelled, emit,
                                           post=lambda url, values: _request(url, values, form=True), client=CLIENT)
        emit({'type': 'linked', 'message': 'Microsoft authorized Java Edition sign-in. Checking the Java profile…'})
        token, _, claims = chain(access)
        found = checked_profile(token)
        value = state()
        existing = next((entry for entry in value['accounts'] if entry['uuid'] == found['id']), None)
        identifier = existing['id'] if existing else str(uuid.uuid4())
        credential('write', identifier, refresh)
        entry = {'id': identifier, 'name': found['name'], 'uuid': found['id'], 'xuid': claims['xuid'],
                 'gamertag': claims['gamertag'], 'bedrockAccount': bedrock_account(claims['xuid']),
                 'added': (existing or {}).get('added') or int(time.time()), 'skin': found['skin'],
                 'kind': 'microsoft'}
        value['accounts'] = [e for e in value['accounts'] if e['id'] != identifier] + [entry]
        value['selected'] = identifier
        save(value)
        emit({'type': 'ready', 'message': 'Signed in to Minecraft: Java Edition as ' + found['name'] + '.',
              'account': identifier})
        return identifier
    except InterruptedError:
        emit({'type': 'cancelled', 'message': 'Java Edition sign-in cancelled.'})
        return None
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def credentials(identifier=None):
    """What a launch needs, minted now: {'name', 'uuid', 'accessToken', 'xuid', 'clientId'}. Never written to disk.
    A local profile needs no sign-in: its own name and offline UUID, and the literal token offline play uses."""
    value = state()
    identifier = identifier or value['selected']
    if not identifier:
        raise RuntimeError('Sign in to Minecraft: Java Edition in Accounts first, or create a local profile.')
    entry = find(identifier)
    if entry.get('kind') == 'local':
        return {'name': entry['name'], 'uuid': entry['uuid'], 'accessToken': '0', 'xuid': None, 'clientId': CLIENT,
                'userType': 'legacy', 'local': True}
    refresh = credential('read', identifier)
    if not _text(refresh):
        raise RuntimeError('This Java Edition sign-in is missing from the Keychain. Sign in again in Accounts.')
    try:
        refresh, access = microsoft_refresh(refresh)
        credential('write', identifier, refresh)
        token, _, claims = chain(access)
        found = checked_profile(token)
    except Unreachable:
        if not value['offline']:
            raise Unreachable('Microsoft sign-in could not be reached. Check your connection, or turn on '
                              '"Play offline when Microsoft can\'t be reached" in Accounts.') from None
        return offline(entry)
    if found['id'] != entry['uuid']:
        raise RuntimeError('This sign-in now belongs to a different Java profile. Sign in again in Accounts.')
    if found['name'] != entry['name'] or found['skin'] != entry.get('skin'):
        entry.update(name=found['name'], skin=found['skin'])
        value['accounts'] = [entry if e['id'] == identifier else e for e in value['accounts']]
        save(value)
    return {'name': found['name'], 'uuid': found['id'], 'accessToken': token,
            'xuid': claims['xuid'] or entry.get('xuid'), 'clientId': CLIENT}


def offline(entry):
    """Without a connection, an account that has signed in here (so owns the game) plays offline, as Prism does: its
    own name and UUID, so worlds and settings are the same, and no token. Singleplayer and LAN work; servers that check
    accounts turn it away."""
    return {'name': entry['name'], 'uuid': entry['uuid'], 'accessToken': '0', 'xuid': entry.get('xuid'),
            'clientId': CLIENT, 'offline': True}


def sign_out(identifier):
    value = state()
    entry = find(identifier)
    if entry.get('kind') == 'local':
        _skin_path(identifier).unlink(missing_ok=True)
    else:
        credential('delete', identifier)
    value['accounts'] = [item for item in value['accounts'] if item['id'] != identifier]
    if value['selected'] == identifier:
        value['selected'] = value['accounts'][0]['id'] if value['accounts'] else None
    save(value)
    return listing()
