"""Unified broker transactions and real private-pipe transport, without accounts."""
import copy
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_auth as auth
import launcher_accounts as accounts
import launcher_xbox as xbox
import xbox_preauth as preauth

STORE = {key: '{}' for key in auth.STORE_KEYS}
VALUE = {'version': 1, 'store': STORE, 'xboxRefresh': 'synthetic-refresh', 'xuid': '123'}


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def engine(self, body):
        engine = self.root / 'engine'
        script = self.root / 'engine.py'
        script.write_text(body)
        # A shebang cannot hold an interpreter path containing spaces.
        engine.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' '
                          + shlex.quote(str(script)) + ' "$@"\n')
        engine.chmod(stat.S_IRWXU)
        return engine

    def test_large_snapshot_round_trip_stays_out_of_arguments_and_stdout(self):
        log = self.root / 'argv.json'
        engine = self.engine('import json,os,sys\n'
            'json.dump(sys.argv,open(' + repr(str(log)) + ',"w"))\n'
            'data=json.load(os.fdopen(int(os.environ["BLOCKINTOSH_STORE_INPUT_FD"])))\n'
            'json.dump(data,os.fdopen(int(os.environ["BLOCKINTOSH_STORE_OUTPUT_FD"]),"w"))\n'
            'print("safe-result")\n')
        store = {'user-DA': json.dumps({'secret': 'synthetic-' * 12000})}
        updated, raw = auth.run_engine(['synthetic'], store, capture=True, timeout=5, engine=engine)
        self.assertEqual(updated, store)
        self.assertEqual(raw, b'safe-result\n')
        self.assertNotIn('synthetic-', log.read_text())

    def test_missing_transport_is_an_error_without_any_vault_fallback(self):
        engine = self.engine('raise SystemExit(2)\n')
        with patch.object(auth, 'vault') as vault:
            with self.assertRaises(RuntimeError): auth.run_engine(['login'], {}, capture=True, timeout=5, engine=engine)
        vault.assert_not_called()

    def test_timeout_stops_the_child(self):
        engine = self.engine('import time\ntime.sleep(30)\n')
        real_popen = subprocess.Popen; processes = []
        def spawn(*args, **kwargs):
            process = real_popen(*args, **kwargs); processes.append(process); return process
        with patch.object(auth.subprocess, 'Popen', side_effect=spawn):
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                auth.run_engine(['login'], {}, capture=True, timeout=0.2, engine=engine)
        self.assertIsNotNone(processes[0].poll())
        with self.assertRaises(ProcessLookupError): os.kill(processes[0].pid, 0)

    def test_unknown_snapshot_entries_are_refused_before_start(self):
        with patch.object(auth.subprocess, 'Popen') as popen:
            with self.assertRaises(RuntimeError): auth.run_engine(['login'], {'unknown': '{}'})
        popen.assert_not_called()

    def test_link_callback_requires_matching_state(self):
        def engine(args, _store, **kwargs):
            os.write(kwargs['link_fd'], json.dumps({'status': 'code', 'code': 'synthetic-code', 'state': 'wrong'}).encode())
            return STORE, b''
        with patch.object(auth, 'run_engine', side_effect=engine):
            with self.assertRaisesRegex(RuntimeError, 'combined'): auth.sign_in_store()

    def test_link_callback_returns_code_and_verifier_privately(self):
        def engine(args, _store, **kwargs):
            state = args[args.index('--xbox-state') + 1]
            os.write(kwargs['link_fd'], json.dumps({'status': 'code', 'code': 'synthetic-code', 'state': state}).encode())
            return STORE, b''
        with patch.object(auth, 'run_engine', side_effect=engine):
            store, code, verifier, interactive = auth.sign_in_store()
        self.assertEqual(store, STORE); self.assertEqual(code, 'synthetic-code')
        self.assertGreaterEqual(len(verifier), 43); self.assertFalse(interactive)

    def test_identity_requires_numeric_xuid(self):
        for raw in (b'{}', b'{"xuid":null}', b'{"xuid":"abc"}', b'not json'):
            with self.subTest(raw=raw), patch.object(auth, 'run_engine', return_value=(STORE, raw)):
                with self.assertRaises(RuntimeError): auth.store_identity(STORE)


