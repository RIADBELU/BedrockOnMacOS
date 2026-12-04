"""LeviLamina's release index: reading tooth.json and lip.toml, the Minecraft build each release supports, and
choosing a release for a build (upgrade or downgrade)."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import launcher_enhancements as enhancements
import launcher_levilamina as levilamina
from levilamina_fixture import DEFAULT, offline_index, release

# as LeviLamina v26.60.5 tags it (trimmed): the default variant is the server build, "client" the client build
TOOTH = json.dumps({'format_version': 3, 'tooth': 'github.com/LiteLDev/LeviLamina', 'version': '26.60.5', 'variants': [
    {'platform': 'win-x64', 'dependencies': {'github.com/LiteLDev/bds': '1.26.60',
                                             'github.com/LiteLDev/bedrock-runtime-data': '26.60.6-server.12'},
     'assets': [{'type': 'zip', 'urls': ['https://{{tooth}}/releases/download/v{{version}}/levilamina-v{{version}}-server-release-windows-x64.zip'],
                 'placements': [{'type': 'dir', 'src': 'LeviLamina/', 'dest': 'mods/LeviLamina/'}]}]},
    {'label': 'client', 'platform': 'win-x64',
     'dependencies': {'github.com/LiteLDev/CrashLogger': '1.4.*', 'github.com/LiteLDev/PreLoader': '1.16.8',
                      'github.com/LiteLDev/bedrock-runtime-data': '26.60.5-client.12'},
     'assets': [{'type': 'zip', 'urls': ['https://{{tooth}}/releases/download/v{{version}}/levilamina-v{{version}}-client-release-windows-x64.zip'],
                 'placements': [{'type': 'dir', 'src': 'LeviLamina/', 'dest': 'mods/LeviLamina/'}]}]}]})

# as LeviLamina v26.60.12 tags it (trimmed): one default variant with an entry per side
LIP = '''format = 4
id = "github.com/LiteLDev/LeviLamina"
version = "26.60.12"

[[variants.""]]
side = "server"
platform = "win-x64"

[variants."".deps]
"github.com/LiteLDev/bds" = "1.26.60"
"github.com/LiteLDev/bedrock-runtime-data" = "26.60.6-server.19"

[[variants."".assets]]
type = "zip"
urls = ["https://{{id}}/releases/download/v{{version}}/levilamina-v{{version}}-server-release-windows-x64.zip"]
place = [{ src = "LeviLamina/", dest = "mods/LeviLamina/" }]

[[variants.""]]
side = "client"
platform = "win-x64"

[variants."".deps]
"github.com/LiteLDev/CrashLogger" = "1.4.*"
"github.com/LiteLDev/PreLoader" = "1.16.8"
"github.com/LiteLDev/bedrock-runtime-data" = "26.60.5-client.20"

[[variants."".assets]]
type = "zip"
urls = ["https://{{id}}/releases/download/v{{version}}/levilamina-v{{version}}-client-release-windows-x64.zip"]
place = [{ src = "LeviLamina/", dest = "mods/LeviLamina/" }]
'''

# a release from before LeviLamina had a client build
SERVER_ONLY = json.dumps({'format_version': 3, 'version': '1.7.7', 'variants': [
    {'platform': 'win-x64', 'dependencies': {'github.com/LiteLDev/bds': '1.21.124'},
     'assets': [{'type': 'zip', 'urls': ['https://{{tooth}}/releases/download/v{{version}}/levilamina-release-windows-x64.zip'],
                 'placements': []}]}]})


def github_release(tag, client=True, prerelease=False, digest='b' * 64):
    version = tag[1:]
    names = (['levilamina-v%s-client-release-windows-x64.zip' % version] if client else []) + \
        ['levilamina-v%s-server-release-windows-x64.zip' % version]
    return {'tag_name': tag, 'prerelease': prerelease, 'draft': False, 'published_at': '2026-11-30T10:00:00Z',
            'html_url': 'https://github.com/LiteLDev/LeviLamina/releases/tag/' + tag,
            'assets': [{'name': n, 'browser_download_url': 'https://github.com/LiteLDev/LeviLamina/releases/download/%s/%s' % (tag, n),
                        'digest': 'sha256:' + digest} for n in names]}


class VersionTests(unittest.TestCase):
    def test_versions_sort_numerically_with_prereleases_first(self):
        ordered = ['1.8.0-rc.1', '1.8.0-rc.2', '1.8.0', '1.9.9', '26.10.0', '26.60.5', '26.60.12']
        self.assertEqual(sorted(reversed(ordered), key=levilamina.version_key), ordered)
        self.assertLess(levilamina.version_key('26.60.5-client.9'), levilamina.version_key('26.60.5-client.20'))

    def test_dependency_specs(self):
        self.assertTrue(levilamina.matches_spec('1.4.3', '1.4.*'))
        self.assertFalse(levilamina.matches_spec('1.5.0', '1.4.*'))
        self.assertFalse(levilamina.matches_spec('1.4.4-rc.1', '1.4.*'))
        self.assertTrue(levilamina.matches_spec('1.16.8', '1.16.8'))
        self.assertFalse(levilamina.matches_spec('1.16.9', '1.16.8'))
        self.assertTrue(levilamina.matches_spec('26.60.5-client.20', '26.60.5-client.20'))
        self.assertTrue(levilamina.matches_spec('v3.9.3', '3.9.*'))

    def test_runtime_data_names_the_minecraft_build(self):
        self.assertEqual(levilamina.game_for_runtime_data('26.60.5-client.20'), '1.26.60.5')
        self.assertEqual(levilamina.game_for_runtime_data('26.51.1-client.3'), '1.26.51.1')
        self.assertEqual(levilamina.game_for_runtime_data('1.21.132-client.11'), '1.21.132')
        for other in ('26.60.6-server.19', '', None, '1.4.*', 'client'):
            self.assertIsNone(levilamina.game_for_runtime_data(other))

    def test_a_release_supports_its_build_to_the_precision_published(self):
        self.assertTrue(levilamina.supports('1.26.60.5', '1.26.60.5'))
        self.assertFalse(levilamina.supports('1.26.60.5', '1.26.60.1'))
        self.assertFalse(levilamina.supports('1.26.60.5', '1.26.60.50'))
        self.assertTrue(levilamina.supports('1.21.132', '1.21.132.1'))
        self.assertFalse(levilamina.supports('1.21.132', '1.21.13.2'))
        self.assertFalse(levilamina.supports(None, '1.26.60.5'))


class ManifestTests(unittest.TestCase):
    def test_tooth_json_client_variant(self):
        entry = levilamina.release_entry(github_release('v26.60.5'), 'tooth.json', TOOTH)
        self.assertEqual(entry['gameVersion'], '1.26.60.5')
        self.assertEqual(entry['runtimeData'], '26.60.5-client.12')
        self.assertEqual(entry['serverVersion'], '1.26.60')
        self.assertEqual(entry['asset']['url'], 'https://github.com/LiteLDev/LeviLamina/releases/download/v26.60.5/levilamina-v26.60.5-client-release-windows-x64.zip')
        self.assertEqual(entry['asset']['sha256'], 'b' * 64)
        self.assertNotIn('github.com/LiteLDev/bds', entry['dependencies'])
        self.assertTrue(levilamina.installable(entry))

    def test_lip_toml_client_side_of_the_default_variant(self):
        entry = levilamina.release_entry(github_release('v26.60.12'), 'lip.toml', LIP)
        self.assertEqual(entry['gameVersion'], '1.26.60.5')
        self.assertEqual(entry['runtimeData'], '26.60.5-client.20')
        self.assertEqual(entry['serverVersion'], '1.26.60')
        self.assertEqual(entry['dependencies']['github.com/LiteLDev/CrashLogger'], '1.4.*')
        self.assertTrue(entry['asset']['url'].endswith('/v26.60.12/levilamina-v26.60.12-client-release-windows-x64.zip'))
        manifest = levilamina.parse_manifest('lip.toml', LIP)
        self.assertEqual(levilamina.client_variant(manifest)['assets'][0]['placements'],
                         [{'src': 'LeviLamina/', 'dest': 'mods/LeviLamina/', 'type': None}])

    def test_dependency_variants(self):
        manifest = levilamina.parse_manifest('tooth.json', json.dumps({'format_version': 3, 'variants': [
            {'platform': 'win-x64', 'assets': [{'type': 'zip', 'urls': ['server']}]},
            {'label': 'client', 'platform': 'win-x64', 'assets': [{'type': 'zip', 'urls': ['client']}]}]}))
        # "#client" picks the client label; a plain dependency, the default variant
        self.assertEqual(levilamina.client_variant(manifest, 'client')['assets'][0]['urls'], ['client'])
        self.assertEqual(levilamina.client_variant(manifest, '')['assets'][0]['urls'], ['server'])
        self.assertEqual(levilamina.split_dependency('github.com/LiteLDev/CrashLogger#client'), ('LiteLDev/CrashLogger', 'client'))
        for other in ('github.com/someone/CrashLogger', 'github.com/LiteLDev/../x', 'gitlab.com/LiteLDev/x'):
            with self.assertRaises(RuntimeError):
                levilamina.split_dependency(other)

    def test_server_only_and_unreadable_releases_have_no_client_build(self):
        for name, text in (('tooth.json', SERVER_ONLY), ('tooth.json', '{broken'), ('lip.toml', 'format = ['), (None, None)):
            entry = levilamina.release_entry(github_release('v1.7.7', client=False), name, text)
            self.assertIsNone(entry['gameVersion'])
            self.assertFalse(levilamina.installable(entry))
        self.assertEqual(levilamina.release_entry(github_release('v1.7.7', client=False), 'tooth.json', SERVER_ONLY)['serverVersion'], '1.21.124')

    def test_a_listed_asset_missing_from_the_release_is_not_installable(self):
        published = github_release('v26.60.12'); published['assets'] = published['assets'][1:]
        entry = levilamina.release_entry(published, 'lip.toml', LIP)
        self.assertFalse(entry['asset']['available'])
        self.assertFalse(levilamina.installable(entry))


class IndexTests(unittest.TestCase):
    def github(self, releases, manifests):
        requests = []
        def fetch(url, limit):
            requests.append(url)
            if url.startswith('https://api.github.com/repos/LiteLDev/LeviLamina/releases?'):
                page = int(url.rsplit('=', 1)[1])
                return json.dumps(releases[(page - 1) * 100:page * 100]).encode()
            tag, name = url.split('/LiteLDev/LeviLamina/')[1].split('/')
            if (tag, name) in manifests:
                return manifests[(tag, name)].encode()
            raise enhancements.NotFound(url)
        return fetch, requests

    def test_every_release_is_listed_with_its_build_newest_first(self):
        releases = [github_release('v26.60.12'), github_release('v26.32.4'), github_release('v26.60.5'),
                    github_release('v1.7.7', client=False)]
        releases += [github_release('v0.%d.0' % n, client=False, prerelease=True) for n in range(120)]
        manifests = {('v26.60.12', 'lip.toml'): LIP, ('v26.60.5', 'tooth.json'): TOOTH,
                     ('v26.32.4', 'tooth.json'): TOOTH.replace('26.60.5-client.12', '26.32.2-client.6'),
                     ('v1.7.7', 'tooth.json'): SERVER_ONLY}
        fetch, requests = self.github(releases, manifests)
        index = levilamina.build_index(fetch=fetch)
        self.assertEqual(len(index['releases']), 124)  # both pages
        self.assertEqual([e['version'] for e in index['releases'][:4]], ['26.60.12', '26.60.5', '26.32.4', '1.7.7'])
        self.assertEqual([e['version'] for e in levilamina.compatible(index, '1.26.60.5')], ['26.60.12', '26.60.5'])
        self.assertEqual(levilamina.supported_games(index)[1], {'gameVersion': '1.26.32.2', 'releases': 1, 'newest': '26.32.4'})
        # a known tag's manifest is not read again; the listing's digests are
        releases[0]['assets'][0]['digest'] = 'sha256:' + 'c' * 64
        fetch, requests = self.github(releases, manifests)
        again = levilamina.build_index(index, fetch=fetch)
        self.assertFalse(any('raw.githubusercontent.com' in url and 'v26.' in url for url in requests))
        self.assertEqual(again['releases'][0]['asset']['sha256'], 'c' * 64)

    def test_choosing_upgrading_and_downgrading(self):
        index = {'releases': DEFAULT}
        self.assertEqual(levilamina.recommended(index, '1.26.60.5')['version'], '26.60.12')
        self.assertEqual(levilamina.choose(index, '1.26.60.5', '26.60.5')['version'], '26.60.5')
        self.assertEqual(levilamina.choose(index, '1.21.132.1')['version'], '1.9.9')
        with self.assertRaisesRegex(RuntimeError, 'made for Minecraft 1.26.51.1, not 1.26.60.5'):
            levilamina.choose(index, '1.26.60.5', '26.51.9')
        with self.assertRaisesRegex(RuntimeError, 'not a known release'):
            levilamina.choose(index, '1.26.60.5', '26.99.0')
        with self.assertRaisesRegex(RuntimeError, 'No LeviLamina release supports Minecraft 1.26.70.1. The newest LeviLamina supports Minecraft 1.26.60.5.'):
            levilamina.choose(index, '1.26.70.1')
        # a pre-release is recommended only when nothing else supports the build
        self.assertEqual(levilamina.recommended(index, '1.21.124.2')['version'], '1.8.0-rc.2')
        index = {'releases': [release('26.60.13', '26.60.5-client.21', prerelease=True)] + DEFAULT}
        self.assertEqual(levilamina.recommended(index, '1.26.60.5')['version'], '26.60.12')
        picker = levilamina.versions(index, '1.26.60.5', installed='26.60.5')
        self.assertEqual(picker['recommended'], '26.60.12')
        self.assertEqual([r['version'] for r in picker['releases']], ['26.60.13', '26.60.12', '26.60.5'])
        self.assertTrue(picker['releases'][0]['prerelease'])
        self.assertIsNone(picker['detail'])
        unsupported = levilamina.versions(index, '1.26.70.1')
        self.assertEqual(unsupported['releases'], [])
        self.assertEqual(unsupported['requiresGame'], '1.26.60.5')

    def test_refreshing_keeps_what_is_on_disk_when_github_fails(self):
        with offline_index(fetched=time.time() - 7 * 3600) as folder:
            with patch.object(levilamina, 'build_index') as build:
                index, error = levilamina.load_index()
                build.assert_not_called()
            self.assertEqual(len(index['releases']), len(DEFAULT))
            with patch.object(levilamina, 'build_index', side_effect=RuntimeError('offline')):
                index, error = levilamina.load_index('auto')
            self.assertEqual(error, 'offline')
            self.assertEqual(len(index['releases']), len(DEFAULT))
            fresh = {'schema': levilamina.SCHEMA, 'fetched': time.time(), 'releases': DEFAULT[:1]}
            with patch.object(levilamina, 'build_index', return_value=fresh):
                index, error = levilamina.load_index('auto')
            self.assertIsNone(error)
            self.assertTrue((folder / 'cache.json').is_file())
            # the launcher's newer copy wins over the shipped one; not stale, so no refresh
            with patch.object(levilamina, 'build_index') as build:
                index, _ = levilamina.load_index('auto')
                build.assert_not_called()
            self.assertEqual(len(index['releases']), 1)

    def test_the_shipped_index_lists_real_releases_with_their_builds(self):
        index = json.loads((Path(__file__).resolve().parents[1] / levilamina.SNAPSHOT).read_text())
        self.assertEqual(index['schema'], levilamina.SCHEMA)
        found = {e['version']: e for e in index['releases']}
        self.assertEqual(found['26.60.5']['gameVersion'], '1.26.60.5')
        self.assertEqual(found['1.9.9']['gameVersion'], '1.21.132')
        self.assertIsNone(found['1.7.7']['gameVersion'])
        # the version Blockintosh pinned before the index keeps its pinned checksum
        pins = json.loads((Path(__file__).resolve().parents[1] / 'sources.lock.json').read_text())['levilamina_client_downloads']
        self.assertEqual(pins[found['26.60.5']['asset']['url']]['sha256'], found['26.60.5']['asset']['sha256'])
        for entry in index['releases']:
            if levilamina.installable(entry):
                self.assertRegex(entry['asset']['sha256'] or '', r'^[0-9a-f]{64}$', entry['version'])


class SwitchTests(unittest.TestCase):
    def setUp(self):
        index = offline_index(); index.__enter__(); self.addCleanup(index.__exit__, None, None, None)

    def test_changing_version_keeps_mods_settings_and_state(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); prefix, game = root / 'prefix', root / 'game'
            game.mkdir()
            (game / 'AppxManifest.xml').write_text('<Package><Identity Version="1.26.6005.0"/></Package>')
            installed = []
            def payload(destination, chosen):
                installed.append(chosen['version'])
                enhancements.write_files(destination, {'PreLoader.dll': chosen['version'].encode(), 'PeEditor.exe': b'e',
                                                       'bedrock_runtime_data': b'd', 'mods/LeviLamina/manifest.json': b'{}',
                                                       'mods/LeviLamina/config/config.json': b'{"default": true}'})
                return {'LeviLamina': chosen['version']}
            with patch.object(enhancements, 'levi_payload', side_effect=payload):
                enhancements.install(prefix, game, '1.26.60.5', 'levilamina', loader_version='26.60.5')
                current = enhancements.root_for(prefix, game, 'levilamina')
                (current / 'payload/mods/LeviLamina/config/config.json').write_text('{"mine": true}')
                enhancements.write_files(current / 'payload/mods', {'arke/manifest.json': b'{}', 'arke/settings.txt': b'kept'})
                (current / enhancements.SESSIONS).write_text('[]')
                enhancements.set_enabled(prefix, game, 'levilamina', False)
                item = enhancements.status(prefix, game, '1.26.60.5')['items'][0]
                self.assertEqual((item['version'], item['recommended'], item['updateAvailable']), ('26.60.5', '26.60.12', True))
                with self.assertRaisesRegex(RuntimeError, 'Remove the existing'):
                    enhancements.install(prefix, game, '1.26.60.5', 'levilamina', loader_version='26.60.12')
                enhancements.install(prefix, game, '1.26.60.5', 'levilamina', replace=True)  # the recommended one
            self.assertEqual(installed, ['26.60.5', '26.60.12'])
            receipt = json.loads((current / 'receipt.json').read_text())
            self.assertEqual((receipt['version'], receipt['loaderGameVersion'], receipt['gameVersion']), ('26.60.12', '1.26.60.5', '1.26.60.5'))
            self.assertEqual((current / 'payload/PreLoader.dll').read_bytes(), b'26.60.12')
            self.assertEqual((current / 'payload/mods/arke/settings.txt').read_bytes(), b'kept')
            self.assertEqual((current / 'payload/mods/LeviLamina/config/config.json').read_text(), '{"mine": true}')
            self.assertTrue((current / enhancements.SESSIONS).is_file())
            item = enhancements.status(prefix, game, '1.26.60.5')['items'][0]
            self.assertEqual((item['version'], item['enabled'], item['updateAvailable']), ('26.60.12', False, False))

    def test_a_failed_switch_leaves_the_installed_release(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); prefix, game = root / 'prefix', root / 'game'
            game.mkdir()
            def payload(destination, chosen):
                if chosen['version'] != '26.60.5':
                    raise RuntimeError('The LeviLamina release failed its SHA-256 check.')
                enhancements.write_files(destination, {'PreLoader.dll': b'old'})
            with patch.object(enhancements, 'levi_payload', side_effect=payload):
                enhancements.install(prefix, game, '1.26.60.5', 'levilamina', loader_version='26.60.5')
                with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
                    enhancements.install(prefix, game, '1.26.60.5', 'levilamina', replace=True, loader_version='26.60.12')
                with self.assertRaisesRegex(RuntimeError, 'made for Minecraft 1.26.51.1'):
                    enhancements.install(prefix, game, '1.26.60.5', 'levilamina', replace=True, loader_version='26.51.9')
            current = enhancements.root_for(prefix, game, 'levilamina')
            self.assertEqual(json.loads((current / 'receipt.json').read_text())['version'], '26.60.5')
            self.assertEqual((current / 'payload/PreLoader.dll').read_bytes(), b'old')


if __name__ == '__main__':
    unittest.main()
