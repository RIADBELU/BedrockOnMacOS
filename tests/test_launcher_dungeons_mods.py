"""Mod libraries for Minecraft Dungeons (CurseForge) and Dungeons II (Nexus Mods): installed into Blockintosh's data
folder, linked into the launch mirror, never into the player's game folder."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dungeons as dungeons
import launcher_dungeons_mods as mods
import launcher_nexus as nexus
from test_launcher_dungeons import installation


def archive(path, entries):
    with zipfile.ZipFile(path, 'w') as output:
        for name, data in entries.items():
            output.writestr(name, data)
    return path


class ModLibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for target, name, value in ((mods, 'LIBRARY', self.folder / 'data/mods'), (mods, 'REMOVED', self.folder / 'data/mods/.removed'),
                                    (dungeons, 'STATE', self.folder / 'data'), (dungeons, 'LOCATIONS', self.folder / 'data/locations.json'),
                                    (mods, 'game_running', lambda game: False)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        printing = patch('builtins.print')
        printing.start()
        self.addCleanup(printing.stop)

    def install(self, game, entries, project=1, file=1, name='Test mod', provider='curseforge'):
        source = archive(self.folder / ('mod-%d-%d.zip' % (project, file)), entries)
        return mods.install_files(game, source, {'provider': provider, 'project': project, 'file': file, 'name': name},
                                  label=name)

    def test_paks_are_found_wherever_the_archive_keeps_them(self):
        cases = [
            ({'Warden.pak': b'p', 'readme.txt': b'r'}, ['Warden.pak']),
            ({'TheWarden/TheWarden_P.pak': b'p', 'TheWarden/TheWarden_P.utoc': b'u', 'TheWarden/TheWarden_P.ucas': b'c',
              'TheWarden/TheWarden_P.neorune.json': b'{}', 'TheWarden/preview.png': b'i'},
             ['TheWarden/TheWarden_P.neorune.json', 'TheWarden/TheWarden_P.pak', 'TheWarden/TheWarden_P.ucas',
              'TheWarden/TheWarden_P.utoc']),
            # a ~mods folder keeps its layout, assets included (Custom Skins Loader's ~mods/skins)
            ({'Dungeons/Content/Paks/~mods/Skins.pak': b'p', 'Dungeons/Content/Paks/~mods/skins/steve.png': b'i',
              'README.md': b'r'}, ['Skins.pak', 'skins/steve.png']),
        ]
        for entries, expected in cases:
            with self.subTest(entries=list(entries)), tempfile.TemporaryDirectory() as temporary:
                found = mods.unpack(archive(self.folder / 'case.zip', entries), Path(temporary))
                self.assertEqual(sorted(found), expected)

    def test_script_loaders_program_files_and_incomplete_paks_are_refused(self):
        for entries, message in (({'ue4ss/Mods/x/main.lua': b'', 'x.pak': b''}, 'script loader'),
                                 ({'dwmapi.dll': b'', 'x.pak': b''}, 'script loader'),
                                 ({'Content/Paks/LogicMods/x.pak': b''}, 'script loader'),
                                 ({'x.pak': b'', 'x.utoc': b''}, 'incomplete'),
                                 ({'readme.txt': b''}, 'no .pak'),
                                 ({'a/x.pak': b'', 'b/x.pak': b''}, 'two files')):
            with self.subTest(entries=list(entries)), tempfile.TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(RuntimeError, message):
                    mods.unpack(archive(self.folder / 'bad.zip', entries), Path(temporary))

    def test_unsafe_archives_are_refused(self):
        with zipfile.ZipFile(self.folder / 'escape.zip', 'w') as output:
            output.writestr('../escape.pak', b'p')
        link = zipfile.ZipInfo('link.pak')
        link.external_attr = (0o120777 << 16)
        with zipfile.ZipFile(self.folder / 'link.zip', 'w') as output:
            output.writestr(link, 'target')
        for name in ('escape.zip', 'link.zip'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                with self.assertRaises(RuntimeError):
                    mods.unpack(self.folder / name, Path(temporary))
        self.assertFalse((self.folder / 'escape.pak').exists())

    @unittest.skipUnless(Path(mods.BSDTAR).is_file(), 'bsdtar')
    def test_7z_archives_extract_through_bsdtar(self):
        source = self.folder / 'src'
        (source / 'Mod').mkdir(parents=True)
        (source / 'Mod/Mod_P.pak').write_bytes(b'pak')
        subprocess.run([mods.BSDTAR, '--format', '7zip', '-cf', str(self.folder / 'mod.7z'), '-C', str(source), 'Mod'],
                       check=True)
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(list(mods.unpack(self.folder / 'mod.7z', Path(temporary))), ['Mod/Mod_P.pak'])

    def test_receipts_list_remove_and_collisions(self):
        identifier = self.install('dungeons', {'Warden.pak': b'pak'}, project=12, file=34, name='The Warden')
        self.assertEqual(identifier, 'curseforge-12-34')
        [record] = mods.installed('dungeons')
        self.assertEqual((record['name'], record['files'], record['project'], record['file'], record['size']),
                         ('The Warden', ['Warden.pak'], 12, 34, 3))
        receipt = json.loads((Path(record['path']) / mods.RECEIPT).read_text())
        self.assertEqual(receipt['provider'], 'curseforge')
        self.assertEqual(len(receipt['sha256']['Warden.pak']), 64)
        self.assertEqual(mods.installed('dungeons2'), [])   # each game has its own library
        with self.assertRaisesRegex(RuntimeError, 'already installed'):
            self.install('dungeons', {'Other.pak': b'p'}, project=12, file=34)
        with self.assertRaisesRegex(RuntimeError, 'already installed by The Warden'):
            self.install('dungeons', {'warden.PAK': b'p'}, project=13, file=1)
        recovered = Path(mods.remove('dungeons', identifier))
        self.assertEqual(mods.installed('dungeons'), [])
        self.assertTrue((recovered / identifier / 'Warden.pak').is_file())
        self.assertEqual(json.loads((recovered / 'removal.json').read_text())['name'], 'The Warden')
        with self.assertRaisesRegex(RuntimeError, 'no longer installed'):
            mods.remove('dungeons', identifier)
        with self.assertRaisesRegex(RuntimeError, 'no longer installed'):
            mods.remove('dungeons', '../../data')

    def test_dungeons_ii_paks_get_a_folder_of_their_own(self):
        self.install('dungeons2', {'Loader_P.pak': b'p', 'Loader_P.utoc': b'u', 'Loader_P.ucas': b'c'},
                     name='Blueprint Loader', provider='nexus')
        self.assertEqual(mods.installed('dungeons2')[0]['files'],
                         ['Blueprint Loader/Loader_P.pak', 'Blueprint Loader/Loader_P.ucas', 'Blueprint Loader/Loader_P.utoc'])

    def test_install_and_remove_need_the_game_closed(self):
        identifier = self.install('dungeons', {'A.pak': b'p'})
        with patch.object(mods, 'game_running', lambda game: game == 'dungeons'):
            with self.assertRaisesRegex(RuntimeError, 'Close Minecraft Dungeons first'):
                self.install('dungeons', {'B.pak': b'p'}, file=2)
            with self.assertRaisesRegex(RuntimeError, 'Close Minecraft Dungeons first'):
                mods.remove('dungeons', identifier)
            self.install('dungeons2', {'C.pak': b'p'}, provider='nexus')   # the other game is closed

    def test_the_launch_mirror_links_mods_without_changing_the_installation(self):
        root = installation(self.folder / 'game', steam=True)
        paks = root / 'Dungeons/Content/Paks'
        (paks / '~mods/skins').mkdir(parents=True)
        (paks / 'Dungeons-WindowsNoEditor.pak').write_bytes(b'base')
        (paks / '~mods/Mine.pak').write_bytes(b'player')
        (paks / '~mods/skins/alex.png').write_bytes(b'player skin')
        before = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        self.install('dungeons', {'~mods/Skins.pak': b'p', '~mods/skins/steve.png': b'i'}, project=1, name='Skins')
        self.install('dungeons', {'Warden/Warden.pak': b'w'}, project=2, name='Warden')
        record = dungeons.inspect('dungeons', root)
        with patch.object(dungeons, 'DUNGEONS_COMPAT', self.folder / 'missing.dll'):
            mirror, replaced = dungeons.mirror('dungeons', record)
        folder = mirror / mods.PAKS / mods.MODS_FOLDER
        self.assertIn('~mods', replaced)
        for path in (mirror / 'Dungeons/Content', mirror / mods.PAKS, folder, folder / 'skins'):
            self.assertFalse(path.is_symlink(), path)
        self.assertEqual((mirror / mods.PAKS / 'Dungeons-WindowsNoEditor.pak').read_bytes(), b'base')
        self.assertEqual((folder / 'Mine.pak').read_bytes(), b'player')
        self.assertEqual((folder / 'skins/alex.png').read_bytes(), b'player skin')
        self.assertEqual((folder / 'skins/steve.png').read_bytes(), b'i')
        self.assertEqual((folder / 'Skins.pak').read_bytes(), b'p')
        self.assertTrue((folder / 'Warden').is_symlink())   # a mod's own folder is linked whole
        self.assertEqual((folder / 'Warden/Warden.pak').read_bytes(), b'w')
        after = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        self.assertEqual(before, after)

    def test_game_folder_mods_are_listed_read_only(self):
        root = installation(self.folder / 'game', 'Microsoft.MinecraftDungeons2', agility=True)
        mods_folder = root / mods.PAKS / mods.MODS_FOLDER
        (mods_folder / 'BlueprintLoader').mkdir(parents=True)
        for suffix in ('.pak', '.utoc', '.ucas'):
            (mods_folder / 'BlueprintLoader' / ('BlueprintLoader_P' + suffix)).write_bytes(b'x')
        (mods_folder / 'BlueprintLoader/READ_THIS_FILE.txt').write_text('read me')
        (mods_folder / 'CustomSkinLoader/pak').mkdir(parents=True)
        (mods_folder / 'CustomSkinLoader/pak/CustomSkinLoader_P.pak').write_bytes(b'x')
        (mods_folder / 'Loose_P.pak').write_bytes(b'x')
        (mods_folder / 'Loose_P.sig').write_bytes(b'x')
        (mods_folder / 'WASDControls').mkdir()
        (mods_folder / 'WASDControls/WASDControls_P.pak').write_bytes(b'x')
        (mods_folder / 'Empty').mkdir()
        (mods_folder / '.DS_Store').write_bytes(b'')
        before = sorted(str(path) for path in root.rglob('*'))
        found = mods.game_folder_mods('dungeons2', root)
        self.assertEqual([(mod['name'], mod['provider']) for mod in found],
                         [('Blueprint Loader', 'game'), ('Custom Skin Loader', 'game'), ('Loose P', 'game'), ('WASD Controls', 'game')])
        self.assertEqual(found[0]['files'], ['BlueprintLoader/BlueprintLoader_P.pak', 'BlueprintLoader/BlueprintLoader_P.ucas',
                                             'BlueprintLoader/BlueprintLoader_P.utoc'])
        self.assertEqual(found[2]['files'], ['Loose_P.pak', 'Loose_P.sig'])
        self.assertEqual(sorted(str(path) for path in root.rglob('*')), before)
        # the same mod again from Blockintosh would only be skipped at launch: refused, naming the game folder's copy
        with patch.object(mods, 'game_folder_mods', lambda game: found):
            with self.assertRaisesRegex(RuntimeError, 'already in your game folder.*Blueprint Loader'):
                self.install('dungeons2', {'BlueprintLoader/BlueprintLoader_P.pak': b'p', 'BlueprintLoader/BlueprintLoader_P.utoc': b'u',
                                           'BlueprintLoader/BlueprintLoader_P.ucas': b'c'}, provider='nexus')
        self.assertEqual(mods.game_folder_mods('dungeons2', self.folder / 'nothing'), [])

    def test_dungeons_ii_mods_made_for_an_earlier_game_are_left_out(self):
        import launcher_iostore
        from test_launcher_iostore import container, game, package, script
        launcher_iostore._cache.clear()
        root = installation(self.folder / 'game', 'Microsoft.MinecraftDungeons2', agility=True)
        paks = root / mods.PAKS
        game(paks, [script(1), script(2)])

        def mod(name, imports):
            utoc = container(self.folder / 'built' / name / (name + '_P.utoc'),
                             [(launcher_iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Mods/' + name + '/ModActor', imports))])
            return {name + '/' + path.name: path.read_bytes() for path in utoc.parent.iterdir()} | {name + '/' + name + '_P.pak': b'p'}
        self.install('dungeons2', mod('ItemStats', [script(1), script(9)]), project=30, name='Item Stats', provider='nexus')
        self.install('dungeons2', mod('BlueprintLoader', [script(1), script(2)]), project=2, name='Blueprint Loader', provider='nexus')
        # the player's own copy of an outdated mod, in the game folder's ~mods
        for path, data in mod('TrueDPS', [script(7)]).items():
            (paks / mods.MODS_FOLDER / path).parent.mkdir(parents=True, exist_ok=True)
            (paks / mods.MODS_FOLDER / path).write_bytes(data)
        before = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        with patch.object(dungeons, 'DUNGEONS_COMPAT', self.folder / 'missing.dll'):
            mirror, replaced = dungeons.mirror('dungeons2', dungeons.inspect('dungeons2', root))
        folder = mirror / mods.PAKS / mods.MODS_FOLDER
        self.assertTrue((folder / 'BlueprintLoader').is_symlink())
        self.assertFalse((folder / 'ItemStats').exists())
        self.assertFalse((folder / 'TrueDPS').exists())
        self.assertIn('~mods', replaced)
        after = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        self.assertEqual(before, after)
        # the Installed list says why
        installed, game_folder = mods.installed('dungeons2'), mods.game_folder_mods('dungeons2', root)
        mods.check('dungeons2', installed, game_folder, root=root)
        self.assertEqual({mod['name']: mod.get('problem') for mod in installed + game_folder},
                         {'Blueprint Loader': None, 'Item Stats': mods.OUTDATED, 'True DPS': mods.OUTDATED})
        # a game whose script objects can't be read leaves every mod in
        launcher_iostore._cache.clear()
        (paks / 'global.ucas').write_bytes(b'')
        with patch.object(dungeons, 'DUNGEONS_COMPAT', self.folder / 'missing.dll'):
            mirror, _replaced = dungeons.mirror('dungeons2', dungeons.inspect('dungeons2', root))
        self.assertTrue((mirror / mods.PAKS / mods.MODS_FOLDER / 'ItemStats').is_symlink())
        self.assertTrue((mirror / mods.PAKS / mods.MODS_FOLDER / 'TrueDPS').exists())

    def test_without_mods_the_mirror_is_unchanged(self):
        root = installation(self.folder / 'game')
        with patch.object(dungeons, 'DUNGEONS_COMPAT', self.folder / 'missing.dll'):
            mirror, replaced = dungeons.mirror('dungeons', dungeons.inspect('dungeons', root))
        self.assertTrue((mirror / 'Dungeons/Content').is_symlink())
        self.assertNotIn('~mods', replaced)

    def test_hosts_are_restricted(self):
        for value in ('http://media.forgecdn.net/x', 'https://forgecdn.net.evil.test/x', 'https://u:p@media.forgecdn.net/x',
                      'https://media.forgecdn.net:8443/x', 'file:///etc/passwd', None):
            self.assertIsNone(mods.https_host(value, ('forgecdn.net',)))
        self.assertTrue(mods.https_host('https://media.forgecdn.net/x.png', ('forgecdn.net',)))
        self.assertIsNone(nexus.image_url('https://evil.test/x.png'))
        with self.assertRaises(RuntimeError):
            nexus._download_host('https://files.example.com/mod.zip')
        self.assertTrue(nexus._download_host('https://cf-files.nexusmods.com/x.zip'))


class CurseForgeDungeonsTests(unittest.TestCase):
    project = {'id': 5, 'gameId': 69271, 'name': 'The Warden', 'authors': [{'name': 'Maker'}],
               'links': {'websiteUrl': 'https://www.curseforge.com/minecraft-dungeons/mods/the-warden'}}

    def test_search_needs_the_proxys_dungeons_route(self):
        with patch('launcher_mods.api', return_value={'results': [{'id': 1, 'name': 'Bedrock pack'}], 'total': 1}):
            with self.assertRaisesRegex(RuntimeError, 'another game'):
                mods.curseforge_search()
        with patch('launcher_mods.api', side_effect=RuntimeError('CurseForge could not load this content (HTTP 404).')):
            with self.assertRaisesRegex(RuntimeError, 'can\'t search Minecraft Dungeons'):
                mods.curseforge_search()
        reply = {'gameId': 69271, 'total': 1, 'pageSize': 20,
                 'results': [{'id': 5, 'name': 'The Warden', 'thumbnailUrl': 'https://evil.test/x.png'}]}
        with patch('launcher_mods.api', return_value=reply) as api:
            found = mods.curseforge_search('warden', 'updated', 2)
        self.assertEqual(api.call_args.args[0], 'dungeons/search')
        self.assertEqual(api.call_args.kwargs['sortField'], 3)
        self.assertEqual(found['results'][0]['name'], 'The Warden')
        self.assertIsNone(found['results'][0]['thumbnailUrl'])

    def test_other_games_projects_are_refused(self):
        for detail in ({**self.project, 'gameId': 78022}, {**self.project, 'id': 6}, None):
            with self.subTest(detail=detail), patch('launcher_mods.api', return_value={'data': detail}):
                with self.assertRaisesRegex(RuntimeError, 'not a Minecraft Dungeons mod'):
                    mods.curseforge_details(5)

    def test_files_say_what_can_be_installed(self):
        listing = {'data': [{'id': 1, 'gameId': 69271, 'fileName': 'TheWarden.zip', 'releaseType': 1},
                            {'id': 2, 'gameId': 69271, 'fileName': 'Setup.exe'},
                            {'id': 3, 'gameId': 78022, 'fileName': 'pack.mcaddon'}]}
        with patch('launcher_mods.api', side_effect=[{'data': self.project}, listing]):
            found = mods.curseforge_files(5)
        self.assertEqual([(item['id'], item['installable']) for item in found['files']], [(1, True), (2, False)])
        self.assertTrue(found['files'][0]['websiteUrl'].endswith('/the-warden/files/1'))

    def test_author_distribution_restriction_is_kept(self):
        with patch.object(mods, 'game_running', lambda game: False), \
                patch('launcher_mods.api', return_value={'data': {**self.project, 'allowModDistribution': False}}):
            with self.assertRaisesRegex(RuntimeError, 'requires downloading from CurseForge'):
                mods.curseforge_install(5, 1)


class NexusTests(unittest.TestCase):
    def test_nxm_links_are_parsed_for_dungeons_ii_only(self):
        mod, file, grant = nexus.parse_nxm('nxm://minecraftdungeons2/mods/9/files/456?key=abc-DEF_1&expires=1790000000&user_id=7')
        self.assertEqual((mod, file, grant), (9, 456, {'key': 'abc-DEF_1', 'expires': '1790000000'}))
        for link in ('nxm://skyrimspecialedition/mods/9/files/456?key=a&expires=1', 'https://minecraftdungeons2/mods/9/files/4',
                     'nxm://minecraftdungeons2/mods/9/files/456', 'nxm://minecraftdungeons2/mods/9/files/456?key=a b&expires=1',
                     'nxm://minecraftdungeons2/../mods/9/files/456?key=a&expires=1'):
            with self.subTest(link=link), self.assertRaises(RuntimeError):
                nexus.parse_nxm(link)

    def test_downloads_follow_nexus_premium_rules(self):
        with patch.object(nexus, 'status', return_value={'configured': True, 'premium': False}), \
                patch.object(nexus, '_request') as request:
            with self.assertRaisesRegex(RuntimeError, 'Premium'):
                nexus.download_links(9, 456)
            request.assert_not_called()
        links = [{'URI': 'https://evil.test/x.zip'}, {'URI': 'https://cf-files.nexusmods.com/x.zip'}]
        with patch.object(nexus, 'status', return_value={'configured': True, 'premium': False}), \
                patch.object(nexus, 'api_key', return_value='secret'), \
                patch.object(nexus, '_request', return_value=links) as request:
            self.assertEqual(nexus.download_links(9, 456, {'key': 'k', 'expires': '5'}), ['https://cf-files.nexusmods.com/x.zip'])
        url = request.call_args.args[0]
        self.assertIn('/games/minecraftdungeons2/mods/9/files/456/download_link.json?key=k&expires=5', url)
        self.assertNotIn('secret', url)   # the API key goes in its header only
        self.assertEqual(request.call_args.kwargs['headers'], {'apikey': 'secret'})

    def test_details_refuse_adult_and_other_games_mods(self):
        node = {'modId': 9, 'gameId': 10391, 'name': 'Skins', 'description': '', 'adultContent': True}
        for value, message in ((node, 'adult'), ({**node, 'adultContent': False, 'gameId': 3279}, 'not a Minecraft Dungeons II')):
            with self.subTest(value=value), patch.object(nexus, 'graphql', return_value={'legacyMods': {'nodes': [value]}}):
                with self.assertRaisesRegex(RuntimeError, message):
                    nexus.details(9)

    def test_search_hides_adult_mods(self):
        reply = {'mods': {'totalCount': 2, 'nodes': [{'modId': 1, 'name': 'A', 'adultContent': False},
                                                     {'modId': 2, 'name': 'B', 'adultContent': True}]}}
        with patch.object(nexus, 'graphql', return_value=reply) as query:
            self.assertEqual([item['id'] for item in nexus.search('a', 'downloads')['results']], [1])
        variables = query.call_args.args[1]
        self.assertEqual(variables['filter']['adultContent'], [{'value': False}])
        self.assertEqual(variables['filter']['gameDomainName'], [{'value': 'minecraftdungeons2'}])

    def test_bbcode_descriptions_become_text(self):
        text = nexus.bbcode_text('[size=5][b]Loader[/b][/size]\n<br />[img]https://x/y.png[/img][list][*]One[/list]'
                                 '<br />[url=https://example.com/guide]Guide[/url] [url=javascript:bad()]Bad[/url] &amp;')
        self.assertEqual(text, 'Loader\n\n• One\nGuide (https://example.com/guide) Bad &')

    def test_the_account_status_never_reads_keychain(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(nexus, 'ACCOUNT', Path(temporary) / 'account.json'), \
                patch.object(nexus, '_keychain', side_effect=AssertionError('Keychain read')):
            self.assertEqual(nexus.status(), {'configured': False})
            (Path(temporary) / 'account.json').write_text(json.dumps({'name': 'Player', 'premium': True}))
            self.assertEqual(nexus.status()['name'], 'Player')


if __name__ == '__main__':
    unittest.main()
