"""Exercise recovery boundaries and the repeat-launch opt-in without Wine."""
import contextlib
import fcntl
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_service as service
import launcher_treatment_cache as cache


class TreatmentCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.data = self.root / 'data'
        for module in (profiles, service, cache):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Luki')
        self.identifier = self.profile['id']
        self.prefix = Path(self.profile['prefixes']['mcsoda-x64'])
        self.namespace = self.make_caches()
        self.options = self.namespace / 'Users/Shared/games/com.mojang/minecraftpe/options.txt'
        self.options.parent.mkdir(parents=True)
        self.options.write_text('keep options')
        self.world = self.namespace / 'Users/123/games/com.mojang/minecraftWorlds/world/level.dat'
        self.world.parent.mkdir(parents=True)
        self.world.write_text('keep world')
        self.credentials = self.prefix / 'user.reg'
        self.credentials.write_text('keep credentials')

    def make_caches(self, prefix=None, edition='release', user='crossover'):
        namespace = (prefix or self.prefix) / 'drive_c/users' / user / 'AppData/Roaming' / cache.NAMESPACES[edition]
        for name in cache.CACHES:
            directory = namespace / name
            directory.mkdir(parents=True, exist_ok=True)
            (directory / 'data.json').write_text(name + ' original')
        return namespace

    def clear(self):
        return cache.clear(self.prefix, 'release', self.identifier, emit=lambda _: None)

    def service(self, *args):
        with patch.object(sys, 'argv', ['launcher_service.py', '--profile', self.identifier, *args]), contextlib.redirect_stdout(io.StringIO()):
            service.main()

    def assert_kept(self):
        self.assertEqual(self.options.read_text(), 'keep options')
        self.assertEqual(self.world.read_text(), 'keep world')
        self.assertEqual(self.credentials.read_text(), 'keep credentials')

    def test_selected_profile_and_edition_only_with_recoverable_bytes(self):
        preview = self.make_caches(edition='preview')
        other = profiles.create_profile('Other')
        other_namespace = self.make_caches(Path(other['prefixes']['mcsoda-x64']))
        record = (self.data / 'profiles' / self.identifier / 'profile.json').read_bytes()
        backup = self.clear()
        self.assertTrue(backup.is_relative_to(self.data / 'backups/treatment-cache' / self.identifier / 'release'))
        manifest = json.loads((backup / 'manifest.json').read_text())
        self.assertEqual(manifest['state'], 'backed-up')
        self.assertEqual(manifest['edition'], 'release')
        self.assertEqual(len(manifest['folders']), 2)
        for name in cache.CACHES:
            self.assertFalse((self.namespace / name).exists())
            self.assertEqual((backup / self.namespace.relative_to(self.prefix) / name / 'data.json').read_text(), name + ' original')
            self.assertTrue((preview / name).is_dir())
            self.assertTrue((other_namespace / name).is_dir())
        self.assertEqual((self.data / 'profiles' / self.identifier / 'profile.json').read_bytes(), record)
        self.assert_kept()

    def test_no_caches_is_a_noop_and_single_cache_is_supported(self):
        first = self.clear()
        self.assertIsNone(self.clear())
        self.assertEqual(list(first.parent.iterdir()), [first])
        (self.namespace / 'Flighting').mkdir()
        second = self.clear()
        self.assertNotEqual(first, second)
        self.assertEqual(len(json.loads((second / 'manifest.json').read_text())['folders']), 1)
        self.assert_kept()

    def test_preserves_two_generations_on_repeated_launches(self):
        cache.save(self.identifier, 'release', True)
        backups = []
        for generation in range(2):
            env = {}
            cache.configure_launch(self.identifier, env)
            backups.append(cache.prepare(self.prefix, 'release', env, emit=lambda _: None))
            self.assertNotIn(cache.ENVIRONMENT, env)
            if generation == 0:
                self.make_caches()
                (self.namespace / 'Flighting/data.json').write_text('new generation')
        relative = self.namespace.relative_to(self.prefix) / 'Flighting/data.json'
        self.assertEqual((backups[0] / relative).read_text(), 'Flighting original')
        self.assertEqual((backups[1] / relative).read_text(), 'new generation')
        self.assert_kept()

    def test_keeps_only_the_newest_backups(self):
        import launcher_caches
        made = []
        for _ in range(launcher_caches.KEEP_TREATMENT_BACKUPS + 2):
            self.make_caches()
            made.append(self.clear())
        folder = self.data / 'backups/treatment-cache' / self.identifier / 'release'
        self.assertEqual(sorted(folder.iterdir()), sorted(made[-launcher_caches.KEEP_TREATMENT_BACKUPS:]))
        self.assert_kept()

    def test_opt_in_defaults_off_and_does_not_leak_between_profiles_or_editions(self):
        env = {cache.ENVIRONMENT: 'stale inherited choice', 'KEEP': 'yes'}
        cache.configure_launch(self.identifier, env)
        self.assertEqual(env, {'KEEP': 'yes'})
        self.assertIsNone(cache.prepare(self.prefix, 'release', env))
        graphics.save_settings(self.identifier, {'graphicsBackend': 'dxmt', 'metal3Fallback': True})
        cache.save(self.identifier, 'release', True)
        cache.save(self.identifier, 'preview', False)
        cache.configure_launch(self.identifier, env)
        self.assertIsNone(cache.prepare(self.prefix, 'preview', env))
        self.assertTrue((self.namespace / 'Flighting').is_dir())
        self.assertEqual(cache.preferences(self.identifier), {'release': True, 'preview': False})
        settings = graphics.read_settings(self.identifier)
        self.assertEqual(settings['graphicsBackend'], 'dxmt')
        self.assertTrue(settings['metal3Fallback'])
        other = profiles.create_profile('Other')
        cache.configure_launch(other['id'], env)
        self.assertNotIn(cache.ENVIRONMENT, env)
        cache.save(self.identifier, 'release', False)
        cache.configure_launch(self.identifier, env)
        self.assertNotIn(cache.ENVIRONMENT, env)

    def test_real_wine_user_names_are_discovered(self):
        second_user = self.make_caches(user='steamuser')
        backup = self.clear()
        self.assertEqual(len(json.loads((backup / 'manifest.json').read_text())['folders']), 4)
        self.assertFalse((second_user / 'Flighting').exists())
        self.assert_kept()

    def test_symlink_cache_is_rejected_before_any_move(self):
        # A bad second namespace must leave the valid first namespace intact.
        second = self.make_caches(user='z-last-user')
        (second / 'treatments').rename(self.root / 'outside')
        (second / 'treatments').symlink_to(self.root / 'outside', target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'symbolic links'):
            self.clear()
        self.assertTrue((self.namespace / 'Flighting').is_dir())
        self.assertTrue((self.root / 'outside/data.json').is_file())
        self.assertFalse((self.data / 'backups').exists())

    def test_symlink_ancestor_and_backup_root_are_rejected(self):
        roaming = self.namespace.parent
        roaming.rename(self.root / 'outside-roaming')
        roaming.symlink_to(self.root / 'outside-roaming', target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'symbolic links'):
            self.clear()
        roaming.unlink()
        (self.root / 'outside-roaming').rename(roaming)
        (self.data / 'backups').symlink_to(self.root / 'outside-backups', target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'symbolic links'):
            self.clear()
        self.assertTrue((self.namespace / 'Flighting').is_dir())

    def test_failed_second_move_rolls_back_the_first(self):
        original = Path.rename
        def rename(source, destination):
            if source == self.namespace / 'treatments':
                raise OSError('simulated volume/permission failure')
            return original(source, destination)
        with patch.object(Path, 'rename', rename):
            with self.assertRaisesRegex(RuntimeError, 'Moved folders were restored'):
                self.clear()
        for name in cache.CACHES:
            self.assertEqual((self.namespace / name / 'data.json').read_text(), name + ' original')
        self.assert_kept()

    def test_service_blocks_game_running_and_concurrent_operation(self):
        for command in (['clear-treatment-cache', '--edition', 'release'],
                        ['treatment-cache-setting', '--edition', 'release', '--enabled', 'on']):
            with patch.object(service, 'game_running', return_value=True):
                with self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft'):
                    self.service(*command)
            with (self.data / 'operation.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(RuntimeError, 'Another launcher operation'):
                    self.service(*command)
        self.assertEqual(cache.preferences(self.identifier), {})
        self.assertTrue((self.namespace / 'Flighting').is_dir())

    def test_service_manual_action_and_setting_persist_for_selected_profile(self):
        with patch.object(service, 'game_running', return_value=False):
            self.service('treatment-cache-setting', '--edition', 'release', '--enabled', 'on')
            self.service('clear-treatment-cache', '--edition', 'release')
        self.assertEqual(cache.preferences(self.identifier), {'release': True})
        self.assertFalse((self.namespace / 'treatments').exists())
        self.assert_kept()


if __name__ == '__main__':
    unittest.main()
