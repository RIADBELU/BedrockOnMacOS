"""Xbox device-code, cache and scoped Wine credential boundary checks."""
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_xbox as xbox
import xbox_preauth as preauth
import offline_registry as registry


class FakeWait:
    def __init__(self, cancel=False): self.delays = []; self.cancel = cancel
    def wait(self, delay): self.delays.append(delay); return self.cancel
    def is_set(self): return self.cancel


class XboxTests(unittest.TestCase):
    def test_device_challenge_hides_device_secret_and_rejects_untrusted_url(self):
        payload = {'device_code': 'device-secret', 'user_code': 'TEST-1234', 'expires_in': 900}
        device, event, delay = xbox.device_challenge(payload, now=100)
        self.assertEqual(device, 'device-secret'); self.assertEqual(event['expiresAt'], 1000)
        self.assertNotIn('device-secret', json.dumps(event))
        for url in ('https://microsoft.com.evil.test/', 'http://microsoft.com/', 'https://evil@microsoft.com/'):
            with self.assertRaises(RuntimeError): xbox.device_challenge({**payload, 'verification_uri': url})

    def test_pending_and_slow_down_respect_poll_interval(self):
        wait = FakeWait()
        post = Mock(side_effect=[{'error': 'authorization_pending'}, {'error': 'slow_down'},
                                 {'refresh_token': 'refresh', 'access_token': 'access'}])
        self.assertEqual(xbox.poll_device('device', 1000, 5, wait, lambda event: None, post=post, clock=lambda: 0), ('refresh', 'access'))
        self.assertEqual(wait.delays, [5, 5, 10])

    def test_cancellation_does_not_poll_or_store(self):
        post = Mock()
        with self.assertRaises(InterruptedError):
            xbox.poll_device('device', 1000, 5, FakeWait(True), lambda event: None, post=post, clock=lambda: 0)
        post.assert_not_called()

    def test_declined_and_expired_responses_never_echo_secrets(self):
        for error in ('access_denied', 'expired_token', 'unknown-secret-error'):
            with self.assertRaises(RuntimeError) as caught:
                xbox.poll_device('device', 1000, 5, FakeWait(), lambda event: None,
                    post=lambda *args: {'error': error, 'error_description': 'secret-response'}, clock=lambda: 0)
            self.assertNotIn('secret', str(caught.exception))

    def test_status_reads_only_metadata_and_keychain_account_is_isolated(self):
        with tempfile.TemporaryDirectory() as td, patch.object(xbox, 'DATA', Path(td)), \
                patch.object(xbox, 'find_profile'), patch.object(xbox, 'credential') as keychain:
            self.assertFalse(xbox.account_status('default')['linked'])
            self.assertNotEqual(xbox.credential_account('default'), xbox.credential_account('00000000-0000-0000-0000-000000000001'))
            first = xbox.credential_account('default')
            with patch.object(xbox, 'DATA', Path(td) / 'another'):
                self.assertNotEqual(first, xbox.credential_account('default'))
            keychain.assert_not_called()

    def test_launch_preparation_refreshes_day_old_tokens_and_hands_off_oauth(self):
        with tempfile.TemporaryDirectory() as td, patch.object(xbox, 'DATA', Path(td)), \
                patch.object(preauth, 'DATA', Path(td)), patch.object(preauth, 'logger', None):
            folder = xbox.account_folder('default')
            cache = folder / 'winegdk-preauth'
            cache.mkdir(parents=True)
            epoch = preauth._account_cache_epoch(cache)
            stale = {name: 'synthetic' for name in preauth._ONLINE_PREAUTH_REQUIREMENTS}
            for field in preauth._ONLINE_PREAUTH_REQUIREMENTS.values():
                if field: stale[field] = '2000-01-01T00:00:00Z'
            stale['_account_epoch'] = epoch
            (cache / 'device.json').write_text(json.dumps(stale))
            def mint(access, require_event_tickets=False):
                self.assertEqual(access, 'fresh-access')
                self.assertTrue(require_event_tickets)
                self.assertTrue(preauth._online_preauth_problems(preauth._load_online_preauth(cache / 'device.json')))
                fresh = dict(stale)
                for field in preauth._ONLINE_PREAUTH_REQUIREMENTS.values():
                    if field: fresh[field] = '2999-01-01T00:00:00Z'
                return preauth._store_online_preauth(cache / 'device.json', fresh, expected_epoch=epoch)
            events = []
            with patch.object(xbox, 'post_form', return_value={'refresh_token': 'rotated-refresh', 'access_token': 'fresh-access', 'expires_in': 3600}), \
                    patch.object(xbox, 'credential') as keychain, patch.object(preauth, 'xbl_preauth', side_effect=mint), \
                    patch.object(xbox.pictures, 'fetch_gamerpic'), patch.object(xbox.time, 'time', return_value=1791400000):
                refresh, path = xbox.prepare_tokens(
                    'default', 'old-refresh', emit=events.append,
                    require_event_tickets=True)
            payload = preauth._load_online_preauth(path)
            self.assertEqual(refresh, 'rotated-refresh')
            self.assertEqual(payload['msa_access_token'], 'fresh-access')
            self.assertNotIn('msa_refresh_token', payload)
            self.assertEqual(payload['msa_expiry_epoch'], '1791403600')
            keychain.assert_called_once_with('write', 'default', 'rotated-refresh')
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertNotIn('fresh-access', json.dumps(events))
            self.assertNotIn('rotated-refresh', json.dumps(events))

    def test_event_tickets_are_complete_fresh_and_bound_to_the_profile_xuid(self):
        payload = {
            'xbl_xuid': '12345',
            'event_device_token': 'device-ticket',
            'event_device_uhs': 'device-hash',
            'event_device_xuid': '12345',
            'event_device_expiry': '2999-01-01T00:00:00Z',
            'event_user_token': 'user-ticket',
            'event_user_uhs': 'user-hash',
            'event_user_xuid': '12345',
            'event_user_expiry': '2999-01-01T00:00:00Z',
        }
        self.assertEqual(
            preauth._validated_event_ticket_fields(payload, expected_xuid='12345'),
            {key: value for key, value in payload.items() if key != 'xbl_xuid'})
        mismatched = dict(payload, event_user_xuid='67890')
        self.assertEqual(
            preauth._validated_event_ticket_fields(mismatched, expected_xuid='12345'), {})
        partial = dict(payload)
        partial.pop('event_user_token')
        self.assertEqual(preauth._validated_event_ticket_fields(partial), {})
        self.assertNotIn(
            'event_device_token',
            preauth._sanitize_optional_event_tickets(mismatched))

    def test_event_uploader_uses_selected_xbox_account_without_windows_store_session(self):
        import launcher_xbox_events as uploads

        class Session:
            active = True
            path = Path('/tmp/game-events.jsonl')

        with patch.object(xbox.accounts, 'resolve', return_value='default'), \
                patch.object(xbox.accounts, 'metadata', return_value={'xuid': '12345'}), \
                patch.object(preauth, '_load_online_preauth',
                             return_value={'xbl_xuid': '12345', 'xbl_uhs': 'hash', 'xbl_token': 'token'}), \
                patch('launcher_auth.event_tickets', return_value={'device': (), 'user': ()}) as tickets, \
                patch('launcher_auth.windows_title_enabled',
                      side_effect=AssertionError('Store-title gate used')), \
                patch.object(uploads, 'mark_eligible') as eligible, \
                patch.object(uploads, 'Uploader') as uploader:
            uploader.return_value.start.return_value = 'started'
            result = xbox.event_uploader(
                'default', {'WINEGDK_PREAUTH_DEVICE': 'Z:/account/device.json'}, Session())
        self.assertEqual(result, 'started')
        tickets.assert_called_once_with('default')
        eligible.assert_called_once_with(Session.path)
        self.assertEqual(uploader.call_args.kwargs['expected_xuid'], '12345')

    def test_missing_oauth_expiry_drops_previous_handoff(self):
        with tempfile.TemporaryDirectory() as td, patch.object(xbox, 'DATA', Path(td)), \
                patch.object(preauth, 'DATA', Path(td)), patch.object(preauth, 'logger', None):
            folder = xbox.account_folder('default')
            cache = folder / 'winegdk-preauth'; cache.mkdir(parents=True)
            epoch = preauth._account_cache_epoch(cache)
            fresh = {name: 'synthetic' for name in preauth._ONLINE_PREAUTH_REQUIREMENTS}
            for field in preauth._ONLINE_PREAUTH_REQUIREMENTS.values():
                if field: fresh[field] = '2999-01-01T00:00:00Z'
            fresh.update(_account_epoch=epoch, msa_access_token='old-access',
                         msa_refresh_token='old-refresh', msa_expiry_epoch='1')
            self.assertTrue(preauth._store_online_preauth(cache / 'device.json', fresh, expected_epoch=epoch))
            with patch.object(xbox, 'post_form', return_value={'refresh_token': 'new-refresh', 'access_token': 'new-access'}), \
                    patch.object(xbox, 'credential'), patch.object(preauth, 'xbl_preauth', return_value=True), \
                    patch.object(xbox.pictures, 'fetch_gamerpic'):
                _, path = xbox.prepare_tokens('default', 'old-refresh')
            payload = preauth._load_online_preauth(path)
            self.assertFalse(any(field.startswith('msa_') for field in payload))

    def test_expired_online_tokens_do_not_report_account_prepared(self):
        with tempfile.TemporaryDirectory() as td, patch.object(xbox, 'DATA', Path(td)):
            folder = xbox.account_folder('default'); folder.mkdir(parents=True)
            (folder / 'account.json').write_text(json.dumps({'linked': True, 'prepared': True}))
            self.assertTrue(xbox.account_status('default')['linked'])
            self.assertFalse(xbox.account_status('default')['prepared'])

    def test_unlinked_launch_drops_inherited_account_cache(self):
        with patch.object(xbox.accounts, 'resolve', return_value=None), patch.object(xbox, 'credential') as keychain:
            env, online = xbox.prepare_launch('default', Path('/unused'), 'mcsoda-x64', {'WINEGDK_PREAUTH_DEVICE': 'other-account', 'HOME': 'keep'})
        self.assertFalse(online); self.assertEqual(env, {'HOME': 'keep'}); keychain.assert_not_called()

    def test_offline_launch_scrubs_crash_leftover_registry_without_keychain_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            hive = prefix / 'system.reg'
            hive.write_bytes(b'WINE REGISTRY Version 2\n;; All keys relative to REGISTRY\\Machine\n')
            registry.update_prefix_registry(prefix, machine=[registry.reg_sz(xbox.GDK_KEY, 'RefreshToken', 'synthetic-crash-token')], offline_confirmed=True)
            with patch.object(xbox.accounts, 'resolve', return_value=None), patch.object(xbox, 'stop_prefix', return_value=True), patch.object(xbox, 'credential') as keychain:
                env, online = xbox.prepare_launch('default', prefix, 'mcsoda-x64', {'WINEGDK_PREAUTH_DEVICE': 'stale'})
            self.assertFalse(online); self.assertNotIn('WINEGDK_PREAUTH_DEVICE', env)
            self.assertNotIn('RefreshToken', hive.read_text()); keychain.assert_not_called()

    def test_offline_launch_aborts_if_stale_prefix_cannot_stop(self):
        with patch.object(xbox.accounts, 'resolve', return_value=None), patch.object(xbox, 'stop_prefix', side_effect=RuntimeError('cannot stop')):
            with self.assertRaisesRegex(RuntimeError, 'cannot stop'):
                xbox.prepare_launch('default', Path('/prefix'), 'mcsoda-x64', {})

    def test_registry_credential_escaping_permissions_and_removal(self):
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td); hive = prefix / 'system.reg'
            hive.write_bytes(b'WINE REGISTRY Version 2\n;; All keys relative to REGISTRY\\Machine\n\n#arch=win64\n')
            with self.assertRaises(RuntimeError):
                registry.update_prefix_registry(prefix, machine=[registry.reg_sz(xbox.GDK_KEY, 'RefreshToken', 'synthetic')])
            registry.update_prefix_registry(prefix, machine=[registry.reg_sz(xbox.GDK_KEY, 'RefreshToken', 'a\\b"c')], offline_confirmed=True)
            self.assertIn('"RefreshToken"="a\\\\b\\"c"', hive.read_text())
            self.assertEqual(stat.S_IMODE(hive.stat().st_mode), 0o600)
            registry.update_prefix_registry(prefix, machine=[registry.reg_delete(xbox.GDK_KEY, 'RefreshToken')], offline_confirmed=True)
            self.assertNotIn('RefreshToken', hive.read_text())

    def test_stop_commands_scope_prefix_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td); (prefix / 'system.reg').write_text('hive')
            with patch.object(Path, 'is_file', return_value=True), patch.object(xbox.subprocess, 'run', return_value=Mock(returncode=0)) as run:
                self.assertTrue(xbox.stop_prefix(prefix, 'mcsoda-x64'))
                self.assertEqual([call.args[0][-1] for call in run.call_args_list], ['-k', '-w'])
                for call in run.call_args_list: self.assertEqual(call.kwargs['env']['WINEPREFIX'], str(prefix.resolve()))
            with patch.object(Path, 'is_file', return_value=True), patch.object(xbox.subprocess, 'run', return_value=Mock(returncode=1)):
                with self.assertRaises(RuntimeError): xbox.stop_prefix(prefix, 'mcsoda-x64')

    def test_already_stopped_server_still_requires_successful_wait(self):
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td); (prefix / 'system.reg').write_text('hive')
            with patch.object(Path, 'is_file', return_value=True), patch.object(xbox.subprocess, 'run', side_effect=[Mock(returncode=1), Mock(returncode=0)]):
                self.assertTrue(xbox.stop_prefix(prefix, 'mcsoda-x64'))

    def test_logout_does_not_delete_keychain_if_prefix_cleanup_failed(self):
        with patch.object(xbox.accounts, 'find_account'), patch.object(xbox.accounts, 'profiles', return_value=[{'prefixes': {'mcsoda-x64': '/prefix'}}]), \
                patch.object(xbox, 'clear_registry', side_effect=RuntimeError('blocked')), patch.object(xbox, 'credential') as keychain:
            with self.assertRaises(RuntimeError): xbox.sign_out('default')
            keychain.assert_not_called()

    def test_preauth_network_failure_redacts_secrets(self):
        messages = []
        with tempfile.TemporaryDirectory() as td, patch.object(preauth, 'DATA', Path(td)), \
                patch.object(preauth, 'logger', messages.append), patch('urllib.request.urlopen', side_effect=OSError('private-access-token')):
            self.assertFalse(preauth.xbl_preauth('private-access-token'))
        diagnostic = preauth.xbl_preauth_diagnostic()
        self.assertEqual(diagnostic['category'], 'network')
        self.assertNotIn('private-access-token', json.dumps(messages + [diagnostic]))

    def test_signed_chain_matches_winegdk_audiences_and_does_not_accept_terms(self):
        import base64
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        calls = []
        messages = []
        expiry = '2999-01-01T00:00:00Z'
        class Response:
            status = 200
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps(self.data).encode()
        with tempfile.TemporaryDirectory() as td, patch.object(preauth, 'DATA', Path(td)), patch.object(preauth, 'logger', messages.append):
            def serve(request, **kwargs):
                body = json.loads(request.data)
                calls.append((request.full_url, body))
                key = serialization.load_pem_private_key((Path(td) / 'winegdk-preauth/device-key.pem').read_bytes(), password=None)
                signature = base64.b64decode(request.get_header('Signature'))
                self.assertEqual(len(signature), 76)
                path = xbox.urllib.parse.urlparse(request.full_url).path.encode()
                signed = signature[:4] + b'\0' + signature[4:12] + b'\0POST\0' + path + b'\0\0' + request.data + b'\0'
                der = encode_dss_signature(int.from_bytes(signature[12:44], 'big'), int.from_bytes(signature[44:], 'big'))
                key.public_key().verify(der, signed, ec.ECDSA(hashes.SHA256()))
                auth = {'Token': 'synthetic-response-token', 'NotAfter': expiry,
                        'DisplayClaims': {'xui': [{'xid': '12345', 'gtg': 'TestPlayer', 'uhs': 'hash', 'agg': 'Adult'}]}}
                if 'sisu.' in request.full_url:
                    self.assertFalse(body['OfferTermsAcceptance']); self.assertFalse(body['AcceptOffers'])
                    return Response({'AuthorizationToken': auth})
                return Response(auth)
            with patch('urllib.request.urlopen', side_effect=serve):
                self.assertTrue(preauth.xbl_preauth(
                    'synthetic-access-secret', require_event_tickets=True))
            payload = preauth._load_online_preauth(Path(td) / 'winegdk-preauth/device.json')
            self.assertFalse(preauth._online_preauth_problems(payload))
            self.assertEqual(payload['mp_rp'], 'https://multiplayer.minecraft.net/')
            self.assertEqual(payload['realms_rp'], 'https://pocket.realms.minecraft.net/')
            self.assertEqual(payload['xbl_gamertag'], 'TestPlayer')
            self.assertEqual(len(base64.b64decode(payload['ecc_private_blob_b64'])), 104)
            windows_app_calls = [
                body for _, body in calls
                if body.get('AppId') == preauth.WINDOWS_TITLE_APP_ID
            ]
            self.assertEqual(
                {body['RelyingParty'] for body in windows_app_calls},
                {'http://vortex.microsoft.com', 'http://events.xboxlive.com'})
            self.assertTrue(all(body['AppId'] == preauth.WINDOWS_TITLE_APP_ID
                                for body in windows_app_calls))
            self.assertEqual(payload['event_device_xuid'], payload['xbl_xuid'])
            self.assertEqual(payload['event_user_xuid'], payload['xbl_xuid'])
            self.assertEqual(payload['event_device_token'], 'synthetic-response-token')
            self.assertEqual(payload['event_user_token'], 'synthetic-response-token')
            self.assertNotIn('synthetic-access-secret', json.dumps(messages))
            self.assertNotIn('synthetic-response-token', json.dumps(messages))

    def test_cache_is_expiry_checked_and_invalidated_on_signout(self):
        with tempfile.TemporaryDirectory() as td, patch.object(preauth, 'DATA', Path(td)):
            cache = Path(td) / 'winegdk-preauth'; cache.mkdir()
            original = preauth._account_cache_epoch(cache)
            complete = {name: 'value' for name in preauth._ONLINE_PREAUTH_REQUIREMENTS}
            for field in preauth._ONLINE_PREAUTH_REQUIREMENTS.values():
                if field: complete[field] = '2999-01-01T00:00:00Z'
            complete['_account_epoch'] = original
            self.assertTrue(preauth._store_online_preauth(cache / 'device.json', complete, expected_epoch=original))
            self.assertEqual(stat.S_IMODE((cache / 'device.json').stat().st_mode), 0o600)
            preauth._purge_account_preauth()
            self.assertFalse((cache / 'device.json').exists())
            self.assertFalse(preauth._store_online_preauth(cache / 'device.json', complete, expected_epoch=original))
            complete['mp_expiry'] = '2000-01-01T00:00:00Z'
            self.assertIn('mp_token', ','.join(preauth._online_preauth_problems(complete)))


if __name__ == '__main__': unittest.main()
