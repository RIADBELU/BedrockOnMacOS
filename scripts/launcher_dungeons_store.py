"""Minecraft Dungeons and Minecraft Dungeons II from the Microsoft Store: bought, or with Xbox Game Pass.

DOWNLOAD (GameSlots.swift) first asks what the profile's Microsoft account can install (access): whether it owns the
game, and whether it has a Game Pass that includes it. A Game Pass member is asked which way to install. Both ways
download the same Xbox PC package (the Windows.Desktop MSIXVC of each game's Store product) with Xodus, as Bedrock's
builds are, and Microsoft's licensing service decides whether the account may have it: Blockintosh only reads what the
account has. A Game Pass licence lasts while the membership does, and each launch asks for it again.

The account is read from the Microsoft Store's collections service (collections.mp.microsoft.com) with a
licensing.xboxlive.com token from the profile's unified sign-in:

- owned: the account's games include the product, or one of the bundles the Store lists as granting it;
- Game Pass: asking for a pass the Store lists as granting the game returns the account's active, recurring
  entitlement (PC Game Pass CFQ7TTC0KGQ8, Game Pass Premium CFQ7TTC0P85B, ...).

That token is Minecraft's title's, and the service answers it with Minecraft's products alone: a game bought on its
own (Minecraft Legends) isn't listed, nor a pass that doesn't include Minecraft (Xbox Game Pass (Starter Edition),
whose games come with a 99-year licence). So Microsoft's licensing service is asked too (licence_end): it lists the
game's product when the account's Store sign-in is licensed for it. A purchase's licence ends in 9999; any other
licence comes with a pass, Starter Edition's when it lasts decades.

The download keeps the package's executables encrypted, as Xodus leaves every Store build. Each launch runs through
Xodus (run), which asks for the licence and decrypts them onto a RAM disk; scripts/dungeons-handoff.py puts them in the
launch folder (launcher_dungeons.mirror) and runs the game. The downloaded files themselves are never decrypted on disk.
"""
import base64
import datetime
import json
import os
import shutil
from pathlib import Path
import urllib.error
import urllib.request

from launcher_paths import ARTIFACTS, DATA, ROOT

# Each game's Windows.Desktop Store product (an MSIXVC package: Microsoft.Lovika, Microsoft.MinecraftDungeons2,
# Microsoft.BadgerWin10 for Minecraft Legends - Windows)
PRODUCTS = {'dungeons': '9P8MK4NC0LJB', 'dungeons2': '9P5786PJB9RP', 'legends': '9N98Z825TNFW'}
# Game Pass memberships, as the Store names them in a product's entitlement keys
PASSES = {'CFQ7TTC0KGQ8': 'PC Game Pass', 'CFQ7TTC0KHS0': 'Xbox Game Pass Ultimate',
          'CFQ7TTC0P85B': 'Xbox Game Pass Premium', 'CFQ7TTC0K5DJ': 'Xbox Game Pass Essential',
          'CFQ7TTC0K6L8': 'Xbox Game Pass for Console', 'CFQ7TTC10QFD': 'Xbox Game Pass (Starter Edition)'}
STARTER = 'CFQ7TTC10QFD'
METHODS = ('gamepass', 'store')
METHOD_NAMES = {'gamepass': 'Xbox Game Pass', 'store': 'Microsoft Store'}
CATALOG = 'https://displaycatalog.mp.microsoft.com/v7.0/products?bigIds={}&market={}&languages=en-US'
COLLECTIONS = 'https://collections.mp.microsoft.com/v7.0/collections/query'
LICENSING = 'http://licensing.xboxlive.com'
INSTALLS = ARTIFACTS / 'dungeons'
DOWNLOADS = DATA / 'dungeons' / 'downloads.json'
STREAMING = '.xodus-streaming.msixvc'
HANDOFF = ROOT / 'scripts/dungeons-handoff.py'


def store_page(game):
    return 'https://apps.microsoft.com/detail/' + PRODUCTS[game]


