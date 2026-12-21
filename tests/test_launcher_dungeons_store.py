"""Minecraft Dungeons from the Microsoft Store: what the account can install, the download, and the licensed launch."""
import base64
import datetime
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dungeons as dungeons
import launcher_dungeons_store as store

spec = importlib.util.spec_from_file_location('dungeons_handoff', Path(__file__).resolve().parents[1] / 'scripts/dungeons-handoff.py')
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)

CATALOG = {'Products': [{'DisplaySkuAvailabilities': [{
    'Sku': {'Properties': {'Packages': [
        {'PlatformDependencies': [{'PlatformName': 'Windows.Desktop'}], 'MaxDownloadSizeInBytes': 5856731136},
        {'PlatformDependencies': [{'PlatformName': 'Windows.Xbox'}], 'MaxDownloadSizeInBytes': 9}]}},
    'Availabilities': [{'LicensingData': {'SatisfyingEntitlementKeys': [
        {'EntitlementKeys': ['big:9P8MK4NC0LJB:0010', 'big:9NB6BVL3MTG4:0010']},
        {'EntitlementKeys': ['big:CFQ7TTC0KGQ8:0001']}, {'EntitlementKeys': ['big:CFQ7TTC0P85B:0001']},
        {'EntitlementKeys': ['big:CFQ7TTC0XXXX:0001', 'nonsense']}]}}]}]}]}
FUTURE = '2099-01-08T00:00:00+00:00'


