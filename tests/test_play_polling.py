"""The launcher's poll while a game runs reuses its last look at worlds, packs and the game's open files."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_content as content
import launcher_game_session as session
import launcher_profiles as profiles


class PlayPollingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name).resolve() / 'data'
        self.data.mkdir()
        for module in (profiles, session):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.prefix = Path(temporary.name).resolve() / 'prefix'
        self.games = self.prefix / 'drive_c/users/player/AppData/Roaming/Minecraft Bedrock/Users/123/games/com.mojang'

    def world(self, name):
        folder = self.games / 'minecraftWorlds' / name
        (folder / 'db').mkdir(parents=True)
        (folder / 'db/000001.log').write_bytes(b'log')
        (folder / 'level.dat').write_bytes(b'level')
        (folder / 'levelname.txt').write_text(name)
        return folder

    def test_worlds_and_packs_are_scanned_again_only_when_they_change_or_after_a_minute(self):
        self.world('first')
        with patch.object(content, 'worlds', wraps=content.worlds) as scan:
            saves, packs = content.while_playing(self.prefix, now=1000)
            self.assertEqual([w['name'] for w in saves], ['first'])
            self.assertEqual(packs, [])
            # the game saving the world: the same answer, without a scan
            (self.games / 'minecraftWorlds/first/db/000001.log').write_bytes(b'longer log')
            self.assertEqual(content.while_playing(self.prefix, now=1030)[0], saves)
            self.assertEqual(scan.call_count, 1)
            # a minute on: scanned again
            content.while_playing(self.prefix, now=1061)
            self.assertEqual(scan.call_count, 2)
            # a new world: scanned at once
            self.world('second')
            saves, _ = content.while_playing(self.prefix, now=1062)
            self.assertEqual(scan.call_count, 3)
            self.assertEqual(sorted(w['name'] for w in saves), ['first', 'second'])
            # a pack added
            pack = self.games / 'resource_packs/pack'
            pack.mkdir(parents=True)
            (pack / 'manifest.json').write_text('{"format_version": 2, "header": {"name": "Pack", "uuid": "u", '
                                                '"version": [1, 0, 0]}, "modules": []}')
            _, packs = content.while_playing(self.prefix, now=1063)
            self.assertEqual(scan.call_count, 4)
            self.assertEqual([p['name'] for p in packs], ['Pack'])
            # a broken cache is scanned past
            next((self.data / 'content-status').glob('*.json')).write_text('{broken')
            content.while_playing(self.prefix, now=1064)
            self.assertEqual(scan.call_count, 5)

    def test_the_games_open_files_are_looked_at_every_30_seconds_while_the_same_game_runs(self):
        folder = self.world('first')
        saves = content.worlds(self.prefix)
        lsof = SimpleNamespace(stdout='p41\nn' + str(folder / 'db/LOCK') + '\n')
        path = self.data / 'game-sessions/scope.inspection.json'
        with patch.object(session.subprocess, 'run', return_value=lsof) as run:
            self.assertEqual(session.open_world_throttled([41], saves, path, now=100), (41, saves[0]))
            self.assertEqual(session.open_world_throttled([41], saves, path, now=129), (41, saves[0]))
            self.assertEqual(run.call_count, 1)
            session.open_world_throttled([41], saves, path, now=131)
            self.assertEqual(run.call_count, 2)
            # a different game process is looked at once
            session.open_world_throttled([41, 42], saves, path, now=132)
            self.assertEqual(run.call_count, 3)
        with patch.object(session.subprocess, 'run', return_value=SimpleNamespace(stdout='p41\n')) as run:
            self.assertIsNone(session.open_world_throttled([43], saves, path, now=140))
            self.assertIsNone(session.open_world_throttled([43], saves, path, now=150))
            self.assertEqual(run.call_count, 1)

    def test_snapshot_reports_the_open_world_and_an_unavailable_inspection(self):
        folder = self.world('first')
        saves = content.worlds(self.prefix)
        lsof = SimpleNamespace(stdout='p41\nn' + str(folder / 'db/LOCK') + '\n')
        with patch.object(session, 'game_pids', return_value=[41]), \
                patch.object(session.subprocess, 'run', return_value=lsof):
            state = session.snapshot(self.prefix, saves)
        self.assertTrue(state['inGame'])
        with patch.object(session, 'game_pids', return_value=[50]), \
                patch.object(session.subprocess, 'run', side_effect=subprocess.TimeoutExpired('lsof', 3)):
            state = session.snapshot(self.prefix, saves)
        self.assertEqual((state['running'], state['inGame'], state['inspectionAvailable']), (True, False, False))


if __name__ == '__main__':
    unittest.main()
