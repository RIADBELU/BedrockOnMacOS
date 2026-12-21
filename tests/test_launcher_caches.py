"""Settings' Storage & caches: what each kind clears, and that nothing outside Blockintosh's own caches goes."""
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_caches as caches
import launcher_profiles as profiles
import launcher_service as service
import launcher_treatment_cache as treatment_cache


def write(path, text='x', size=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ' ' * size)
    return path


class CacheFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.cache, self.data, self.artifacts = self.root / 'cache', self.root / 'data', self.root / 'artifacts'
        for folder in (self.cache, self.data, self.artifacts):
            folder.mkdir()
        # never the real user cache folder or Application Support
        for name, value in (('DATA', self.data), ('ARTIFACTS', self.artifacts)):
            scope = patch.object(caches, name, value)
            scope.start(); self.addCleanup(scope.stop)
        scope = patch.object(caches, 'user_cache_directory', return_value=self.cache)
        scope.start(); self.addCleanup(scope.stop)
        self.places = caches.roots()
        self.outside = write(self.root / 'outside/keep.txt', 'keep')

    def kinds(self):
        return {entry['kind']: entry for entry in caches.status(self.places)['kinds']}

    def clear(self, kind):
        return caches.clear(kind, self.places, emit=lambda _: None)


class CacheTests(CacheFixture):
    def test_roots_are_the_patched_folders(self):
        self.assertEqual(self.places, {'cache': self.cache, 'data': self.data, 'artifacts': self.artifacts})

    def test_shaders_clear_only_the_games_entries(self):
        games = [write(self.cache / 'd3dm/Minecraft.Windows.exe/shaders.cache', size=5000),
                 write(self.cache / 'mullion/MinecraftLegends.Windows.exe/cache.db'),
                 write(self.cache / 'dev.bedrockonmacos.minecraft/com.apple.metal/32024/libraries.data'),
                 write(self.cache / 'dev.bedrockonmacos.minecraft.preview/com.apple.metalfe/modules.timestamp'),
                 write(self.cache / 'dev.bedrockonmacos.dungeons2/com.apple.gpuarchiver/archive')]
        kept = [write(self.cache / 'd3dm/steam.exe/shaders.cache'),
                write(self.cache / 'mullion/d3d12test.exe/cache.db'),
                write(self.cache / 'dxmt/shaders_320.db'),
                write(self.cache / 'dev.bedrockonmacos.launcher/com.apple.metal/32024/libraries.data'),
                write(self.cache / 'dev.bedrockonmacos.minecraftish/com.apple.metal/x'),
                write(self.cache / 'dev.bedrockonmacos.minecraft/other-file'),
                write(self.cache / 'com.metalsharp.app/com.apple.metal/x')]
        shaders = self.kinds()['shaders']
        self.assertEqual(shaders['items'], 5)
        self.assertGreater(shaders['bytes'], 5000)
        result = self.clear('shaders')
        self.assertEqual(result['items'], 5)
        for path in games:
            self.assertFalse(path.exists(), path)
        for path in kept:
            self.assertTrue(path.exists(), path)
        self.assertEqual(self.kinds()['shaders']['items'], 0)

    def test_a_link_is_removed_never_followed(self):
        (self.cache / 'd3dm').mkdir()
        os.symlink(self.outside.parent, self.cache / 'd3dm/Minecraft.Windows.exe')
        self.cache.joinpath('dev.bedrockonmacos.legends').mkdir()
        os.symlink(self.outside.parent, self.cache / 'dev.bedrockonmacos.legends/com.apple.metal')
        self.clear('shaders')
        self.assertFalse(os.path.lexists(self.cache / 'd3dm/Minecraft.Windows.exe'))
        self.assertFalse(os.path.lexists(self.cache / 'dev.bedrockonmacos.legends/com.apple.metal'))
        self.assertEqual(self.outside.read_text(), 'keep')

    def test_a_linked_host_folder_is_not_entered(self):
        os.symlink(self.outside.parent, self.cache / 'dev.bedrockonmacos.minecraft')
        write(self.outside.parent / 'com.apple.metal/data')
        self.assertEqual(self.kinds()['shaders']['items'], 0)
        self.clear('shaders')
        self.assertTrue((self.outside.parent / 'com.apple.metal/data').exists())

    def test_paths_outside_their_root_are_refused(self):
        for path in (self.outside, self.cache, self.cache / '../outside/keep.txt'):
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                caches._remove(path, self.cache)
        self.assertEqual(self.outside.read_text(), 'keep')

    def test_downloads_clear_staging_folders_only(self):
        staged = [write(self.artifacts / 'games/release/.download-abc/game/Minecraft.Windows.exe'),
                  write(self.artifacts / 'games/uwp/.download-def/game/file'),
                  write(self.data / 'runtimes/.gptk-3-download-1/renderer.tar.xz')]
        kept = [write(self.artifacts / 'games/release/build-abc/Minecraft.Windows.exe'),
                write(self.data / 'runtimes/gptk-3.0/lib')]
        self.assertEqual(self.kinds()['downloads']['items'], 3)
        self.clear('downloads')
        for path in staged:
            self.assertFalse(path.exists(), path)
        for path in kept:
            self.assertTrue(path.exists(), path)

    def test_launcher_clears_news_and_catalogue(self):
        news = write(self.artifacts / 'launcher/news/release.json', '{}')
        catalogue = write(self.artifacts / 'launcher/catalogue.json', '[]')
        other = write(self.artifacts / 'launcher/keep.json', '{}')
        self.assertEqual(self.kinds()['launcher']['items'], 2)
        self.clear('launcher')
        self.assertFalse(news.exists())
        self.assertFalse(catalogue.exists())
        self.assertTrue(other.exists())

    def test_logs_keep_the_newest_and_any_still_written(self):
        folder = self.data / 'logs/launches'
        sessions = []
        for index in range(4):
            log = write(folder / f'launch-{index}.log', 'log')
            write(log.with_suffix('.events.jsonl'), '{}')
            os.utime(log, (1000 + index, 1000 + index))
            sessions.append(log)
        self.assertEqual(self.kinds()['logs']['items'], 3)
        with sessions[1].with_suffix('.lock').open('a') as active:
            fcntl.flock(active, fcntl.LOCK_SH)
            result = self.clear('logs')
        self.assertEqual(result['items'], 2)
        self.assertTrue(sessions[3].exists())          # newest
        self.assertTrue(sessions[1].exists())          # its capture still holds it
        self.assertTrue(sessions[1].with_suffix('.events.jsonl').exists())
        for log in (sessions[0], sessions[2]):
            self.assertFalse(log.exists())
            self.assertFalse(log.with_suffix('.events.jsonl').exists())

    def backup(self, profile, edition, stamp, state='backed-up'):
        folder = self.data / 'backups/treatment-cache' / profile / edition / stamp
        write(folder / 'drive_c/Flighting/data.json')
        (folder / 'manifest.json').write_text(json.dumps({'state': state}))
        return folder

    def test_treatment_backups_clear_finished_ones_only(self):
        done = self.backup('default', 'release', '20260101T000000.000000Z-a')
        moving = self.backup('default', 'release', '20260102T000000.000000Z-b', state='moving')
        self.assertEqual(self.kinds()['treatment-backups']['items'], 1)
        self.clear('treatment-backups')
        self.assertFalse(done.exists())
        self.assertTrue(moving.exists())

    def test_newest_treatment_backups_are_kept(self):
        made = [self.backup('default', 'release', f'2026010{day}T000000.000000Z-x') for day in range(1, 6)]
        other = self.backup('default', 'preview', '20250101T000000.000000Z-x')
        removed = caches.keep_newest_treatment_backups(self.data, 'default', 'release', keep=3)
        self.assertEqual(sorted(removed), made[:2])
        for folder in made[2:] + [other]:
            self.assertTrue(folder.exists(), folder)

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            caches.entries('worlds', self.places)


