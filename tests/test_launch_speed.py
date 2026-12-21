"""Launch speed: what Play no longer waits for, and that it still gets the same answers."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_dungeons as dungeons
import launcher_user_paths as paths
import launcher_xbox as xbox


class RunnerSidCacheTests(unittest.TestCase):
    """whoami.exe boots Wine (about a second); its answer is kept per exact runner."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.prefix = base / 'prefix'
        self.prefix.mkdir()
        self.wine = base / 'runner/bin/wine'
        self.wine.parent.mkdir(parents=True)
        self.wine.write_text('wine')
        (self.wine.parent / 'wineserver').write_text('wineserver')
        self.env = {'WINEPREFIX': str(self.prefix)}

    def test_second_launch_with_the_same_runner_does_not_boot_wine(self):
        with patch.object(paths, 'ask_profile_sid', return_value='S-1-5-21-0-0-0-1000') as ask:
            self.assertEqual(paths.profile_sid(self.wine, self.env), 'S-1-5-21-0-0-0-1000')
            self.assertEqual(paths.profile_sid(self.wine, self.env), 'S-1-5-21-0-0-0-1000')
        ask.assert_called_once()
        self.assertTrue((self.prefix / paths.SID_CACHE).is_file())

    def test_a_changed_runner_asks_wine_again(self):
        with patch.object(paths, 'ask_profile_sid', side_effect=['S-1-5-21-0-0-0-1000', 'S-1-5-21-1-2-3-1001']) as ask:
            paths.profile_sid(self.wine, self.env)
            (self.wine.parent / 'wineserver').write_text('an updated wineserver')
            self.assertEqual(paths.profile_sid(self.wine, self.env), 'S-1-5-21-1-2-3-1001')
        self.assertEqual(ask.call_count, 2)

    def test_a_damaged_cache_is_asked_again_never_trusted(self):
        (self.prefix / paths.SID_CACHE).write_text(json.dumps({'runner': paths.runner_identity(self.wine), 'sid': 'nonsense'}))
        with patch.object(paths, 'ask_profile_sid', return_value='S-1-5-21-0-0-0-1000') as ask:
            self.assertEqual(paths.profile_sid(self.wine, self.env), 'S-1-5-21-0-0-0-1000')
        ask.assert_called_once()


class TitleTokenTests(unittest.TestCase):
    """The Windows-title tokens are minted once, in the background, and land in the same sign-in file."""

    def setUp(self):
        xbox._prefetched.clear()
        xbox._deferred.clear()
        self.addCleanup(xbox._prefetched.clear)
        self.addCleanup(xbox._deferred.clear)
        scope = patch.object(xbox.accounts, 'store_scope', return_value='store-account')
        scope.start()
        self.addCleanup(scope.stop)

    def launch(self, defer_title=False):
        """prepare_launch for a linked account, with the network and Wine replaced; returns the tokens stored."""
        stored = []
        with patch.object(xbox.accounts, 'resolve', return_value='account'), \
                patch.object(xbox, 'account_status', return_value={'linked': True}), \
                patch.object(xbox, 'verify_delegate'), \
                patch.object(xbox, 'credential', return_value='refresh'), \
                patch.object(xbox, 'prepare_tokens', return_value=('refresh', Path('/payload.json'))), \
                patch.object(xbox, 'stop_prefix', return_value=True), \
                patch.object(xbox, 'update_prefix_registry'), \
                patch('launcher_auth.windows_title_enabled', return_value=True), \
                patch('launcher_auth.windows_title_preauth', side_effect=lambda current, tokens: tokens), \
                patch.object(xbox.preauth, '_load_online_preauth', return_value={}), \
                patch.object(xbox.preauth, '_store_online_preauth', side_effect=lambda path, value, **_: stored.append(value) or True):
            env, online = xbox.prepare_launch('default', Path('/prefix'), 'mcsoda-x64', {}, defer_title=defer_title)
            self.assertTrue(online)
            if defer_title:
                self.assertEqual(stored, [], 'deferred tokens wait for finish_title')
                xbox.finish_title('default')
        return stored

    def test_prefetched_tokens_are_used_instead_of_minting_again(self):
        release = threading.Event()
        calls = []

        def mint(identifier, title='minecraft', store_scope=None):
            calls.append((identifier, title, store_scope))
            release.wait(5)
            return {'tokens': 'prefetched'}

        with patch('launcher_auth.windows_title_tokens', side_effect=mint), \
                patch('launcher_auth.windows_title_enabled', return_value=True), \
                patch.object(xbox.accounts, 'resolve', return_value='account'), \
                patch.object(xbox, 'account_status', return_value={'linked': True}):
            self.assertIsNotNone(xbox.prefetch_title('default'))
            threading.Timer(0.1, release.set).start()
            stored = self.launch()
        self.assertEqual(calls, [('account', 'minecraft', 'store-account')])
        self.assertEqual(stored, [{'tokens': 'prefetched'}])
        self.assertEqual(xbox._prefetched, {})

    def test_a_failed_prefetch_keeps_the_previous_sign_in_as_before(self):
        with patch('launcher_auth.windows_title_tokens', side_effect=RuntimeError('Xbox Live refused')), \
                patch('launcher_auth.windows_title_enabled', return_value=True), \
                patch.object(xbox.accounts, 'resolve', return_value='account'), \
                patch.object(xbox, 'account_status', return_value={'linked': True}), \
                patch('builtins.print') as printed:
            xbox.prefetch_title('default')
            stored = self.launch()
        self.assertEqual(stored, [])
        self.assertTrue(any('using the previous sign-in' in str(call) for call in printed.call_args_list))

    def test_no_prefetch_without_a_linked_windows_title_account(self):
        with patch.object(xbox.accounts, 'resolve', return_value=None):
            self.assertIsNone(xbox.prefetch_title('default'))
        with patch.object(xbox.accounts, 'resolve', return_value='account'), \
                patch('launcher_auth.windows_title_enabled', return_value=False):
            self.assertIsNone(xbox.prefetch_title('default'))
        self.assertEqual(xbox._prefetched, {})

    def test_deferred_tokens_are_stored_by_finish_title(self):
        with patch('launcher_auth.windows_title_tokens', return_value={'tokens': 'minted while Steam started'}):
            stored = self.launch(defer_title=True)
        self.assertEqual(stored, [{'tokens': 'minted while Steam started'}])
        self.assertEqual(xbox._deferred, {})

    def test_finish_title_without_a_deferred_launch_does_nothing(self):
        with patch.object(xbox, '_apply_title') as apply:
            xbox.finish_title('default')
        apply.assert_not_called()


