"""Optional stable renderer installation, rollback and profile isolation."""
import json
import io
import hashlib
import tarfile
from pathlib import Path
import plistlib
import subprocess
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_gptk as gptk
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_profile_lifecycle as lifecycle
import launcher_service as service
import launcher_accounts as accounts
import launcher_shortcuts as shortcuts


class StableGPTKTests(unittest.TestCase):
    def test_native_minimum_parser_handles_universal_and_legacy_targets(self):
        def thin(version, legacy=False):
            command = (struct.pack('<IIII', 0x24, 16, version, 0) if legacy else
                       struct.pack('<IIIIII', 0x32, 24, 1, version, 0, 0))
            return struct.pack('<IIIIIIII', 0xfeedfacf, 0x100000c, 0, 6, 1, len(command), 0, 0) + command
        arm = thin(0x0f0400)
        intel = thin(0x0e0000, True)
        universal = (struct.pack('>II', 0xcafebabe, 2) +
                     struct.pack('>IIIII', 0x100000c, 0, 48, len(arm), 0) +
                     struct.pack('>IIIII', 0x1000007, 0, 48 + len(arm), len(intel), 0) + arm + intel)
        self.assertEqual(gptk.native_minimum_versions(universal), [(15, 4, 0), (14, 0, 0)])
        self.assertEqual(gptk.native_minimum_versions(thin(0x1a0400)), [(26, 4, 0)])
        for invalid in (arm[:20], arm[:-1], universal[:-1]):
            with self.assertRaises(RuntimeError):
                gptk.native_minimum_versions(invalid)

    def setUp(self):
        # These tests assume a macOS that allows every renderer (GPTK 4 needs 27); tests of other versions patch it
        # again themselves. Without this the default renderer depends on the Mac running the tests.
        mac_ver = patch('platform.mac_ver', return_value=('27.0.1', (), 'arm64'))
        mac_ver.start()
        self.addCleanup(mac_ver.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        # A developer runtime may already bundle GPTK. These installer tests
        # must exercise their fixtures, never read or alter that signed bundle.
        bundled = patch.object(graphics, 'bundled_gptk', return_value=self.root / 'no-bundled-renderer')
        bundled.start(); self.addCleanup(bundled.stop)
        for module in (gptk, profiles, service, accounts):
            scope = patch.object(module, 'DATA', self.root / 'player')
            scope.start(); self.addCleanup(scope.stop)
        self.source = self.root / 'Evaluation environment for Windows games 3.0'
        self.payload = self.source / 'redist/lib'
        for name in gptk.REQUIRED:
            path = self.payload / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name.endswith('.so'):
                path.symlink_to('../../external/libd3dshared.dylib')
            else:
                path.write_bytes(b'fixture')
        (self.payload / gptk.VERSION_PLIST).write_bytes(plistlib.dumps({'CFBundleVersion': '3.0'}))
        for name in ('License.rtf', 'Acknowledgements.rtf', 'Read Me.rtf'):
            (self.source / name).write_text('Apple notice fixture')
        framework = self.payload / 'external/D3DMetal.framework'
        (framework / 'D3DMetal').symlink_to('Versions/A/D3DMetal')

    def mirror_fixture(self, unsafe=False):
        archive = self.root / 'mirror.tar.xz'
        prefix = 'Mirror.app/Contents/Resources/wine/lib/'
        with tarfile.open(archive, 'w:xz') as stream:
            stream.add(self.payload, arcname=prefix.rstrip('/'))
            entry = tarfile.TarInfo(prefix + ('external/D3DMetal.framework/../../../../escape' if unsafe else 'wine/x86_64-windows/kernel32.dll'))
            entry.size = 6
            stream.addfile(entry, io.BytesIO(b'engine'))
        data = archive.read_bytes()
        notices = {}
        for name in ('GPTK3-License.pdf', 'GPTK3-Acknowledgements.pdf', 'GPTK3-Read-Me.pdf'):
            path = self.root / 'licenses' / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'notice')
            notices[name] = hashlib.sha256(b'notice').hexdigest()
        record = {'url': 'https://example.test/renderer.tar.xz', 'bytes': len(data),
                  'sha256': hashlib.sha256(data).hexdigest(), 'minimumMacOS': '15.4',
                  'payloadPrefix': prefix, 'notices': notices}
        class Response(io.BytesIO):
            def geturl(self): return record['url']
        return record, lambda *args, **kwargs: Response(data)

    def test_download_verifies_extracts_only_renderer_and_reports_progress(self):
        record, response = self.mirror_fixture()
        events = []
        with patch.object(gptk, 'ROOT', self.root), patch.object(gptk, 'mirror_record', return_value=record), \
                patch.object(gptk, 'urlopen', side_effect=response):
            installed = gptk.download_and_install(True, events.append)
        self.assertTrue((installed / gptk.VERSION_PLIST).is_file())
        self.assertFalse((installed / 'wine/x86_64-windows/kernel32.dll').exists())
        self.assertEqual((installed / 'GPTK3-License.pdf').read_bytes(), b'notice')
        self.assertTrue((installed / 'wine/x86_64-unix/dxgi.so').is_symlink())
        self.assertEqual([event['phase'] for event in events], ['preparing', 'downloading', 'verifying', 'runtime', 'complete'])
        manifest = json.loads((installed / 'installation.json').read_text())
        self.assertEqual(manifest['archiveSHA256'], record['sha256'])
        self.assertTrue(manifest['licenseAccepted'])
        self.assertEqual(manifest['minimumMacOS'], '15.4')

    def test_license_decline_and_bad_download_never_publish(self):
        with patch.object(gptk, 'urlopen') as network:
            with self.assertRaisesRegex(RuntimeError, 'accept the Apple'):
                gptk.download_and_install(False)
            network.assert_not_called()
        record, response = self.mirror_fixture()
        record['sha256'] = '0' * 64
        with patch.object(gptk, 'ROOT', self.root), patch.object(gptk, 'mirror_record', return_value=record), \
                patch.object(gptk, 'urlopen', side_effect=response):
            with self.assertRaisesRegex(RuntimeError, 'verification failed'):
                gptk.download_and_install(True)
        self.assertFalse(gptk.installed_root().exists())
        self.assertEqual(list(gptk.installed_root().parent.iterdir()), [])

    def test_unsafe_download_and_tampered_notices_do_not_publish(self):
        for unsafe in (True, False):
            record, response = self.mirror_fixture(unsafe)
            if not unsafe:
                (self.root / 'licenses/GPTK3-License.pdf').write_bytes(b'changed')
            with self.subTest(unsafe=unsafe), patch.object(gptk, 'ROOT', self.root), \
                    patch.object(gptk, 'mirror_record', return_value=record), patch.object(gptk, 'urlopen', side_effect=response):
                with self.assertRaisesRegex(RuntimeError, 'Unsafe|notices'):
                    gptk.download_and_install(True)
            self.assertFalse(gptk.installed_root().exists())
            self.assertFalse((self.root / 'escape').exists())

    def test_missing_unix_bridge_is_rejected_before_publication(self):
        (self.payload / 'wine/x86_64-unix/dxgi.so').unlink()
        record, response = self.mirror_fixture()
        with patch.object(gptk, 'ROOT', self.root), patch.object(gptk, 'mirror_record', return_value=record), \
                patch.object(gptk, 'urlopen', side_effect=response):
            with self.assertRaisesRegex(RuntimeError, 'dxgi.so'):
                gptk.download_and_install(True)
        self.assertFalse(gptk.installed_root().exists())

    def test_download_command_selects_profile_only_after_success(self):
        profile = profiles.create_profile('Download')['id']
        for failure in (True, False):
            with self.subTest(failure=failure), patch.object(service, 'game_running', return_value=False), \
                    patch.object(service.launcher_gptk, 'download_and_install',
                                 side_effect=RuntimeError('failed verification') if failure else None,
                                 return_value=self.root / 'installed') as download, \
                    patch.object(sys, 'argv', ['launcher_service', '--profile', profile, 'install-gptk3', '--agree-to-license']):
                if failure:
                    with self.assertRaisesRegex(RuntimeError, 'failed verification'):
                        service.main()
                    self.assertEqual(graphics.read_backend(profile), 'dxmt')  # unchanged: the automatic default
                else:
                    service.main()
                    self.assertEqual(graphics.read_backend(profile), 'd3dmetal-gptk3')
                self.assertTrue(download.call_args.args[0])

    def test_install_retains_complete_pair_notices_and_links_outside_profiles(self):
        profile = profiles.create_profile('Stable')
        original = graphics.read_settings(profile['id'])
        installed = gptk.install(self.source)
        self.assertTrue(graphics.runtime_plan('d3dmetal-gptk3')['available'])
        self.assertTrue((installed / 'external/D3DMetal.framework/D3DMetal').is_file())
        self.assertTrue((installed / 'external/D3DMetal.framework/D3DMetal').is_symlink())
        self.assertEqual((installed / 'License.rtf').read_bytes(), (self.source / 'License.rtf').read_bytes())
        self.assertEqual(graphics.read_settings(profile['id']), original)
        self.assertFalse(Path(profile['prefixes']['mcsoda-x64']).exists())
        manifest = json.loads((installed / 'installation.json').read_text())
        self.assertIn('wine/x86_64-windows/d3d11.dll', manifest['sha256'])
        with patch.object(gptk, 'evaluation_folder') as mount:
            self.assertEqual(gptk.install(self.root / 'missing.dmg'), installed)
            mount.assert_not_called()

    def test_wrong_version_missing_notices_or_external_links_never_publish(self):
        version = self.payload / gptk.VERSION_PLIST
        for value in ('4.0b3', '3.0b3'):
            version.write_bytes(plistlib.dumps({'CFBundleVersion': value}))
            with self.assertRaisesRegex(RuntimeError, '3.0 stable'):
                gptk.install(self.source)
            self.assertFalse(gptk.installed_root().exists())
        version.write_bytes(plistlib.dumps({'CFBundleVersion': '3.0'}))
        notice = self.source / 'License.rtf'
        notice.unlink()
        with self.assertRaisesRegex(RuntimeError, 'License.rtf'):
            gptk.install(self.source)
        notice.write_text('fixture')
        (self.payload / 'escape').symlink_to(self.source / 'License.rtf')
        with self.assertRaisesRegex(RuntimeError, 'symbolic link'):
            gptk.install(self.source)
        self.assertFalse(gptk.installed_root().exists())
        self.assertEqual(list(gptk.installed_root().parent.iterdir()), [])

    def test_copy_failure_keeps_existing_game_data_and_cleans_staging(self):
        save = gptk.DATA / 'world.dat'; save.parent.mkdir(); save.write_bytes(b'world')
        with patch.object(gptk.shutil, 'copytree', side_effect=OSError('disk full')):
            with self.assertRaises(OSError): gptk.install(self.source)
        self.assertEqual(save.read_bytes(), b'world')
        self.assertFalse(gptk.installed_root().exists())
        self.assertEqual(list(gptk.installed_root().parent.iterdir()), [])

    def test_unsplit_d3d12_never_falls_through_to_engine_core(self):
        installed = gptk.install(self.source)
        self.assertIn('d3d12core=d', graphics.runtime_plan('d3dmetal-gptk3')['overrides'])
        core = installed / 'wine/x86_64-windows/d3d12core.dll'
        core.write_bytes(b'paired core fixture')
        self.assertEqual(graphics.runtime_plan('d3dmetal-gptk3')['overrides'], ['d3d11,d3d12,d3d12core,dxgi=b'])
        self.assertEqual(graphics.runtime_plan('d3dmetal-gptk3', d3d11_only=True)['overrides'],
                         ['d3d11,dxgi=b', 'd3d12=n', 'd3d12core=d'])

    def test_dmg_detaches_even_when_payload_is_invalid(self):
        image = self.root / 'evaluation.dmg'; image.touch()
        with patch.object(gptk.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            with self.assertRaisesRegex(RuntimeError, 'redist/lib'):
                gptk.install(image)
        self.assertIn('-readonly', run.call_args_list[0].args[0])
        self.assertEqual(run.call_args_list[1].args[0][1], 'detach')
        self.assertFalse(gptk.installed_root().exists())

    def test_install_command_is_blocked_during_gameplay(self):
        with patch.object(sys, 'argv', ['launcher_service', 'install-gptk3', '--source', str(self.source)]), \
                patch.object(service, 'game_running', return_value=True), \
                patch.object(service.launcher_gptk, 'install') as install:
            with self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft'):
                service.main()
        install.assert_not_called()

    def test_stable_selection_survives_archive_and_is_per_profile(self):
        profile = profiles.create_profile('Stable')
        other = profiles.create_profile('Default renderer')
        graphics.save_backend(profile['id'], 'd3dmetal-gptk3')
        archive = lifecycle.archive_profile(profile['id'], self.root / 'profile.bomprofile')
        restored = lifecycle.restore_profile(archive)
        self.assertEqual(graphics.read_backend(restored['id']), 'd3dmetal-gptk3')
        self.assertEqual(graphics.read_backend(other['id']), 'dxmt')  # the automatic default

    def test_new_shortcut_records_stable_renderer(self):
        template = self.root / 'Launcher.app'
        binary = template / 'Contents/MacOS/BedrockOnMacOS'
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'fixture')
        destination = self.root / 'Play.app'
        with patch.object(shortcuts.subprocess, 'run'):
            shortcuts.create_shortcut(template, destination, self.root, 'default',
                                      'mcsoda-x64', self.root / 'Minecraft', False, 'd3dmetal-gptk3')
        config = plistlib.loads((destination / 'Contents/Resources/DirectLaunch.plist').read_bytes())
        self.assertEqual(config['graphicsBackend'], 'd3dmetal-gptk3')

    def test_renderer_switch_restarts_only_selected_prefix_and_retains_saves(self):
        prefix = self.root / 'prefix'; prefix.mkdir()
        save = prefix / 'world.dat'; save.write_bytes(b'world')
        env = {'WINEPREFIX': str(prefix)}
        with patch.object(graphics.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal')
            run.assert_not_called()
            graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal-gptk3')
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [['/runtime/bin/wineserver', '-k'], ['/runtime/bin/wineserver', '-w']])
            self.assertTrue(all(call.kwargs['env'] == env for call in run.call_args_list))
            run.reset_mock()
            graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal-gptk3')
            run.assert_not_called()
            graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal')
            self.assertEqual(run.call_count, 2)
        self.assertEqual(save.read_bytes(), b'world')

    def test_failed_restart_keeps_previous_marker(self):
        prefix = self.root / 'prefix'
        env = {'WINEPREFIX': str(prefix)}
        graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal')
        with patch.object(graphics.subprocess, 'run', return_value=subprocess.CompletedProcess([], 2)):
            with self.assertRaisesRegex(RuntimeError, 'could not restart'):
                graphics.prepare_session('/runtime/bin/wine', prefix, env, 'd3dmetal-gptk3')
        self.assertEqual(json.loads((prefix / '.blockintosh-graphics.json').read_text())['backend'], 'd3dmetal')
