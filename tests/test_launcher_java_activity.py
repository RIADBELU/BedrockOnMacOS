"""Java Edition's Play page data: playtime by day, servers.dat and the servers its logs say were joined."""
import base64
import datetime
import gzip
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_activity as activity

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 20


def nbt_string(text):
    data = text.encode()
    return struct.pack('>H', len(data)) + data


def servers_dat(entries):
    """A servers.dat as Minecraft writes it: a root compound holding the 'servers' list of compounds."""
    body = b''
    for entry in entries:
        for key, value in entry.items():
            if isinstance(value, bool):
                body += b'\x01' + nbt_string(key) + struct.pack('>b', value)
            else:
                body += b'\x08' + nbt_string(key) + nbt_string(value)
        body += b'\x00'
    return (b'\x0a' + nbt_string('') + b'\x09' + nbt_string('servers') + b'\x0a' + struct.pack('>i', len(entries))
            + body + b'\x00')


def local(year, month, day, hour=0, minute=0):
    return datetime.datetime(year, month, day, hour, minute).timestamp()


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.game = Path(self.directory.name) / 'game'
        (self.game / 'logs').mkdir(parents=True)

    def write_log(self, name, lines, modified):
        path = self.game / 'logs' / name
        data = '\n'.join(lines).encode()
        path.write_bytes(gzip.compress(data) if name.endswith('.gz') else data)
        os.utime(path, (modified, modified))

    def test_each_log_is_a_game_from_its_first_to_its_last_line(self):
        # out-of-order thread lines don't count as midnight; a real midnight does
        self.write_log('2026-12-04-1.log.gz', ['[23:30:00] [main/INFO]: Loading', '[23:40:00] [Render thread/INFO]: x',
                                               '[23:39:59] [Worker/INFO]: y', '[00:45:00] [Render thread/INFO]: Stopping!'],
                       local(2026, 12, 5, 0, 45))
        self.write_log('latest.log', ['[10:00:00] [main/INFO]: Loading', 'a line without a time',
                                      '[10:15:00] [Render thread/INFO]: Stopping!'], local(2026, 12, 5, 10, 15))
        now = local(2026, 12, 5, 12)
        self.assertEqual(sorted(activity.sessions(self.game, now=now)),
                         [(local(2026, 12, 4, 23, 30), local(2026, 12, 5, 0, 45)), (local(2026, 12, 5, 10), local(2026, 12, 5, 10, 15))])
        week = activity.week([{'id': 'one', 'gameDirectory': str(self.game)}, {'id': 'gone'}], now=now)
        self.assertEqual(len(week), 7)
        self.assertEqual([day['day'] for day in week][-2:], ['2026-12-04', '2026-12-05'])
        self.assertEqual([day['minutes'] for day in week][-2:], [30, 60])
        self.assertEqual(sum(day['minutes'] for day in week[:-2]), 0)

    def test_the_week_starts_at_its_first_midnight(self):
        self.write_log('2026-11-28-1.log.gz', ['[22:00:00] [main/INFO]: Loading', '[02:00:00] [main/INFO]: Stopping!'],
                       local(2026, 11, 29, 2))
        week = activity.week([{'gameDirectory': str(self.game)}], now=local(2026, 12, 5, 12))
        self.assertEqual(week[0], {'day': '2026-11-29', 'minutes': 120})

    def test_servers_dat_keeps_names_addresses_and_valid_icons(self):
        (self.game / 'servers.dat').write_bytes(servers_dat([
            {'name': 'Hypixel', 'ip': 'MC.Hypixel.net', 'icon': base64.b64encode(PNG).decode()},
            {'name': 'Local', 'ip': 'localhost:25566', 'icon': base64.b64encode(b'not a png').decode()},
            {'name': 'Hidden', 'ip': 'secret.example', 'hidden': True},
            {'name': '', 'ip': 'play.example.net:25565'},
        ]))
        saved = activity.saved_servers(self.game)
        self.assertEqual([(s['name'], s['address']) for s in saved],
                         [('Hypixel', 'mc.hypixel.net'), ('Local', 'localhost:25566'), ('play.example.net:25565', 'play.example.net')])
        self.assertEqual(base64.b64decode(saved[0]['icon']), PNG)
        self.assertIsNone(saved[1]['icon'])

    def test_unreadable_servers_dat_is_an_empty_list(self):
        (self.game / 'servers.dat').write_bytes(b'\x0a\x00')
        self.assertEqual(activity.saved_servers(self.game), [])
        self.assertEqual(activity.saved_servers(self.game / 'missing'), [])

    def test_logs_order_servers_by_their_last_connection(self):
        (self.game / 'servers.dat').write_bytes(servers_dat([
            {'name': 'Hypixel', 'ip': 'mc.hypixel.net', 'icon': base64.b64encode(PNG).decode()},
            {'name': 'Never joined', 'ip': 'quiet.example'}]))
        now = local(2026, 12, 5, 20)
        self.write_log('2026-12-01-1.log.gz', ['[18:02:11] [Render thread/INFO]: Connecting to mc.hypixel.net, 25565'],
                       local(2026, 12, 1, 19))
        self.write_log('latest.log', ['[12:00:00] [Render thread/INFO]: [System] [CHAT] hello',
                                      '[14:30:05] [Render thread/INFO]: Connecting to Play.Direct.net, 25570'],
                       local(2026, 12, 5, 15))
        servers = activity.recent_servers([{'id': 'one', 'gameDirectory': str(self.game)}], now=now)
        self.assertEqual([s['address'] for s in servers], ['play.direct.net:25570', 'mc.hypixel.net'])
        self.assertEqual(servers[0]['name'], 'play.direct.net:25570')   # Direct Connect: named by its address
        self.assertIsNone(servers[0]['icon'])
        self.assertEqual(servers[1]['name'], 'Hypixel')
        self.assertEqual(servers[1]['lastPlayed'], int(local(2026, 12, 1, 18, 2) + 11))
        self.assertEqual(servers[1]['instance'], 'one')

    def test_a_latest_log_line_after_its_last_write_is_from_the_day_before(self):
        self.write_log('latest.log', ['[23:50:00] [Render thread/INFO]: Connecting to late.example, 25565'],
                       local(2026, 12, 5, 0, 20))
        found = activity.connections(self.game, now=local(2026, 12, 5, 1))
        self.assertEqual(found['late.example'], local(2026, 12, 4, 23, 50))

    def test_all_servers_merges_every_installations_list_and_puts_joined_first(self):
        other = Path(self.directory.name) / 'other'
        (other / 'logs').mkdir(parents=True)
        (self.game / 'servers.dat').write_bytes(servers_dat([{'name': 'Zeta', 'ip': 'zeta.example'},
                                                              {'name': 'Hypixel', 'ip': 'mc.hypixel.net'}]))
        (other / 'servers.dat').write_bytes(servers_dat([{'name': 'Alpha', 'ip': 'alpha.example'},
                                                         {'name': 'Hypixel again', 'ip': 'mc.hypixel.net',
                                                          'icon': base64.b64encode(PNG).decode()}]))
        self.write_log('latest.log', ['[14:30:05] [Render thread/INFO]: Connecting to mc.hypixel.net, 25565'],
                       local(2026, 12, 5, 15))
        listing = [{'id': 'one', 'gameDirectory': str(self.game)}, {'id': 'two', 'gameDirectory': str(other)}]
        servers = activity.all_servers(listing, now=local(2026, 12, 5, 20))
        self.assertEqual([(s['name'], s['instance']) for s in servers],
                         [('Hypixel', 'one'), ('Alpha', 'two'), ('Zeta', 'one')])
        self.assertEqual(base64.b64decode(servers[0]['icon']), PNG)
        self.assertIsNone(servers[1]['lastPlayed'])
        self.assertEqual([s['address'] for s in activity.recent_servers(listing, now=local(2026, 12, 5, 20))], ['mc.hypixel.net'])

    def test_the_default_server_icon_comes_from_an_installed_client_jar(self):
        home = Path(self.directory.name) / 'home'
        self.assertIsNone(activity.default_server_icon(home=home))
        jar = home / 'Library/Application Support/minecraft/versions/1.21/1.21.jar'
        jar.parent.mkdir(parents=True)
        with zipfile.ZipFile(jar, 'w') as archive:
            archive.writestr(activity.UNKNOWN_SERVER, PNG)
        broken = Path(self.directory.name) / 'broken.jar'
        broken.write_bytes(b'not a zip')
        self.assertEqual(base64.b64decode(activity.default_server_icon([broken], home=home)), PNG)

    def test_old_logs_are_skipped(self):
        self.write_log('2026-01-01-1.log.gz', ['[10:00:00] [Render thread/INFO]: Connecting to old.example, 25565'],
                       local(2026, 1, 1, 11))
        self.assertEqual(activity.connections(self.game, now=local(2026, 12, 5)), {})


