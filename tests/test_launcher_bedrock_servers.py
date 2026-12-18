"""Bedrock Edition's servers for Join Server: recently played (featured ones by name), added ones, the featured list."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_bedrock_servers as servers


class BedrockServerTests(unittest.TestCase):
    def test_recent_featured_and_addressed(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'recentlyPlayed').mkdir()
            (Path(folder) / 'recentlyPlayed/2535.json').write_text(json.dumps({'entries': [
                {'displayName': 'The Hive 3PP', 'lastSuccessfulJoinTimeEpochSeconds': 1796601908,
                 'target': {'experienceId': '36943f1b', 'type': 'Experience'}},
                {'displayName': 'My Realm Thing', 'lastSuccessfulJoinTimeEpochSeconds': 5, 'target': {'type': 'Experience'}},
                {'displayName': 'Friend', 'lastSuccessfulJoinTimeEpochSeconds': 7,
                 'target': {'type': 'Server', 'address': 'Play.Example.net', 'port': 19133}}, 'junk']}))
            found = servers.recent(folder)
            self.assertEqual(found[0], {'name': 'The Hive', 'address': 'geo.hivebedrock.network',
                                        'lastPlayed': 1796601908, 'featured': True})
            self.assertIsNone(found[1]['address'])
            self.assertEqual(found[2]['address'], 'play.example.net:19133')

    def test_external_servers(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'external_servers.txt').write_text(
                '1:My: Server:mc.example.net:19132:1700000000\n2:LAN:192.168.1.5:19140:0\nbroken\n3:Blank::19132:0\n')
            self.assertEqual(servers.saved(folder), [
                {'name': 'My: Server', 'address': 'mc.example.net', 'lastPlayed': 1700000000, 'featured': False},
                {'name': 'LAN', 'address': '192.168.1.5:19140', 'lastPlayed': None, 'featured': False}])

    def test_missing_folders_read_as_nothing(self):
        self.assertEqual(servers.recent('/nonexistent'), [])
        self.assertEqual(servers.saved('/nonexistent'), [])


if __name__ == '__main__':
    unittest.main()
