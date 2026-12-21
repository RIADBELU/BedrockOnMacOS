"""Blockintosh's own Steam: one prefix, set up from Valve's installer, updated in place between Rosetta and FEX."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dungeons as dungeons
import launcher_steam as steam


def runtime(root, name, record):
    wine = root / name / 'bin/wine'
    wine.parent.mkdir(parents=True)
    wine.write_text('')
    (wine.parent / 'wineserver').write_text('')
    (root / name / '.blockintosh-runtime.json').write_text(record)
    return wine


class SteamTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for module, name, value in ((steam, 'STATE', self.folder / 'steam'), (steam, 'PREFIX', self.folder / 'steam/prefix'),
                                    (dungeons, 'STATE', self.folder / 'data'),
                                    (dungeons, 'LOCATIONS', self.folder / 'data/locations.json')):
            scope = patch.object(module, name, value)
            scope.start(); self.addCleanup(scope.stop)
        self.rosetta = runtime(self.folder, 'x64', 'rosetta 8.1')
        self.fex = runtime(self.folder, 'arm64', 'fex 8.1')
        self.calls = []

    def wineboot(self, command, **_):
        self.calls.append([Path(command[0]).parent.parent.name, *command[1:]])
        if command[1:2] == ['wineboot']:
            steam.PREFIX.mkdir(parents=True, exist_ok=True)
            (steam.PREFIX / 'system.reg').write_text('made by ' + Path(command[0]).parent.parent.name)

    def prepare(self, wine, lane):
        with patch('subprocess.run', side_effect=self.wineboot), patch.object(steam, 'stop_sessions') as stop:
            done = steam.prepare(wine, {}, lane, emit=lambda _: None)
        return done, stop

    def install_client(self):
        folder = steam.folder()
        folder.mkdir(parents=True)
        (folder / 'Steam.exe').write_bytes(b'MZ')
        return folder

    def test_the_prefix_is_made_once_and_left_alone_on_the_same_runtime(self):
        done, stop = self.prepare(self.rosetta, 'rosetta')
        self.assertEqual(done, 'created')
        stop.assert_not_called()
        self.assertEqual(self.calls[0], ['x64', 'wineboot', '-u', '-r'])
        self.assertEqual(steam.lane(), 'rosetta')
        self.calls.clear()
        self.assertIsNone(self.prepare(self.rosetta, 'rosetta')[0])
        self.assertEqual(self.calls, [])

    def test_another_runtime_updates_the_prefix_in_place_and_keeps_steams_files(self):
        self.prepare(self.rosetta, 'rosetta')
        client = self.install_client() / 'Steam.exe'
        self.assertTrue(steam.needs_update(self.fex))
        self.calls.clear()
        done, stop = self.prepare(self.fex, 'fex')
        self.assertEqual(done, 'updated')
        stop.assert_called_once()                      # the other runtime's session is stopped first
        self.assertEqual(self.calls[0], ['arm64', 'wineboot', '-u', '-r'])
        self.assertEqual(steam.lane(), 'fex')
        self.assertTrue(client.is_file())
        # the registry as Rosetta left it is kept aside
        self.assertEqual((steam.PREFIX / steam.BACKUP / 'rosetta/system.reg').read_text(), 'made by x64')
        self.assertFalse(steam.needs_update(self.fex))
        self.assertTrue(steam.needs_update(self.rosetta))

    def test_setup_takes_the_installer_from_valve_runs_it_silently_and_removes_it(self):
        ran = []

        def run(command, **options):
            self.wineboot(command, **options)
            if command[-1] == '/S':
                ran.append(Path(command[1]).name)
                self.install_client()

        def download(url, destination, check_host, **_):
            check_host(url)
            Path(destination).write_bytes(b'MZ' + b'\0' * (1024 * 1024))
            return 1024 * 1024 + 2

        with patch('subprocess.run', side_effect=run), patch.object(steam, 'stop_sessions'), \
                patch('launcher_dungeons_mods.download', side_effect=download):
            steam.setup(self.rosetta, {}, 'rosetta', emit=lambda _: None)
        self.assertEqual(ran, ['SteamSetup.exe'])
        self.assertIsNotNone(steam.client())
        self.assertFalse((steam.STATE / 'SteamSetup.exe').exists())

    def test_the_installer_is_refused_from_another_host_or_when_it_is_not_a_program(self):
        with self.assertRaises(RuntimeError):
            steam._check_host('https://example.com/client/installer/SteamSetup.exe')
        with self.assertRaises(RuntimeError):
            steam._check_host('http://cdn.akamai.steamstatic.com/client/installer/SteamSetup.exe')
        steam._check_host(steam.INSTALLER_URL)

        def page(url, destination, check_host, **_):
            Path(destination).write_bytes(b'<html>' * 200000)
            return 1200000

        with patch('launcher_dungeons_mods.download', side_effect=page), self.assertRaises(RuntimeError):
            steam.download_installer(steam.STATE / 'SteamSetup.exe')
        self.assertEqual(list(steam.STATE.iterdir()), [])

    def library_game(self, game, folder_name, state='4'):
        library = self.install_client() / 'steamapps' if steam.client() is None else steam.folder() / 'steamapps'
        root = library / 'common' / folder_name
        root.mkdir(parents=True)
        (root / 'MinecraftLegends.Windows.exe').write_bytes(b'MZ')
        (root / 'steam_api64.dll').write_bytes(b'MZ')
        (library / ('appmanifest_' + dungeons.GAMES[game]['steamAppId'] + '.acf')).write_text(
            '"AppState"\n{\n\t"appid"\t\t"%s"\n\t"StateFlags"\t\t"%s"\n\t"installdir"\t\t"%s"\n}\n'
            % (dungeons.GAMES[game]['steamAppId'], state, folder_name))
        return root

    def test_a_game_steam_finished_installing_is_taken_up_and_runs_with_that_steam(self):
        root = self.library_game('legends', 'MinecraftLegends')
        self.assertEqual(steam.games(), {'legends': str(root)})
        self.assertEqual(dungeons.adopt_steam_games(), ['legends'])
        record = dungeons.status()['legends']
        self.assertEqual(record['path'], str(root))
        self.assertTrue(record['ownSteam'])
        self.assertTrue(steam.owns(record['steamClient']))
        self.assertEqual(dungeons.adopt_steam_games(), [])

    def test_a_game_still_downloading_is_not_taken_up(self):
        self.library_game('legends', 'MinecraftLegends', state='1026')
        self.assertEqual(steam.games(), {})
        self.assertEqual(dungeons.adopt_steam_games(), [])

    def test_a_game_the_player_removed_stays_removed_until_located_again(self):
        root = self.library_game('legends', 'MinecraftLegends')
        dungeons.adopt_steam_games()
        dungeons.forget('legends')
        self.assertEqual(dungeons.adopt_steam_games(), [])
        self.assertIsNone(dungeons.status()['legends'])
        dungeons.locate('legends', root)
        self.assertEqual(json.loads(dungeons.LOCATIONS.read_text())[dungeons.STEAM_DECLINED], [])

    def test_a_located_installation_is_not_replaced_by_steams_copy(self):
        self.library_game('legends', 'MinecraftLegends')
        other = self.folder / 'elsewhere/MinecraftLegends'
        other.mkdir(parents=True)
        (other / 'MinecraftLegends.Windows.exe').write_bytes(b'MZ')
        dungeons.locate('legends', other)
        self.assertEqual(dungeons.adopt_steam_games(), [])
        self.assertFalse(dungeons.status()['legends']['ownSteam'])

    def test_steams_copy_replaces_a_located_folder_that_is_gone(self):
        root = self.library_game('legends', 'MinecraftLegends')
        from launcher_profiles import atomic_json
        dungeons.LOCATIONS.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(dungeons.LOCATIONS, {'legends': str(self.folder / 'unplugged/MinecraftLegends')})
        self.assertEqual(dungeons.adopt_steam_games(), ['legends'])
        self.assertEqual(dungeons.status()['legends']['path'], str(root))

    def test_uninstalling_steam_deletes_its_prefix_and_forgets_only_the_games_inside_it(self):
        self.prepare(self.rosetta, 'rosetta')
        self.library_game('legends', 'MinecraftLegends')
        dungeons.adopt_steam_games()
        outside = self.folder / 'elsewhere/Minecraft Dungeons/Dungeons/Binaries/Win64'
        outside.mkdir(parents=True)
        (outside / 'Dungeons-Win64-Shipping.exe').write_bytes(b'MZ')
        dungeons.locate('dungeons', self.folder / 'elsewhere/Minecraft Dungeons')
        with patch.object(steam, 'close_steam') as close:
            forgotten = steam.uninstall(emit=lambda _: None)
        close.assert_called_once()
        self.assertEqual(forgotten, ['legends'])
        self.assertFalse(steam.PREFIX.exists())
        status = dungeons.status()
        self.assertIsNone(status['legends'])
        self.assertEqual(status['dungeons']['path'], str(self.folder / 'elsewhere/Minecraft Dungeons'))
        self.assertTrue(outside.is_dir())

    def test_uninstalling_refuses_a_folder_blockintosh_did_not_make(self):
        real = self.folder / 'someone-elses'
        real.mkdir()
        (real / 'keep.txt').write_text('keep')
        steam.STATE.mkdir(parents=True)
        steam.PREFIX.symlink_to(real, target_is_directory=True)
        with patch.object(steam, 'close_steam'), self.assertRaises(RuntimeError):
            steam.uninstall(emit=lambda _: None)
        self.assertTrue((real / 'keep.txt').is_file())

    def test_a_game_with_blockintoshs_steam_plays_in_that_steams_prefix(self):
        import inspect
        source = inspect.getsource(dungeons.play)
        self.assertIn("prefix = launcher_steam.PREFIX if shared else prefix_for(game, profile, backend)", source)
        self.assertLess(source.index('launcher_controllers.environment('), source.index('launcher_steam.prepare('))
        self.assertLess(source.index('launcher_steam.prepare('), source.index('start_steam('))


if __name__ == '__main__':
    unittest.main()
