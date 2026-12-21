"""Bedrock Edition joins a server on start by protocol activation; only well-formed links reach the game."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_bedrock_connect as connect


class BedrockConnectTests(unittest.TestCase):
    def test_links(self):
        self.assertEqual(connect.uri('play.example.net'), 'minecraft://connect/?serverUrl=play.example.net&serverPort=19132')
        self.assertEqual(connect.uri(' 127.0.0.1:19133 ', 'minecraft-preview'),
                         'minecraft-preview://connect/?serverUrl=127.0.0.1&serverPort=19133')

    def test_bad_addresses_are_refused(self):
        for bad in ('', '-x', 'a b', 'host:0', 'host:70000', 'host:port', 'a:1:2', 'a&serverPort=1', 'x' * 300):
            with self.assertRaises(RuntimeError):
                connect.address(bad)
        with self.assertRaises(RuntimeError):
            connect.uri('a', 'javascript')

    def test_only_its_own_links_are_valid(self):
        self.assertTrue(connect.valid_uri(connect.uri('mc.example.net:19140')))
        for bad in ('minecraft://connect/?serverUrl=a&serverPort=1&x=2', 'minecraft://creator/?Editor=true',
                    'minecraft://connect/?serverUrl=a%20b&serverPort=19132', 'other://connect/?serverUrl=a&serverPort=1',
                    'minecraft://connect/?serverPort=19132&serverUrl=a', ''):
            self.assertFalse(connect.valid_uri(bad), bad)


if __name__ == '__main__':
    unittest.main()
