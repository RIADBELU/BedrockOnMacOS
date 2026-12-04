"""Launcher-wide account selection, with non-destructive legacy discovery.

The registry contains identity references only. Xbox secrets and Xodus Store
credentials keep their original Keychain services and cache directories.
"""
import json
import os
import subprocess
import uuid
from launcher_profiles import DATA, atomic_json, find_profile, profiles
from launcher_pictures import cached_gamerpic


def valid_id(value):
    if value == 'default':
        return value
    try:
        if isinstance(value, str) and str(uuid.UUID(value)) == value:
            return value
    except (ValueError, AttributeError):
        pass
    raise RuntimeError('Invalid account identifier.')


def online_ready(folder):
    """Check game-token expiry locally without accessing Keychain or the network."""
    from xbox_preauth import _load_online_preauth, _online_preauth_problems
    cache = folder / 'winegdk-preauth/device.json'
    if cache.is_symlink() or cache.parent.is_symlink():
        return False
    return not _online_preauth_problems(_load_online_preauth(cache))


def metadata(identifier):
    valid_id(identifier)
    path = DATA / 'accounts' / identifier / 'account.json'
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError('Account storage must be a local directory.')
    try:
        record = json.loads(path.read_text())
        tag = record.get('gamertag')
        xuid = record.get('xuid')
        return {'linked': record.get('linked') is True,
                'prepared': record.get('prepared') is True and online_ready(path.parent),
                'gamertag': tag if isinstance(tag, str) and len(tag) <= 64 else None,
                'xuid': xuid if isinstance(xuid, str) and xuid.isdigit() and len(xuid) <= 20 else None,
                'avatarPath': cached_gamerpic(path.parent, record.get('linked') is True, xuid)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'linked': False, 'prepared': False, 'gamertag': None, 'xuid': None}


def state():
    path = DATA / 'account-selection.json'
    if path.is_symlink():
        raise RuntimeError('Account selection must be a local file.')
    try:
        value = json.loads(path.read_text())
        if value.get('version') != 1:
            raise ValueError
        for account in value['accounts']:
            valid_id(account['id']); valid_id(account['storeScope'])
        if len({a['id'] for a in value['accounts']}) != len(value['accounts']):
            raise ValueError
        for identifier in value.get('removed', []): valid_id(identifier)
        if value.get('selected') is not None: valid_id(value['selected'])
        for profile, account in value['profiles'].items():
            valid_id(profile)
            if account not in ('inherit', 'offline'): valid_id(account)
        if not isinstance(value.get('removed', []), list): raise ValueError
        if value.get('storeGlobal') is not None: valid_id(value['storeGlobal'])
        for profile, scope in value.get('storeProfiles', {}).items():
            valid_id(profile); valid_id(scope)
    except FileNotFoundError:
        value = {'version': 1, 'accounts': [], 'selected': None, 'profiles': {}, 'removed': []}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        raise RuntimeError('Saved account selection could not be read. Restore account-selection.json before changing accounts.') from None
    # Discovery is metadata-only and does not move credentials or files, so an
    # already-running game can finish with its original pre-auth cache.
    known = {a['id'] for a in value['accounts']} | set(value.get('removed', []))
    for profile in profiles():
        identifier = profile['id']
        if identifier not in known and metadata(identifier)['linked']:
            value['accounts'].append({'id': identifier, 'storeScope': identifier})
            if value['selected'] is None:
                value['selected'] = identifier
            if identifier != 'default':
                value['profiles'].setdefault(identifier, identifier)
    return value


def save(value):
    atomic_json(DATA / 'account-selection.json', value)


def accounts():
    return [{**account, **metadata(account['id'])} for account in state()['accounts']]


def find_account(identifier):
    valid_id(identifier)
    match = next((a for a in state()['accounts'] if a['id'] == identifier), None)
    if match is None:
        raise RuntimeError('The selected Xbox account is no longer saved. Choose an account in Accounts.')
    return match


def selection(profile):
    find_profile(profile)
    return state()['profiles'].get(profile, 'inherit')


def resolve(profile):
    find_profile(profile)
    value = state()
    choice = value['profiles'].get(profile, 'inherit')
    identifier = value['selected'] if choice == 'inherit' else None if choice == 'offline' else choice
    if identifier is not None:
        find_account(identifier)  # Missing pinned identities never switch silently.
    return identifier


def select(identifier):
    value = state()
    if value['selected'] is not None:
        value['storeGlobal'] = find_account(value['selected'])['storeScope']
    if identifier != 'offline':
        value['storeGlobal'] = find_account(identifier)['storeScope']
    value['selected'] = None if identifier == 'offline' else identifier
    save(value)


def assign(profile, identifier):
    find_profile(profile)
    if identifier not in ('inherit', 'offline'): find_account(identifier)
    value = state()
    if identifier == 'offline':
        value.setdefault('storeProfiles', {})[profile] = store_scope(profile)
    value['profiles'][profile] = identifier
    save(value)


def assign_store_scope(profile, scope=None):
    find_profile(profile)
    scope = valid_id(scope or profile)
    value = state()
    value.setdefault('storeProfiles', {})[profile] = scope
    save(value)
    return scope


