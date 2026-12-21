"""Xbox event upload: the game's own events, once each, for its own account."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_xbox_events as uploads
import launcher_game_events as game_events

XUID = '2533274800000000'
TICKETS = {'device': ('uhs-d', 'synthetic-device', 4102444800.0), 'user': ('uhs-u', 'synthetic-user', 4102444800.0)}


def record(name='BlockBroken', xuid=XUID, **extra):
    value = {'version': 1, 'time': '2026-11-27T12:00:00.000Z', 'xuid': xuid,
             'scid': '4fc10100-5f7a-4470-899b-280835760c07', 'playSessionId': 'session', 'name': name,
             'dimensions': '{"BlockType":1,"Cheevos":1}', 'measurements': '{"Count":2}'}
    value.update(extra)
    return json.dumps(value) + '\n'


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.session = Path(self.temp.name) / 'session.jsonl'
        self.session.write_text('')
        self.sent = []

    def send(self, status=200, answer=None):
        def sender(body, headers):
            self.sent.append((body, headers))
            lines = body.decode().splitlines()
            return status, json.dumps(answer if answer is not None else {'acc': len(lines), 'rej': 0})
        return sender

    def uploader(self, status=200, eligible=True, **kwargs):
        if eligible:
            uploads.mark_eligible(self.session)
        return uploads.Uploader(self.session, lambda: TICKETS, send=self.send(status), emit=lambda line: None, **kwargs)

    def test_an_unmarked_session_is_never_sent(self):
        self.session.write_text(record())
        self.assertTrue(self.uploader(eligible=False).flush())
        self.assertEqual(self.sent, [])

    def test_events_are_sent_once_exactly_as_recorded(self):
        self.session.write_text(record() + record('AwardAchievement', dimensions='{"AchievementID":40}'))
        uploader = self.uploader()
        self.assertTrue(uploader.flush())
        self.assertTrue(uploader.flush())
        self.assertEqual(len(self.sent), 1)
        lines = [json.loads(line) for line in self.sent[0][0].decode().splitlines()]
        self.assertEqual([line['name'] for line in lines],
                         ['Microsoft.XboxLive.T896928775.BlockBroken', 'Microsoft.XboxLive.T896928775.AwardAchievement'])
        base = lines[1]['data']['baseData']
        self.assertEqual(lines[1]['iKey'], 'P-XBL-T896928775')
        self.assertEqual(lines[1]['data']['baseType'], 'Microsoft.XboxLive.InGame')
        self.assertEqual(base['properties'], {'AchievementID': 40})
        self.assertEqual((base['userId'], base['titleId']), (XUID, '896928775'))
        self.assertEqual(lines[0]['data']['baseData']['measurements'], {'Count': 2})
        self.assertEqual([line['seqNum'] for line in lines], [1, 2])
        self.assertEqual(uploader.state['awarded'], 1)
        # A new uploader for the same file resumes after what was accepted.
        again = uploads.Uploader(self.session, lambda: TICKETS, send=self.send(), emit=lambda line: None)
        self.assertTrue(again.flush())
        self.assertEqual(len(self.sent), 1)

    def test_headers_carry_the_device_and_user_tickets(self):
        self.session.write_text(record())
        self.uploader().flush()
        headers = self.sent[0][1]
        self.assertEqual(headers['X-AuthXToken'], 'XBL3.0 x=uhs-d;synthetic-device')
        self.assertEqual(headers['X-Tickets'], '"%s"="x:XBL3.0 x=uhs-u;synthetic-user"' % XUID)
        self.assertTrue(headers['Content-Type'].startswith('application/x-json-stream'))

    def test_a_failed_send_retries_the_same_events_later(self):
        self.session.write_text(record())
        uploader = self.uploader(status=503)
        self.assertFalse(uploader.flush())
        uploader._send = self.send(200)
        self.assertTrue(uploader.flush())
        self.assertEqual([body for body, _ in self.sent][0], [body for body, _ in self.sent][1])
        self.assertEqual(json.loads(self.sent[1][0].decode().splitlines()[0])['seqNum'], 1)

    def test_a_line_still_being_written_waits(self):
        self.session.write_text(record() + record('ItemAcquired')[:-10])
        uploader = self.uploader()
        uploader.flush()
        self.assertEqual(len(self.sent[0][0].decode().splitlines()), 1)
        with self.session.open('a') as stream:
            stream.write(record('ItemAcquired')[-10:])
        uploader.flush()
        self.assertEqual(len(self.sent), 2)

    def test_malformed_records_are_skipped_not_repaired(self):
        self.session.write_text(record(xuid='0') + 'garbage\n' + record(name='bad name') + record())
        self.uploader().flush()
        self.assertEqual(len(self.sent[0][0].decode().splitlines()), 1)

    def test_another_users_events_are_never_vouched_for(self):
        self.session.write_text(record() + record(xuid='2533274899999999'))
        self.uploader().flush()
        self.assertEqual(self.sent, [])

    def test_selected_xbox_account_mismatch_stays_pending(self):
        self.session.write_text(record())
        uploader = self.uploader(expected_xuid='2533274899999999')
        self.assertFalse(uploader.flush())
        self.assertEqual(self.sent, [])
        self.assertEqual(uploader.state['offset'], 0)

    def test_rejected_tickets_are_minted_again(self):
        self.session.write_text(record())
        calls = []
        uploads.mark_eligible(self.session)
        uploader = uploads.Uploader(self.session, lambda: calls.append(1) or TICKETS, send=self.send(401),
                                    emit=lambda line: None)
        self.assertFalse(uploader.flush())
        self.assertFalse(uploader.flush())
        self.assertEqual(len(calls), 2)

    def test_dry_run_sends_nothing(self):
        self.session.write_text(record())
        lines = []
        uploads.mark_eligible(self.session)
        uploads.Uploader(self.session, lambda: TICKETS, send=self.send(), emit=lines.append, dry_run=True).flush()
        self.assertEqual(self.sent, [])
        self.assertIn('would send 1 events', lines[0])

    def test_report_names_counts_never_tokens(self):
        self.session.write_text(record('AwardAchievement'))
        lines = []
        uploads.mark_eligible(self.session)
        uploader = uploads.Uploader(self.session, lambda: TICKETS, send=self.send(), emit=lines.append)
        uploader.flush(); uploader.report()
        self.assertEqual(lines[-1], 'Xbox achievements: 1 Xbox game event sent, 1 achievement report.')
        self.assertNotIn('synthetic', lines[-1])


class SettingTests(unittest.TestCase):
    def test_off_by_default_and_saved_per_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'launch-settings.json'
            with patch('launcher_graphics.settings_path', return_value=path):
                self.assertFalse(game_events.achievements_enabled('default'))
                game_events.save_achievements('default', True)
                self.assertTrue(game_events.achievements_enabled('default'))
                game_events.save_achievements('default', False)
                self.assertFalse(game_events.achievements_enabled('default'))

    def test_turning_it_on_records_the_session(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(game_events, 'DATA', Path(folder)):
            env = {}
            session = game_events.prepare(env, '11111111-1111-4111-8111-111111111111', environ={}, enabled=True)
            self.assertTrue(session.active)
            self.assertIn(game_events.ENVIRONMENT, env)


if __name__ == '__main__':
    unittest.main()


def achievement(identifier, name, unlocked, state='Achieved', score='10'):
    return {'id': identifier, 'name': name, 'description': 'Make a Hoe.', 'progressState': state,
            'progression': {'timeUnlocked': unlocked}, 'rewards': [{'type': 'Gamerscore', 'value': score}],
            'mediaAssets': [{'type': 'Icon', 'url': 'https://images-eds-ssl.xboxlive.com/image?url=icon'}]}


class UnlockTests(unittest.TestCase):
    STARTED = 1795821900.0   # 2026-11-27T23:25:00Z

    def watcher(self, results, **kwargs):
        lines = []
        watcher = uploads.UnlockWatcher(XUID, lambda: ('uhs', 'token'), None, started=self.STARTED,
                                        fetch=lambda xuid, auth: results.pop(0) if results else [],
                                        download=lambda identifier, url: None, emit=lines.append,
                                        sleep=lambda seconds: None, **kwargs)
        return watcher, lines

    def markers(self, lines):
        return [json.loads(line[len(uploads.MARKER):]) for line in lines if line.startswith(uploads.MARKER)]

    def test_announces_only_this_sessions_unlocks_once(self):
        old = achievement('40', 'Taking Inventory', '2020-03-02T01:09:49.0000000Z')
        new = achievement('42', 'Time to Farm!', '2026-11-27T23:26:11.4567890Z')
        watcher, lines = self.watcher([[old, new], [old, new]])
        watcher.check(); watcher.check()
        self.assertEqual([(m['id'], m['name'], m['gamerscore']) for m in self.markers(lines)],
                         [('42', 'Time to Farm!', 10)])
        self.assertIn('unlocked "Time to Farm!" (10 gamerscore)', lines[-1])

    def test_locked_or_undated_achievements_are_ignored(self):
        watcher, lines = self.watcher([[achievement('42', 'x', '2026-11-27T23:26:11Z', state='InProgress'),
                                        achievement('43', 'y', '')]])
        self.assertEqual(watcher.check(), 0)
        self.assertEqual(lines, [])

    def test_after_upload_retries_until_xbox_grants_it(self):
        new = achievement('42', 'Time to Farm!', '2026-11-27T23:26:11Z')
        watcher, lines = self.watcher([[], [new]])
        watcher.after_upload(wait=True)
        self.assertEqual(len(self.markers(lines)), 1)

    def test_a_failed_lookup_is_quiet(self):
        watcher, lines = self.watcher([])
        watcher._fetch = lambda xuid, auth: (_ for _ in ()).throw(OSError('offline'))
        self.assertEqual(watcher.check(), 0)
        self.assertEqual(lines, [])

    def test_icons_only_from_xbox_hosts(self):
        with tempfile.TemporaryDirectory() as folder:
            watcher = uploads.UnlockWatcher(XUID, None, folder)
            self.assertIsNone(watcher.download_icon('42', 'https://example.com/icon.png'))
            self.assertIsNone(watcher.download_icon('42', 'http://images-eds-ssl.xboxlive.com/x'))
            self.assertIsNone(watcher.download_icon('../42', 'https://images-eds-ssl.xboxlive.com/x'))

    def test_uploader_checks_for_unlocks_after_quit(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder) / 'session.jsonl'
            session.write_text(record('ItemCrafted'))
            uploads.mark_eligible(session)
            calls = []
            class Watcher:
                def after_upload(self, wait=False): calls.append(wait)
            uploader = uploads.Uploader(session, lambda: TICKETS, emit=lambda line: None, unlocks=Watcher(),
                                        send=lambda body, headers: (200, '{"acc":1,"rej":0}'))
            uploader.stop()
            self.assertEqual(calls, [True])