def level_dat(name, played_ms, mode, hardcore=False):
    """A level.dat as Minecraft writes it: gzipped NBT, a root compound holding 'Data'."""
    data = (b'\x08' + nbt_string('LevelName') + nbt_string(name) + b'\x04' + nbt_string('LastPlayed') + struct.pack('>q', played_ms)
            + b'\x03' + nbt_string('GameType') + struct.pack('>i', mode) + b'\x01' + nbt_string('hardcore') + bytes([hardcore]))
    return gzip.compress(b'\x0a' + nbt_string('') + b'\x0a' + nbt_string('Data') + data + b'\x00\x00')


class WorldTests(unittest.TestCase):
    def test_worlds_read_from_level_dat_newest_first_across_installations(self):
        with tempfile.TemporaryDirectory() as temporary:
            one, two = Path(temporary, 'one'), Path(temporary, 'two')
            for game, folder, name, played, mode in ((one, 'New World', 'New World', 1_700_000_000_000, 1),
                                                     (one, 'Hard', 'Hard Times', 1_600_000_000_000, 0),
                                                     (two, 'Other', 'Other World', 1_800_000_000_000, 2)):
                (game / 'saves' / folder).mkdir(parents=True)
                (game / 'saves' / folder / 'level.dat').write_bytes(level_dat(name, played, mode, hardcore=folder == 'Hard'))
            (one / 'saves/New World/icon.png').write_bytes(PNG)
            (one / 'saves/Broken').mkdir()
            (one / 'saves/Broken/level.dat').write_bytes(b'not gzip')
            worlds = activity.recent_worlds([{'id': 'a', 'gameDirectory': str(one)}, {'id': 'b', 'gameDirectory': str(two)},
                                             {'id': 'c', 'gameDirectory': str(Path(temporary, 'missing'))}])
            self.assertEqual([(w['name'], w['folder'], w['instance'], w['mode']) for w in worlds],
                             [('Other World', 'Other', 'b', 'adventure'), ('New World', 'New World', 'a', 'creative'),
                              ('Hard Times', 'Hard', 'a', 'survival')])
            self.assertEqual(worlds[1]['lastPlayed'], 1_700_000_000)
            self.assertEqual(base64.b64decode(worlds[1]['icon']), PNG)
            self.assertTrue(worlds[2]['hardcore'] and worlds[2]['icon'] is None)


if __name__ == '__main__':
    unittest.main()
