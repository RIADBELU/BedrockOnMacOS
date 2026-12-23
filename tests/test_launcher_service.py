"""Check video-edit boundaries and the ported catalogue trust checks."""
import json
import contextlib
import fcntl
import io
import os
from pathlib import Path
import sys
import tempfile
import subprocess
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_service as service


class LauncherTests(unittest.TestCase):
    def test_download_options_validate_products_and_bound_concurrency(self):
        env = service.download_options({'keep': 'value'}, 'release', ' 9nxp44l49shj ', 16)
        self.assertEqual(env['BOM_XODUS_PRODUCT'], service.BUNDLE_PRODUCT)
        self.assertEqual(env['BOM_XODUS_PACKAGE_PRODUCT'], service.PRODUCTS['release'][0])
        self.assertEqual(env['BOM_XODUS_PARALLEL'], '16')
        self.assertEqual(env['keep'], 'value')
        for connections in (0, 17, True):
            with self.assertRaises(RuntimeError): service.download_options({}, 'release', connections=connections)
        for product in ('', '--help', 'https://example.com', '9NXP44L49SHJ\nX'):
            with self.assertRaises(RuntimeError): service.download_options({}, 'release', product)
        with self.assertRaisesRegex(RuntimeError, 'contains Release'):
            service.download_options({}, 'preview', service.BUNDLE_PRODUCT)

    def test_download_connections_are_forwarded_to_xodus_without_shell(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(service, 'run_streamed', return_value=0) as run:
            env = service.download_options({}, 'release', connections=4)
            service.acquire_build(service.BUNDLE_PRODUCT, Path(folder), env)
        self.assertEqual(run.call_args.args[0][-2:], ['--parallel', '4'])
        self.assertEqual(run.call_args.kwargs['env']['BOM_XODUS_PACKAGE_PRODUCT'], service.PRODUCTS['release'][0])

    def test_bundle_resolves_bedrock_component_and_stages_without_overwriting_latest(self):
        existing = self.path.parent / 'games/release/latest'
        existing.mkdir(parents=True)
        fixture = existing / 'Minecraft.Windows.exe'
        fixture.write_bytes(b'original game')
        env = service.download_options({}, 'release', service.BUNDLE_PRODUCT)
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'acquire_build') as acquire, \
                patch.object(service, 'game_record', return_value={'edition': 'release', 'version': 'new'}), \
                patch.object(service, 'installed_games', return_value=[]):
            destination = service.download_build('release', 'latest', env)
        self.assertEqual(acquire.call_args.args[0], service.PRODUCTS['release'][0])
        self.assertNotEqual(destination, existing)
        self.assertTrue(destination.is_dir())
        self.assertEqual(fixture.read_bytes(), b'original game')

    def test_custom_product_wrong_edition_never_replaces_existing_build(self):
        existing = self.path.parent / 'games/release/latest'
        existing.mkdir(parents=True)
        fixture = existing / 'Minecraft.Windows.exe'
        fixture.write_bytes(b'original game')
        env = service.download_options({}, 'release', service.PRODUCTS['preview'][0])
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'acquire_build'), \
                patch.object(service, 'game_record', return_value={'edition': 'preview', 'version': 'new'}):
            with self.assertRaisesRegex(RuntimeError, 'does not match'):
                service.download_build('release', 'latest', env)
        self.assertEqual(fixture.read_bytes(), b'original game')
        self.assertEqual(list(existing.parent.iterdir()), [existing])

    def setUp(self):
        # These tests assume a macOS that allows every renderer (GPTK 4 needs 27); tests of other versions patch it
        # again themselves. Without this the default renderer depends on the Mac running the tests.
        mac_ver = patch('platform.mac_ver', return_value=('27.0.1', (), 'arm64'))
        mac_ver.start()
        self.addCleanup(mac_ver.stop)
        integrity = patch.object(service.launcher_installation, 'verify')
        integrity.start(); self.addCleanup(integrity.stop)
        requirements = patch.object(service, 'require_rosetta')
        requirements.start(); self.addCleanup(requirements.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'options.txt'
        data = patch.object(service, 'DATA', self.path.parent)
        data.start(); self.addCleanup(data.stop)
        self.original = b'gfx_vsync:1\r\ngfx_max_framerate:0\r\ngfx_max_framerate_advanced:0\r\nkeep:untouched\r\n'
        self.path.write_bytes(self.original)

    def test_game_os_check_precedes_account_or_game_access(self):
        with patch.object(service, 'require_game_macos', side_effect=RuntimeError('gameplay requires macOS 26.4')), \
                patch.object(service, 'game_record') as record, patch.object(service.accounts, 'resolve') as account:
            with self.assertRaisesRegex(RuntimeError, 'gameplay requires macOS 26.4'):
                service.launch_check('default', self.path.parent)
        record.assert_not_called()
        account.assert_not_called()

    def test_launch_check_honors_shortcut_renderer_override(self):
        with patch.object(service, 'require_game_macos') as gate, \
                patch.object(service, 'game_record', return_value=None), \
                patch.object(service.graphics_backend, 'read_backend') as stored:
            with self.assertRaisesRegex(RuntimeError, 'complete installed Minecraft'):
                service.launch_check('default', self.path.parent, 'd3dmetal-gptk3')
        gate.assert_called_once_with('d3dmetal-gptk3')
        stored.assert_not_called()

    def test_active_game_blocks_video_edit(self):
        with patch.object(service, 'game_running', return_value=True):
            with self.assertRaisesRegex(RuntimeError, 'Close Minecraft'):
                service.apply_graphics(self.path.parent, False, 120)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_download_verifies_and_returns_exact_build_before_runtime_setup(self):
        for edition, version in [('release', 'latest'), ('preview', '1.26.1.0')]:
            with self.subTest(edition=edition), \
                    patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service, 'catalogue', return_value=[{'version': version, 'urls': ['https://example.test/build.msixvc']}]), \
                    patch.object(service, 'run_streamed', return_value=0) as run, \
                    patch.object(service, 'game_record', return_value={'version': '1.26.1.0', 'edition': edition}) as verify, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                destination = service.download_build(edition, version, {'BOM_XODUS_PROFILE': 'test-scope'})
            events = [json.loads(line) for line in output.getvalue().splitlines() if line.startswith('{')]
            self.assertEqual([event['phase'] for event in events], ['preparing', 'verifying'])
            self.assertEqual(run.call_args.kwargs['env'], {'BOM_XODUS_PROFILE': 'test-scope', 'BOM_XODUS_PROGRESS': '1'})
            self.assertEqual(run.call_args.args[0][2], service.PRODUCTS[edition][0] if version == 'latest' else 'https://example.test/build.msixvc')
            verify.assert_called_once_with(self.path.parent / 'games' / edition / version)
            self.assertEqual(destination, self.path.parent / 'games' / edition / version)

    def test_incomplete_download_never_reports_success(self):
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', return_value=0), \
                patch.object(service, 'game_record', return_value={'version': '1.26.5203.0', 'edition': 'release'}), \
                patch.object(service.launcher_installation, 'verify', side_effect=RuntimeError('missing font')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaisesRegex(RuntimeError, 'missing font'):
                service.download_build('release', 'latest', {})
        self.assertNotIn('Downloaded:', output.getvalue())

    def test_authentication_failure_even_with_zero_exit_never_prepares_runtime(self):
        # A failed exit forgets the refused Store session. store_forget is always replaced here: the real one deletes
        # the default Store sign-in from the Keychain of whoever runs the tests.
        for code, forgotten, message in ((0, True, 'Open Microsoft Store sign-in'),
                                         (101, True, 'expired sign-in was removed: choose Play again'),
                                         (101, False, 'Open Microsoft Store sign-in')):
            def download(command, *, on_line, **kwargs):
                on_line('Failed to authenticate Xbox user: reqwest::Error { kind: Status(400, None) }\n')
                return code
            with self.subTest(code=code, forgotten=forgotten), \
                    patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service.accounts, 'store_forget', return_value=forgotten) as forget, \
                    patch.object(service, 'run_streamed', side_effect=download) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, message):
                    service.install_build('release', 'latest', self.path.parent, 'mcsoda-x64', 'd3dmetal', {})
            self.assertEqual(forget.call_count, 1 if code else 0)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][1], 'streaming')

    def test_destination_write_failure_precedes_acquisition(self):
        destination = self.path.parent / 'unwritable'
        with patch.object(service.tempfile, 'TemporaryFile', side_effect=PermissionError('access denied')), \
                patch.object(service, 'run_streamed') as run:
            with self.assertRaisesRegex(RuntimeError, 'cannot write.*' + str(destination)):
                service.acquire_build('product', destination, {})
        run.assert_not_called()

    def test_a_refused_store_session_is_forgotten_so_play_asks_for_sign_in_again(self):
        def download(command, *, on_line, **kwargs):
            on_line("thread 'main' panicked at crates/xodus/src/api/xbox/mod.rs:54:10:\n")
            on_line('Failed to authenticate Xbox user: reqwest::Error { kind: Status(400, None), '
                    'url: "https://user.auth.xboxlive.com/user/authenticate" }\n')
            return 101
        scope = '1d0e3a4c-2b5f-4f6a-8c7d-9e0f1a2b3c4d'
        with patch.object(service, 'run_streamed', side_effect=download), \
                patch.object(service.accounts, 'store_forget', return_value=True) as forget, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'expired sign-in was removed.*do not need to reinstall'):
                service.acquire_build('product', self.path.parent, {'BOM_XODUS_PROFILE': scope})
        forget.assert_called_once_with(scope)
        # a launch: the same refusal from the licensed launch, seen through the runtime's output
        lines = []
        with patch.object(service.runtime_compat, 'run_streamed',
                          side_effect=lambda command, *, env, on_line: (on_line('Failed to authenticate Xbox user: '
                                                                                'Status(400, None)\n'), 101)[1]):
            code, _ = service.runtime_compat.attempt(['launch'], {}, None, lambda line: lines.append(line))
        self.assertEqual(code, 101)
        self.assertTrue(service.xodus_authentication_failed(lines[0]))
        self.assertFalse(service.xodus_authentication_failed('Failed to authenticate Xbox user: connection timed out'))

    def test_network_failure_is_not_reported_as_a_rejected_sign_in(self):
        def download(command, *, on_line, **kwargs):
            on_line('Failed to authenticate Xbox user: connection timed out\n')
            return 101
        with patch.object(service, 'run_streamed', side_effect=download), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'download failed'):
                service.acquire_build('product', self.path.parent, {})

    def test_a_full_device_group_says_so_with_the_page_to_remove_one(self):
        def download(command, *, on_line, **kwargs):
            on_line('Error: not entitled to this content: Device group is full, please remove a device\n')
            return 1
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', side_effect=download), \
                patch.object(service, 'game_record') as verify, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'Too many devices.*account.microsoft.com/devices/content'):
                service.download_build('release', 'latest', {})
        verify.assert_not_called()

    def test_an_account_without_minecraft_is_told_so_even_when_xodus_exits_zero(self):
        def download(command, *, on_line, **kwargs):
            on_line('not entitled to this content: Users do not possess any satisfying entitlements for the content '
                    'id in question.\n')
            return 0
        for side_by_side in (False, True):
            with self.subTest(side_by_side=side_by_side), patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service, 'run_streamed', side_effect=download), \
                    patch.object(service, 'game_record') as verify, \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'doesn’t own Minecraft for Windows'):
                    service.download_build('preview', 'latest', {}, side_by_side=side_by_side)
                verify.assert_not_called()

    def test_zero_exit_after_disk_space_failure_does_not_reach_verification(self):
        def download(command, *, on_line, **kwargs):
            on_line('not enough free disk space on /test: need 100 bytes, have 0 bytes\n')
            return 0
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', side_effect=download), \
                patch.object(service, 'game_record') as verify, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'not enough free space'):
                service.download_build('release', 'latest', {})
        verify.assert_not_called()

    def test_profile_update_publishes_separate_build_and_preserves_existing_data(self):
        old = self.path.parent / 'games/release/latest'
        old.mkdir(parents=True)
        (old / 'Minecraft.Windows.exe').write_bytes(b'old shared build')
        saved_data = self.path.parent / 'profile/worlds/level.dat'
        saved_data.parent.mkdir(parents=True)
        saved_data.write_bytes(b'world and settings fixture')

        def download(command, **kwargs):
            self.assertEqual(command[2], service.PRODUCTS['release'][0])
            Path(command[3], 'Minecraft.Windows.exe').write_bytes(b'new verified build')
            return 0

        record = {'version': '1.26.6001.0', 'edition': 'release'}
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', side_effect=download), \
                patch.object(service, 'installed_games', return_value=[]), \
                patch.object(service, 'game_record', return_value=record), \
                contextlib.redirect_stdout(io.StringIO()):
            destination = service.download_build('release', 'latest', {}, side_by_side=True)
        self.assertNotEqual(destination, old)
        self.assertEqual((destination / 'Minecraft.Windows.exe').read_bytes(), b'new verified build')
        self.assertEqual((old / 'Minecraft.Windows.exe').read_bytes(), b'old shared build')
        self.assertEqual(saved_data.read_bytes(), b'world and settings fixture')
        self.assertFalse(list(old.parent.glob('.download-*')))

    def test_failed_profile_update_cleans_staging_and_keeps_old_build(self):
        old = self.path.parent / 'games/release/latest'
        old.mkdir(parents=True)
        (old / 'Minecraft.Windows.exe').write_bytes(b'old build')
        for failure in ('download', 'verification', 'edition'):
            with self.subTest(failure=failure), \
                    patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service, 'run_streamed', return_value=0, side_effect=RuntimeError('download failed') if failure == 'download' else None), \
                    patch.object(service, 'game_record', return_value={'version': '1.26.1.0', 'edition': 'preview' if failure == 'edition' else 'release'}), \
                    patch.object(service.launcher_installation, 'verify', side_effect=RuntimeError('verification failed') if failure == 'verification' else None), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    service.download_build('release', 'latest', {}, side_by_side=True)
            self.assertEqual((old / 'Minecraft.Windows.exe').read_bytes(), b'old build')
            self.assertEqual(list(old.parent.iterdir()), [old])

    def test_profile_update_reuses_verified_build_of_same_version_and_edition(self):
        existing = self.path.parent / 'games/release/existing'
        existing.mkdir(parents=True)
        record = {'path': str(existing), 'version': '1.26.1.0', 'edition': 'release'}
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', return_value=0), \
                patch.object(service, 'game_record', return_value=record), \
                patch.object(service, 'installed_games', return_value=[dict(record, edition='preview'), record]), \
                contextlib.redirect_stdout(io.StringIO()):
            destination = service.download_build('release', 'latest', {}, side_by_side=True)
        self.assertEqual(destination, existing)
        self.assertEqual(list(existing.parent.iterdir()), [existing])

    def test_latest_that_is_already_installed_says_microsoft_still_offers_it(self):
        existing = self.path.parent / 'games/release/existing'
        existing.mkdir(parents=True)
        record = {'path': str(existing), 'version': '1.26.63.1', 'edition': 'release'}
        for version, expected in (('latest', [{'type': 'already-latest', 'version': '1.26.63.1'}]), ('1.26.63.1', [])):
            with self.subTest(version=version), \
                    patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service, 'catalogue', return_value=[{'version': version, 'urls': ['https://example.test/build.msixvc']}]), \
                    patch.object(service, 'run_streamed', return_value=0), \
                    patch.object(service, 'game_record', return_value=record), \
                    patch.object(service, 'installed_games', return_value=[record]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(service.download_build('release', version, {}, side_by_side=True), existing)
            events = [json.loads(line) for line in output.getvalue().splitlines() if line.startswith('{')]
            self.assertEqual([event for event in events if event['type'] == 'already-latest'], expected)

    def test_rejected_latest_lookup_does_not_send_players_to_the_community_list_first(self):
        def download(command, *, on_line, **kwargs):
            on_line('Failed to authenticate Xbox user: reqwest::Error { kind: Status(400, None) }\n')
            return 0
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'run_streamed', side_effect=download), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError) as raised:
                service.download_build('release', 'latest', {})
        self.assertIn('community index', str(raised.exception))
        self.assertNotIn('Choose a numbered version', str(raised.exception))

    def test_profile_update_reports_exact_manifest_build_only_after_runtime_success(self):
        destination = self.path.parent / 'games/release/build-fixture'
        record = {'path': str(destination), 'version': '1.26.6001.0', 'edition': 'release'}
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds), \
                    patch.object(service, 'download_build', return_value=destination) as download, \
                    patch.object(service, 'game_record', return_value=record), \
                    patch.object(service.diagnostics, 'new_launch', return_value={}), \
                    patch.object(service, 'run_streamed', side_effect=None if succeeds else OSError('setup failed')), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                if succeeds:
                    service.install_build('release', 'latest', self.path.parent / 'same-profile', 'mcsoda-x64', 'd3dmetal', {}, side_by_side=True)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'runtime preparation failed'):
                        service.install_build('release', 'latest', self.path.parent / 'same-profile', 'mcsoda-x64', 'd3dmetal', {}, side_by_side=True)
                download.assert_called_once_with('release', 'latest', {}, side_by_side=True)
            results = [json.loads(line) for line in output.getvalue().splitlines() if line.startswith('{')]
            installed = [result for result in results if result['type'] == 'installed-build']
            self.assertEqual(installed, [{'type': 'installed-build', 'build': record}] if succeeds else [])

    def test_install_prepares_downloaded_build_in_selected_profile_under_same_lock(self):
        destination = self.path.parent / 'games/preview/latest'
        prefix = self.path.parent / 'Selected profile/prefix'
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            # Both acquisition and setup must retain the service's operation lock.
            with (self.path.parent / 'operation.lock').open('a') as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotIn('"complete"', output.getvalue())
            return 0

        with patch.object(service.display, 'enabled', return_value=True), \
                patch.object(service.graphics_backend, 'metal3_fallback', return_value=True), \
                patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(prefix)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={'BOM_XODUS_PROFILE': 'default'}), \
                patch.object(service, 'game_record', return_value={'edition': 'preview'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service.subprocess, 'run', side_effect=run), \
                patch.object(service, 'run_streamed', side_effect=run), \
                patch.object(service.xbox, 'prepare_launch') as xbox_prepare, \
                patch.object(service.presence, 'session') as presence, \
                patch.object(sys, 'argv', ['launcher_service', '--profile', 'selected', '--runtime', 'mcsoda-x64',
                                          'download', '--edition', 'preview', '--graphics-backend', 'd3dmetal']), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            service.main()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0][2], service.PRODUCTS['preview'][0])
        setup, options = calls[1]
        self.assertEqual(setup[setup.index('--game-dir') + 1], str(destination.resolve()))
        self.assertEqual(setup[setup.index('--prefix') + 1], str(prefix.resolve()))
        self.assertEqual(setup[setup.index('--engine') + 1], 'mcsoda-x64')
        self.assertEqual(setup[setup.index('--graphics') + 1], 'd3dmetal')
        for flag in ('--setup-only', '--winrt', '--native-gameinput', '--install-gameinput'):
            self.assertIn(flag, setup)
        self.assertNotIn('--repair-gameinput', setup)
        setup_env = options['env']
        log = Path(setup_env['BOM_LAUNCH_LOG'])
        self.assertTrue(log.is_file())
        self.assertEqual(json.loads(log.read_text().splitlines()[1])['profile'], 'selected')
        self.assertTrue(Path(setup_env['BOM_LAUNCH_EVENTS']).is_file())
        self.assertEqual({key: value for key, value in setup_env.items() if not key.startswith('BOM_LAUNCH_')},
                         {'BOM_XODUS_PROFILE': 'default', 'BOM_HIDPI': '1', 'BOM_METAL3_FALLBACK': '1'})
        self.assertTrue(options['check'])
        xbox_prepare.assert_not_called()
        presence.assert_not_called()
        events = [json.loads(line)['phase'] for line in output.getvalue().splitlines() if line.startswith('{')]
        self.assertEqual(events, ['preparing', 'verifying', 'runtime', 'complete'])

    def test_download_failure_does_not_prepare_runtime(self):
        with patch.object(service, 'download_build', side_effect=RuntimeError('download failed')), \
                patch.object(service.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'download failed'):
                service.install_build('release', 'latest', self.path.parent, 'mcsoda-x64', 'd3dmetal', {})
        run.assert_not_called()

    def test_runtime_failure_preserves_download_and_does_not_report_installed(self):
        destination = self.path.parent / 'games/release/latest'
        destination.mkdir(parents=True)
        fixture = destination / 'Minecraft.Windows.exe'
        fixture.write_bytes(b'completed download')
        for error in (subprocess.CalledProcessError(1, 'setup'), OSError('could not start')):
            with self.subTest(error=error), \
                    patch.object(service, 'download_build', return_value=destination), \
                    patch.object(service, 'run_streamed', side_effect=error), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(RuntimeError, 'downloaded, but runtime preparation failed'):
                    service.install_build('release', 'latest', self.path.parent, 'mcsoda-x64', 'd3dmetal', {})
            self.assertNotIn('"complete"', output.getvalue())
            self.assertNotIn('Installed and runtime ready:', output.getvalue())
            self.assertEqual(fixture.read_bytes(), b'completed download')

    def test_manual_setup_reuses_install_runtime_command(self):
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service, 'run_streamed') as run, \
                patch.object(sys, 'argv', ['launcher_service', 'setup', '--game-dir', str(self.path.parent)]):
            service.main()
        self.assertEqual(run.call_args.args[0], service.game_command(self.path.parent, self.path.parent.resolve(), 'mcsoda-x64', 'd3dmetal') + ['--setup-only'])

    def test_failed_or_incomplete_download_never_reports_complete(self):
        for failed_process in (False, True):
            with self.subTest(failed_process=failed_process), \
                    patch.object(service, 'ARTIFACTS', self.path.parent), \
                    patch.object(service, 'run_streamed', return_value=1 if failed_process else 0), \
                    patch.object(service, 'game_record', return_value=None), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaises((RuntimeError, subprocess.CalledProcessError)):
                    service.download_build('release', 'latest', {})
            self.assertNotIn('"complete"', output.getvalue())
            self.assertNotIn('Installed:', output.getvalue())

    def test_unavailable_version_does_not_start_download(self):
        with patch.object(service, 'catalogue', return_value=[]), \
                patch.object(service, 'run_streamed') as run, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'no longer in the catalogue'):
                service.download_build('preview', '1.2.3.4', {})
        run.assert_not_called()

    def test_video_edit_preserves_format_and_backup(self):
        with patch.object(service, 'game_running', return_value=False), patch.object(service, 'options_path', return_value=self.path):
            service.apply_graphics(self.path.parent, False, 120)
        changed = self.path.read_bytes()
        self.assertIn(b'gfx_vsync:0\r\n', changed)
        self.assertIn(b'gfx_max_framerate:0\r\n', changed)
        self.assertIn(b'gfx_max_framerate_advanced:0\r\n', changed)
        self.assertIn(b'keep:untouched\r\n', changed)
        self.assertEqual(next(self.path.parent.glob('options.before-launcher-*')).read_bytes(), self.original)

    def test_missing_key_does_not_partially_edit(self):
        self.path.write_bytes(b'gfx_vsync:1\n')
        with patch.object(service, 'game_running', return_value=False), patch.object(service, 'options_path', return_value=self.path):
            with self.assertRaisesRegex(RuntimeError, 'Missing expected'):
                service.apply_graphics(self.path.parent, False, 30)
        self.assertEqual(self.path.read_bytes(), b'gfx_vsync:1\n')
        self.assertEqual(list(self.path.parent.glob('options.before-launcher-*')), [])

    def test_video_settings_follow_edition_even_when_other_edition_is_newer(self):
        prefix = self.path.parent / 'prefix'
        paths = {}
        for edition, name in [('release', 'Minecraft Bedrock'), ('preview', 'Minecraft Bedrock Preview')]:
            path = prefix / 'drive_c/users/player/AppData/Roaming' / name / 'Users/123/games/com.mojang/minecraftpe/options.txt'
            path.parent.mkdir(parents=True)
            path.write_bytes(self.original)
            paths[edition] = path
        os.utime(paths['release'], (200, 200))
        os.utime(paths['preview'], (100, 100))
        with patch.object(service, 'game_running', return_value=False):
            service.apply_graphics(prefix, False, 144, 'preview')
        self.assertEqual(paths['release'].read_bytes(), self.original)
        self.assertFalse(service.read_graphics(prefix, 'preview')['vsync'])
        self.assertEqual(service.read_graphics(prefix, 'preview')['fps'], 0)
        self.assertTrue(service.read_graphics(prefix, 'release')['vsync'])
        # Preview is now newest, but Release must still target its own options.
        with patch.object(service, 'game_running', return_value=False):
            service.apply_graphics(prefix, False, 60, 'release')
        self.assertEqual(service.read_graphics(prefix, 'preview')['fps'], 0)
        self.assertEqual(service.read_graphics(prefix, 'release')['fps'], 0)

    def test_missing_preview_options_never_falls_back_to_release(self):
        prefix = self.path.parent / 'prefix'
        path = prefix / 'drive_c/users/player/AppData/Roaming/Minecraft Bedrock/Users/123/games/com.mojang/minecraftpe/options.txt'
        path.parent.mkdir(parents=True)
        path.write_bytes(self.original)
        # Preview has no options.txt yet, so it reports the game's defaults and
        # writes nothing: Release's own file must stay untouched either way.
        self.assertEqual(service.read_graphics(prefix, 'preview'),
                         {'available': True, 'path': None, 'vsync': True, 'fps': 0, 'advancedFPS': 0})
        with patch.object(service, 'game_running', return_value=False):
            service.apply_graphics(prefix, False, 144, 'preview')
        self.assertEqual(path.read_bytes(), self.original)

    def test_catalogue_filters_wrong_host_product_scheme_and_extension(self):
        content = service.PRODUCTS['release'][1]
        valid = f'http://assets1.xboxlive.com/path/{content}/build.msixvc'
        candidates = [valid, valid.replace('assets1.xboxlive.com', 'xboxlive.com.evil.test'),
                      valid.replace(content, 'wrong-product'), valid.replace('.msixvc', '.exe'),
                      valid.replace('http:', 'file:')]
        builds = service.indexed_versions({'release': {'1.26.1.0': candidates, '../escape': [valid]}}, 'release')
        self.assertEqual(builds, [{'version': '1.26.1.0', 'urls': [valid]}])

    def test_catalogue_says_when_it_was_fetched_and_when_the_saved_copy_stands_in(self):
        valid = f'http://assets1.xboxlive.com/path/{service.PRODUCTS["release"][1]}/build.msixvc'
        index = json.dumps({'release': {'1.26.70.3': [valid]}}).encode()
        cache = self.path.parent / 'launcher/catalogue.json'
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service.urllib.request, 'urlopen', return_value=contextlib.nullcontext(io.BytesIO(index))):
            fresh = service.catalogue_status('release')
        self.assertEqual((fresh['builds'][0]['version'], fresh['stale']), ('1.26.70.3', False))
        self.assertEqual(fresh['fetchedAt'], cache.stat().st_mtime)
        os.utime(cache, (1_700_000_000, 1_700_000_000))
        with patch.object(service, 'ARTIFACTS', self.path.parent), \
                patch.object(service.urllib.request, 'urlopen', side_effect=OSError('offline')):
            saved = service.catalogue_status('release')
            self.assertEqual(service.catalogue('release'), saved['builds'])
        self.assertEqual((saved['builds'], saved['fetchedAt'], saved['stale']), (fresh['builds'], 1_700_000_000, True))

    def test_incomplete_or_cacheless_game_is_not_playable(self):
        folder = self.path.parent
        (folder / 'Minecraft.Windows.exe').write_bytes(b'ciphertext')
        (folder / 'appxmanifest.xml').write_text('<Package><Identity Version="1.26.5203.0" Name="Microsoft.MinecraftUWP" /></Package>')
        self.assertIsNone(service.game_record(folder))
        (folder / '.xodus-streaming.msixvc').write_bytes(b'cache')
        self.assertEqual(service.game_record(folder)['version'], '1.26.52.3')
        self.assertEqual(service.game_record(folder)['packageVersion'], '1.26.5203.0')

    def test_running_game_blocks_pack_removal(self):
        import sys
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'game_running', return_value=True), \
                patch.object(service, 'remove_pack') as remove, \
                patch.object(sys, 'argv', ['launcher_service.py', '--prefix', str(self.path.parent),
                                          'remove-pack', '--pack', '/not-a-pack', '--edition', 'release']):
            with self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft'):
                service.main()
        remove.assert_not_called()

    def test_editor_and_metalfx_use_normal_launch_checks_and_forward_modes(self):
        (self.path.parent / 'system.reg').write_text('prepared prefix')
        cases = [('mcsoda-x64', 'd3dmetal', *modes) for modes in
                 ((False, False, False), (True, False, False), (False, True, False),
                  (True, True, False), (False, True, True), (True, True, True))]
        cases += [('metalsharp-fex', backend, editor, False, False)
                  for backend in ('fex-vkd3d', 'fex-mullion') for editor in (False, True)]
        for engine, backend, editor, metalfx, nvidia in cases:
            with self.subTest(engine=engine, backend=backend, editor=editor, metalfx=metalfx, nvidia=nvidia), \
                    patch.object(service, 'DATA', self.path.parent), \
                    patch.object(service, 'find_profile', return_value={'prefixes': {engine: str(self.path.parent)}}), \
                    patch.object(service, 'game_running', return_value=False), \
                    patch.object(service.accounts, 'store_scope', return_value='default'), \
                    patch.object(service.accounts, 'scope_environment', return_value={}), \
                    patch.object(service, 'launch_check', return_value={'ready': True}) as check, \
                    patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                    patch.object(service.graphics_backend, 'require_supported', return_value=backend), \
                    patch.object(service.metalsharp, 'require_supported') as runtime_ready, \
                    patch.object(service.xbox, 'prepare_launch', return_value=({}, False)) as prepare, \
                    patch.object(service.runtime_compat, 'enabled', return_value=False), \
                    patch.object(service.runtime_compat, 'launch') as launch, \
                    patch.object(sys, 'argv', ['launcher_service', '--runtime', engine, 'play', '--engine', engine, '--graphics-backend', backend, '--game-dir', str(self.path.parent)] +
                                 (['--editor', '--debug-channels=' + service.diagnostics.WINRT_DEBUG_CHANNELS] if editor else []) +
                                 (['--metalfx'] if metalfx else []) +
                                 (['--metalfx-nvidia'] if nvidia else [])):
                service.main()
                self.assertEqual(runtime_ready.call_count, 2 if engine == service.metalsharp.ENGINE else 0)
                check.assert_called_once()
                prepare.assert_called_once()
                command = launch.call_args.args[0]
                self.assertEqual('--editor' in command, editor)
                self.assertEqual('--metalfx' in command, metalfx)
                self.assertEqual('--metalfx-nvidia' in command, nvidia)
                self.assertIn('--game-mode', command)
                self.assertIn('--native-gameinput', command)
                channels = service.diagnostics.WINRT_DEBUG_CHANNELS if editor else service.diagnostics.DEFAULT_DEBUG_CHANNELS
                self.assertIn('--debug-channels=' + channels + ',+bomruntime', command)

    def test_editor_cannot_bypass_store_sign_in(self):
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service, 'launch_check', return_value={'ready': False}), \
                patch.object(service.xbox, 'prepare_launch') as prepare, \
                patch.object(service.runtime_compat, 'launch') as launch, \
                patch.object(sys, 'argv', ['launcher_service', 'play', '--editor']):
            with self.assertRaisesRegex(RuntimeError, 'Microsoft Store sign-in'):
                service.main()
            prepare.assert_not_called()
            launch.assert_not_called()

    def test_fresh_profile_setup_runs_before_xbox_preparation_and_is_reused(self):
        prefix = self.path.parent / 'fresh-profile'
        events = []
        achievement_options = []
        def setup(command, **kwargs):
            events.append('setup')
            self.assertIn('--setup-only', command)
            self.assertEqual(command[command.index('--prefix') + 1], str(prefix.resolve()))
            prefix.mkdir(parents=True)
            (prefix / 'system.reg').write_text('prepared')
        def prepare(*args, achievements=False):
            self.assertTrue((prefix / 'system.reg').is_file())
            achievement_options.append(achievements)
            events.append('xbox')
            return {}, False
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service.game_events, 'achievements_enabled', return_value=True), \
                patch.object(service.accounts, 'resolve', return_value='default'), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(prefix)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service, 'launch_check', return_value={'ready': True}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service, 'run_streamed', side_effect=setup) as runtime_setup, \
                patch.object(service.xbox, 'prepare_launch', side_effect=prepare), \
                patch.object(service.runtime_compat, 'enabled', return_value=False), \
                patch.object(service.runtime_compat, 'launch', side_effect=lambda *a, **k: events.append('launch')), \
                patch.object(sys, 'argv', ['launcher_service', 'play', '--game-dir', str(self.path.parent)]):
            service.main()
            service.main()
        self.assertEqual(events, ['setup', 'xbox', 'launch', 'xbox', 'launch'])
        self.assertEqual(achievement_options, [True, True])
        runtime_setup.assert_called_once()

    def test_missing_rosetta_stops_install_before_download_or_account_work(self):
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service, 'require_rosetta', side_effect=RuntimeError('Rosetta 2 is required')), \
                patch.object(service, 'install_build') as install, \
                patch.object(service.accounts, 'scope_environment') as account, \
                patch.object(sys, 'argv', ['launcher_service', 'download']):
            with self.assertRaisesRegex(RuntimeError, 'Rosetta 2'):
                service.main()
        install.assert_not_called()
        account.assert_not_called()

    def test_failed_fresh_profile_setup_stops_before_xbox_credentials(self):
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent / 'fresh')}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service, 'launch_check', return_value={'ready': True}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service, 'run_streamed', side_effect=subprocess.CalledProcessError(1, 'setup')), \
                patch.object(service.xbox, 'prepare_launch') as prepare, \
                patch.object(service.runtime_compat, 'launch') as launch, \
                patch.object(sys, 'argv', ['launcher_service', 'play', '--game-dir', str(self.path.parent)]):
            with self.assertRaises(subprocess.CalledProcessError):
                service.main()
        prepare.assert_not_called()
        launch.assert_not_called()


    def test_repair_windows_environment_backs_up_then_rebuilds_then_sets_up_without_sign_out(self):
        events = []
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service.lifecycle, 'repair_backup', side_effect=lambda *a, **k: events.append('backup')), \
                patch.object(service.launcher_engine, 'clear', side_effect=lambda *a, **k: events.append(('clear', k)) or True), \
                patch.object(service.xbox, 'sign_out') as sign_out, \
                patch.object(service, 'run_streamed', side_effect=lambda command, **k: events.append(command[-1])), \
                patch.object(sys, 'argv', ['launcher_service', 'repair', '--rebuild-windows', '--game-dir', str(self.path.parent)]), \
                contextlib.redirect_stdout(io.StringIO()):
            service.main()
        self.assertEqual(events, ['backup', ('clear', {'backup': False}), '--setup-only'])
        sign_out.assert_not_called()

    def test_play_runs_a_pending_windows_update_before_xbox_credentials_go_into_the_prefix(self):
        (self.path.parent / 'system.reg').write_text('prepared prefix')
        events = []
        with patch.object(service, 'DATA', self.path.parent), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.path.parent)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', return_value={}), \
                patch.object(service, 'launch_check', return_value={'ready': True}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.graphics_backend, 'require_supported', return_value='d3dmetal'), \
                patch.object(service.launcher_engine, 'needs_setup', side_effect=[True, False]), \
                patch.object(service, 'run_streamed', side_effect=lambda command, **k: events.append(command[-1])), \
                patch.object(service.xbox, 'prepare_launch', side_effect=lambda *a, **k: events.append('xbox') or ({}, False)), \
                patch.object(service.runtime_compat, 'enabled', return_value=False), \
                patch.object(service.runtime_compat, 'launch', side_effect=lambda *a, **k: events.append('launch')), \
                patch.object(sys, 'argv', ['launcher_service', 'play', '--game-dir', str(self.path.parent)]), \
                contextlib.redirect_stdout(io.StringIO()):
            service.main()
            service.main()
        self.assertEqual(events, ['--setup-only', 'xbox', 'launch', 'xbox', 'launch'])

    def test_a_translocated_app_is_refused_with_what_to_do(self):
        translocated = Path('/private/var/folders/ab/AppTranslocation/0A1B/d/Blockintosh.app/Contents/Resources/backend')
        import launcher_requirements
        with self.assertRaisesRegex(RuntimeError, 'Move Blockintosh to Applications'):
            launcher_requirements.require_installed_location(translocated)
        launcher_requirements.require_installed_location(Path('/Applications/Blockintosh.app/Contents/Resources/backend'))
        with patch.object(service, 'require_installed_location', side_effect=RuntimeError('moved')):
            with self.assertRaisesRegex(RuntimeError, 'moved'):
                service.require_runtime('mcsoda-x64', 'd3dmetal')

    def test_a_failed_operation_ends_with_a_plain_failure_line(self):
        for error, expected in ((RuntimeError('Rosetta 2 is required to run Minecraft.'),
                                 ('rosetta-missing', 'install-rosetta', 1)),
                                (subprocess.CalledProcessError(53, ['launch']), ('windows-environment', 'repair-windows', 53))):
            def main():
                print('wine: could not load kernel32.dll, status c0000135', flush=True)
                raise error
            with self.subTest(error=error), patch.object(service, 'main', side_effect=main), \
                    contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as errors:
                code = service.cli()
            reported = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual((reported['type'], reported['class'], reported['action'], code), ('failure', *expected))
            self.assertTrue(errors.getvalue())

if __name__ == '__main__':
    unittest.main()