def add():
    value = state(); identifier = str(uuid.uuid4())
    import launcher_auth
    entry = {'id': identifier, 'storeScope': identifier}
    if launcher_auth.enabled():
        entry['authProvider'] = 'blockintosh-xbox-v1'
    value['accounts'].append(entry)
    save(value)
    return identifier


def forget(identifier):
    removed = find_account(identifier)
    value = state()
    unified = launcher_auth_enabled()
    if not unified:
        if value['selected'] == identifier: value['storeGlobal'] = removed['storeScope']
        for profile, choice in value['profiles'].items():
            if choice == identifier:
                value.setdefault('storeProfiles', {})[profile] = removed['storeScope']
    elif removed.get('authProvider') == 'blockintosh-v1':
        store_profiles = value.setdefault('storeProfiles', {})
        for profile in profiles():
            profile_id = profile['id']
            if profile_id not in store_profiles and resolve(profile_id) == identifier:
                store_profiles[profile_id] = removed['storeScope']
    value['accounts'] = [a for a in value['accounts'] if a['id'] != identifier]
    value.setdefault('removed', []).append(identifier)
    if value['selected'] == identifier: value['selected'] = None
    for profile, account in value['profiles'].items():
        if account == identifier: value['profiles'][profile] = 'offline'
    save(value)


def store_scope(profile):
    value = state()
    if launcher_auth_enabled():
        if profile in value.get('storeProfiles', {}):
            return value['storeProfiles'][profile]
        identifier = resolve(profile)
        if identifier:
            account = find_account(identifier)
            if account.get('authProvider') == 'blockintosh-v1' and store_status(account['storeScope'])['saved']:
                return account['storeScope']
        return profile
    identifier = resolve(profile)
    if identifier: return find_account(identifier)['storeScope']
    if value['profiles'].get(profile, 'inherit') == 'offline':
        return value.get('storeProfiles', {}).get(profile, profile)
    return value.get('storeGlobal', profile)


def launcher_auth_enabled():
    import launcher_auth
    return launcher_auth.enabled()


def environment(profile):
    scope = store_scope(profile)
    return scope_environment(scope)


def scope_environment(scope):
    valid_id(scope)
    env = dict(os.environ)
    env.pop('BOM_XODUS_PROFILE', None)
    if scope != 'default': env['BOM_XODUS_PROFILE'] = scope
    import launcher_auth
    if launcher_auth.enabled():
        env['BOM_AUTH_SCOPE'] = scope
    return env


def store_request(action, scope, timeout=5):
    import launcher_auth
    if launcher_auth.enabled():
        if action in ('store-status', 'store-delete'):
            return launcher_auth.vault('status' if action == 'store-status' else action, scope)
        raise RuntimeError('Invalid unified account request.')
    from launcher_profiles import ROOT
    helper = os.environ.get('BOM_CREDENTIAL_HELPER', str(ROOT / 'artifacts/BedrockOnMacOS.app/Contents/MacOS/BedrockCredentials'))
    result = subprocess.run([helper], input=json.dumps({'action': action, 'account': valid_id(scope)}),
                            text=True, capture_output=True, timeout=timeout)
    payload = json.loads(result.stdout)
    if result.returncode or not isinstance(payload, dict): raise ValueError
    return payload


def store_status(scope):
    try:
        payload = store_request('store-status', scope)
        return {'saved': payload.get('saved') is True, 'available': payload.get('available') is True}
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return {'saved': False, 'available': False}


def store_forget(scope):
    """Delete this scope's saved Microsoft Store credentials from the Keychain."""
    try:
        store_request('store-delete', scope, timeout=20)
        return True
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return False


def needs_unified_sign_in(account):
    """Accounts saved before 0.7.0 hold Xodus/Xbox Keychain items the unified
    broker deliberately never reads. They keep their profiles, worlds and
    gamertag, and show as signed out until the player signs in once more."""
    import launcher_auth
    return launcher_auth.enabled() and account.get('authProvider') not in (
        'blockintosh-v1', 'blockintosh-xbox-v1')


def status(profile):
    value = state(); identifier = resolve(profile)
    stores = {a['storeScope']: store_status(a['storeScope']) for a in value['accounts']}
    scope = store_scope(profile)
    if scope not in stores: stores[scope] = store_status(scope)
    empty = {'linked': False, 'prepared': False, 'gamertag': None}
    listed = []
    for account in accounts():
        entry = {**account, 'store': stores[account['storeScope']], 'needsSignIn': False}
        if needs_unified_sign_in(account):
            entry.update(linked=False, prepared=False, needsSignIn=True)
        listed.append(entry)
    xbox = metadata(identifier) if identifier else empty
    if identifier and needs_unified_sign_in(find_account(identifier)):
        xbox = {**xbox, 'linked': False, 'prepared': False}
    return {'accounts': listed,
            'selectedAccount': value['selected'], 'profileAccount': selection(profile),
            'effectiveAccount': identifier, 'xbox': xbox,
            'store': stores[scope]}
