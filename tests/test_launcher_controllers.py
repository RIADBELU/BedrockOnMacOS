"""Controllers in Wine sessions: SDL's discovery hints, the mappings it reads and the WineBus policy per prefix."""
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_controllers as controllers
from prefix_setup import configure_registry, registration_text

XBOX = '030000005e040000130b000001050000,Xbox Wireless Controller,a:b0,b:b1,platform:Mac OS X,'
GENERIC = '0300000009120000004a000001000000,OpenJoystickDriver Generic HID Gamepad,a:b0,b:b1,'


class ControllerTests(unittest.TestCase):
    def setUp(self):
        # Every test gets its own data folder and no bundled, OpenJoystickDriver or player mappings unless it adds them.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name) / 'data'
        for name, value in (('DATA', self.data), ('MAPPINGS', self.data / 'none.txt'),
                            ('PLAYER_MAPPINGS', self.data / 'controllers/gamecontrollerdb.txt')):
            patcher = patch.object(controllers, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ojd_patcher = patch.object(controllers, '_ojd_mappings', return_value=[])
        self.ojd = self.ojd_patcher.start()
        self.addCleanup(self.ojd_patcher.stop)

    def test_environment_enables_sony_drivers_without_replacing_custom_mappings(self):
        env = {'SDL_JOYSTICK_HIDAPI_PS4': '0', 'SDL_GAMECONTROLLERCONFIG': 'custom',
               'SDL_JOYSTICK_HIDAPI_XBOX': '0'}
        controllers.environment(env)
        self.assertEqual(env['SDL_JOYSTICK_HIDAPI_PS4'], '1')
        self.assertEqual(env['SDL_JOYSTICK_HIDAPI_PS5'], '1')
        self.assertEqual(env['SDL_GAMECONTROLLERCONFIG'], 'custom')
        self.assertEqual(env['SDL_JOYSTICK_HIDAPI_XBOX'], '0')

    def test_nintendo_pads_map_to_xbox_by_position_unless_the_player_wants_labels(self):
        env = {}
        controllers.environment(env)
        for hint in ('SWITCH', 'JOY_CONS', 'COMBINE_JOY_CONS', 'NINTENDO_CLASSIC'):
            self.assertEqual(env['SDL_JOYSTICK_HIDAPI_' + hint], '1')
        self.assertEqual(env['SDL_GAMECONTROLLER_USE_BUTTON_LABELS'], '0')
        env = {'SDL_GAMECONTROLLER_USE_BUTTON_LABELS': '1', 'SDL_JOYSTICK_HIDAPI_COMBINE_JOY_CONS': '0'}
        controllers.environment(env)
        self.assertEqual((env['SDL_GAMECONTROLLER_USE_BUTTON_LABELS'], env['SDL_JOYSTICK_HIDAPI_COMBINE_JOY_CONS']), ('1', '0'))

    def test_iokit_reads_every_pad_unless_the_player_chose_gamecontroller(self):
        env = {}
        controllers.environment(env)
        self.assertEqual(env['SDL_JOYSTICK_MFI'], '0')
        self.assertEqual(env['SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS'], '1')
        env = {'SDL_JOYSTICK_MFI': '1', 'SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS': '0'}
        controllers.environment(env)
        self.assertEqual(env['SDL_JOYSTICK_MFI'], '1')
        self.assertEqual(env['SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS'], '0')

    def test_one_mapping_file_bundled_then_openjoystickdriver_then_the_players_own(self):
        bundled = self.data / 'bundled.txt'
        bundled.parent.mkdir(parents=True)
        bundled.write_text('# Windows\n03000000300f00000a01000000000000,Windows only,a:b2,platform:Windows,\n'
                           '# Mac OS X\n' + XBOX + '\n')
        controllers.PLAYER_MAPPINGS.parent.mkdir(parents=True)
        controllers.PLAYER_MAPPINGS.write_text('# mine\n' + XBOX.replace('a:b0', 'a:b3') + '\nnot a mapping\n')
        self.ojd.return_value = controllers._for_macos([GENERIC])
        with patch.object(controllers, 'MAPPINGS', bundled):
            env = {}
            controllers.environment(env)
        lines = Path(env['SDL_GAMECONTROLLERCONFIG_FILE']).read_text().splitlines()
        mappings = [line for line in lines if not line.startswith('#')]
        # SDL keeps the last mapping it reads for a controller, so the player's line comes last
        self.assertEqual(mappings, [XBOX, GENERIC + 'platform:Mac OS X,', XBOX.replace('a:b0', 'a:b3')])
        self.assertNotIn('Windows only', '\n'.join(lines))

    def test_a_players_own_mapping_file_is_kept(self):
        env = {'SDL_GAMECONTROLLERCONFIG_FILE': '/my/mappings.txt'}
        controllers.environment(env)
        self.assertEqual(env['SDL_GAMECONTROLLERCONFIG_FILE'], '/my/mappings.txt')
        self.assertFalse((self.data / 'controller-sdl/gamecontrollerdb.txt').exists())

    def test_without_any_mappings_sdl_keeps_its_built_in_list(self):
        env = {}
        controllers.environment(env)
        self.assertNotIn('SDL_GAMECONTROLLERCONFIG_FILE', env)

    def test_the_bundled_database_is_the_pinned_one_and_has_macos_mappings(self):
        import hashlib, json
        lock = json.loads((controllers.ROOT / 'sources.lock.json').read_text())['sdl_gamecontrollerdb']
        bundled = controllers.ROOT / 'assets/controllers/gamecontrollerdb.txt'
        self.assertEqual(hashlib.sha256(bundled.read_bytes()).hexdigest(), lock['sha256'])
        self.assertGreater(len(controllers._read_mappings(bundled)), 100)

    def test_openjoystickdriver_mappings_come_from_its_tool_and_never_block_a_launch(self):
        self.ojd_patcher.stop()
        tool = self.data / 'ojd'
        tool.parent.mkdir(parents=True)
        tool.write_text('#!/bin/sh\n')
        tool.chmod(0o755)
        output = 'Note: some notice\n' + GENERIC + '\n'
        with patch.object(controllers, 'OJD', (str(tool),)), patch.object(controllers.shutil, 'which', return_value=None), \
             patch.object(controllers.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=output)) as run:
            self.assertEqual(controllers._ojd_mappings(), [GENERIC + 'platform:Mac OS X,'])
        self.assertEqual(run.call_args.args[0], [str(tool), 'virtual', 'export-mapping'])
        for failure in (subprocess.TimeoutExpired('ojd', 5), OSError('gone')):
            with patch.object(controllers, 'OJD', (str(tool),)), patch.object(controllers.shutil, 'which', return_value=None), \
                 patch.object(controllers.subprocess, 'run', side_effect=failure):
                self.assertEqual(controllers._ojd_mappings(), [])
        with patch.object(controllers, 'OJD', ('/nowhere/ojd',)), patch.object(controllers.shutil, 'which', return_value=None):
            self.assertEqual(controllers._ojd_mappings(), [])

    def engine(self, root, sdl=True):
        contents = Path(root) / 'Blockintosh Wine x86_64.app/Contents'
        (contents / 'bin').mkdir(parents=True)
        (contents / 'lib').mkdir()
        (contents / 'bin/wine').write_text('')
        if sdl:
            (contents / 'lib' / controllers.SDL_LIBRARY).write_text('sdl')
        # the engine folder links bin/ into the app, as installed engines do
        engine = Path(root) / 'engine'
        engine.mkdir()
        (engine / 'bin').symlink_to(contents / 'bin')
        return engine / 'bin/wine', (contents / 'lib' / controllers.SDL_LIBRARY).resolve()

    def test_environment_puts_only_the_engines_sdl_first_on_the_fallback_path(self):
        with tempfile.TemporaryDirectory() as root:
            wine, library = self.engine(root)
            env = {}
            controllers.environment(env, wine)
            parts = env['DYLD_FALLBACK_LIBRARY_PATH'].split(':')
            folder = Path(parts[0])
            self.assertEqual(parts[1:], controllers.DYLD_DEFAULT_FALLBACK)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), [controllers.SDL_LIBRARY])
            self.assertEqual((folder / controllers.SDL_LIBRARY).resolve(), library)
            # a second launch reuses the folder without adding it twice
            controllers.environment(env, wine)
            self.assertEqual(env['DYLD_FALLBACK_LIBRARY_PATH'].split(':'), parts)

    def test_environment_keeps_an_existing_fallback_path(self):
        with tempfile.TemporaryDirectory() as root:
            wine, _ = self.engine(root)
            env = {'DYLD_FALLBACK_LIBRARY_PATH': '/custom/lib'}
            controllers.environment(env, wine)
            self.assertEqual(env['DYLD_FALLBACK_LIBRARY_PATH'].split(':')[1:], ['/custom/lib'])

    def test_environment_without_engine_sdl_leaves_the_loader_alone(self):
        with tempfile.TemporaryDirectory() as root:
            wine, _ = self.engine(root, sdl=False)
            env = {}
            controllers.environment(env, wine)
            self.assertNotIn('DYLD_FALLBACK_LIBRARY_PATH', env)

    def test_environment_repairs_a_link_left_by_a_moved_app(self):
        with tempfile.TemporaryDirectory() as root:
            wine, library = self.engine(root)
            env = {}
            folder = controllers.sdl_search_path(env, wine)
            link = folder / controllers.SDL_LIBRARY
            link.unlink()
            link.symlink_to('/moved/away/' + controllers.SDL_LIBRARY)
            controllers.sdl_search_path({}, wine)
            self.assertEqual(link.resolve(), library)

    def prefix(self, root):
        prefix = Path(root) / 'prefix'
        prefix.mkdir()
        return prefix

    def test_upgrade_imports_policy_then_restarts_only_selected_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            wine, _ = self.engine(root)
            prefix = self.prefix(root)
            env = {'WINEPREFIX': str(prefix)}
            with patch.object(controllers, 'configure_registry', return_value=True) as configure, \
                 patch.object(controllers.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                 patch('builtins.print'):
                self.assertTrue(controllers.apply(wine, prefix, env))
            entries = configure.call_args.args[-1]
            self.assertEqual(entries[controllers.WINEBUS], {'Enable SDL': 1, 'Map Controllers': 1})
            self.assertEqual({key.rsplit('\\', 1)[-1] for key in entries if key != controllers.WINEBUS},
                             {'054c/05c4', '054c/09cc', '054c/0ba0', '054c/0ce6', '054c/0df2'}
                             | {'057e/' + product for product in controllers.NINTENDO_PRODUCTS})
            self.assertIn('057e/2009', {key.rsplit('\\', 1)[-1] for key in entries})
            self.assertTrue(all(values == {'Hidraw': 0} for key, values in entries.items()
                                if key != controllers.WINEBUS))
            server = str(Path(wine).parent / 'wineserver')
            self.assertEqual([call.args[0] for call in run.call_args_list], [[server, '-k'], [server, '-w']])
            self.assertTrue(all(call.kwargs['env'] is env for call in run.call_args_list))
            self.assertFalse((prefix / controllers.PENDING_RESTART).exists())

    def test_sony_raw_hid_stays_on_without_a_usable_sdl_mapping(self):
        for sdl, env in ((False, {}), (True, {'SDL_JOYSTICK_HIDAPI': '0'})):
            with tempfile.TemporaryDirectory() as root:
                wine, _ = self.engine(root, sdl=sdl)
                prefix = self.prefix(root)
                with patch.object(controllers, 'configure_registry', return_value=False) as configure, \
                     patch('builtins.print') as printed:
                    controllers.apply(wine, prefix, env)
                entries = configure.call_args.args[-1]
                self.assertEqual(entries[controllers.WINEBUS], {'Enable SDL': 1, 'Map Controllers': 1})
                self.assertEqual(len(entries), 1 + len(controllers.SONY_PRODUCTS))
                self.assertTrue(all(values == {'Hidraw': 1} for key, values in entries.items()
                                    if key != controllers.WINEBUS))
                self.assertIn('Sony pads keep raw HID', str(printed.call_args))
                # Nintendo's pads are left alone without SDL
                self.assertFalse(any('057e/' in key for key in entries))

    def test_existing_policy_is_reused_from_active_control_set(self):
        with tempfile.TemporaryDirectory() as root:
            wine, _ = self.engine(root)
            prefix = self.prefix(root)
            with patch.object(controllers, 'configure_registry', return_value=False) as configure, patch('builtins.print'):
                controllers.apply(wine, prefix, {})
            entries = configure.call_args.args[-1]
            text = registration_text(entries).splitlines()[2:]
            # Recreate Wine's persisted escaping and CurrentControlSet alias.
            persisted = '[System\\\\Select]\n"Current"=dword:00000002\n'
            for line in text:
                if line.startswith('['):
                    line = line.replace('HKEY_LOCAL_MACHINE\\', '').replace('CurrentControlSet', 'ControlSet002')
                    line = line.replace('\\', '\\\\')
                persisted += line + '\n'
            (prefix / 'system.reg').write_text(persisted)
            with patch.object(controllers, 'configure_registry', wraps=configure_registry), \
                 patch.object(controllers.subprocess, 'run') as run, patch('builtins.print'):
                self.assertFalse(controllers.apply(wine, prefix, {}))
                run.assert_not_called()

    def test_failed_import_never_kills_session_and_failed_restart_stops_launch(self):
        with tempfile.TemporaryDirectory() as root:
            prefix = self.prefix(root)
            with patch.object(controllers, 'configure_registry', side_effect=RuntimeError('import failed')), \
                 patch.object(controllers.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'import failed'):
                    controllers.apply('wine', prefix, {})
                run.assert_not_called()
        for result in (SimpleNamespace(returncode=2), subprocess.TimeoutExpired('wineserver', 25)):
            with tempfile.TemporaryDirectory() as root:
                prefix = self.prefix(root)
                with patch.object(controllers, 'configure_registry', return_value=True), \
                     patch.object(controllers.subprocess, 'run', side_effect=[result]):
                    with self.assertRaisesRegex(RuntimeError, 'could not restart'):
                        controllers.apply('wine', prefix, {})
                self.assertTrue((prefix / controllers.PENDING_RESTART).is_file())

    def test_a_failed_restart_is_retried_on_the_next_launch(self):
        with tempfile.TemporaryDirectory() as root:
            wine, _ = self.engine(root)
            prefix = self.prefix(root)
            with patch.object(controllers, 'configure_registry', return_value=True), \
                 patch.object(controllers.subprocess, 'run', side_effect=subprocess.TimeoutExpired('wineserver', 25)):
                with self.assertRaisesRegex(RuntimeError, 'could not restart'):
                    controllers.apply(wine, prefix, {})
            # the registry matches by now, but WineBus still runs with the old policy
            with patch.object(controllers, 'configure_registry', return_value=False), \
                 patch.object(controllers.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                 patch('builtins.print'):
                self.assertFalse(controllers.apply(wine, prefix, {}))
            server = str(Path(wine).parent / 'wineserver')
            self.assertEqual([call.args[0] for call in run.call_args_list], [[server, '-k'], [server, '-w']])
            self.assertFalse((prefix / controllers.PENDING_RESTART).is_file())



class PackagingTests(unittest.TestCase):
    def test_every_packaging_path_ships_the_mapping_database(self):
        # package-native-backend.py: build-native-app.py's candidates. build-feature-debug.py: build-beta-app.py, which
        # the Release workflow runs on top of an older base app.
        for script in ('package-native-backend.py', 'build-feature-debug.py'):
            with self.subTest(script=script):
                source = (controllers.ROOT / 'scripts' / script).read_text()
                self.assertIn("'assets/controllers/gamecontrollerdb.txt'", source)

if __name__ == '__main__':
    unittest.main()