def _fetch(url, *, body=None, headers=None, timeout=30):
    request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                     headers={'Accept': 'application/json', **(headers or {}),
                                              **({} if body is None else {'Content-Type': 'application/json'})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError('The Microsoft Store answered HTTP ' + str(error.code) + '.') from None
    except (urllib.error.URLError, OSError, ValueError):
        raise RuntimeError('The Microsoft Store could not be reached. Check your internet connection and retry.') from None


def catalog(game, market='US'):
    """What the Store says about the game's product: its package, and which products and passes grant it."""
    import launcher_dungeons as dungeons
    dungeons.require_game(game)
    product = PRODUCTS[game]
    found = _fetch(CATALOG.format(product, market)).get('Products') or []
    if not found:
        raise RuntimeError('The Microsoft Store no longer lists ' + dungeons.GAMES[game]['name'] + '.')
    granting, passes, size = {product}, [], 0
    for availability in found[0].get('DisplaySkuAvailabilities') or []:
        for package in ((availability.get('Sku') or {}).get('Properties') or {}).get('Packages') or []:
            if any(d.get('PlatformName') == 'Windows.Desktop' for d in package.get('PlatformDependencies') or []):
                size = max(size, int(package.get('MaxDownloadSizeInBytes') or 0))
        for offer in availability.get('Availabilities') or []:
            for satisfying in ((offer.get('LicensingData') or {}).get('SatisfyingEntitlementKeys') or []):
                for key in satisfying.get('EntitlementKeys') or []:
                    parts = key.split(':')
                    if len(parts) == 3 and parts[0] == 'big':
                        if parts[1] in PASSES:
                            passes.append(parts[1])
                        elif not parts[1].startswith('CFQ7'):
                            granting.add(parts[1])
    return {'product': product, 'granting': sorted(granting), 'passes': sorted(set(passes)), 'size': size}


def _authorization(profile):
    """A licensing token for the profile's Microsoft account (unified sign-in). It is a secret; never log it."""
    import launcher_accounts as accounts
    import launcher_auth
    identifier = accounts.resolve(profile)
    if not identifier:
        raise RuntimeError('Sign in with your Microsoft account in Accounts first, then choose Download again.')
    if not launcher_auth.enabled():
        raise RuntimeError('Downloading Dungeons needs unified Microsoft sign-in, which this build of Blockintosh '
                           'doesn\'t use. Locate an installation instead.')
    result = launcher_auth.windows_title_tokens(identifier, [LICENSING],
                                                store_scope=accounts.store_scope(profile))
    token = (result.get('secretXsts') or {}).get(LICENSING) or {}
    claims = ((token.get('DisplayClaims') or {}).get('xui') or [{}])[0]
    if not token.get('Token') or not claims.get('uhs'):
        raise RuntimeError('Xbox Live didn\'t let Blockintosh read this account\'s games. Sign in again in Accounts.')
    return 'XBL3.0 x=' + claims['uhs'] + ';' + token['Token']


def _items(authorization, query, pages=20):
    items, continuation = [], None
    for _ in range(pages):
        body = {'maxPageSize': 100, 'market': 'US', 'validityType': 'All', 'beneficiaries': [], **query}
        if continuation:
            body['continuationToken'] = continuation
        found = _fetch(COLLECTIONS, body=body, headers={'Authorization': authorization})
        items += [item for item in found.get('items') or [] if isinstance(item, dict)]
        continuation = found.get('continuationToken')
        if not continuation:
            break
    return items


def _active(item, now=None):
    """Active and not past its end date (the service writes UTC; owned games end in 9999)."""
    end = str(item.get('endDate') or '')
    if item.get('status') != 'Active':
        return False
    if end.startswith('9999'):
        return True
    try:
        stamp = datetime.datetime.fromisoformat(end[:19]).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return False
    return stamp > (now or datetime.datetime.now(datetime.timezone.utc))


# A purchase's licence ends in 9999. Xbox Game Pass (Starter Edition) licenses its games for 99 years; other passes'
# licences end with the membership.
PURCHASE_YEAR = 9999
STARTER_YEARS = 50


def _licence_claims(token):
    """The products a licence token lists (licensableProducts), read locally. The token is a credential: only these
    claims are returned, and nothing here logs it."""
    parts = token.split('.')
    if len(parts) != 3:
        return []
    try:
        body = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
        claim = body.get('LicenseTokenClaim')
        if isinstance(claim, str):
            try:
                claim = json.loads(claim)
            except ValueError:
                claim = json.loads(base64.b64decode(claim + '=' * (-len(claim) % 4)))
        products = claim.get('licensableProducts') if isinstance(claim, dict) else None
    except (ValueError, TypeError, AttributeError):
        return []
    return [{'productId': p.get('productId'), 'endDate': str(p.get('endDate') or '')}
            for p in products or [] if isinstance(p, dict)]


def licence_end(game, profile, now=None):
    """When the account's licence for the game's own product ends (Microsoft's licensing service), or None when it has
    none, it has ended, or the service can't be asked: the collections answer stands."""
    import launcher_accounts as accounts
    import launcher_auth
    product = PRODUCTS[game]
    identifier = accounts.resolve(profile)
    if not identifier:
        return None
    try:
        token = launcher_auth.license_token(identifier, product, [product],
                                            store_scope=accounts.store_scope(profile))
    except (RuntimeError, OSError, KeyError, ValueError):
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    ends = []
    for claim in _licence_claims(token):
        try:
            end = datetime.datetime.fromisoformat(claim['endDate'][:19]).replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
        if claim['productId'] == product and end > now:
            ends.append(end)
    return max(ends, default=None)


def owned(items, granting):
    """Whether the account's games include the product or a bundle granting it, bought (not through a pass)."""
    return any(item.get('productId') in granting and not item.get('recurrenceId') and _active(item) for item in items)


def access(game, profile):
    """What the profile's Microsoft account can install: {'owned', 'gamePass', 'passes': [names], ...}."""
    import launcher_dungeons as dungeons
    details = catalog(game)
    authorization = _authorization(profile)
    games = _items(authorization, {'productKinds': ['Game']})
    passes = []
    for identifier in details['passes']:
        found = _items(authorization, {'productSkuIds': [{'productId': identifier}], 'expandSatisfyingItems': True},
                       pages=1)
        if any(_active(item) for item in found):
            passes.append(PASSES[identifier])
    bought = owned(games, set(details['granting']))
    if not bought:
        end = licence_end(game, profile)
        if end and end.year >= PURCHASE_YEAR:
            bought = True
        elif end and not passes:
            # licensed through a pass the Minecraft title token can't see
            now = datetime.datetime.now(datetime.timezone.utc)
            starter = STARTER in details['passes'] and end.year - now.year >= STARTER_YEARS
            passes.append(PASSES[STARTER] if starter else 'Xbox Game Pass')
    # PC Game Pass first: it's the one that includes PC games by name
    passes.sort(key=lambda name: (name != 'PC Game Pass', name))
    return {'game': game, 'name': dungeons.GAMES[game]['name'], 'product': details['product'],
            'owned': bought, 'gamePass': bool(passes), 'passes': passes,
            'size': details['size'], 'storeURL': store_page(game), 'folder': str(default_folder(game))}


def default_folder(game):
    """Where the install folder choice starts: the folder an earlier download of the game went into (to resume
    or update it), else Blockintosh's own."""
    entry = downloads().get(game)
    if isinstance(entry, dict) and entry.get('path'):
        parent = Path(entry['path']).parent
        if parent.is_dir():
            return parent
    return INSTALLS


def install_folder(game, folder=None):
    """The game's own folder inside the chosen one (named after the game), or Blockintosh's default."""
    import launcher_dungeons as dungeons
    if folder is None:
        return INSTALLS / game
    chosen = Path(folder).expanduser()
    if not chosen.is_absolute() or not chosen.is_dir():
        raise RuntimeError('Choose an existing folder to install ' + dungeons.GAMES[game]['name'] + ' in.')
    name = dungeons.GAMES[game]['name']
    # choosing the game's own folder again (to resume) installs there, not in a folder inside it
    return chosen.resolve() if chosen.name == name else chosen.resolve() / name


def downloads():
    try:
        value = json.loads(DOWNLOADS.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def method_for(game, path):
    """How a downloaded installation was installed ('gamepass' or 'store'), or None for a located one."""
    entry = downloads().get(game)
    if (isinstance(entry, dict) and entry.get('method') in METHODS and entry.get('path') == str(path)
            and entry.get('complete') is not False):
        return entry['method']
    return None


def encrypted(root):
    """A Store download: Xodus's package beside the files, whose executables stay encrypted."""
    return (Path(root) / STREAMING).is_file()


def engine():
    import launcher_auth
    return launcher_auth.core_path() if launcher_auth.enabled() else ROOT / 'upstream/xodus/target/release/xodus-cli'


def download(game, profile, method, folder=None, *, connections=8):
    """Check the account for the chosen way, download the game with Xodus and locate it. Returns its record."""
    import launcher_accounts as accounts
    import launcher_dungeons as dungeons
    from launcher_process import run_streamed
    from launcher_profiles import atomic_json
    if method not in METHODS:
        raise RuntimeError('Choose Xbox Game Pass or Microsoft Store.')
    name = dungeons.GAMES[game]['name']
    progress('preparing')
    found = access(game, profile)
    if method == 'gamepass' and not found['gamePass']:
        raise RuntimeError('This Microsoft account has no Game Pass membership that includes ' + name + '. '
                           'Choose Microsoft Store if you bought it.')
    if method == 'store' and not found['owned']:
        raise RuntimeError('This Microsoft account hasn\'t bought ' + name + '. Buy it in the Microsoft Store ('
                           + store_page(game) + ')' + (', or install it with ' + found['passes'][0]
                                                       if found['gamePass'] else '') + '.')
    destination = install_folder(game, folder)
    try:
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RuntimeError('Blockintosh can\'t write to ' + str(destination) + ': ' + str(error)) from None
    entries = downloads()
    if (entries.get(game) or {}).get('path') != str(destination):
        # remember where this download goes, so choosing Download again resumes it there
        entries[game] = {'method': method, 'path': str(destination), 'product': found['product'], 'complete': False}
        atomic_json(DOWNLOADS, entries)
    print('Downloading ' + name + ' (' + format_size(found['size']) + ') with ' +
          (found['passes'][0] if method == 'gamepass' else 'your Microsoft Store purchase') + ' to ' + str(destination)
          + '.', flush=True)
    failures = []
    import launcher_auth

    def observe(line):
        if launcher_auth.DEVICE_GROUP_MARKER in line:
            failures.append('devices')
        elif 'not entitled to this content' in line:
            failures.append('entitlement')
        elif 'not enough free disk space on ' in line:
            failures.append('space')
        elif 'not logged in:' in line or 'Failed to authenticate Xbox user' in line:
            failures.append('sign-in')
    env = {**accounts.environment(profile), 'BOM_XODUS_PROGRESS': '1', 'BOM_XODUS_PACKAGE_PRODUCT': found['product']}
    code = run_streamed([str(engine()), 'streaming', found['product'], str(destination), '--parallel', str(connections)],
                        env=env, on_line=observe)
    if 'space' in failures:
        raise RuntimeError('There isn\'t enough free space for ' + name + ' in ' + str(destination) + ' (it needs about '
                           + format_size(found['size']) + '). Choose Download again and pick another folder, or free some space there to resume.')
    if 'devices' in failures:
        raise RuntimeError(launcher_auth.DEVICE_GROUP_FULL)
    if 'entitlement' in failures:
        raise RuntimeError('Microsoft didn\'t give this account a licence for ' + name + '. ' +
                           ('Check that your Game Pass membership is active.' if method == 'gamepass' else
                            'Check that you bought it with this Microsoft account.'))
    if 'sign-in' in failures:
        raise RuntimeError('Microsoft no longer accepts this account\'s sign-in. Sign in again in Accounts, then '
                           'choose Download again to resume.')
    if code:
        raise RuntimeError(name + ' didn\'t finish downloading (exit status ' + str(code) + '). Choose Download again '
                           'to resume; what was downloaded is kept.')
    progress('verifying')
    record = dungeons.locate(game, destination)
    entries = downloads()
    entries[game] = {'method': method, 'path': record['path'], 'product': found['product'], 'complete': True}
    atomic_json(DOWNLOADS, entries)
    record['store'] = method
    print('Installed ' + name + ' with ' + METHOD_NAMES[method] + ': ' + record['path'], flush=True)
    return record


def format_size(size):
    return (str(round(size / 1e9, 1)) + ' GB') if size else 'its full size'


def progress(phase, completed=0, total=0):
    print(json.dumps({'type': 'download-progress', 'phase': phase, 'completedBytes': completed,
                      'totalBytes': total}), flush=True)


def licensed(command, env, profile, record, folder, cwd):
    """The launch, through Xodus: it asks Microsoft for the licence, decrypts the executables onto a RAM disk and
    starts the handoff, which links them into the launch folder and runs the command."""
    import launcher_accounts as accounts
    account = accounts.environment(profile)
    for key in ('BOM_AUTH_SCOPE', 'BOM_XODUS_PROFILE'):
        env.pop(key, None)
        if key in account:
            env[key] = account[key]
    env['BOM_DUNGEONS_HANDOFF'] = json.dumps({
        'command': [str(part) for part in command], 'cwd': str(cwd), 'mirror': str(folder), 'source': record['path'],
        # macOS drops DYLD_* on the way through Xodus and /usr/bin/env; the handoff puts them back
        'dyld': {key: value for key, value in env.items() if key.startswith('DYLD_')}})
    return [str(engine()), 'run', record['path'], str(HANDOFF)]


class StoreBroker:
    """Answer a running game's Store licence-token requests (XStoreQueryLicenseTokenAsync, patches/gdk/0013).

    WineGDK writes <name>.request into the folder WINEGDK_STORE_BROKER names: the game's custom string, then one
    Store product ID per line. This answers with <name>.token (what Microsoft's licensing service issues for the
    profile's account and the game's own Store product) or <name>.error. Tokens are credentials: nothing here logs
    one, and the folder is private to the user and emptied when the game stops.
    """
    INTERVAL = 0.1

    def __init__(self, game, identifier, folder, emit=print, mint=None, store_scope=None):
        import threading
        self.parent = PRODUCTS[game]
        self.identifier, self.folder, self.emit = identifier, Path(folder), emit
        self.store_scope = store_scope
        self._mint = mint
        self._stop = threading.Event()
        self._thread = None

    def environment(self):
        return {'WINEGDK_STORE_BROKER': 'Z:' + str(self.folder).replace('/', '\\')}

    def mint(self, products, custom):
        if self._mint:
            return self._mint(products, custom)
        import launcher_auth
        return launcher_auth.license_token(self.identifier, self.parent, products, custom,
                                           store_scope=self.store_scope)

    @staticmethod
    def _write(path, text):
        temporary = path.with_name(path.name + '.part')
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, 'w') as handle:
            handle.write(text)
        os.replace(temporary, path)

    def answer(self, request):
        """Handle one request file; returns whether a token was issued."""
        base = request.with_suffix('')
        try:
            lines = request.read_text(errors='strict').split('\n')
        except (OSError, UnicodeDecodeError):
            lines = []
        request.unlink(missing_ok=True)
        custom, products = (lines[0], [line for line in lines[1:] if line]) if lines else ('', [])
        try:
            token = self.mint(products, custom)
        except RuntimeError as error:
            self.emit('Store licence token for the game failed: ' + str(error))
            self._write(base.with_suffix('.error'), 'error\n')
            return False
        self._write(base.with_suffix('.token'), token)
        self.emit('Store licence token issued for ' + str(len(products)) + ' product' + ('' if len(products) == 1 else 's')
                  + '.')
        return True

    def poll(self):
        for request in sorted(self.folder.glob('license-*.request')):
            self.answer(request)

    def _run(self):
        while not self._stop.wait(self.INTERVAL):
            try:
                self.poll()
            except OSError:
                pass

    def start(self):
        import threading
        if self.folder.exists():
            shutil.rmtree(self.folder)
        self.folder.mkdir(parents=True, mode=0o700)
        self._thread = threading.Thread(target=self._run, name='store-broker', daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        shutil.rmtree(self.folder, ignore_errors=True)


def store_broker(game, profile, record, env):
    """Start answering the game's Store licence-token requests for a Microsoft Store or Xbox PC installation signed in
    with unified sign-in, adding its folder to env; None for a Steam build or without an account."""
    import launcher_accounts as accounts
    import launcher_auth
    identifier = accounts.resolve(profile)
    if record.get('steam') or not record.get('gdk') or game not in PRODUCTS or not identifier or not launcher_auth.enabled():
        return None
    broker = StoreBroker(game, identifier, DATA / 'dungeons' / 'store-broker' / game,
                         emit=lambda message: print(message, flush=True),
                         store_scope=accounts.store_scope(profile)).start()
    env.update(broker.environment())
    return broker


def uninstall(game):
    """Take the game out of Blockintosh. A download Blockintosh made is deleted (its folder must match the download
    record and hold Xodus's package); an installation the player located is only forgotten, its folder untouched.
    Saves, settings and the game's prefix are kept. Returns what was done: 'deleted' or 'forgotten'."""
    import launcher_dungeons as dungeons
    from launcher_profiles import atomic_json
    dungeons.require_game(game)
    located = dungeons._locations().get(game)
    entries = downloads()
    entry = entries.get(game) if isinstance(entries.get(game), dict) else None
    action = 'forgotten'
    if entry and entry.get('path') and (not located or Path(located) == Path(entry['path'])):
        folder = Path(entry['path'])
        if folder.is_dir():
            if not (folder / STREAMING).is_file() or folder.is_symlink():
                raise RuntimeError('Blockintosh did not download ' + str(folder) + ', so it will not delete it.')
            shutil.rmtree(folder)
        entries.pop(game, None)
        atomic_json(DOWNLOADS, entries)
        action = 'deleted'
    dungeons.forget(game)
    shutil.rmtree(dungeons.STATE / 'mirror' / game, ignore_errors=True)
    return action
