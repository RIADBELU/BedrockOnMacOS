"""UWP prototype (scripts/launcher_uwp.py): ownership is required, packages are checked, nothing unsafe is unpacked."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_uwp as uwp


def block_map(files):
    entries = []
    for name, data in files.items():
        blocks = ''.join('<Block Hash="%s"/>' % base64.b64encode(hashlib.sha256(data[i:i + 65536]).digest()).decode()
                         for i in range(0, len(data), 65536))
        entries.append('<File Name="%s" Size="%d" LfhSize="30">%s</File>' % (name.replace('/', '\\'), len(data), blocks))
    return ('<BlockMap xmlns="http://schemas.microsoft.com/appx/2010/blockmap" HashMethod="http://www.w3.org/2001/04/xmlenc#sha256">'
            + ''.join(entries) + '</BlockMap>')


class UWPTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.folder, ignore_errors=True))

    def test_each_installed_build_is_listed_once(self):
        import launcher_service as service
        artifacts = self.folder / 'artifacts'
        builds = [artifacts / 'games/uwp' / ('build-' + version) for version in ('0.12.1', '0.14.0.1')]
        for build in builds:
            build.mkdir(parents=True)
        record = lambda path: ({'path': str(path), 'version': Path(path).name[6:], 'edition': 'uwp'}
                               if Path(path) in builds else None)
        with patch.object(service, 'ARTIFACTS', artifacts), patch.object(uwp, 'enabled', return_value=True), \
                patch.object(service.ios, 'enabled', return_value=False), \
                patch.object(uwp, 'record', side_effect=record), \
                patch.object(uwp, 'installed', return_value=[record(build) for build in builds]):
            listed = service.installed_games()
        self.assertEqual([game['path'] for game in listed], [str(build) for build in builds])

    def test_catalogue_keeps_only_well_formed_release_builds(self):
        payload = [['1.19.83.1', '383FA522-5568-48D1-94FA-DD44B31F02B3', 0], ['1.20.0.20', 'aaaaaaaa-5568-48d1-94fa-dd44b31f02b3', 2],
                   ['../1.0', '383fa522-5568-48d1-94fa-dd44b31f02b3', 0], ['1.16.221.1', 'not-an-id', 0],
                   ['1.16.221.1', 'bc9ded47-a0be-4bcd-a008-2f1c247a22ef', 0]]
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        with patch.object(uwp, 'STATE', self.folder), patch.object(uwp, 'fetch', return_value=response), \
                patch('json.load', return_value=payload):
            builds = uwp.catalogue()
        self.assertEqual(builds, [{'version': '1.19.83.1', 'updateId': '383fa522-5568-48d1-94fa-dd44b31f02b3'},
                                  {'version': '1.16.221.1', 'updateId': 'bc9ded47-a0be-4bcd-a008-2f1c247a22ef'}])

    def test_package_names_are_decoded_and_traversal_is_refused(self):
        self.assertEqual(uwp.package_name('data/gui/edit%400.5x.png'), 'data/gui/edit@0.5x.png')
        for name in ('../escape', '/absolute', 'a/%2E%2E/b', 'back\\slash'):
            with self.assertRaises(RuntimeError, msg=name):
                uwp.package_name(name)

    def test_block_map_detects_a_changed_file(self):
        files = {'Minecraft.Windows.exe': os.urandom(70000), 'data/a.txt': b'hello'}
        for name, data in files.items():
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_bytes(data)
        (self.folder / 'AppxBlockMap.xml').write_text(block_map(files))
        self.assertEqual(uwp.verify_block_map(self.folder), 2)
        (self.folder / 'data/a.txt').write_bytes(b'hellO')
        with self.assertRaises(RuntimeError):
            uwp.verify_block_map(self.folder)

    def fake_xodus(self, body):
        script = self.folder / ('xodus-%d' % len(list(self.folder.glob('xodus-*'))))
        script.write_text('#!/bin/sh\n' + body)
        script.chmod(0o755)
        return script

    def test_ownership_requires_an_issued_licence_and_deletes_its_keys(self):
        state = self.folder / 'state'
        state.mkdir()
        granted = self.fake_xodus('mkdir -p "$3" && printf k > "$3/key.cik"\n')
        refused = self.fake_xodus('echo "licensing: entitlement not found" >&2; exit 1\n')
        with patch.object(uwp, 'STATE', state):
            uwp.verify_ownership(granted, os.environ.copy())
            self.assertEqual(list(state.iterdir()), [])  # the licence's keys are gone
            with self.assertRaisesRegex(RuntimeError, 'did not issue'):
                uwp.verify_ownership(refused, os.environ.copy())
        empty = self.fake_xodus('exit 0\n')  # success without a licence is not ownership
        with patch.object(uwp, 'STATE', state), self.assertRaises(RuntimeError):
            uwp.verify_ownership(empty, os.environ.copy())

    def test_download_checks_ownership_before_windows_update(self):
        calls = []
        with patch.object(uwp, 'STATE', self.folder / 'state'), patch.object(uwp, 'GAMES', self.folder / 'games'), \
                patch.object(uwp, 'catalogue', return_value=[{'version': '1.19.83.1', 'updateId': '383fa522-5568-48d1-94fa-dd44b31f02b3'}]), \
                patch.object(uwp, 'verify_ownership', side_effect=RuntimeError('not owned')), \
                patch.object(uwp, 'resolve', side_effect=lambda *a: calls.append(a)), patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, 'not owned'):
                uwp.download('1.19.83.1', 'xodus', {})
        self.assertEqual(calls, [])

    def test_licence_reaches_the_game_only_when_microsoft_issues_it_now(self):
        with patch('builtins.print'):
            with patch.object(uwp, 'verify_ownership', return_value=None):
                self.assertTrue(uwp.launch_licence('xodus', {}))
            for error in (RuntimeError('Microsoft did not issue a licence (401)'), OSError('no xodus'),
                          __import__('subprocess').TimeoutExpired('xodus', 180)):
                with patch.object(uwp, 'verify_ownership', side_effect=error):
                    self.assertFalse(uwp.launch_licence('xodus', {}))
        game = self.folder / 'build-0.16.1.0'
        build = {'version': '0.16.1.0', 'executable': 'Minecraft.Win10.DX11.exe'}
        for licensed in (True, False):
            seen = {}
            # a value inherited from the launcher's own environment never reaches the game
            with patch.object(uwp, 'record', return_value=build), patch.object(uwp, 'prepare_prefix', return_value=self.folder), \
                    patch.object(uwp, 'launch_environment', return_value={'WINEDLLOVERRIDES': '', 'BLOCKINTOSH_STORE_LICENCE': 'verified'}), \
                    patch('launcher_process.run_streamed', side_effect=lambda command, env, cwd: seen.update(env) or 0), \
                    patch.object(uwp, 'renderer_settings'), patch.object(uwp, 'setup_controllers'), patch.object(uwp, 'wine_for', return_value=Path('/wine')), \
                    patch.object(uwp, 'hosted', return_value=['wine', 'game.exe']), patch('builtins.print'):
                uwp.play(game, 'default', licensed=licensed)
            self.assertEqual(seen.get('BLOCKINTOSH_STORE_LICENCE'), 'verified' if licensed else None)

    def test_the_games_output_goes_to_the_launchs_persistent_log(self):
        game = self.folder / 'build'
        build = {'version': '0.14.0.1', 'executable': 'Minecraft.Win10.DX11.exe'}
        for launch, expected in (({'BOM_LAUNCH_LOG': '/logs/launch.log', 'BOM_LAUNCH_ATTEMPT': 'a1', 'OTHER': 'x'},
                                  ('/logs/launch.log', 'a1')), (None, (None, None))):
            seen = {}
            with patch.object(uwp, 'record', return_value=build), patch.object(uwp, 'prepare_prefix', return_value=self.folder), \
                    patch.object(uwp, 'launch_environment', return_value={'WINEDLLOVERRIDES': '', 'BOM_LAUNCH_LOG': '/stale'}), \
                    patch('launcher_process.run_streamed', side_effect=lambda command, env, cwd: seen.update(env) or 0), \
                    patch.object(uwp, 'renderer_settings'), patch.object(uwp, 'setup_controllers'), patch.object(uwp, 'wine_for', return_value=Path('/wine')), \
                    patch.object(uwp, 'hosted', return_value=['wine', 'game.exe']), patch('builtins.print'):
                uwp.play(game, 'default', launch_env=launch)
            self.assertEqual((seen.get('BOM_LAUNCH_LOG'), seen.get('BOM_LAUNCH_ATTEMPT')), expected)
            self.assertNotIn('OTHER', seen)

    def test_a_prefix_from_another_wine_is_updated_before_anything_with_a_short_timeout_runs(self):
        import os
        engine = self.folder / 'engine'
        (engine / 'bin').mkdir(parents=True)
        (engine / 'share/wine').mkdir(parents=True)
        wine, inf = engine / 'bin/wine', engine / 'share/wine/wine.inf'
        inf.touch()
        os.utime(inf, (1796602303, 1796602303))
        prefix = self.folder / 'prefix'
        prefix.mkdir()
        self.assertFalse(uwp.prefix_outdated(prefix, wine))              # a new prefix: prepared by its stamp
        (prefix / '.update-timestamp').write_text('1796602303\n')
        self.assertFalse(uwp.prefix_outdated(prefix, wine))
        (prefix / '.update-timestamp').write_text('disable\n')
        self.assertFalse(uwp.prefix_outdated(prefix, wine))
        (prefix / '.update-timestamp').write_text('1790000000\n')        # left by an earlier Blockintosh Wine
        self.assertTrue(uwp.prefix_outdated(prefix, wine))
        self.assertFalse(uwp.prefix_outdated(prefix, self.folder / 'missing/bin/wine'))

        (prefix / '.blockintosh-uwp-overlay').write_text('overlay')
        for timestamp, commands in (('1790000000', 2), ('1796602303', 0)):
            (prefix / '.update-timestamp').write_text(timestamp + '\n')
            with patch.object(uwp, 'prefix_for', return_value=prefix), patch.object(uwp, 'resolve_backend', return_value='d3dmetal'), \
                    patch.object(uwp, 'launch_environment', return_value={}), patch.object(uwp, 'wine_for', return_value=wine), \
                    patch.object(uwp, 'overlay_record', return_value='overlay'), patch.object(uwp, 'register') as register, \
                    patch.object(uwp.subprocess, 'run') as run, patch('builtins.print') as say:
                self.assertEqual(uwp.prepare_prefix('default', 'd3dmetal'), prefix)
            self.assertEqual(run.call_count, commands)
            if commands:
                self.assertEqual(run.call_args_list[0].args[0], [str(wine), 'wineboot', '-u'])
                self.assertEqual(run.call_args_list[0].kwargs['timeout'], 900)
                self.assertIn('Updating', say.call_args.args[0])
                register.assert_called_once()

    def test_fex_launch_runs_in_its_host_against_the_linked_runtime(self):
        import launcher_game_host, launcher_metalsharp, launcher_overlay
        wine = Path('/data/uwp/runtime/fex-engine/bin/wine')
        exe = Path('/games/build/Minecraft.Win10.DX11.exe')
        env = {}
        with patch.object(launcher_game_host, 'executable', return_value=Path('/host/MinecraftGameHost')) as executable, \
                patch.object(uwp, 'fex_host_signed', return_value=True), patch.object(launcher_game_host, 'prepare_session'), \
                patch.object(launcher_metalsharp, 'installed_root', return_value=Path('/runtime')), \
                patch.object(launcher_overlay, 'configure_launch'), patch('builtins.print'):
            command = uwp.hosted(wine, env, 'default', exe.parent, exe, 'fex-mullion')
        # the host is checked against the installed runtime it is pinned to, then loads the copy's identical ntdll
        self.assertEqual(executable.call_args[0], (Path('/runtime/bin/wine'), launcher_game_host.UWP_FEX_BUNDLE))
        self.assertEqual(command, ['/host/MinecraftGameHost', str(exe)])   # the game's own process, no start.exe
        self.assertEqual(env['BOM_GAME_HOST_NTDLL'], '/data/uwp/runtime/fex-engine/lib/wine/aarch64-unix/ntdll.so')
        self.assertEqual((env['BOM_GAME_HOST_EXEC'], env['BOM_WINE_EXEC']), ('/host/MinecraftGameHost', str(wine)))
        # no host: the copy's Wine runs the game
        env = {}
        with patch.object(launcher_game_host, 'executable', side_effect=RuntimeError('missing')), \
                patch.object(launcher_metalsharp, 'installed_root', return_value=Path('/runtime')), \
                patch.object(launcher_overlay, 'configure_launch'), patch('builtins.print'):
            self.assertEqual(uwp.hosted(wine, env, 'default', exe.parent, exe, 'fex-mullion'), [str(wine), str(exe)])
        self.assertNotIn('BOM_GAME_HOST_NTDLL', env)
        # an ad-hoc host (a local build this Mac's Developer ID can't sign with Wine's profile): Wine runs the game
        env = {}
        with tempfile.TemporaryDirectory() as folder:
            host = Path(folder) / 'MinecraftUWPFEXGameHost.app/Contents/MacOS/MinecraftGameHost'
            host.parent.mkdir(parents=True)
            self.assertFalse(uwp.fex_host_signed(host))
            with patch.object(launcher_game_host, 'executable', return_value=host), \
                    patch.object(launcher_metalsharp, 'installed_root', return_value=Path('/runtime')), \
                    patch.object(launcher_overlay, 'configure_launch'), patch('builtins.print'):
                self.assertEqual(uwp.hosted(wine, env, 'default', exe.parent, exe, 'fex-mullion'), [str(wine), str(exe)])
            self.assertNotIn('BOM_GAME_HOST_EXEC', env)
            (host.parent.parent / 'embedded.provisionprofile').write_bytes(b'profile')
            self.assertTrue(uwp.fex_host_signed(host))

    def test_fex_launch_uses_the_profile_metalfx_with_ray_tracing_and_dlss_off(self):
        import launcher_fex_metalfx as metalfx, launcher_fex_features as features, launcher_graphics as graphics
        env = {'MULLION_CONFIG': 'inherited'}
        settings = {'fexMetalFXScale': '1.5', 'fexMetalFXSharpness': '25', 'fexRayTracing': True, 'fexDLSS': True}
        with patch.object(uwp, 'STATE', self.folder), patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(metalfx, 'fanless_macbook_air', return_value=False), \
                patch.object(graphics, 'prepare_session') as session, patch('builtins.print'):
            uwp.renderer_settings('default', env, self.folder / 'prefix', Path('/wine'), 'fex-mullion')
        self.assertEqual(env[metalfx.ENVIRONMENT], '1.5')
        self.assertEqual((env[features.ENVIRONMENT['rtx']], env[features.ENVIRONMENT['dlss']]), ('0', '0'))
        self.assertIn('d3d11.metalSpatialUpscale=True', env['MULLION_CONFIG'])
        self.assertIn('d3d11.metalSpatialUpscaleFactor = 1.5', (self.folder / 'launch/fex/.blockintosh-graphics/mullion.conf').read_text())
        self.assertEqual(env['BOM_METALFX_SHARPNESS'], '0.25')
        self.assertIn('nvngx,_nvngx,nvapi64=d', env['WINEDLLOVERRIDES'])
        # the session restarts when the display's input scale changes
        session.assert_called_once_with(Path('/wine'), self.folder / 'prefix', env, 'fex-mullion')

    def test_rosetta_mullion_runs_on_the_linked_x86_64_runtime_with_its_metalfx(self):
        import launcher_game_host, launcher_overlay, launcher_fex_metalfx as metalfx, launcher_graphics as graphics
        overlay = self.folder / 'uwp-build'
        (overlay / 'x86_64-windows').mkdir(parents=True)
        (overlay / 'x86_64-windows/twinapi.appcore.dll').write_bytes(b'MZ')
        with patch.object(uwp, 'OVERLAY', overlay):
            self.assertEqual(uwp.resolve_backend('dxmt'), 'dxmt')   # no longer started on GPTK 3
        self.assertEqual(uwp.prefix_for('p', 'dxmt').parent.name, 'prefixes')   # Rosetta's prefix, shared with GPTK
        with patch.object(uwp, 'linked_runtime', return_value=Path('/data/uwp/runtime/rosetta-engine')) as linked:
            self.assertEqual(uwp.wine_for('dxmt'), Path('/data/uwp/runtime/rosetta-engine/bin/wine'))
        linked.assert_called_once_with('rosetta')
        # the Mullion lane's own MetalFX preference; ray tracing and DLSS off
        env = {}
        settings = {'mullionMetalFXScale': '1.75', 'mullionRayTracing': True, 'mullionDLSS': True, 'fexMetalFXScale': 'off'}
        with patch.object(uwp, 'STATE', self.folder), patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(graphics, 'prepare_session'), patch('builtins.print'):
            uwp.renderer_settings('default', env, self.folder / 'prefix', Path('/wine'), 'dxmt')
        self.assertEqual((env[metalfx.ENVIRONMENT], env['BOM_FEX_RTX'], env['BOM_FEX_DLSS']), ('1.75', '0', '0'))
        self.assertIn('metalSpatialUpscaleFactor = 1.75', (self.folder / 'launch/rosetta/.blockintosh-graphics/mullion.conf').read_text())
        # its host loads the linked copy's ntdll
        wine = Path('/data/uwp/runtime/rosetta-engine/bin/wine')
        env = {}
        with patch.object(launcher_game_host, 'executable', return_value=Path('/host/MinecraftGameHost')) as executable, \
                patch.object(launcher_game_host, 'prepare_session'), patch.object(launcher_overlay, 'configure_launch'), \
                patch.object(uwp, 'engine_root', return_value=Path('/runtime')), patch('builtins.print'):
            uwp.hosted(wine, env, 'default', Path('/games/build'), Path('/games/build/game.exe'), 'dxmt')
        self.assertEqual(executable.call_args[0], (Path('/runtime/bin/wine'), launcher_game_host.UWP_BUNDLE))
        self.assertEqual(env['BOM_GAME_HOST_NTDLL'], '/data/uwp/runtime/rosetta-engine/lib/wine/x86_64-unix/ntdll.so')

    def test_gptk_launch_uses_the_gptk_metalfx_without_ray_tracing(self):
        import launcher_graphics as graphics
        env = {'D3DM_MTL4': '1'}
        settings = {'gptkMetalFXScale': '2', 'gptkMetalFXSharpness': 'auto', 'gptkDLSS': True}
        with patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(graphics, 'prepare_session') as session, patch('builtins.print'):
            uwp.renderer_settings('default', env, self.folder / 'prefix', Path('/wine'), 'd3dmetal')
        self.assertEqual((env['BOM_METALFX_SPATIAL_FACTOR'], env['BOM_METALFX_SHARPNESS'], env['D3DM_MTL4']), ('2', '0.15', '0'))
        self.assertIn('d3d11.metalSpatialUpscaleFactor=2', env['D3DMETAL_METALFX_CONFIG'])
        session.assert_called_once_with(Path('/wine'), self.folder / 'prefix', env, 'd3dmetal')
        # the GPTK launch environment never offers DirectX Raytracing to these builds
        with patch.object(graphics, 'runtime_plan', return_value={'available': False, 'missing': ['x']}) as plan:
            with self.assertRaises(RuntimeError):
                uwp.launch_environment('d3dmetal', self.folder)
        self.assertIs(plan.call_args.kwargs['dxr'], False)

    def test_launch_shows_the_metal_hud_when_asked(self):
        game = self.folder / 'game'
        game.mkdir()
        build = {'version': '0.14.0.1', 'executable': 'Minecraft.Win10.DX11.exe'}
        for hud in (False, True):
            seen = {}
            with patch.object(uwp, 'record', return_value=build), patch.object(uwp, 'prepare_prefix', return_value=self.folder), \
                    patch.object(uwp, 'launch_environment', return_value={'WINEDLLOVERRIDES': '', 'MTL_HUD_ENABLED': '1'}), \
                    patch('launcher_process.run_streamed', side_effect=lambda command, env, cwd: seen.update(env) or 0), \
                    patch.object(uwp, 'renderer_settings'), patch.object(uwp, 'setup_controllers'), patch.object(uwp, 'wine_for', return_value=Path('/wine')), \
                    patch.object(uwp, 'hosted', return_value=['wine', 'game.exe']), patch('builtins.print'):
                uwp.play(game, 'default', metal_hud=hud)
            self.assertEqual(seen.get('MTL_HUD_ENABLED'), '1' if hud else None)

    def test_launch_runs_in_the_windows_10_host_with_overlay_and_quit(self):
        import launcher_game_host, launcher_overlay, launcher_quit
        env = {'WINEDLLOVERRIDES': '', 'WINEPREFIX': str(self.folder)}
        with patch.object(launcher_game_host, 'executable', return_value=Path('/host/MinecraftGameHost')) as executable, \
                patch.object(launcher_game_host, 'prepare_session') as session, \
                patch.object(launcher_overlay, 'configure_launch') as overlay, patch('builtins.print'):
            self.assertEqual(uwp.hosted(Path('/wine/bin/wine'), env, 'default', Path('/games/build'),
                                        Path('/games/build/game.exe')), ['/host/MinecraftGameHost', '/games/build/game.exe'])
        self.assertEqual(executable.call_args[0][1], launcher_game_host.UWP_BUNDLE)
        self.assertNotIn('BOM_GAME_HOST_NTDLL', env)   # GPTK runs the installed runtime itself
        self.assertEqual((env['BOM_GAME_HOST_EXEC'], env['BOM_WINE_EXEC'], env['BOM_GAME_DIR']),
                         ('/host/MinecraftGameHost', '/wine/bin/wine', '/games/build'))
        session.assert_called_once()
        overlay.assert_called_once_with('default', env)
        # no host built: plain Wine, nothing hosted
        env = {}
        with patch.object(launcher_game_host, 'executable', side_effect=RuntimeError('missing\nrebuild')), \
                patch('builtins.print'):
            self.assertEqual(uwp.hosted('wine', env, 'default', Path('/games/build'), Path('/games/build/game.exe')),
                             ['wine', '/games/build/game.exe'])
        self.assertNotIn('BOM_GAME_HOST_EXEC', env)
        # the quit shortcut's marker makes it a normal exit
        build = {'version': '0.16.1.0', 'executable': 'Minecraft.Win10.DX11.exe'}
        def quit_by_shortcut(command, env, cwd):
            launcher_quit.request(self.folder)
            return 137
        with patch.object(uwp, 'record', return_value=build), patch.object(uwp, 'prepare_prefix', return_value=self.folder), \
                patch.object(uwp, 'launch_environment', return_value={'WINEDLLOVERRIDES': ''}), \
                patch.object(uwp, 'renderer_settings'), patch.object(uwp, 'setup_controllers'), patch.object(uwp, 'wine_for', return_value=Path('/wine')), \
                patch.object(uwp, 'hosted', return_value=['host', 'game.exe']), \
                patch('launcher_process.run_streamed', side_effect=quit_by_shortcut), patch('builtins.print'):
            self.assertEqual(uwp.play(self.folder / 'build', 'default'), 0)
        self.assertFalse(launcher_quit.marker(self.folder).exists())

    def test_unpack_rejects_unsafe_members(self):
        archive = self.folder / 'bad.appx'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('../outside.txt', b'x')
        with self.assertRaises(RuntimeError):
            uwp.unpack(archive, self.folder / 'out')
        self.assertFalse((self.folder / 'outside.txt').exists())

    def test_record_needs_marker_and_executable(self):
        game = self.folder / 'build-1.19.83.1'
        game.mkdir()
        self.assertIsNone(uwp.record(game))
        (game / uwp.MARKER).write_text(json.dumps({'version': '1.19.83.1', 'packageVersion': '1.19.8301.0'}))
        self.assertIsNone(uwp.record(game))
        (game / 'Minecraft.Windows.exe').write_bytes(b'MZ')
        self.assertEqual(uwp.record(game)['edition'], 'uwp')
        self.assertEqual(uwp.record(game)['executable'], 'Minecraft.Windows.exe')

    def test_old_builds_use_the_executable_their_manifest_names(self):
        manifest = ('<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"><Applications>'
                    '<Application Id="App" Executable="%s"/></Applications></Package>')
        game = self.folder / 'build-0.16.1.0'
        game.mkdir()
        (game / uwp.MARKER).write_text(json.dumps({'version': '0.16.1.0', 'packageVersion': '0.1601.0.0'}))
        (game / 'AppxManifest.xml').write_text(manifest % 'Minecraft.Win10.DX11.exe')
        self.assertIsNone(uwp.record(game))   # named, but not there
        (game / 'Minecraft.Win10.DX11.exe').write_bytes(b'MZ')
        self.assertEqual(uwp.record(game)['executable'], 'Minecraft.Win10.DX11.exe')
        # never a path out of the build folder, nor anything but an .exe
        for name in ('../Minecraft.Win10.DX11.exe', 'sub\\Minecraft.exe', 'run.bat'):
            (game / 'AppxManifest.xml').write_text(manifest % name)
            self.assertIsNone(uwp.executable(game), name)

    def test_profile_prefixes_are_named_safely_and_listed_for_sign_out(self):
        with patch.object(uwp, 'STATE', self.folder):
            self.assertEqual(uwp.prefix_for('../x y').name, '.._x_y')
            self.assertEqual(uwp.prefix_for('../x y').parent, self.folder / 'prefixes')
            ready = uwp.prefix_for('ready')
            ready.mkdir(parents=True)
            (ready / 'system.reg').write_text('WINE REGISTRY Version 2\n')
            uwp.prefix_for('empty').mkdir()
            self.assertEqual(uwp.prefixes(), [ready])

    def test_fex_prefixes_are_kept_apart_and_stopped_by_fex(self):
        with patch.object(uwp, 'STATE', self.folder):
            rosetta, fex = uwp.prefix_for('p', 'd3dmetal-gptk3'), uwp.prefix_for('p', 'fex-mullion')
            self.assertEqual(rosetta.parent, self.folder / 'prefixes')
            self.assertEqual(fex.parent, self.folder / 'prefixes-fex')
            for prefix in (rosetta, fex):
                prefix.mkdir(parents=True)
                (prefix / 'system.reg').write_text('WINE REGISTRY Version 2\n')
            self.assertEqual(uwp.prefixes_with_engines(), [(rosetta, uwp.ENGINE), (fex, 'metalsharp-fex')])
            self.assertEqual(uwp.engine_for('fex-mullion'), 'metalsharp-fex')
            self.assertEqual(uwp.engine_for('d3dmetal'), uwp.ENGINE)

    def test_backend_follows_the_profile_lane_when_its_dlls_are_present(self):
        overlay = self.folder / 'uwp-build'
        with patch.object(uwp, 'OVERLAY', overlay), patch.object(uwp, 'FEX_OVERLAY', overlay / 'aarch64-windows'):
            # Rosetta only: GPTK 4, GPTK 3 and Mullion run; FEX starts on GPTK 3
            (overlay / 'x86_64-windows').mkdir(parents=True)
            (overlay / 'x86_64-windows/twinapi.appcore.dll').write_bytes(b'MZ')
            self.assertFalse(uwp.fex_available())
            for backend in ('d3dmetal', 'd3dmetal-gptk3', 'dxmt'):
                self.assertEqual(uwp.resolve_backend(backend), backend)
            for backend in ('fex-mullion', 'fex-vkd3d', None):
                self.assertEqual(uwp.resolve_backend(backend), uwp.DEFAULT_BACKEND, backend)
            # with the ARM64X DLLs, FEX runs them on Mullion (D3D11), whichever FEX renderer is selected
            (overlay / 'aarch64-windows').mkdir()
            (overlay / 'aarch64-windows/twinapi.appcore.dll').write_bytes(b'MZ')
            (overlay / 'overlay-aarch64.json').write_text('{}')
            self.assertTrue(uwp.fex_available())
            for backend in ('fex-mullion', 'fex-vkd3d'):
                self.assertEqual(uwp.resolve_backend(backend), 'fex-mullion', backend)
            self.assertEqual(uwp.resolve_backend('dxmt'), 'dxmt')

    def test_fex_launch_allows_d3d11_and_runs_the_linked_runtime(self):
        plan = {'overrides': ['d3d11,d3d10core=d'], 'environment': {}, 'components': [], 'missing': []}
        def apply(backend, env, *args, **kwargs):
            self.assertEqual(backend, 'fex-mullion')
            env.update(GRAPHICS_BACKEND='dxmt', WINEDLLPATH='')
            return plan
        with patch('launcher_graphics.apply_environment', side_effect=apply), \
                patch.object(uwp, 'fex_runtime', return_value=self.folder / 'engine'):
            env = uwp.launch_environment('fex-mullion', self.folder / 'prefix')
        self.assertNotIn('d3d11', env['WINEDLLOVERRIDES'])
        self.assertNotIn('WINEDLLPATH', env)
        self.assertEqual((env['GRAPHICS_BACKEND'], env['BOM_CPU_RUNTIME'], env['WINEMSYNC']), ('dxmt', 'metalsharp-fex', '1'))
        self.assertEqual(env['WINEPREFIX'], str(self.folder / 'prefix'))

    def test_experiment_setting_keeps_other_settings(self):
        settings = self.folder / 'launcher-settings.json'
        settings.write_text(json.dumps({'runtimeCompatibilityRetry': True}))
        with patch.object(uwp, 'SETTINGS', settings), patch.object(uwp, 'available', return_value=True), \
                patch.dict(os.environ, {}, clear=False):
            os.environ.pop('BOM_UWP_PROTOTYPE', None)
            uwp.set_enabled(True)
            self.assertTrue(uwp.enabled())
            uwp.set_enabled(False)
            self.assertFalse(uwp.enabled())
            self.assertTrue(json.loads(settings.read_text())['runtimeCompatibilityRetry'])
        with patch.object(uwp, 'SETTINGS', settings), patch.object(uwp, 'available', return_value=False), \
                self.assertRaises(RuntimeError):
            uwp.set_enabled(True)

    def test_pinned_microsoft_root(self):
        self.assertIsNotNone(uwp.microsoft_context())

    def test_launcher_has_art_for_builds_without_their_own(self):
        # Windows 10 Edition builds have no hbui menu art; the launcher finds them by the marker and shows its own.
        sources = ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS'
        art = sources / 'Resources/windows10-edition-art.png'
        self.assertTrue(art.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
        swift = (sources / 'LauncherImages.swift').read_text()
        self.assertIn('"' + art.name + '"', swift)
        self.assertIn('"' + uwp.MARKER + '"', swift)



class UWPControllerTests(unittest.TestCase):
    def test_play_sets_up_controllers_after_the_prefix_and_before_the_game_session(self):
        import inspect
        source = inspect.getsource(uwp.play)
        self.assertLess(source.index('prepare_prefix('), source.index('setup_controllers('))
        self.assertLess(source.index('setup_controllers('), source.index('hosted('))
        calls = []
        import launcher_controllers
        with patch.object(launcher_controllers, 'environment', side_effect=lambda env, wine: calls.append('environment')), \
                patch.object(launcher_controllers, 'apply', side_effect=lambda wine, prefix, env: calls.append('apply')):
            uwp.setup_controllers(Path('/wine'), Path('/prefix'), {})
        self.assertEqual(calls, ['environment', 'apply'])

if __name__ == '__main__':
    unittest.main()