class IndependentCredentialTests(unittest.TestCase):
    def test_store_sign_in_uses_no_xbox_handoff(self):
        events = []
        with patch.object(auth, 'capabilities'), patch.object(auth, 'device_seed', return_value={'device': '{}'}), \
             patch.object(auth, 'run_engine', return_value=(STORE, b'')) as run, \
             patch.object(auth, 'save_store') as save_store, patch.object(auth, 'save_device') as save_device:
            auth.sign_in_store_only('profile-scope', events.append)
        run.assert_called_once_with(['login'], {'device': '{}'}, capture=True, timeout=900)
        save_store.assert_called_once_with('profile-scope', STORE)
        save_device.assert_called_once_with(STORE)
        self.assertEqual(events[-1]['type'], 'ready')

    def test_partial_vaults_and_legacy_combined_vault_are_valid(self):
        self.assertEqual(auth.checked_vault({'version': 1, 'store': STORE}, require_store=True)['store'], STORE)
        self.assertEqual(auth.checked_vault({'version': 1, 'xboxRefresh': 'synthetic-refresh'},
                                            require_xbox=True)['xboxRefresh'], 'synthetic-refresh')
        self.assertEqual(auth.checked_vault(VALUE, require_store=True, require_xbox=True), VALUE)

    def test_store_update_preserves_the_xbox_credential(self):
        existing = {'version': 1, 'xboxRefresh': 'synthetic-refresh', 'xuid': '123'}
        with patch.object(auth, 'vault', side_effect=[{'value': existing}, {}]) as vault:
            auth.save_store('profile-scope', STORE)
        self.assertEqual(vault.call_args_list[1].args[2],
                         {'version': 1, 'store': STORE, 'xboxRefresh': 'synthetic-refresh', 'xuid': '123'})

    def test_xbox_update_preserves_the_store_credential(self):
        existing = {'version': 1, 'store': STORE}
        with patch('launcher_accounts.metadata', return_value={'xuid': '123'}), \
             patch.object(auth, 'vault', side_effect=[{'value': existing}, {}]) as vault:
            auth.save_xbox('xbox-scope', 'synthetic-refresh', '123')
        self.assertEqual(vault.call_args_list[1].args[2],
                         {'version': 1, 'store': STORE, 'xboxRefresh': 'synthetic-refresh', 'xuid': '123'})


