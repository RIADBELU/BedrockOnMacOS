"""Java Edition joins a server on start: Mojang's quick play where the version has it, --server and --port before."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_launch as launch

QUICK_PLAY = [{'rules': [{'action': 'allow', 'features': {'is_quick_play_multiplayer': True, 'is_quick_play_realms': None}}],
               'value': ['--quickPlayMultiplayer', '${quickPlayMultiplayer}']},
              {'rules': [{'action': 'allow', 'features': {'is_quick_play_realms': True}}],
               'value': ['--quickPlayRealms', '${quickPlayRealms}']},
              {'rules': [{'action': 'allow', 'features': {'is_quick_play_singleplayer': True}}],
               'value': ['--quickPlaySingleplayer', '${quickPlaySingleplayer}']}]


class JoinTests(unittest.TestCase):
    def test_addresses_are_checked_before_reaching_the_command_line(self):
        for good in ('mc.hypixel.net', 'play.example.net:25570', '192.168.1.20', 'localhost:25566'):
            self.assertEqual(launch.server_address(' ' + good + ' '), good)
        for bad in ('', '-Dexploit=1', '--server', 'a b', 'host:0', 'host:70000', 'host:port', 'x' * 300, 'a;b'):
            with self.assertRaises(RuntimeError):
                launch.server_address(bad)

    def test_quick_play_versions_get_their_own_argument(self):
        game = launch._strip_unresolved(launch._arguments(['--username', '${auth_player_name}'] + QUICK_PLAY,
                                                          {'auth_player_name': 'Steve', 'quickPlayMultiplayer': 'mc.hypixel.net'},
                                                          {'is_quick_play_multiplayer': True}))
        self.assertEqual(launch._join_arguments(game, 'mc.hypixel.net'),
                         ['--username', 'Steve', '--quickPlayMultiplayer', 'mc.hypixel.net'])

    def test_without_a_server_quick_play_stays_out(self):
        game = launch._strip_unresolved(launch._arguments(QUICK_PLAY, {}, {'is_quick_play_multiplayer': False}))
        self.assertEqual(game, [])

    def test_a_world_opens_with_quick_play(self):
        game = launch._strip_unresolved(launch._arguments(QUICK_PLAY, {'quickPlaySingleplayer': 'New World (2)'},
                                                          {'is_quick_play_singleplayer': True}))
        self.assertEqual(game, ['--quickPlaySingleplayer', 'New World (2)'])

    def test_world_folders_are_checked_before_reaching_the_command_line(self):
        self.assertEqual(launch.world_folder(' New World '), 'New World')
        for bad in ('', '.', '..', '../escape', 'a/b', 'a\\b', 'x' * 300):
            with self.assertRaises(RuntimeError):
                launch.world_folder(bad)

    def test_older_versions_get_server_and_port(self):
        self.assertEqual(launch._join_arguments(['--username', 'Steve'], 'play.example.net:25570'),
                         ['--username', 'Steve', '--server', 'play.example.net', '--port', '25570'])
        self.assertEqual(launch._join_arguments([], 'mc.hypixel.net'), ['--server', 'mc.hypixel.net', '--port', '25565'])


if __name__ == '__main__':
    unittest.main()
