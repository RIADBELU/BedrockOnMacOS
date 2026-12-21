"""Regression for game-normalized FPS, account changes and runtime handoff."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_accounts as accounts
import launcher_graphics as graphics
import launcher_profile_lifecycle as lifecycle
import launcher_profiles as profiles
import launcher_service as service
import launcher_video as video

OPTIONS = b'gfx_vsync:1\r\ngfx_max_framerate:60\r\ngfx_max_framerate_advanced:0\r\nkeep:precious\r\n'


class VideoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        helper = self.root / 'libBlockintoshMetal.dylib'
        helper.touch()
        scope = patch.object(video, 'HELPER', helper)
        scope.start(); self.addCleanup(scope.stop)
        for module in (profiles, accounts):
            scope = patch.object(module, 'DATA', self.root / 'data')
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Video')
        self.prefix = Path(self.profile['prefixes']['mcsoda-x64'])
        self.release = self.options('release', 'Shared')
        self.account = self.options('release', '123')
        self.preview = self.options('preview', 'Shared')
        guard = patch.object(service, 'game_running', return_value=False)
        guard.start(); self.addCleanup(guard.stop)

    def options(self, edition, user):
        name = 'Minecraft Bedrock Preview' if edition == 'preview' else 'Minecraft Bedrock'
        path = self.prefix / ('drive_c/users/crossover/AppData/Roaming/' + name + '/Users/' + user + '/games/com.mojang/minecraftpe/options.txt')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(OPTIONS)
        return path

    def apply(self, fps, vsync=False, edition='release'):
        service.apply_graphics(self.prefix, vsync, fps, edition, self.profile['id'])

    def test_game_rewrite_to_60_does_not_replace_requested_limit_or_vsync(self):
        self.apply(144)
        for path in (self.release, self.account):
            self.assertIn(b'gfx_vsync:0\r\n', path.read_bytes())
            self.assertIn(b'gfx_max_framerate:0\r\n', path.read_bytes())
            self.assertEqual(next(path.parent.glob('options.before-launcher-*')).read_bytes(), OPTIONS)
            path.write_bytes(OPTIONS)  # Reproduce the file Minecraft leaves.
        result = service.read_graphics(self.prefix, 'release', self.profile['id'])
        self.assertEqual((result['fps'], result['vsync']), (144, False))
        self.assertEqual(service.read_graphics(self.prefix, 'release')['fps'], 60)
        self.assertEqual(self.preview.read_bytes(), OPTIONS)
        self.assertEqual(video.saved(self.profile['id'], 'release'), {'vsync': False, 'fps': 144})

    def test_next_launch_heals_all_accounts_and_sets_renderer_cap(self):
        self.apply(120)
        fresh_account = self.options('release', '456')
        self.account.write_bytes(OPTIONS)
        env = {'D3DM_MAX_FPS': '30', 'KEEP': 'yes'}
        video.configure_launch(self.profile['id'], env)
        video.prepare(self.prefix, 'release', 'd3dmetal', env)
        self.assertEqual(env, {'BOM_METAL_MAX_FPS': '120', 'BOM_METAL_VSYNC': '0', 'KEEP': 'yes', video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_FULLSCREEN': '1'})
        for path in (self.release, self.account, fresh_account):
            self.assertIn(b'gfx_vsync:0\r\n', path.read_bytes())
            self.assertIn(b'gfx_max_framerate:0\r\n', path.read_bytes())
            self.assertIn(b'keep:precious\r\n', path.read_bytes())
        self.assertEqual(self.preview.read_bytes(), OPTIONS)
        backups = list(self.prefix.rglob('options.before-launcher-*'))
        video.configure_launch(self.profile['id'], env)
        video.prepare(self.prefix, 'release', 'd3dmetal', env)
        self.assertEqual(list(self.prefix.rglob('options.before-launcher-*')), backups)

    def test_unlimited_and_unconfigured_profiles_clear_inherited_renderer_cap(self):
        for configured in (False, True):
            if configured: self.apply(0)
            env = {'D3DM_MAX_FPS': '60', video.ENVIRONMENT: 'stale', 'KEEP': 'yes'}
            video.configure_launch(self.profile['id'], env)
            video.prepare(self.prefix, 'release', 'd3dmetal', env)
            self.assertEqual(env, {'BOM_METAL_MAX_FPS': '0', 'BOM_METAL_VSYNC': '0', 'KEEP': 'yes', video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_FULLSCREEN': '1'} if configured else {'KEEP': 'yes', video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_FULLSCREEN': '1'})

    def test_editions_and_profiles_keep_independent_choices(self):
        other = profiles.create_profile('Other')
        self.apply(144)
        self.apply(30, True, 'preview')
        self.assertEqual(service.read_graphics(self.prefix, 'release', self.profile['id'])['fps'], 144)
        self.assertEqual(service.read_graphics(self.prefix, 'preview', self.profile['id'])['fps'], 30)
        self.assertIsNone(video.saved(other['id'], 'release'))
        env = {}
        video.configure_launch(self.profile['id'], env)
        video.prepare(self.prefix, 'preview', 'd3dmetal', env)
        self.assertEqual(env['BOM_METAL_MAX_FPS'], '30')
        self.assertEqual(env['BOM_METAL_VSYNC'], '1')
        self.assertIn(b'gfx_vsync:1', self.preview.read_bytes())

    def test_older_options_without_advanced_limit_are_supported(self):
        original = b'gfx_vsync:1\ngfx_max_framerate:60\nkeep:yes\n'
        changed = video.rewrite(original, {'vsync': False, 'fps': 165}, 'd3dmetal')
        self.assertEqual(changed, b'gfx_vsync:0\ngfx_max_framerate:0\nkeep:yes\n')

    def test_empty_first_launch_options_keep_native_pacing_without_blocking_game(self):
        for backend in ('fex-mullion', 'fex-vkd3d', 'd3dmetal'):
            with self.subTest(backend=backend):
                self.release.write_bytes(b'')
                video.save(self.profile['id'], 'release', {'vsync': False, 'fps': 30})
                env = {}
                video.configure_launch(self.profile['id'], env)
                video.prepare(self.prefix, 'release', backend, env)
                self.assertEqual(self.release.read_bytes(), b'')
                self.assertEqual(list(self.release.parent.glob('options.before-launcher-*')), [])
                self.assertEqual(env['BOM_METAL_MAX_FPS'], '30')
                self.assertEqual(env['BOM_METAL_VSYNC'], '0')
                self.assertEqual(env[video.HELPER_ENVIRONMENT], str(video.HELPER))
                self.assertIn(b'gfx_max_framerate:0', self.account.read_bytes())

    def test_bad_file_never_partially_applies_or_saves_preferences(self):
        self.account.write_text('gfx_vsync:1\n')
        with self.assertRaisesRegex(RuntimeError, 'Missing expected'):
            self.apply(144)
        self.assertEqual(self.release.read_bytes(), OPTIONS)
        self.assertIsNone(video.saved(self.profile['id'], 'release'))
        self.assertEqual(list(self.prefix.rglob('options.before-launcher-*')), [])

    def test_publish_failure_rolls_previous_options_back(self):
        replace = Path.replace
        def fail_once(path, target):
            if target == self.account and path.name == '.options-launcher.tmp':
                raise OSError('simulated write failure')
            return replace(path, target)
        with patch.object(Path, 'replace', fail_once):
            with self.assertRaises(OSError):
                video.apply_files([self.release, self.account], {'vsync': False, 'fps': 144}, 'd3dmetal')
        self.assertEqual(self.release.read_bytes(), OPTIONS)
        self.assertEqual(self.account.read_bytes(), OPTIONS)

    def test_archive_restores_frame_pacing_and_old_archives_default_empty(self):
        self.apply(144)
        archive = lifecycle.archive_profile(self.profile['id'], self.root / 'video.bomprofile')
        restored = lifecycle.restore_profile(archive)
        self.assertEqual(video.preferences(restored['id']), video.preferences(self.profile['id']))
        import zipfile
        old = self.root / 'old.bomprofile'
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(old, 'w') as dst:
            for name in src.namelist():
                value = src.read(name)
                if name == 'profile.json':
                    record = json.loads(value); record.pop(video.SETTING)
                    value = json.dumps(record).encode()
                dst.writestr(name, value)
        restored_old = lifecycle.restore_profile(old)
        self.assertEqual(video.preferences(restored_old['id']), {})

    def test_gptk3_uses_same_native_pacing_for_all_supported_caps(self):
        for fps in (0, 30, 60, 120, 144, 240):
            changed = video.rewrite(OPTIONS, {'vsync': False, 'fps': fps}, 'd3dmetal-gptk3')
            self.assertIn(b'gfx_max_framerate:0', changed)
        self.apply(144)
        env = {}
        video.configure_launch(self.profile['id'], env)
        video.prepare(self.prefix, 'release', 'd3dmetal-gptk3', env)
        self.assertEqual(env, {'BOM_METAL_MAX_FPS': '144', 'BOM_METAL_VSYNC': '0', video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_FULLSCREEN': '1'})

    def test_invalid_preferences_fail_without_starting_a_renderer(self):
        for setting in ({'vsync': False, 'fps': True}, {'vsync': 0, 'fps': 120}, {'vsync': False, 'fps': -1}):
            with self.assertRaises(RuntimeError): video.validate(setting)
        with self.assertRaises(RuntimeError): video.validate_preferences({'unknown': {'vsync': False, 'fps': 120}})

    def test_native_bootstrap_stays_clean_and_only_wine_gets_the_helper(self):
        self.apply(120)
        env = {'DYLD_INSERT_LIBRARIES': '/other/debug.dylib:' + str(video.HELPER),
               video.HELPER_ENVIRONMENT: '/stale/helper.dylib'}
        video.configure_launch(self.profile['id'], env)
        video.prepare(self.prefix, 'release', 'd3dmetal', env)
        self.assertEqual(env['DYLD_INSERT_LIBRARIES'], '/other/debug.dylib')
        self.assertEqual(env[video.HELPER_ENVIRONMENT], str(video.HELPER))
        child = video.wine_environment(env)
        self.assertEqual(child['DYLD_INSERT_LIBRARIES'], '/other/debug.dylib:' + str(video.HELPER))
        self.assertNotIn(video.HELPER_ENVIRONMENT, child)
        self.assertEqual(env['DYLD_INSERT_LIBRARIES'], '/other/debug.dylib')
        self.assertEqual(video.wine_environment(child)['DYLD_INSERT_LIBRARIES'], '/other/debug.dylib')

    def test_unconfigured_profile_keeps_presentation_helper_without_inherited_cap(self):
        env = {'DYLD_INSERT_LIBRARIES': str(video.HELPER),
               video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_SURFACE_TRACE': '1', 'BOM_METAL_FULLSCREEN': '1', 'BOM_METAL_MAX_FPS': '120'}
        video.prepare(self.prefix, 'release', 'd3dmetal', env)
        self.assertEqual(env, {video.HELPER_ENVIRONMENT: str(video.HELPER), 'BOM_METAL_OPAQUE': '1', 'BOM_METAL_SURFACE_TRACE': '1', 'BOM_METAL_FULLSCREEN': '1'})

    def test_the_game_starts_in_full_screen_except_on_blockintosh_intel(self):
        for backend in graphics.BACKENDS:
            env = {'BOM_METAL_FULLSCREEN': 'stale'}
            video.prepare(self.prefix, 'release', backend, env)
            self.assertEqual(env.get('BOM_METAL_FULLSCREEN'), None if backend in graphics.INTEL_BACKENDS else '1')

    def test_start_in_full_screen_off_starts_the_game_in_a_window(self):
        for setting, expected in (('0', None), ('1', '1'), (None, '1')):
            env = {'BOM_METAL_FULLSCREEN': 'stale'}
            if setting is not None:
                env[video.FULLSCREEN_SETTING] = setting
            video.prepare(self.prefix, 'release', 'd3dmetal', env)
            self.assertEqual(env.get('BOM_METAL_FULLSCREEN'), expected, setting)

    def test_surface_tracing_is_an_opt_in(self):
        env = {}
        video.prepare(self.prefix, 'release', 'fex-mullion', env)
        self.assertNotIn('BOM_METAL_SURFACE_TRACE', env)
        env = {'BOM_METAL_SURFACE_TRACE': '1'}
        video.prepare(self.prefix, 'release', 'fex-mullion', env)
        self.assertEqual(env['BOM_METAL_SURFACE_TRACE'], '1')

    def test_wine_rejects_a_different_helper_path(self):
        with self.assertRaisesRegex(RuntimeError, 'missing or changed'):
            video.wine_environment({video.HELPER_ENVIRONMENT: '/unselected/library.dylib'})