class SteamSignInTests(unittest.TestCase):
    """Steam's sign-in is read from its own log, without starting Wine in the prefix it is starting in."""

    OK = b"[2026-12-03 11:00:47] [Logging On, 4, 7] [U:1:125677019] RecvMsgClientLogOnResponse() : [U:1:125677019] 'OK'\n"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.steam = Path(temporary.name)
        (self.steam / 'logs').mkdir()
        self.log = self.steam / 'logs/connection_log.txt'

    def test_only_a_sign_in_written_after_play_counts(self):
        self.log.write_bytes(self.OK)   # an earlier session's
        sign_in = dungeons.SteamSignIn(self.steam)
        self.assertFalse(sign_in.signed_in())
        with self.log.open('ab') as log:
            log.write(b"[2026-12-03 11:01:00] [Connected, 4, 7] [U:1:125677019] Logging on [U:1:125677019]\n")
        self.assertFalse(sign_in.signed_in())
        with self.log.open('ab') as log:
            log.write(self.OK)
        self.assertTrue(sign_in.signed_in())

    def test_a_refused_log_on_or_a_log_off_is_not_a_sign_in(self):
        sign_in = dungeons.SteamSignIn(self.steam)
        self.log.write_bytes(b"[x] [Logged On, 4, 7] [U:1:1] LogOff()\n"
                             b"[x] RecvMsgClientLogOnResponse() : [U:1:1] 'Invalid Password'\n")
        self.assertFalse(sign_in.signed_in())

    def test_a_line_still_being_written_is_read_once_complete(self):
        sign_in = dungeons.SteamSignIn(self.steam)
        self.log.write_bytes(self.OK[:40])
        self.assertFalse(sign_in.signed_in())
        with self.log.open('ab') as log:
            log.write(self.OK[40:])
        self.assertTrue(sign_in.signed_in())

    def test_a_new_log_file_is_read_from_its_start(self):
        self.log.write_bytes(b'x' * 4096)
        sign_in = dungeons.SteamSignIn(self.steam)
        self.log.write_bytes(self.OK)   # Steam rotated its log: shorter than where Play started reading
        self.assertTrue(sign_in.signed_in())

    def test_waiting_returns_on_the_log_without_asking_wine(self):
        sign_in = dungeons.SteamSignIn(self.steam)
        self.log.write_bytes(self.OK)

        class Running:
            def poll(self):
                return None

        process = Running()
        with patch.object(dungeons, '_steam_user') as registry, patch('builtins.print'):
            self.assertIs(dungeons._wait_for_steam(process, '/wine', {}, sign_in), process)
        registry.assert_not_called()

    def test_without_a_log_the_registry_still_answers(self):
        class Running:
            def poll(self):
                return None

        with patch.object(dungeons, '_steam_user', return_value=125677019), \
                patch.object(dungeons, 'STEAM_REGISTRY_FIRST', 0), patch('builtins.print'):
            process = Running()
            self.assertIs(dungeons._wait_for_steam(process, '/wine', {}, dungeons.SteamSignIn(self.steam)), process)


class VerifyOnceTests(unittest.TestCase):
    def test_play_verifies_the_build_once_and_tells_the_game_launch(self):
        service = (ROOT / 'scripts/launcher_service.py').read_text()
        experiment = (ROOT / 'scripts/launch-experiment.py').read_text()
        verified = service.index("env['BOM_INSTALL_VERIFIED'] = str(args.game_dir.resolve())")
        self.assertLess(service.index('launcher_installation.verify(args.game_dir)'), verified)
        self.assertIn("os.environ.get('BOM_INSTALL_VERIFIED') != str(Path(game_dir).resolve())", experiment)


if __name__ == '__main__':
    unittest.main()