class XboxEventTicketTests(unittest.TestCase):
    def test_event_tickets_use_the_selected_xbox_cache_not_store_tokens(self):
        payload = {
            'xbl_xuid': '123',
            'event_device_token': 'device-ticket',
            'event_device_uhs': 'device-hash',
            'event_device_xuid': '123',
            'event_device_expiry': '2999-01-01T00:00:00Z',
            'event_user_token': 'user-ticket',
            'event_user_uhs': 'user-hash',
            'event_user_xuid': '123',
            'event_user_expiry': '2999-01-01T00:00:00Z',
        }
        with patch.object(accounts, 'metadata', return_value={'xuid': '123'}), \
                patch.object(xbox, 'account_folder', return_value=Path('/selected-account')), \
                patch.object(preauth, '_load_online_preauth', return_value=payload) as load, \
                patch.object(preauth, '_account_cache_epoch', return_value='legacy'), \
                patch.object(auth, 'windows_title_tokens', side_effect=AssertionError('Store token path used')):
            tickets = auth.event_tickets('default')
        load.assert_called_once_with(
            Path('/selected-account/winegdk-preauth/device.json'))
        self.assertEqual(tickets['device'][:2], ('device-hash', 'device-ticket'))
        self.assertEqual(tickets['user'][:2], ('user-hash', 'user-ticket'))

    def test_event_tickets_refuse_another_xbox_identity(self):
        payload = {'xbl_xuid': '456'}
        with patch.object(accounts, 'metadata', return_value={'xuid': '123'}), \
                patch.object(xbox, 'account_folder', return_value=Path('/selected-account')), \
                patch.object(preauth, '_load_online_preauth', return_value=payload), \
                patch.object(preauth, '_account_cache_epoch', return_value='legacy'), \
                patch.object(auth, 'windows_title_tokens', side_effect=AssertionError('Store token path used')):
            with self.assertRaisesRegex(RuntimeError, 'selected Xbox account'):
                auth.event_tickets('default')


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for module in (auth, xbox, accounts):
            p = patch.object(module, 'DATA', self.root); p.start(); self.addCleanup(p.stop)
        p = patch.object(accounts, 'state', return_value={'version': 1, 'accounts': [], 'profiles': {}, 'removed': []})
        p.start(); self.addCleanup(p.stop)

    def flow(self, *, xuid='123', prepared=True, prepare_error=None, publish_error=None, store_error=None, replace=None):
        events = []
        def prepare(identifier, refresh, access, emit):
            folder = xbox.account_folder(identifier); folder.mkdir(parents=True)
            (folder / 'synthetic-cache').write_text('synthetic')
            if prepare_error: raise prepare_error
        with patch.object(auth, 'capabilities'), \
             patch.object(auth, 'sign_in_store', side_effect=store_error, return_value=(STORE, 'synthetic-code', 'verifier', False)), \
             patch.object(auth, 'store_identity', return_value=(STORE, '123')), \
             patch.object(xbox, 'post_form', return_value={'refresh_token': 'synthetic-refresh', 'access_token': 'synthetic-access'}) as post, \
             patch.object(xbox, 'prepare_tokens', side_effect=prepare), \
             patch.object(accounts, 'metadata', return_value={'xuid': xuid, 'prepared': prepared}), \
             patch.object(auth, 'device_seed', return_value={}), \
             patch.object(auth, 'vault') as vault, \
             patch.object(auth, 'publish_account', side_effect=publish_error, return_value=None) as publish, \
             patch.object(xbox, 'sign_in') as old_sign_in:
            error = None; identifier = None
            try: identifier = auth.add_account(events.append, replace=replace)
            except BaseException as caught: error = caught
        return identifier, error, events, vault, publish, old_sign_in, post

    def test_only_verified_prepared_account_is_saved(self):
        identifier, error, events, vault, publish, old, _ = self.flow()
        self.assertIsNone(error)
        vault.assert_any_call('write', identifier, VALUE)
        # The Mac's Store device is kept for later sign-ins, device credentials only.
        vault.assert_any_call('write', None, {'version': 1, 'store': {'dev_license': '{}', 'device-tokens': '{}'}}, device=True)
        self.assertEqual(vault.call_count, 2)
        publish.assert_called_once_with(identifier, '123', None)
        old.assert_not_called()
        self.assertEqual(events[-1]['type'], 'ready')
        self.assertNotIn('synthetic-code', json.dumps(events))
        self.assertNotIn('synthetic-refresh', json.dumps(events))

    def test_unknown_mismatched_or_unprepared_xbox_identity_is_not_saved(self):
        for kwargs in ({'xuid': None}, {'xuid': '456'}, {'prepared': False}):
            with self.subTest(kwargs=kwargs):
                _, error, events, vault, publish, _, _ = self.flow(**kwargs)
                self.assertIsInstance(error, RuntimeError)
                vault.assert_not_called(); publish.assert_not_called()
                self.assertFalse(any(e['type'] == 'ready' for e in events))
                self.assertEqual(list((self.root / 'accounts').iterdir()), [])

    def test_preparation_failure_or_cancellation_leaves_no_credentials_or_cache(self):
        for error in (RuntimeError('synthetic failure'), KeyboardInterrupt()):
            with self.subTest(error=type(error)):
                _, caught, _, vault, publish, _, _ = self.flow(prepare_error=error)
                self.assertIs(caught, error)
                vault.assert_not_called(); publish.assert_not_called()
                self.assertEqual(list((self.root / 'accounts').iterdir()), [])

    def test_failed_registry_commit_removes_the_staged_vault(self):
        _, error, _, vault, _, _, _ = self.flow(publish_error=RuntimeError('synthetic commit failure'))
        self.assertIsInstance(error, RuntimeError)
        self.assertEqual([c.args[0] for c in vault.call_args_list], ['write', 'delete'])
        self.assertEqual(list((self.root / 'accounts').iterdir()), [])

    def test_failed_shared_session_does_not_fall_back_to_device_code(self):
        _, error, _, vault, publish, old, _ = self.flow(store_error=RuntimeError('synthetic link failure'))
        self.assertIsInstance(error, RuntimeError)
        vault.assert_not_called(); publish.assert_not_called(); old.assert_not_called()

    def test_named_reauthorization_cannot_switch_identity(self):
        _, error, _, vault, publish, _, post = self.flow(xuid='456', replace='default')
        self.assertIsInstance(error, RuntimeError)
        vault.assert_not_called(); publish.assert_not_called(); post.assert_not_called()

    def test_existing_identity_adopts_new_store_scope_and_profile_bindings(self):
        old = '11111111-1111-4111-8111-111111111111'
        new = '22222222-2222-4222-8222-222222222222'
        value = {'version': 1, 'accounts': [{'id': old, 'storeScope': old}], 'selected': old,
                 'profiles': {'default': old}, 'storeGlobal': old,
                 'storeProfiles': {'default': old}, 'removed': []}
        with patch.object(accounts, 'state', return_value=copy.deepcopy(value)), \
             patch.object(accounts, 'accounts', return_value=[{'id': old, 'storeScope': old, 'xuid': '123'}]), \
             patch.object(accounts, 'save') as save:
            auth.publish_account(new, '123')
        saved = save.call_args.args[0]
        self.assertEqual(saved['selected'], new)
        self.assertEqual(saved['accounts'], [{'id': new, 'storeScope': new, 'authProvider': 'blockintosh-v1'}])
        self.assertEqual(saved['profiles']['default'], new)
        self.assertEqual(saved['storeProfiles']['default'], new)
        self.assertEqual(saved['storeGlobal'], new)
        self.assertIn(old, saved['removed'])

    def test_pre_070_entry_without_xuid_is_replaced_by_its_reauthorization(self):
        old = '11111111-1111-4111-8111-111111111111'
        new = '22222222-2222-4222-8222-222222222222'
        value = {'version': 1, 'accounts': [{'id': old, 'storeScope': old}], 'selected': old,
                 'profiles': {'survival': old}, 'storeGlobal': old, 'storeProfiles': {}, 'removed': []}
        with patch.object(accounts, 'state', return_value=copy.deepcopy(value)), \
             patch.object(accounts, 'accounts', return_value=[{'id': old, 'storeScope': old, 'xuid': None}]), \
             patch.object(accounts, 'metadata', return_value={'xuid': None}), \
             patch.object(accounts, 'save') as save:
            existing = auth.publish_account(new, '123', old)
        saved = save.call_args.args[0]
        self.assertEqual(existing['id'], old)
        self.assertEqual([a['id'] for a in saved['accounts']], [new])
        self.assertEqual(saved['profiles']['survival'], new)
        self.assertIn(old, saved['removed'])

    def test_unknown_xuid_does_not_adopt_an_unnamed_entry(self):
        old = '11111111-1111-4111-8111-111111111111'
        value = {'version': 1, 'accounts': [{'id': old, 'storeScope': old}], 'selected': old,
                 'profiles': {}, 'storeGlobal': old, 'storeProfiles': {}, 'removed': []}
        with patch.object(accounts, 'state', return_value=copy.deepcopy(value)), \
             patch.object(accounts, 'accounts', return_value=[{'id': old, 'storeScope': old, 'xuid': None}]), \
             patch.object(accounts, 'save') as save:
            self.assertIsNone(auth.publish_account('22222222-2222-4222-8222-222222222222', '123'))
        self.assertEqual(len(save.call_args.args[0]['accounts']), 2)

    def test_crash_recovery_removes_unpublished_vault_and_cache(self):
        identifier = '22222222-2222-4222-8222-222222222222'
        auth.atomic_json(auth.transaction_folder() / (identifier + '.json'), {'version': 1, 'id': identifier})
        folder = xbox.account_folder(identifier); folder.mkdir(parents=True)
        (folder / 'synthetic-cache').write_text('synthetic')
        with patch.object(auth, 'vault') as vault:
            auth.recover_pending()
        vault.assert_called_once_with('delete', identifier)
        self.assertFalse(folder.exists())
        self.assertEqual(list(auth.transaction_folder().iterdir()), [])

    def test_crash_recovery_preserves_published_credentials(self):
        identifier = '22222222-2222-4222-8222-222222222222'
        marker = auth.transaction_folder() / (identifier + '.json')
        auth.atomic_json(marker, {'version': 1, 'id': identifier})
        with patch.object(auth, 'published', return_value=True), patch.object(auth, 'vault') as vault:
            auth.recover_pending()
        vault.assert_not_called(); self.assertFalse(marker.exists())

    def test_recovery_failure_keeps_the_journal_for_retry(self):
        identifier = '22222222-2222-4222-8222-222222222222'
        marker = auth.transaction_folder() / (identifier + '.json')
        auth.atomic_json(marker, {'version': 1, 'id': identifier})
        with patch.object(auth, 'vault', side_effect=RuntimeError('synthetic vault failure')):
            with self.assertRaises(RuntimeError): auth.recover_pending()
        self.assertTrue(marker.exists())


