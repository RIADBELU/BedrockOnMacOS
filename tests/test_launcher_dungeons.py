"""Minecraft Dungeons and Dungeons II run from the player's own installation, which Blockintosh never changes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dungeons as dungeons

CONFIG = ('<?xml version="1.0" encoding="utf-8"?><Game configVersion="1"><Identity Name="%s" Publisher="CN=Microsoft" '
          'Version="1.1.3.0" /><TitleId>6B9DE498</TitleId></Game>')


def installation(root, identity=None, agility=False, steam=False):
    binaries = root / 'Dungeons/Binaries/Win64'
    binaries.mkdir(parents=True)
    (binaries / 'Dungeons-Win64-Shipping.exe').write_bytes(b'MZ game')
    (binaries / 'xgameruntime.dll').write_bytes(b'the game folder\'s own')
    (root / 'Dungeons.exe').write_bytes(b'MZ bootstrap')
    (root / 'Dungeons/Content').mkdir()
    (root / 'Engine').mkdir()
    if identity:
        (root / 'MicrosoftGame.config').write_text(CONFIG % identity)
    if agility:
        (binaries / 'D3D12').mkdir()
    if steam:
        folder = root / 'Engine/Binaries/ThirdParty/Steamworks/Steamv157/Win64'
        folder.mkdir(parents=True)
        (folder / 'steam_api64.dll').write_bytes(b'MZ')
    return root


class DungeonsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for name, value in (('STATE', self.folder / 'data'), ('LOCATIONS', self.folder / 'data/locations.json')):
            scope = patch.object(dungeons, name, value)
            scope.start(); self.addCleanup(scope.stop)

    def test_crash_windows_are_turned_off_in_the_games_prefix(self):
        with patch('prefix_setup.configure_registry') as configure:
            dungeons.quiet_crash_dialogs(Path('/wine'), Path('/prefix'), {})
        configure.assert_called_once_with(Path('/wine'), Path('/prefix'), {},
                                          {r'Software\Wine\WineDbg': {'ShowCrashDialog': 0}}, hive='HKEY_CURRENT_USER')

    def test_the_launch_sets_up_controllers_before_the_prefix_starts_and_applies_them_after(self):
        import inspect
        source = inspect.getsource(dungeons.play)
        self.assertLess(source.index('launcher_controllers.environment('), source.index('prepare_prefix('))
        self.assertLess(source.index('prepare_prefix('), source.index('launcher_controllers.apply('))
        self.assertLess(source.index('launcher_controllers.apply('), source.index('start_steam('))

    def test_a_game_counts_as_running_by_any_executable_from_its_own_mirror(self):
        pattern = None

        def pgrep(command, **_):
            nonlocal pattern
            pattern = command[-1]
            return type('Result', (), {'returncode': 0})()
        with patch.object(dungeons.subprocess, 'run', side_effect=pgrep):
            self.assertTrue(dungeons.game_running('legends'))
        import re
        for path, matches in ((r'Z:\data\mirror\legends\MinecraftLegends.Windows.exe', True),
                              ('/data/mirror/dungeons/Dungeons/Binaries/WinGDK/Dungeons-WinGDK-Shipping.exe', False),
                              ('/data/mirror/legends/notes.txt', False)):
            self.assertEqual(bool(re.search(pattern, path, re.I)), matches, path)
        with patch.object(dungeons, 'game_running', side_effect=lambda game: game == 'dungeons2'):
            self.assertEqual(dungeons.running_games(), ['dungeons2'])

    def test_the_status_poll_checks_only_games_started_from_here_or_with_its_steam(self):
        import launcher_steam
        with patch.object(dungeons, 'game_running', return_value=True) as running, \
                patch.object(launcher_steam, 'session_running', return_value=False):
            self.assertEqual(dungeons.running_games(launched_only=True), [])
            running.assert_not_called()
            dungeons.launched_marker('legends').parent.mkdir(parents=True)
            dungeons.launched_marker('legends').touch()
            self.assertEqual(dungeons.running_games(launched_only=True), ['legends'])
            self.assertEqual(running.call_count, 1)
        with patch.object(dungeons, 'game_running', side_effect=lambda game: game == 'dungeons'), \
                patch.object(launcher_steam, 'session_running', return_value=True):
            self.assertEqual(dungeons.running_games(launched_only=True), ['dungeons'])
        self.assertTrue(str(dungeons.launched_marker('legends')).startswith(str(self.folder)))

    def test_stop_ends_the_games_prefixes_with_their_own_wineserver(self):
        for lane in ('rosetta', 'fex'):
            for profile in ('default', 'other'):
                prefix = self.folder / 'data/prefixes' / lane / 'dungeons' / profile
                prefix.mkdir(parents=True)
                (prefix / 'system.reg').write_text('')
        (self.folder / 'data/prefixes/rosetta/legends/default').mkdir(parents=True)
        (self.folder / 'data/prefixes/rosetta/legends/default/system.reg').write_text('')
        engines = self.folder / 'engines'
        for engine in (dungeons.ENGINE, 'fex-engine'):
            (engines / engine / 'bin').mkdir(parents=True)
            (engines / engine / 'bin/wineserver').write_text('')
        stopped = []
        import launcher_metalsharp
        import launcher_quit
        with patch.object(dungeons, 'engine_root', side_effect=lambda engine: engines / engine), \
                patch.object(launcher_metalsharp, 'ENGINE', 'fex-engine'), \
                patch.object(launcher_quit, 'stop_prefix',
                             side_effect=lambda prefix, server: stopped.append((prefix.name, server.parent.parent.name))
                             or prefix.name == 'default'):
            self.assertEqual(dungeons.stop('dungeons'), ['rosetta/default', 'fex/default'])
        self.assertEqual(stopped, [('default', dungeons.ENGINE), ('other', dungeons.ENGINE),
                                   ('default', 'fex-engine'), ('other', 'fex-engine')])
        # a prefix with a session keeps the quit marker for its launch; one without has none left behind
        self.assertTrue(launcher_quit.marker(self.folder / 'data/prefixes/rosetta/dungeons/default').is_file())
        self.assertFalse(launcher_quit.marker(self.folder / 'data/prefixes/rosetta/dungeons/other').is_file())
        self.assertFalse(launcher_quit.marker(self.folder / 'data/prefixes/rosetta/legends/default').is_file())

    def test_locate_finds_the_installation_from_inside_it_and_remembers_it(self):
        root = installation(self.folder / 'Minecraft Dungeons II', 'Microsoft.MinecraftDungeons2', agility=True)
        record = dungeons.locate('dungeons2', root / 'Dungeons/Binaries/Win64')
        self.assertEqual((record['path'], record['gdk'], record['steam']), (str(root.resolve()), True, False))
        self.assertEqual(json.loads(dungeons.LOCATIONS.read_text()), {'dungeons2': str(root.resolve())})
        self.assertEqual(dungeons.status()['dungeons2']['path'], str(root.resolve()))
        self.assertIsNone(dungeons.status()['dungeons'])
        dungeons.forget('dungeons2')
        self.assertIsNone(dungeons.status()['dungeons2'])

    def test_the_xbox_pc_gdk_layout_is_found_and_mirrored(self):
        root = self.folder / 'store'
        binaries = root / 'Dungeons/Binaries/WinGDK'
        (binaries / 'D3D12').mkdir(parents=True)
        (binaries / 'Dungeons-WinGDK-Shipping.exe').write_bytes(b'MZ')
        (root / 'MicrosoftGame.config').write_text(CONFIG % 'Microsoft.MinecraftDungeons2')
        record = dungeons.locate('dungeons2', binaries)
        self.assertEqual(record['executable'], 'Dungeons/Binaries/WinGDK/Dungeons-WinGDK-Shipping.exe')
        mirror, _ = dungeons.mirror('dungeons2', record)
        self.assertFalse((mirror / 'Dungeons/Binaries/WinGDK').is_symlink())
        self.assertTrue((mirror / record['executable']).is_file())

    def test_the_xbox_pc_build_of_dungeons_is_found(self):
        root = self.folder / 'lovika'
        binaries = root / 'Dungeons/Binaries/Win64'
        binaries.mkdir(parents=True)
        (binaries / 'Dungeons.exe').write_bytes(b'MZ')
        (root / 'MicrosoftGame.config').write_text(CONFIG % 'Microsoft.Lovika')
        record = dungeons.locate('dungeons', root)
        self.assertEqual(record['executable'], 'Dungeons/Binaries/Win64/Dungeons.exe')
        self.assertTrue(record['gdk'])

    def test_the_wrong_game_or_an_empty_folder_is_refused(self):
        second = installation(self.folder / 'two', 'Microsoft.MinecraftDungeons2')
        with self.assertRaisesRegex(RuntimeError, 'holds Minecraft Dungeons II'):
            dungeons.locate('dungeons', second)
        steam_first = installation(self.folder / 'one', steam=True)   # Steam's Dungeons: no MicrosoftGame.config
        self.assertTrue(dungeons.locate('dungeons', steam_first)['steam'])
        with self.assertRaisesRegex(RuntimeError, 'holds Minecraft Dungeons,'):
            dungeons.locate('dungeons2', steam_first)
        with self.assertRaisesRegex(RuntimeError, 'has no Minecraft Dungeons II'):
            dungeons.locate('dungeons2', self.folder)
        self.assertFalse(dungeons.LOCATIONS.exists() and 'dungeons2' in json.loads(dungeons.LOCATIONS.read_text()))

    def test_a_vanished_installation_is_reported(self):
        root = installation(self.folder / 'gone', 'Microsoft.MinecraftDungeons2')
        dungeons.locate('dungeons2', root)
        (root / dungeons.SHIPPING).unlink()
        self.assertTrue(dungeons.status()['dungeons2']['missing'])

    def test_the_launch_mirror_changes_only_the_runtime_files_and_leaves_the_installation_alone(self):
        root = installation(self.folder / 'game', 'Microsoft.MinecraftDungeons2', agility=True)
        record = dungeons.inspect('dungeons2', root)
        before = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        gdk = self.folder / 'xgameruntime.dll'
        gdk.write_bytes(b'WineGDK')
        native = self.folder / 'd3d12.dll'
        native.write_bytes(b'VKD3D')
        with patch.object(dungeons, 'GDK_DLL', gdk):
            mirror, replaced = dungeons.mirror('dungeons2', record, {'native': {'d3d12.dll': str(native)}})
        binaries = mirror / dungeons.SHIPPING.parent
        # the game's own runtime is left out: Wine loads WineGDK's from the prefix, once
        self.assertFalse((binaries / 'xgameruntime.dll').exists() or (binaries / 'xgameruntime.dll').is_symlink())
        self.assertFalse((mirror / 'xgameruntime.dll').exists() or (mirror / 'xgameruntime.dll').is_symlink())
        self.assertEqual((binaries / 'd3d12.dll').read_bytes(), b'VKD3D')
        self.assertEqual((binaries / 'Dungeons-Win64-Shipping.exe').resolve(), (root / dungeons.SHIPPING).resolve())
        self.assertTrue((mirror / 'Dungeons/Content').is_symlink() and (mirror / 'Engine').is_symlink())
        self.assertFalse((mirror / 'Dungeons').is_symlink())   # what the game writes beside itself stays in the mirror
        self.assertEqual(replaced, ['xgameruntime.dll', 'd3d12.dll'])
        after = sorted((path.relative_to(root), path.read_bytes() if path.is_file() else None) for path in root.rglob('*'))
        self.assertEqual(before, after)

    def test_renderers_follow_each_games_direct3d(self):
        with patch('launcher_metalsharp.ENGINE', 'metalsharp-fex'), patch('builtins.print'):
            self.assertEqual(dungeons.resolve_backend('dungeons', 'metalsharp-fex', 'fex-vkd3d'), 'fex-mullion')
            self.assertEqual(dungeons.resolve_backend('dungeons2', 'metalsharp-fex', 'fex-vkd3d'), 'fex-vkd3d')
            self.assertEqual(dungeons.resolve_backend('dungeons2', 'mcsoda-x64', 'd3dmetal'), 'd3dmetal')
            self.assertEqual(dungeons.resolve_backend('dungeons', 'mcsoda-x64', 'fex-vkd3d'), dungeons.DEFAULT_BACKEND)
        # Blockintosh Intel: the profile's Intel renderer, else DXVK; never an Apple-silicon one
        with patch.object(dungeons, 'INTEL', True), patch('launcher_graphics.DEFAULT', 'intel-dxvk'):
            self.assertEqual(dungeons.resolve_backend('dungeons2', 'blockintosh-wine-7.0-intel', 'intel-vkd3d'),
                             'intel-vkd3d')
            self.assertEqual(dungeons.resolve_backend('dungeons', 'blockintosh-wine-7.0-intel', 'd3dmetal'), 'intel-dxvk')
        self.assertEqual(dungeons.lane_of('fex-mullion'), 'fex')
        self.assertEqual(dungeons.lane_of('dxmt'), 'rosetta')


    def test_a_steam_edition_finds_its_app_id_and_the_bottles_steam_client(self):
        bottle = self.folder / 'Bottle'
        steam = bottle / 'drive_c/Program Files (x86)/Steam'
        library = self.folder / 'Bottle/drive_c/SteamLibrary/steamapps'
        root = installation(library / 'common/Minecraft Dungeons II', 'Microsoft.MinecraftDungeons2', steam=True)
        (library / 'appmanifest_1912410.acf').write_text('"AppState"\n{\n\t"appid"\t\t"1912410"\n\t"installdir"\t\t"Minecraft Dungeons II"\n}\n')
        (library / 'appmanifest_730.acf').write_text('"AppState"\n{\n\t"appid"\t\t"730"\n\t"installdir"\t\t"Counter-Strike"\n}\n')
        steam.mkdir(parents=True)
        (steam / 'Steam.exe').write_bytes(b'MZ')
        record = dungeons.inspect('dungeons2', root)
        self.assertEqual((record['steamClient'], record['steamAppId']), (str(steam / 'Steam.exe'), '1912410'))
        # outside a Steam library, with no located Steam, there is nothing to find
        self.assertEqual(dungeons.steam_install(installation(self.folder / 'copy', 'Microsoft.MinecraftDungeons2')),
                         {'client': None, 'appId': None})

    def test_steam_can_be_located_when_it_isnt_beside_the_game(self):
        # a copy outside any Steam library: no client and no manifest of its own
        root = installation(self.folder / 'Games/Minecraft Dungeons II', 'Microsoft.MinecraftDungeons2', steam=True)
        record = dungeons.locate('dungeons2', root)
        self.assertIsNone(record['steamClient'])
        self.assertEqual(record['steamAppId'], '1912410')   # the game's own Steam app
        prefix = self.folder / 'Other Bottle'
        steam = prefix / 'drive_c/Program Files (x86)/Steam'
        (steam / 'steamapps').mkdir(parents=True)
        (steam / 'steam.exe').write_bytes(b'MZ')
        with self.assertRaisesRegex(RuntimeError, 'no steam.exe'):
            dungeons.locate_steam(prefix)
        found = dungeons.locate_steam(steam)['dungeons2']
        self.assertEqual(found['steamClient'], str((steam / 'steam.exe').resolve()))
        # a library that Steam lists in libraryfolders.vdf gives the app ID from its manifest
        library = prefix / 'drive_c/Games/SteamLibrary/steamapps'
        library.mkdir(parents=True)
        (library / 'appmanifest_42.acf').write_text('"AppState"\n{\n\t"appid"\t\t"42"\n\t"installdir"\t\t"Minecraft Dungeons II"\n}\n')
        (steam / 'steamapps/libraryfolders.vdf').write_text('"libraryfolders"\n{\n\t"1"\n\t{\n\t\t"path"\t\t"C:\\\\Games\\\\SteamLibrary"\n\t}\n}\n')
        self.assertEqual(dungeons.status()['dungeons2']['steamAppId'], '42')

    def test_display_mode_changes_are_emulated_so_other_displays_stay_on(self):
        calls = []
        with patch('prefix_setup.configure_registry', side_effect=lambda *a, **k: calls.append((a, k))):
            dungeons.display_settings('fex-mullion', Path('/prefix'), {})
        (wine, prefix, env, entries), options = calls[0]
        self.assertEqual(entries, {r'Software\Wine\X11 Driver': {'EmulateModeset': 'y'}})
        self.assertEqual(options, {'hive': 'HKEY_CURRENT_USER'})
        self.assertEqual(wine, dungeons.wine_for('fex-mullion'))


    def _saved_settings(self, root, mode):
        folder = Path(root) / 'drive_c/users/me/AppData/Local/Dungeons2/Saved/Config/WinGDK'
        folder.mkdir(parents=True)
        settings = folder / 'GameUserSettings.ini'
        settings.write_text('[ScalabilityGroups]\nResolutionSizeX=1104\nResolutionSizeY=621\n'
                            'LastUserConfirmedResolutionSizeX=1104\nLastUserConfirmedResolutionSizeY=621\n'
                            'FullscreenMode=' + mode + '\n')
        return settings

    def test_without_metalfx_a_saved_fullscreen_size_becomes_the_displays(self):
        with tempfile.TemporaryDirectory() as root:
            settings = self._saved_settings(root, '1')
            self.assertEqual(dungeons.fit_saved_resolution(root, {'BOM_FEX_METALFX_SCALE': 'off'}, (1920, 1080)), [settings])
            text = settings.read_text()
            for line in ('ResolutionSizeX=1920', 'ResolutionSizeY=1080', 'LastUserConfirmedResolutionSizeX=1920',
                         'LastUserConfirmedResolutionSizeY=1080', 'FullscreenMode=1'):
                self.assertIn(line, text)

    def test_windowed_sizes_and_metalfx_launches_keep_the_saved_size(self):
        with tempfile.TemporaryDirectory() as root:
            settings = self._saved_settings(root, '2')
            self.assertEqual(dungeons.fit_saved_resolution(root, {}, (1920, 1080)), [])
            self.assertIn('ResolutionSizeX=1104', settings.read_text())
        with tempfile.TemporaryDirectory() as root:
            settings = self._saved_settings(root, '1')
            self.assertEqual(dungeons.fit_saved_resolution(root, {'BOM_FEX_METALFX_SCALE': '1.75'}, (1920, 1080)), [])
            self.assertEqual(dungeons.fit_saved_resolution(root, {'BOM_METALFX_SPATIAL_FACTOR': '1.5'}, (1920, 1080)), [])
            self.assertIn('ResolutionSizeX=1104', settings.read_text())


    def test_legends_is_found_by_the_executable_its_microsoftgame_config_names(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root).resolve()
            (root / 'MicrosoftGame.config').write_text(
                '<?xml version="1.0"?><Game configVersion="1"><Identity Name="Microsoft.BadgerWin10" Publisher="CN=x" Version="1.0.0.0"/>'
                '<MSAAppId>000000004C2D1A7B</MSAAppId><TitleId>61B2E8AE</TitleId>'
                '<ExecutableList><Executable Name="Bin\\Legends.exe" TargetDeviceFamily="PC" Id="Game"/></ExecutableList></Game>')
            (root / 'Bin').mkdir()
            (root / 'Bin/Legends.exe').write_bytes(b'MZ')
            self.assertEqual(dungeons.find_root(root / 'Bin'), root)
            self.assertEqual(dungeons.kind_of(root), 'legends')
            self.assertEqual(dungeons.shipping_of(root), Path('Bin/Legends.exe'))
            self.assertEqual(dungeons.xbox_title(root), ('000000004C2D1A7B', 0x61B2E8AE))
            with self.assertRaises(RuntimeError):
                dungeons.inspect('dungeons2', root)

    def test_a_config_naming_a_missing_or_outside_executable_is_not_legends(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / 'MicrosoftGame.config').write_text(
                '<Game><Identity Name="Microsoft.BadgerWin10"/><ExecutableList><Executable Name="..\\x.exe"/>'
                '<Executable Name="Missing.exe"/></ExecutableList></Game>')
            self.assertIsNone(dungeons.find_root(root))


    def test_d3d12_leaves_a_gptk_override_list_for_legends_own_stand_in(self):
        self.assertEqual(dungeons.gptk_without_d3d12('d3d11,d3d12,d3d12core,dxgi=b'), 'd3d11,d3d12core,dxgi=b')
        self.assertEqual(dungeons.gptk_without_d3d12('d3d12=b'), '')
        self.assertEqual(dungeons.gptk_without_d3d12('d3d12core=d'), 'd3d12core=d')
        with patch.object(dungeons, 'LEGENDS_COMPAT', Path(__file__)), \
             patch('launcher_graphics.apply_environment', return_value={'overrides': ['d3d11,d3d12,d3d12core,dxgi=b']}):
            env, plan = dungeons.environment('legends', 'd3dmetal', Path('/prefix'))
            self.assertIn('d3d12=n,b', env['WINEDLLOVERRIDES'].split(';'))
            self.assertIn('d3d11,d3d12core,dxgi=b', env['WINEDLLOVERRIDES'].split(';'))
            self.assertEqual(plan['backend'], 'd3dmetal')
            env, plan = dungeons.environment('dungeons2', 'd3dmetal', Path('/prefix'))
            self.assertNotIn('d3d12=n,b', env['WINEDLLOVERRIDES'].split(';'))


    def test_steams_legends_is_found_by_its_executable_without_a_microsoftgame_config(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root).resolve()
            game = root / 'steamapps/common/MinecraftLegends'
            game.mkdir(parents=True)
            (game / 'MinecraftLegends.Windows.exe').write_bytes(b'MZ')
            (game / 'steam_api64.dll').write_bytes(b'MZ')
            (root / 'steamapps/appmanifest_1928870.acf').write_text('"AppState"\n{\n\t"appid"\t\t"1928870"\n'
                                                                    '\t"installdir"\t\t"MinecraftLegends"\n}\n')
            self.assertEqual(dungeons.find_root(game / 'data'), game)   # a folder inside it
            self.assertEqual(dungeons.find_root(game), game)
            self.assertEqual(dungeons.kind_of(game), 'legends')
            with patch.object(dungeons, '_locations', return_value={}):
                record = dungeons.inspect('legends', game)
            self.assertEqual((record['executable'], record['gdk'], record['steam'], record['steamAppId']),
                             ('MinecraftLegends.Windows.exe', False, True, '1928870'))
            with self.assertRaises(RuntimeError):
                dungeons.inspect('dungeons2', game)


if __name__ == '__main__':
    unittest.main()