class CacheServiceTests(CacheFixture):
    def setUp(self):
        super().setUp()
        for module in (profiles, service, treatment_cache):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Luki')['id']

    def service(self, *args):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['launcher_service.py', '--profile', self.profile, *args]), \
                contextlib.redirect_stdout(output):
            service.main()
        return output.getvalue()

    def test_status_lists_every_kind(self):
        write(self.artifacts / 'launcher/catalogue.json', '[]')
        status = json.loads(self.service('cache-status'))
        self.assertEqual([entry['kind'] for entry in status['kinds']], list(caches.KINDS))
        self.assertEqual({entry['kind']: entry['items'] for entry in status['kinds']}['launcher'], 1)

    def test_clear_is_refused_while_a_game_runs(self):
        shader = write(self.cache / 'd3dm/Minecraft.Windows.exe/shaders.cache')
        with patch.object(service, 'game_running', return_value=True), \
                self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft session'):
            self.service('cache-clear', '--kind', 'shaders')
        with patch.object(service, 'game_running', return_value=False), \
                patch.object(service.dungeons, 'running_games', return_value=['legends']), \
                self.assertRaisesRegex(RuntimeError, 'Close Minecraft Dungeons'):
            self.service('cache-clear', '--kind', 'shaders')
        self.assertTrue(shader.exists())
        with patch.object(service, 'game_running', return_value=False), \
                patch.object(service.dungeons, 'running_games', return_value=[]):
            self.assertIn('Cleared shaders: 1 item', self.service('cache-clear', '--kind', 'shaders'))
        self.assertFalse(shader.exists())


if __name__ == '__main__':
    unittest.main()