class ModeTests(unittest.TestCase):
    def test_sign_in_mode_defaults_to_unified_and_rejects_unknown_values(self):
        with patch.object(auth, 'PACKAGED_UNIFIED_AUTH', False), \
                patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1'}, clear=True):
            self.assertTrue(auth.unified_sign_in_enabled())
        with patch.object(auth, 'PACKAGED_UNIFIED_AUTH', False), \
                patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1', 'BOM_SIGN_IN_MODE': 'separate'}, clear=True):
            self.assertFalse(auth.unified_sign_in_enabled())
        with patch.object(auth, 'PACKAGED_UNIFIED_AUTH', False), \
                patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1', 'BOM_SIGN_IN_MODE': 'invalid'}, clear=True):
            with self.assertRaisesRegex(RuntimeError, 'Invalid Microsoft sign-in mode'):
                auth.unified_sign_in_enabled()

    def test_xbox_account_creation_does_not_use_combined_store_sign_in(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for module in (accounts, xbox):
            scope = patch.object(module, 'DATA', root); scope.start(); self.addCleanup(scope.stop)
        with patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1', 'BOM_SIGN_IN_MODE': 'separate'}), \
             patch.object(xbox, 'sign_in') as sign_in, patch.object(auth, 'add_account') as combined:
            xbox.add_account(lambda _: None)
        sign_in.assert_called_once()
        combined.assert_not_called()

    def test_unified_xbox_account_creation_uses_combined_sign_in(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for module in (accounts, xbox):
            scope = patch.object(module, 'DATA', root); scope.start(); self.addCleanup(scope.stop)
        with patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1', 'BOM_SIGN_IN_MODE': 'unified'}), \
             patch.object(xbox, 'sign_in') as sign_in, patch.object(auth, 'add_account') as combined:
            xbox.add_account(lambda _: None)
        combined.assert_called_once()
        sign_in.assert_not_called()

    def test_source_experiment_uses_separate_data_and_core(self):
        command = [sys.executable, '-B', '-c',
            'import sys,json;sys.path.insert(0,"scripts");import launcher_auth as a,launcher_service as s;'
            'print(json.dumps([a.enabled(),str(a.DATA),str(s.XODUS)]))']
        env = dict(os.environ, BOM_UNIFIED_AUTH='1', PYTHONDONTWRITEBYTECODE='1')
        env.pop('BOM_DATA_DIR', None)
        result = subprocess.run(command, env=env, cwd=auth.ROOT, capture_output=True, text=True, check=True)
        enabled, data, core = json.loads(result.stdout)
        self.assertTrue(enabled); self.assertTrue(data.endswith('/Blockintosh-UnifiedAuth-Test'))
        self.assertEqual(core, str(auth.core_path()))

    def test_development_app_shares_the_normal_data_folder_as_production(self):
        # The Development app built with unified sign-in asks for the player's normal folder, as production uses it
        command = [sys.executable, '-B', '-c',
            'import sys,json;sys.path.insert(0,"scripts");import launcher_auth as a;print(json.dumps([a.enabled(),str(a.DATA)]))']
        env = dict(os.environ, BOM_UNIFIED_AUTH='1', BOM_UNIFIED_AUTH_DATA='shared', PYTHONDONTWRITEBYTECODE='1')
        env.pop('BOM_DATA_DIR', None)
        result = subprocess.run(command, env=env, cwd=auth.ROOT, capture_output=True, text=True, check=True)
        enabled, data = json.loads(result.stdout)
        self.assertTrue(enabled); self.assertTrue(data.endswith('/BedrockOnMacOS'))

    def packaged_data_folder(self, manifest):
        with tempfile.TemporaryDirectory() as folder:
            backend = Path(folder) / 'Resources/backend'
            (backend / 'scripts').mkdir(parents=True)
            (backend / 'scripts/launcher_paths.py').write_bytes((auth.ROOT / 'scripts/launcher_paths.py').read_bytes())
            (backend / 'bundle.json').write_text(json.dumps(manifest))
            env = dict(os.environ, BOM_UNIFIED_AUTH='1', PYTHONDONTWRITEBYTECODE='1')
            env.pop('BOM_DATA_DIR', None)
            result = subprocess.run([sys.executable, '-B', '-c', 'import launcher_paths as p;print(p.DATA)'],
                                    env=env, cwd=backend / 'scripts', capture_output=True, text=True, check=True)
            return result.stdout.strip()

    def test_production_unified_app_keeps_the_normal_data_folder(self):
        # The launcher exports BOM_UNIFIED_AUTH to its backend; that must not move a production install's data.
        self.assertTrue(self.packaged_data_folder({'unifiedAuth': True}).endswith('/BedrockOnMacOS'))

    def test_unified_test_candidate_stays_isolated(self):
        data = self.packaged_data_folder({'unifiedAuth': True, 'unifiedAuthTest': True})
        self.assertTrue(data.endswith('/Blockintosh-UnifiedAuth-Test'))

    def test_shared_test_candidate_uses_existing_application_support(self):
        data = self.packaged_data_folder({'unifiedAuth': True, 'unifiedAuthTest': False})
        self.assertTrue(data.endswith('/BedrockOnMacOS'))

    def test_pre_070_accounts_show_as_needing_sign_in(self):
        legacy = '11111111-1111-4111-8111-111111111111'
        unified = '22222222-2222-4222-8222-222222222222'
        xbox_only = '33333333-3333-4333-8333-333333333333'
        value = {'version': 1, 'accounts': [{'id': legacy, 'storeScope': legacy},
                                            {'id': unified, 'storeScope': unified, 'authProvider': 'blockintosh-v1'},
                                            {'id': xbox_only, 'storeScope': xbox_only, 'authProvider': 'blockintosh-xbox-v1'}],
                 'selected': legacy, 'profiles': {}, 'storeGlobal': legacy, 'storeProfiles': {}, 'removed': []}
        ready = {'linked': True, 'prepared': True, 'gamertag': 'Synthetic', 'xuid': '123'}
        with patch.dict(os.environ, {'BOM_UNIFIED_AUTH': '1'}), \
             patch.object(accounts, 'state', return_value=value), \
             patch.object(accounts, 'find_profile'), \
             patch.object(accounts, 'metadata', return_value=dict(ready)), \
             patch.object(accounts, 'store_status', return_value={'saved': False, 'available': True}):
            summary = accounts.status('default')
        listed = {a['id']: a for a in summary['accounts']}
        self.assertEqual((listed[legacy]['needsSignIn'], listed[legacy]['linked']), (True, False))
        self.assertEqual((listed[unified]['needsSignIn'], listed[unified]['linked']), (False, True))
        self.assertEqual((listed[xbox_only]['needsSignIn'], listed[xbox_only]['linked']), (False, True))
        self.assertEqual(listed[legacy]['gamertag'], 'Synthetic')
        self.assertFalse(summary['xbox']['linked'])

    def test_compiled_engine_requires_private_credentials(self):
        if not auth.engine_path().is_file(): self.skipTest('Build the experimental engine first')
        self.assertEqual(auth.capabilities()['credentialTransport'], 'private-snapshot-v1')
        env = {k: v for k, v in os.environ.items() if not k.startswith('BLOCKINTOSH_STORE_')}
        result = subprocess.run([str(auth.engine_path()), 'login'], env=env, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'private credential transport', result.stderr)


class NativeValidationTests(unittest.TestCase):
    def test_native_vault_validates_without_keychain_access(self):
        helper = auth.helper_path()
        if not helper.is_file(): self.skipTest('Build the experimental native vault first')
        for value, valid in ((VALUE, True), ({**VALUE, 'xuid': ''}, False),
                             ({**VALUE, 'store': {}}, False), ({**VALUE, 'xboxRefresh': ''}, False)):
            with self.subTest(valid=valid, value_keys=list(value)):
                request = {'action': 'validate', 'account': 'default@0123456789abcdef', 'value': value}
                result = subprocess.run([str(helper)], input=json.dumps(request), capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, valid)
                if valid: self.assertTrue(json.loads(result.stdout)['valid'])
                self.assertNotIn('synthetic-refresh', result.stdout + result.stderr)


    def test_another_games_title_is_registered_for_its_sign_in(self):
        import launcher_auth
        try:
            self.assertEqual(launcher_auth.register_title('legends-test', '000000004c2d1a7b', 0x61B2E8AE, 'Legends'), 'legends-test')
            self.assertEqual(launcher_auth.XBOX_TITLES['legends-test'], ('000000004C2D1A7B', 0x61B2E8AE, 'Legends'))
            self.assertEqual(launcher_auth.xbox_title_for(0x61B2E8AE), 'legends-test')
            self.assertEqual(launcher_auth.TITLE_RELYING_PARTIES['legends-test'], launcher_auth.WINDOWS_TITLE_RELYING_PARTIES)
            for client, title in (('nothex0000000000', 1), ('000000004C2D1A7B', 0), (None, None)):
                with self.assertRaises(RuntimeError):
                    launcher_auth.register_title('legends-bad', client, title, 'Legends')
        finally:
            launcher_auth.XBOX_TITLES.pop('legends-test', None)
            launcher_auth.TITLE_RELYING_PARTIES.pop('legends-test', None)


if __name__ == '__main__': unittest.main()


class WindowsTitleTests(unittest.TestCase):
    def result(self, xid='123', refused=None):
        import base64
        def token(name, **claims):
            return {'Token': 'synthetic-' + name, 'NotAfter': '2099-01-01T00:00:00.0000000Z',
                    'DisplayClaims': {'xui': [dict(uhs='uhs-' + name, **claims)]}}
        xsts = {rp: token(key) for key, rp in auth.WINDOWS_TITLE_RELYING_PARTIES.items()}
        xsts['http://xboxlive.com'] = token('xbl', xid=xid, gtg='Synthetic', agg='Adult', prv='185 190')
        if refused:
            xsts[refused] = None
        return {'protocol': 1, 'titleId': 896928775, 'clientId': '0000000040159362', 'deviceType': 'Win32',
                'deviceId': '{11111111-2222-3333-4444-555555555555}',
                'secretProofKey': {'curve': 'P-256', 'd': base64.b64encode(b'd' * 32).decode(),
                                   'publicSec1': base64.b64encode(b'\x04' + b'x' * 32 + b'y' * 32).decode()},
                'secretDeviceToken': {'Token': 'synthetic-device', 'NotAfter': '2099-01-01T00:00:00Z'},
                'secretUserToken': {'Token': 'synthetic-user', 'NotAfter': '2099-01-01T00:00:00Z'},
                'secretTitleToken': {'DisplayClaims': {'xti': {'tid': '896928775'}}},
                'secretXsts': xsts}

    def test_every_xbox_field_moves_to_the_windows_title(self):
        import base64
        payload = {'xbl_xuid': '123', 'msa_access_token': 'kept', 'mp_token': 'android', '_account_epoch': 'e'}
        updated = auth.windows_title_preauth(payload, self.result())
        blob = base64.b64decode(updated['ecc_private_blob_b64'])
        self.assertEqual(blob, (0x32534345).to_bytes(4, 'little') + (32).to_bytes(4, 'little') + b'x' * 32 + b'y' * 32 + b'd' * 32)
        self.assertEqual(updated['device_id'], '{11111111-2222-3333-4444-555555555555}')
        self.assertEqual((updated['device_token'], updated['user_token']), ('synthetic-device', 'synthetic-user'))
        self.assertEqual((updated['xbl_token'], updated['achievements_token']), ('synthetic-xbl', 'synthetic-xbl'))
        for prefix in ('sisu', 'mp', 'realms', 'lic'):
            self.assertEqual(updated[prefix + '_token'], 'synthetic-' + prefix)
            self.assertEqual(updated[prefix + '_rp'], auth.WINDOWS_TITLE_RELYING_PARTIES[prefix])
        self.assertEqual(updated['msa_access_token'], 'kept')
        self.assertEqual(updated['xbox_title'], 'windows-896928775')
        self.assertEqual(payload['mp_token'], 'android')  # the input is not modified

    def test_a_different_xbox_user_is_refused(self):
        with self.assertRaises(RuntimeError):
            auth.windows_title_preauth({'xbl_xuid': '123'}, self.result(xid='999'))

    def test_a_refused_service_token_fails_instead_of_mixing_titles(self):
        with self.assertRaises(RuntimeError):
            auth.windows_title_preauth({'xbl_xuid': '123'}, self.result(refused='https://multiplayer.minecraft.net/'))

    def test_default_with_unified_sign_in_and_android_opt_out(self):
        with patch.object(auth, 'enabled', return_value=False):
            self.assertFalse(auth.windows_title_enabled({}))
        with patch.object(auth, 'enabled', return_value=True):
            self.assertTrue(auth.windows_title_enabled({}))
            self.assertFalse(auth.windows_title_enabled({'BOM_XBOX_TITLE': 'android'}))

    def test_session_marker(self):
        self.assertTrue(auth.windows_title_session({'xbox_title': 'windows-896928775'}))
        self.assertFalse(auth.windows_title_session({'xbox_title': 'android'}))
        self.assertFalse(auth.windows_title_session({}))

    def test_renewal_runs_on_schedule_and_reports_a_failure_once(self):
        import threading
        calls, lines, done = [], [], threading.Event()
        def renew():
            calls.append(1)
            if len(calls) >= 3: done.set()
            raise RuntimeError('synthetic refusal')
        renewal = auth.WindowsTitleRenewal('id', '/nonexistent', emit=lines.append, renew=renew)
        renewal.INTERVAL = 0.01
        renewal.start(); done.wait(2); renewal.stop()
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(len(lines), 1)
        self.assertNotIn('synthetic', lines[0])

    def test_another_games_title_is_asked_for_and_checked(self):
        dungeons = dict(self.result(), titleId=0x6B9DE498, clientId='00000000497C1B94',
                        secretTitleToken={'DisplayClaims': {'xti': {'tid': str(0x6B9DE498)}}})
        dungeons['secretXsts'] = dict(dungeons['secretXsts'], **{auth.MINECRAFT_SERVICES_RP: {
            'Token': 'synthetic-services', 'NotAfter': '2099-01-01T00:00:00.0000000Z',
            'DisplayClaims': {'xui': [{'uhs': 'uhs-services'}]}}})
        calls = []
        def engine(arguments, store, **kwargs):
            calls.append(kwargs.get('environment'))
            return STORE, json.dumps(dungeons).encode()
        with patch('launcher_accounts.find_account', return_value={'storeScope': 'scope'}), \
             patch.object(auth, 'vault', return_value={'value': {'store': STORE}}), \
             patch.object(auth, 'checked_vault', side_effect=lambda value, **_kwargs: value), \
             patch.object(auth, 'run_engine', side_effect=engine):
            self.assertEqual(auth.windows_title_tokens('id', title='dungeons2')['titleId'], 0x6B9DE498)
            self.assertEqual(calls[-1], {'BLOCKINTOSH_XBOX_TITLE': '00000000497C1B94:1805509784'})
            # Minecraft's own sign-in sends no override, and refuses another title's tokens
            with self.assertRaisesRegex(RuntimeError, 'Minecraft for Windows'):
                auth.windows_title_tokens('id')
            self.assertEqual(calls[-1], {})
        updated = auth.windows_title_preauth({'xbl_xuid': '123'}, dungeons)
        # the runtime's marker stays Minecraft's; the title it really is renews it
        self.assertTrue(auth.windows_title_session(updated))
        self.assertEqual(auth.xbox_title_for(updated['xbox_title_id']), 'dungeons2')
        # its mp slot carries Minecraft's services for WineGDK (patches/gdk/0012)
        self.assertEqual((updated['mp_rp'], updated['mp_token']), (auth.MINECRAFT_SERVICES_RP, 'synthetic-services'))

    def test_windows_title_tokens_use_profile_store_scope(self):
        calls = []
        def vault(action, scope, value=None, **_kwargs):
            calls.append((action, scope))
            return {'value': VALUE}
        with patch('launcher_accounts.find_account', return_value={'storeScope': 'xbox-store'}), \
             patch.object(auth, 'vault', side_effect=vault), \
             patch.object(auth, 'run_engine', return_value=(STORE, json.dumps(self.result()).encode())):
            auth.windows_title_tokens('id', store_scope='profile-store')
        self.assertEqual(calls, [('read', 'profile-store'), ('write', 'profile-store')])

    def test_store_license_token_uses_profile_store_scope(self):
        calls = []
        def vault(action, scope, value=None, **_kwargs):
            calls.append((action, scope))
            return {'value': VALUE}
        with patch('launcher_accounts.find_account', return_value={'storeScope': 'xbox-store'}), \
             patch.object(auth, 'vault', side_effect=vault), \
             patch.object(auth, 'run_engine', return_value=(STORE, b'{"protocol":1,"licenseToken":"synthetic-license"}')):
            token = auth.license_token('id', '123456789012', ['123456789012'],
                                       store_scope='profile-store')
        self.assertEqual(token, 'synthetic-license')
        self.assertEqual(calls, [('read', 'profile-store'), ('write', 'profile-store')])

    def test_renewal_leaves_a_non_windows_session_alone(self):
        import xbox_preauth
        renewal = auth.WindowsTitleRenewal('id', '/nonexistent')
        with patch.object(xbox_preauth, '_load_online_preauth', return_value={'xbl_xuid': '123'}), \
             patch.object(auth, 'windows_title_tokens') as mint:
            self.assertFalse(renewal.renew_once())
        mint.assert_not_called()


class StoreDeviceTests(unittest.TestCase):
    def state(self, *accounts_):
        return {'version': 1, 'accounts': list(accounts_), 'profiles': {}, 'removed': []}

    def test_resign_in_reuses_the_accounts_own_device(self):
        own = {'id': 'a', 'storeScope': 'a', 'authProvider': 'blockintosh-v1'}
        other = {'id': 'b', 'storeScope': 'b', 'authProvider': 'blockintosh-v1'}
        stores = {'a': dict(STORE, **{'dev_license': '{"own":1}'}), 'b': dict(STORE, **{'dev_license': '{"other":1}'})}
        with patch.object(accounts, 'state', return_value=self.state(other, own)), \
             patch.object(auth, 'vault', side_effect=lambda action, scope, *a: {'value': dict(VALUE, store=stores[scope])}):
            self.assertEqual(json.loads(auth.device_seed('a')['dev_license']), {'own': 1})
            # Without a re-sign-in target, this Mac's device item wins over other accounts.
            self.assertEqual(set(auth.device_seed('a')), set(auth.DEVICE_KEYS))

    def test_a_new_account_joins_this_macs_device_and_never_copies_user_tokens(self):
        other = {'id': 'b', 'storeScope': 'b', 'authProvider': 'blockintosh-v1'}
        with patch.object(accounts, 'state', return_value=self.state(other)), \
             patch.object(auth, 'vault', return_value={'value': VALUE}):
            seed = auth.device_seed(None)
        self.assertEqual(set(seed), {'dev_license', 'device-tokens'})

    def test_this_macs_device_is_preferred_over_another_account(self):
        other = {'id': 'b', 'storeScope': 'b', 'authProvider': 'blockintosh-v1'}
        def read(action, scope, value=None, device=False):
            if device:
                return {'value': {'version': 1, 'store': {'dev_license': '{"mac":1}', 'device-tokens': '{}'}}}
            return {'value': dict(VALUE, store=dict(STORE, dev_license='{"other":1}'))}
        with patch.object(accounts, 'state', return_value=self.state(other)), patch.object(auth, 'vault', side_effect=read):
            self.assertEqual(json.loads(auth.device_seed(None)['dev_license']), {'mac': 1})

    def test_saving_the_device_never_stores_user_tokens_or_fails_sign_in(self):
        with patch.object(auth, 'vault') as vault:
            self.assertTrue(auth.save_device(STORE))
        written = vault.call_args.args[2]
        self.assertEqual(set(written['store']), set(auth.DEVICE_KEYS))
        self.assertEqual(vault.call_args.kwargs, {'device': True})
        with patch.object(auth, 'vault', side_effect=RuntimeError('locked')):
            self.assertFalse(auth.save_device(STORE))
        self.assertFalse(auth.save_device({'user-DA': '{}'}))

    def test_device_key_is_per_data_folder(self):
        self.assertRegex(auth.device_key(), r'^device@[0-9a-f]{16}$')

    def test_no_device_means_a_fresh_sign_in(self):
        legacy = {'id': 'c', 'storeScope': 'c'}
        with patch.object(accounts, 'state', return_value=self.state(legacy)), \
             patch.object(auth, 'vault', side_effect=RuntimeError('locked')):
            self.assertEqual(auth.device_seed('c'), {})

    def test_store_refusals_become_actionable_messages(self):
        self.assertIn('account.microsoft.com/devices',
                      auth.store_failure(['x', 'not entitled to this content: Device group is full, please remove a device']))
        self.assertIn('license', auth.store_failure(['not entitled to this content']))
        self.assertIsNone(auth.store_failure(['something else']))

    def test_redaction(self):
        line = auth.redact('Authorization: XBL3.0 x=123;eyJ' + 'a' * 200 + ' url?code=M.C509_secret-oauth-code&x=1')
        self.assertNotIn('eyJ', line); self.assertNotIn('secret', line)
        self.assertEqual(auth.redact('wine: ordinary log line'), 'wine: ordinary log line')
        # Lines from a real launch log that must stay readable.
        for line in ('BOM_METAL_SURFACE opaque=1 transaction=0 pixelFormat=80 colorspace=srgb',
                     'BOM_XODUS_HANDOFF_EXIT code=0 signal=None',
                     'BOM_GAME_WINDOW_IDENTITY pid=1 executable=/Volumes/SANDISK SSD/GitHub Desktop/BedrockOnMacOS/'
                     'artifacts/release-0700-r4/Blockintosh.app/Contents/Resources/backend/runtime/blockintosh-wine-5.0/'
                     'Blockintosh Wine.app/Contents/lib/wine/aarch64-unix/wine'):
            self.assertEqual(auth.redact(line), line)
        for secret in ('url?t=EwB4A+l3BAAU' + 'a' * 40, 'x-token: eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln',
                       'Authorization: XBL3.0 x=1234;abcdef', 'refresh_token=M.C' + 'b' * 30):
            self.assertIn('[redacted]', auth.redact(secret))


class EngineDiagnosticsTests(TransportTests):
    def test_failure_reason_is_reported_and_secrets_are_not(self):
        engine = self.engine('import sys\nsys.stderr.write("token eyJ' + 'b' * 120 + '\\n")\n'
                             'sys.stderr.write("not entitled to this content: Device group is full\\n")\nraise SystemExit(1)\n')
        with self.assertRaises(RuntimeError) as caught:
            auth.run_engine(['run'], {}, capture=True, timeout=10, engine=engine)
        self.assertIn('account.microsoft.com/devices', str(caught.exception))
        self.assertNotIn('eyJ', str(caught.exception))

    def test_a_game_that_exits_with_a_status_is_not_a_store_failure(self):
        engine = self.engine('import sys\nsys.stderr.write("BOM_XODUS_HANDOFF_EXIT code=Some(1) signal=None\\n")\n'
                             'raise SystemExit(1)\n')
        with self.assertRaises(auth.GameExited) as caught:
            auth.run_engine(['run'], {}, capture=True, timeout=10, engine=engine)
        self.assertEqual(caught.exception.code, 1)

    def test_a_lingering_child_holding_stderr_does_not_fail_the_exchange(self):
        # Like wineserver: a grandchild keeps the engine's stderr open after it exits.
        engine = self.engine('import json,os,subprocess,sys\n'
            'subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"])\n'
            'json.dump({},os.fdopen(int(os.environ["BLOCKINTOSH_STORE_OUTPUT_FD"]),"w"))\n')
        updated, _ = auth.run_engine(['run'], {}, capture=False, timeout=10, engine=engine)
        self.assertEqual(updated, {})