class AccessTests(unittest.TestCase):
    def test_the_catalog_names_the_granting_products_the_passes_and_the_pc_package_size(self):
        with patch.object(store, '_fetch', return_value=CATALOG):
            found = store.catalog('dungeons')
        self.assertEqual(found['product'], '9P8MK4NC0LJB')
        self.assertEqual(found['granting'], ['9NB6BVL3MTG4', '9P8MK4NC0LJB'])
        self.assertEqual(found['passes'], ['CFQ7TTC0KGQ8', 'CFQ7TTC0P85B'])   # an unknown CFQ7 pass is neither
        self.assertEqual(found['size'], 5856731136)

    def test_only_active_entitlements_count(self):
        now = datetime.datetime(2026, 11, 29, tzinfo=datetime.timezone.utc)
        self.assertTrue(store._active({'status': 'Active', 'endDate': '9999-12-31T23:59:59.9999999+00:00'}, now))
        self.assertTrue(store._active({'status': 'Active', 'endDate': '2027-01-08T00:00:00+00:00'}, now))
        self.assertFalse(store._active({'status': 'Active', 'endDate': '2026-01-08T00:00:00+00:00'}, now))
        self.assertFalse(store._active({'status': 'Expired', 'endDate': FUTURE}, now))
        self.assertFalse(store._active({'status': 'Active', 'endDate': 'soon'}, now))

    def test_a_game_through_a_pass_is_not_owned(self):
        granting = {'9P8MK4NC0LJB', '9NB6BVL3MTG4'}
        bought = {'productId': '9NB6BVL3MTG4', 'status': 'Active', 'endDate': '9999-12-31T23:59:59+00:00'}
        through_pass = {**bought, 'recurrenceId': 'r', 'endDate': FUTURE}
        self.assertTrue(store.owned([bought], granting))
        self.assertFalse(store.owned([through_pass], granting))
        self.assertFalse(store.owned([{**bought, 'productId': '9NBLGGH2JHXJ'}], granting))

    def test_access_reports_a_game_pass_member_who_hasnt_bought_it(self):
        def items(authorization, query, pages=20):
            self.assertEqual(authorization, 'XBL3.0 x=uhs;token')
            if query.get('productKinds') == ['Game']:
                return [{'productId': '9NBLGGH2JHXJ', 'status': 'Active', 'endDate': '9999-12-31T00:00:00+00:00'}]
            if query['productSkuIds'] == [{'productId': 'CFQ7TTC0KGQ8'}]:
                return [{'productId': '9NBLGGH2JHXJ', 'status': 'Active', 'endDate': FUTURE, 'recurrenceId': 'r'}]
            return []
        with patch.object(store, '_fetch', return_value=CATALOG), \
             patch.object(store, '_authorization', return_value='XBL3.0 x=uhs;token'), \
             patch.object(store, '_items', side_effect=items), \
             patch.object(store, 'licence_end', return_value=None):
            found = store.access('dungeons', 'default')
        self.assertEqual((found['owned'], found['gamePass'], found['passes']), (False, True, ['PC Game Pass']))
        self.assertEqual(found['storeURL'], 'https://apps.microsoft.com/detail/9P8MK4NC0LJB')

    @staticmethod
    def licence(products, encode_claim=False):
        claim = json.dumps({'licensableProducts': products, 'tokenVersion': 1})
        if encode_claim:
            claim = base64.b64encode(claim.encode()).decode()
        body = base64.urlsafe_b64encode(json.dumps({'LicenseTokenClaim': claim}).encode()).decode().rstrip('=')
        return 'header.' + body + '.signature'

    def access_with_licence(self, licence, catalog=CATALOG):
        # Minecraft's title token: the collection lists Minecraft alone, and no pass that includes the game
        def items(authorization, query, pages=20):
            return [{'productId': '9NBLGGH2JHXJ', 'status': 'Active', 'endDate': '9999-12-31T00:00:00+00:00'}] \
                if query.get('productKinds') == ['Game'] else []
        token = self.licence(licence)
        with patch.object(store, '_fetch', return_value=catalog), \
             patch.object(store, '_authorization', return_value='XBL3.0 x=uhs;token'), \
             patch.object(store, '_items', side_effect=items), \
             patch('launcher_accounts.resolve', return_value='account'), \
             patch('launcher_accounts.store_scope', return_value='profile-store'), \
             patch('launcher_auth.license_token', return_value=token) as asked:
            found = store.access('dungeons', 'default')
        asked.assert_called_once_with('account', '9P8MK4NC0LJB', ['9P8MK4NC0LJB'],
                                      store_scope='profile-store')
        return found['owned'], found['passes']

    def test_a_licence_the_collection_cant_see_is_a_purchase_or_a_pass_by_when_it_ends(self):
        dungeons = {'productId': '9P8MK4NC0LJB', 'skuId': '0010'}
        starter = json.loads(json.dumps(CATALOG))
        starter['Products'][0]['DisplaySkuAvailabilities'][0]['Availabilities'][0]['LicensingData'][
            'SatisfyingEntitlementKeys'].append({'EntitlementKeys': ['big:CFQ7TTC10QFD:0002']})
        # bought on its own (Minecraft Legends): the licence never ends
        self.assertEqual(self.access_with_licence([{**dungeons, 'endDate': '9999-12-31T23:59:59.9999999+00:00'}]),
                         (True, []))
        # Xbox Game Pass (Starter Edition)'s 99-year licence
        self.assertEqual(self.access_with_licence([{**dungeons, 'endDate': '2125-12-27T00:00:00+00:00'}], starter),
                         (False, ['Xbox Game Pass (Starter Edition)']))
        # a membership's licence, from a pass the collection didn't show
        self.assertEqual(self.access_with_licence([{**dungeons, 'endDate': FUTURE}]), (False, ['Xbox Game Pass']))
        # no licence, an ended one, or another product's
        self.assertEqual(self.access_with_licence([]), (False, []))
        self.assertEqual(self.access_with_licence([{**dungeons, 'endDate': '2020-01-01T00:00:00+00:00'}]), (False, []))
        self.assertEqual(self.access_with_licence([{**dungeons, 'productId': '9MXC54R0LV8Q', 'endDate': FUTURE}]),
                         (False, []))

    def test_the_licence_is_read_from_its_claims_and_a_failure_leaves_the_collection_answer(self):
        legends = {'productId': '9N98Z825TNFW', 'skuId': '0010', 'endDate': '9999-12-31T23:59:59.9999999+00:00'}
        for encode in (False, True):
            with patch('launcher_accounts.resolve', return_value='account'), \
                 patch('launcher_accounts.store_scope', return_value='profile-store'), \
                 patch('launcher_auth.license_token', return_value=self.licence([legends], encode)):
                self.assertEqual(store.licence_end('legends', 'default').year, 9999)
        with patch('launcher_accounts.resolve', return_value='account'), \
             patch('launcher_accounts.store_scope', return_value='profile-store'), \
             patch('launcher_auth.license_token', side_effect=RuntimeError('Microsoft did not issue a licence token.')):
            self.assertIsNone(store.licence_end('legends', 'default'))
        with patch('launcher_accounts.resolve', return_value=None):
            self.assertIsNone(store.licence_end('legends', 'default'))
        self.assertEqual(store._licence_claims('not a token'), [])

    def test_reading_the_account_needs_a_signed_in_unified_account(self):
        with patch('launcher_accounts.resolve', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'Sign in'):
                store._authorization('default')


class DownloadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for module, name, value in ((store, 'INSTALLS', self.folder / 'installs'),
                                    (store, 'DOWNLOADS', self.folder / 'data/downloads.json'),
                                    (dungeons, 'STATE', self.folder / 'data'),
                                    (dungeons, 'LOCATIONS', self.folder / 'data/locations.json')):
            patcher = patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.access = {'game': 'dungeons', 'name': 'Minecraft Dungeons', 'product': '9P8MK4NC0LJB', 'owned': False,
                       'gamePass': True, 'passes': ['PC Game Pass'], 'size': 5856731136,
                       'storeURL': store.store_page('dungeons')}

    def streamed(self, lines=(), code=0, files=True):
        def run(command, *, env, on_line=None, **_):
            self.command, self.env = command, env
            if files:
                root = Path(command[3])
                (root / 'Dungeons/Binaries/Win64').mkdir(parents=True)
                (root / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe').write_bytes(b'encrypted')
                (root / 'MicrosoftGame.config').write_text('<Game><Identity Name="Microsoft.Lovika"/></Game>')
                (root / store.STREAMING).write_bytes(b'xvd')
            for line in lines:
                on_line(line)
            return code
        return patch('launcher_process.run_streamed', side_effect=run)

    def test_game_pass_downloads_the_pc_package_and_locates_it(self):
        with patch.object(store, 'access', return_value=self.access), self.streamed(), \
             patch('launcher_accounts.environment', return_value={'BOM_AUTH_SCOPE': 'scope'}):
            record = store.download('dungeons', 'default', 'gamepass')
        self.assertEqual(self.command[1:3], ['streaming', '9P8MK4NC0LJB'])
        self.assertEqual(self.env['BOM_XODUS_PACKAGE_PRODUCT'], '9P8MK4NC0LJB')   # no bundle redirect
        self.assertEqual(self.env['BOM_AUTH_SCOPE'], 'scope')
        self.assertEqual(record['store'], 'gamepass')
        status = dungeons.status()['dungeons']
        self.assertEqual((status['store'], status['encrypted'], status['gdk']), ('gamepass', True, True))

    def test_a_chosen_folder_gets_the_games_own_folder_and_is_offered_again(self):
        chosen = self.folder / 'External'
        chosen.mkdir()
        with patch.object(store, 'access', return_value=self.access), \
             patch('launcher_accounts.environment', return_value={}), self.streamed([], 1, files=False):
            with self.assertRaises(RuntimeError):
                store.download('dungeons', 'default', 'gamepass', chosen)
        self.assertEqual(Path(self.command[3]), chosen.resolve() / 'Minecraft Dungeons')
        self.assertEqual(store.default_folder('dungeons'), chosen.resolve())   # resume there
        self.assertIsNone(store.method_for('dungeons', chosen.resolve() / 'Minecraft Dungeons'))   # not finished
        # choosing the game's own folder again resumes in it
        self.assertEqual(store.install_folder('dungeons', chosen / 'Minecraft Dungeons'), chosen.resolve() / 'Minecraft Dungeons')
        with self.assertRaisesRegex(RuntimeError, 'existing folder'):
            store.install_folder('dungeons', self.folder / 'missing')
        self.assertEqual(store.install_folder('dungeons'), store.INSTALLS / 'dungeons')

    def test_uninstall_deletes_a_download_and_only_forgets_a_located_copy(self):
        with patch.object(store, 'access', return_value=self.access), self.streamed(), \
             patch('launcher_accounts.environment', return_value={}):
            record = store.download('dungeons', 'default', 'gamepass')
        folder = Path(record['path'])
        self.assertEqual(store.uninstall('dungeons'), 'deleted')
        self.assertFalse(folder.exists())
        self.assertEqual(store.downloads(), {})
        self.assertIsNone(dungeons.status()['dungeons'])
        # the player's own copy stays where it is
        copy = self.folder / 'copy'
        (copy / 'Dungeons/Binaries/Win64').mkdir(parents=True)
        (copy / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe').write_bytes(b'MZ')
        dungeons.locate('dungeons', copy)
        self.assertEqual(store.uninstall('dungeons'), 'forgotten')
        self.assertTrue((copy / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe').is_file())
        self.assertIsNone(dungeons.status()['dungeons'])

    def test_uninstall_refuses_to_delete_a_folder_blockintosh_did_not_download(self):
        folder = self.folder / 'not-ours'
        folder.mkdir()
        (folder / 'keep.txt').write_text('mine')
        store.DOWNLOADS.parent.mkdir(parents=True, exist_ok=True)
        store.DOWNLOADS.write_text(json.dumps({'dungeons': {'method': 'store', 'path': str(folder)}}))
        with self.assertRaisesRegex(RuntimeError, 'will not delete'):
            store.uninstall('dungeons')
        self.assertTrue((folder / 'keep.txt').is_file())

    def test_each_way_needs_what_it_says(self):
        with patch.object(store, 'access', return_value=self.access):
            with self.assertRaisesRegex(RuntimeError, "hasn't bought Minecraft Dungeons.*PC Game Pass"):
                store.download('dungeons', 'default', 'store')
        with patch.object(store, 'access', return_value={**self.access, 'gamePass': False, 'passes': [], 'owned': True}):
            with self.assertRaisesRegex(RuntimeError, 'no Game Pass membership'):
                store.download('dungeons', 'default', 'gamepass')
        with self.assertRaisesRegex(RuntimeError, 'Choose'):
            store.download('dungeons', 'default', 'steam')

    def test_failures_are_explained_and_the_partial_download_is_kept(self):
        for line, message in (('Error: not entitled to this content: no', 'licence'),
                              # Microsoft's device limit arrives as a refused licence, and is not one
                              ('Error: not entitled to this content: Device group is full, please remove a device',
                               'account.microsoft.com/devices/content'),
                              ('not enough free disk space on /Volumes/X', 'free space'),
                              ('not logged in: gone', 'Sign in again')):
            with patch.object(store, 'access', return_value=self.access), self.streamed([line], 1, files=False), \
                 patch('launcher_accounts.environment', return_value={}):
                with self.assertRaisesRegex(RuntimeError, message):
                    store.download('dungeons', 'default', 'gamepass')
        # kept as unfinished, so Download offers the same folder to resume
        self.assertIs(store.downloads()['dungeons']['complete'], False)
        self.assertIsNone(store.method_for('dungeons', store.INSTALLS / 'dungeons'))

    def test_a_located_installation_has_no_store_method(self):
        root = self.folder / 'copy'
        (root / 'Dungeons/Binaries/Win64').mkdir(parents=True)
        (root / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe').write_bytes(b'MZ')
        record = dungeons.locate('dungeons', root)
        self.assertEqual((record['store'], record['encrypted']), (None, False))

    def test_the_licensed_launch_runs_through_xodus_with_the_handoff(self):
        env = {'DYLD_INSERT_LIBRARIES': '/helper.dylib', 'BOM_AUTH_SCOPE': 'old'}
        with patch('launcher_accounts.environment', return_value={'BOM_AUTH_SCOPE': 'new'}), \
             patch.object(store, 'engine', return_value=Path('/engine')):
            command = store.licensed(['/host', '/mirror/x.exe'], env, 'default', {'path': '/games/dungeons'},
                                     Path('/mirror'), Path('/mirror/bin'))
        self.assertEqual(command, ['/engine', 'run', '/games/dungeons', str(store.HANDOFF)])
        spec = json.loads(env['BOM_DUNGEONS_HANDOFF'])
        self.assertEqual(spec['command'], ['/host', '/mirror/x.exe'])
        self.assertEqual(spec['dyld'], {'DYLD_INSERT_LIBRARIES': '/helper.dylib'})
        self.assertEqual(env['BOM_AUTH_SCOPE'], 'new')


class StoreBrokerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / 'broker'
        self.lines = []

    def test_a_licence_token_request_is_answered_with_the_games_own_product(self):
        calls = []
        def mint(products, custom):
            calls.append((products, custom))
            return 'eyJ.synthetic.token'
        broker = store.StoreBroker('dungeons2', 'id', self.folder, emit=self.lines.append, mint=mint)
        self.assertEqual(broker.parent, '9P5786PJB9RP')
        self.folder.mkdir()
        (self.folder / 'license-1-1.request').write_text('custom-id\n9P5786PJB9RP\n9MWC46DG1856\n')
        broker.poll()
        self.assertEqual(calls, [(['9P5786PJB9RP', '9MWC46DG1856'], 'custom-id')])
        self.assertEqual((self.folder / 'license-1-1.token').read_text(), 'eyJ.synthetic.token')
        self.assertFalse((self.folder / 'license-1-1.request').exists())
        self.assertNotIn('synthetic', ' '.join(self.lines))   # tokens are never logged
        self.assertEqual(broker.environment()['WINEGDK_STORE_BROKER'][:2], 'Z:')

    def test_a_refusal_answers_with_an_error(self):
        def mint(products, custom):
            raise RuntimeError('Microsoft did not issue a licence token.')
        broker = store.StoreBroker('dungeons2', 'id', self.folder, emit=self.lines.append, mint=mint)
        self.folder.mkdir()
        (self.folder / 'license-1-2.request').write_text('x\n9P5786PJB9RP\n')
        broker.poll()
        self.assertTrue((self.folder / 'license-1-2.error').exists())
        self.assertFalse((self.folder / 'license-1-2.token').exists())

    def test_the_folder_is_fresh_for_each_run_and_removed_after(self):
        broker = store.StoreBroker('dungeons2', 'id', self.folder, mint=lambda p, c: 't')
        self.folder.mkdir()
        (self.folder / 'license-9-9.token').write_text('stale')
        broker.start()
        self.assertEqual(list(self.folder.iterdir()), [])
        broker.stop()
        self.assertFalse(self.folder.exists())

    def test_steam_builds_get_no_broker(self):
        with patch('launcher_accounts.resolve', return_value='id'), patch('launcher_auth.enabled', return_value=True):
            self.assertIsNone(store.store_broker('dungeons2', 'default', {'steam': True, 'gdk': True}, {}))


class HandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def test_the_image_map_stays_inside_the_download(self):
        source = '/games/dungeons'
        found = handoff.entries('3:\\??\\Z:\\games\\dungeons\\Dungeons\\Binaries\\Win64\\Game.exe|4:\\??\\Z:\\GAMES\\dungeons\\Dungeons.exe', source)
        self.assertEqual(found, [(3, ('Dungeons', 'Binaries', 'Win64', 'Game.exe')), (4, ('Dungeons.exe',))])
        for bad in ('x:\\??\\Z:\\games\\dungeons\\a.exe', '3:\\??\\Z:\\elsewhere\\a.exe', '3:\\??\\Z:\\games\\dungeons\\..\\a.exe'):
            with self.assertRaises(SystemExit):
                handoff.entries(bad, source)

    def test_plaintext_replaces_only_the_mirrors_links_into_the_download(self):
        source, mirror, ram = self.folder / 'download', self.folder / 'mirror', self.folder / 'ram'
        (source / 'Engine/Binaries').mkdir(parents=True)
        (source / 'Engine/Binaries/Tool.exe').write_bytes(b'encrypted')
        (source / 'Dungeons.exe').write_bytes(b'encrypted')
        mirror.mkdir()
        (mirror / 'Engine').symlink_to(source / 'Engine')
        (mirror / 'Dungeons.exe').symlink_to(source / 'Dungeons.exe')
        (mirror / 'version.dll').symlink_to(self.folder)   # Blockintosh's own, left alone
        ram.mkdir()
        plaintext = ram / 'Tool.exe'
        plaintext.write_bytes(b'MZ plain')
        self.assertTrue(handoff.place(mirror, source, ('Engine', 'Binaries', 'Tool.exe'), plaintext))
        self.assertTrue(handoff.place(mirror, source, ('Dungeons.exe',), plaintext))
        self.assertFalse(handoff.place(mirror, source, ('version.dll',), plaintext))
        self.assertFalse(handoff.place(mirror, source, ('xgameruntime.dll',), plaintext))   # left out by the mirror
        self.assertEqual((mirror / 'Engine/Binaries/Tool.exe').read_bytes(), b'MZ plain')
        self.assertFalse((mirror / 'Engine').is_symlink())   # made real, so the download is untouched
        self.assertEqual((source / 'Engine/Binaries/Tool.exe').read_bytes(), b'encrypted')
        self.assertEqual((source / 'Dungeons.exe').read_bytes(), b'encrypted')
        self.assertTrue(os.path.samefile(mirror / 'version.dll', self.folder))


if __name__ == '__main__':
    unittest.main()
