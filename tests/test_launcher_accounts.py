"""Account migration, inheritance, switching and private credential boundaries."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_accounts as accounts
import launcher_profiles as profiles
import launcher_xbox as xbox
import launcher_service as service


class AccountTests(unittest.TestCase):
    def setUp(self):
        # These tests assume a macOS that allows every renderer (GPTK 4 needs 27); tests of other versions patch it
        # again themselves. Without this the default renderer depends on the Mac running the tests.
        mac_ver = patch('platform.mac_ver', return_value=('27.0.1', (), 'arm64'))
        mac_ver.start()
        self.addCleanup(mac_ver.stop)
        integrity = patch.object(service.launcher_installation, 'verify')
        integrity.start(); self.addCleanup(integrity.stop)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        for module in (accounts, profiles, xbox):
            scope = patch.object(module, 'DATA', self.data); scope.start(); self.addCleanup(scope.stop)

    def linked(self, identifier, tag='Player', xuid='12345'):
        profiles.atomic_json(self.data / 'accounts' / identifier / 'account.json',
                             {'linked': True, 'prepared': True, 'gamertag': tag, 'xuid': xuid})

    def test_legacy_discovery_preserves_keychain_cache_and_store_scope_without_writes(self):
        self.linked('default')
        marker = self.data / 'accounts/default/winegdk-preauth/device.json'
        marker.parent.mkdir(); marker.write_text('private-cache-unchanged')
        with patch.object(xbox, 'credential') as keychain:
            self.assertEqual(accounts.resolve('default'), 'default')
            self.assertEqual(accounts.find_account('default')['storeScope'], 'default')
            self.assertEqual(accounts.accounts()[0]['gamertag'], 'Player')
            keychain.assert_not_called()
        self.assertFalse((self.data / 'account-selection.json').exists())
        self.assertEqual(marker.read_text(), 'private-cache-unchanged')
        self.assertTrue(xbox.credential_account('default').startswith('default@'))

    def test_profiles_inherit_global_identity_and_same_xodus_scope_after_restart(self):
        self.linked('default'); profile = profiles.create_profile('Worlds')
        accounts.select('default')
        self.assertEqual(accounts.resolve(profile['id']), 'default')
        self.assertNotIn('BOM_XODUS_PROFILE', accounts.environment(profile['id']))
        # All state is reread from disk; no Python or Swift session variable is authoritative.
        self.assertEqual(accounts.state()['selected'], 'default')
        self.assertEqual(stat.S_IMODE((self.data / 'account-selection.json').stat().st_mode), 0o600)

    def test_global_switch_pin_and_offline_never_cross_account_credentials(self):
        self.linked('default'); a = accounts.add(); self.linked(a, 'Other', '67890')
        profile = profiles.create_profile('Pinned')
        accounts.assign(profile['id'], 'default'); accounts.select(a)
        self.assertEqual(accounts.resolve('default'), a)
        self.assertEqual(accounts.resolve(profile['id']), 'default')
        self.assertEqual(accounts.environment('default')['BOM_XODUS_PROFILE'], a)
        self.assertNotIn('BOM_XODUS_PROFILE', accounts.environment(profile['id']))
        self.assertNotEqual(xbox.credential_account(a), xbox.credential_account('default'))
        accounts.assign(profile['id'], 'offline')
        self.assertIsNone(accounts.resolve(profile['id']))
        self.assertNotIn('BOM_XODUS_PROFILE', accounts.environment(profile['id']))
        accounts.assign(profile['id'], 'inherit')
        self.assertEqual(accounts.resolve(profile['id']), a)

    def test_offline_keeps_last_store_scope_across_restart_and_new_profile(self):
        a = accounts.add(); self.linked(a); accounts.select(a)
        accounts.select('offline')
        p = profiles.create_profile('Offline worlds')
        self.assertIsNone(accounts.resolve(p['id']))
        self.assertEqual(accounts.environment(p['id'])['BOM_XODUS_PROFILE'], a)
        self.assertEqual(accounts.state()['storeGlobal'], a)

    def test_legacy_profile_keeps_its_identity_until_unpinned(self):
        self.linked('default'); profile = profiles.create_profile('Legacy')
        self.linked(profile['id'], 'LegacyPlayer', '456')
        self.assertEqual(accounts.selection(profile['id']), profile['id'])
        self.assertEqual(accounts.resolve(profile['id']), profile['id'])
        self.assertEqual(accounts.store_scope(profile['id']), profile['id'])
        accounts.assign(profile['id'], 'inherit')
        self.assertEqual(accounts.resolve(profile['id']), 'default')

    def test_broker_store_status_uses_vault_status_action(self):
        import launcher_auth
        expected = {'saved': True, 'available': True}
        with patch.object(launcher_auth, 'enabled', return_value=True), \
                patch.object(launcher_auth, 'vault', return_value=expected) as vault:
            self.assertEqual(accounts.store_status('default'), expected)
        vault.assert_called_once_with('status', 'default')

    def test_removing_account_disables_pins_and_does_not_select_another(self):
        self.linked('default'); a = accounts.add(); self.linked(a, 'Other', '67890')
        p = profiles.create_profile('Pinned'); accounts.assign(p['id'], 'default')
        accounts.select('default'); accounts.forget('default')
        self.assertIsNone(accounts.resolve('default'))
        self.assertIsNone(accounts.resolve(p['id']))
        self.assertEqual(accounts.selection(p['id']), 'offline')
        self.assertEqual([v['id'] for v in accounts.accounts()], [a])
        self.assertIsNone(accounts.state()['selected'])
        self.assertEqual(accounts.store_scope(p['id']), 'default')
        self.assertEqual(accounts.store_scope('default'), 'default')

    def test_removing_combined_account_preserves_profile_store_choice(self):
        self.linked('default')
        profile = profiles.create_profile('Independent Store')
        value = {'version': 1,
                 'accounts': [{'id': 'default', 'storeScope': 'default', 'authProvider': 'blockintosh-v1'}],
                 'selected': 'default', 'profiles': {profile['id']: 'default'}, 'removed': [],
                 'storeGlobal': 'default',
                 'storeProfiles': {profile['id']: '44444444-4444-4444-8444-444444444444'}}
        accounts.save(value)
        with patch.object(accounts, 'launcher_auth_enabled', return_value=True):
            accounts.forget('default')
        self.assertEqual(accounts.state()['storeProfiles'][profile['id']],
                         '44444444-4444-4444-8444-444444444444')

    def test_logout_adopts_legacy_then_cleans_all_prefixes_without_store_delete(self):
        self.linked('default'); profiles.create_profile('Second')
        import launcher_dungeons
        import launcher_uwp
        uwp_prefix = Path('/nonexistent/uwp/prefixes/default')
        fex_prefix = Path('/nonexistent/uwp/prefixes-fex/default')
        dungeons_prefix = Path('/nonexistent/dungeons/prefixes/fex/dungeons2/default')
        found = [(uwp_prefix, launcher_uwp.ENGINE), (fex_prefix, 'metalsharp-fex')]
        with patch.object(xbox, 'clear_registry') as clear, patch.object(xbox, 'credential') as credential, \
                patch.object(launcher_uwp, 'prefixes_with_engines', return_value=found), \
                patch.object(launcher_dungeons, 'prefixes_with_engines', return_value=[(dungeons_prefix, 'metalsharp-fex')]):
            xbox.sign_out('default')
        # Two profiles times every storage ID in profiles.ENGINES, so a prefix
        # left under the former engine name is scrubbed too, and every Windows 10 Edition and Dungeons prefix, each
        # stopped by its own lane's wineserver (Rosetta's or FEX's).
        self.assertEqual(clear.call_count, 2 * len(profiles.ENGINES) + 3)
        self.assertEqual([call.args for call in clear.call_args_list[-3:]], found + [(dungeons_prefix, 'metalsharp-fex')])
        credential.assert_called_once_with('delete', 'default')
        self.assertFalse(accounts.accounts())
        self.assertIsNone(accounts.resolve('default'))

    def test_unavailable_pinned_account_fails_closed_and_corrupt_state_is_not_reset(self):
        value = accounts.state(); value['profiles']['default'] = '00000000-0000-0000-0000-000000000001'
        accounts.save(value)
        with self.assertRaises(RuntimeError): accounts.resolve('default')
        path = self.data / 'account-selection.json'; path.write_text('{broken')
        with self.assertRaises(RuntimeError): accounts.state()
        self.assertEqual(path.read_text(), '{broken')

    def test_paths_symlinks_and_unknown_accounts_are_rejected(self):
        for identifier in ('../outside', '', 'not-a-uuid'):
            with self.assertRaises(RuntimeError): accounts.find_account(identifier)
        outside = self.data / 'outside'; outside.mkdir()
        folder = self.data / 'accounts/default'; folder.parent.mkdir(); folder.symlink_to(outside)
        with self.assertRaises(RuntimeError): accounts.metadata('default')
        with self.assertRaises(RuntimeError): xbox.account_folder('default')

    def test_store_bridge_uses_metadata_action_and_does_not_return_service_secrets(self):
        self.linked('default')
        result = Mock(returncode=0, stdout=json.dumps({'saved': True, 'available': True, 'value': 'not-to-be-returned'}))
        with patch('subprocess.run', return_value=result) as run, patch.object(xbox, 'credential') as credential:
            status = accounts.status('default')
        request = json.loads(run.call_args.kwargs['input'])
        self.assertEqual(request, {'action': 'store-status', 'account': 'default'})
        self.assertTrue(status['store']['saved'])
        self.assertEqual(run.call_count, 1)
        self.assertNotIn('not-to-be-returned', json.dumps(status)); credential.assert_not_called()

    def test_xodus_namespace_clears_inherited_scope_and_preserves_home(self):
        with patch.dict(os.environ, {'BOM_XODUS_PROFILE': 'other-account', 'HOME': '/original'}):
            env = accounts.environment('default')
        self.assertNotIn('BOM_XODUS_PROFILE', env)
        self.assertEqual(env['HOME'], '/original')

    def test_launch_resolves_global_account_before_keychain_or_registry_handoff(self):
        a = accounts.add(); self.linked(a); accounts.select(a)
        with patch.object(xbox, 'verify_delegate'), patch.object(xbox, 'credential', return_value='private-refresh') as credential, \
                patch.object(xbox, 'prepare_tokens', return_value=('private-refresh', Path('/cache/selected/device.json'))) as prepare, \
                patch.object(xbox, 'stop_prefix', return_value=True), patch.object(xbox, 'update_prefix_registry') as registry:
            env, online = xbox.prepare_launch('default', Path('/prefix'), 'mcsoda-x64', {'WINEGDK_PREAUTH_DEVICE': 'stale'})
        credential.assert_called_once_with('read', a)
        self.assertEqual(prepare.call_args.args[0], a)
        self.assertTrue(online); self.assertEqual(env['WINEGDK_PREAUTH_DEVICE'], 'Z:\\cache\\selected\\device.json')
        self.assertTrue(registry.called)

    def test_store_signin_command_targets_account_even_with_other_profile_pin(self):
        self.linked('default'); a = accounts.add(); self.linked(a, 'Other', '67890')
        accounts.assign('default', 'default')
        binary = self.data / 'xodus'; binary.write_bytes(b'BOM_XODUS_PROFILE')
        with patch.object(service, 'DATA', self.data), patch.object(service, 'XODUS', binary), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(accounts, 'store_status', return_value={'saved': True, 'available': True}), \
                patch.object(service.subprocess, 'run') as run, \
                patch.object(sys, 'argv', ['launcher_service', 'account-store-login', '--account', a]):
            service.main()
        self.assertEqual(run.call_args.args[0], [str(binary), 'login'])
        self.assertEqual(run.call_args.kwargs['env']['BOM_XODUS_PROFILE'], a)
        self.assertEqual(accounts.resolve('default'), 'default')

    def test_store_signin_command_assigns_an_independent_profile_scope(self):
        profile = profiles.create_profile('Separate Store')
        with patch.object(service, 'DATA', self.data), \
             patch.object(service.launcher_auth, 'enabled', return_value=True), \
             patch.object(service.launcher_auth, 'sign_in_store_only') as sign_in, \
             patch.object(service, 'game_running', return_value=False), \
             patch.object(sys, 'argv', ['launcher_service', 'account-store-login', '--profile', profile['id']]):
            service.main()
        self.assertEqual(accounts.store_scope(profile['id']), profile['id'])
        self.assertEqual(sign_in.call_args.args[0], profile['id'])

    def test_xbox_refresh_uses_combined_sign_in_in_unified_mode(self):
        identifier = '123e4567-e89b-12d3-a456-426614174000'
        with patch.object(service, 'DATA', self.data), \
                patch.object(service.launcher_auth, 'enabled', return_value=True), \
                patch.object(service.launcher_auth, 'unified_sign_in_enabled', return_value=True), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(accounts, 'find_account', return_value={'id': identifier}), \
                patch.object(service.launcher_auth, 'add_account') as combined, \
                patch.object(xbox, 'sign_in') as separate, \
                patch.object(sys, 'argv', ['launcher_service', 'xbox-login', '--account', identifier]):
            service.main()
        combined.assert_called_once()
        self.assertEqual(combined.call_args.kwargs, {'replace': identifier})
        separate.assert_not_called()

    def test_play_command_uses_effective_account_store_scope_not_profile_scope(self):
        a = accounts.add(); self.linked(a); accounts.select(a)
        profile = profiles.create_profile('New profile')
        prefix = Path(profile['prefixes']['mcsoda-x64'])
        prefix.mkdir(parents=True)
        (prefix / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        binary = self.data / 'xodus'; binary.write_bytes(b'BOM_XODUS_PROFILE')
        with patch.object(service, 'DATA', self.data), patch.object(service, 'XODUS', binary), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service, 'game_record', return_value={'path': 'fixture', 'edition': 'release'}), \
                patch.object(accounts, 'store_status', return_value={'saved': True, 'available': True}), \
                patch.object(xbox, 'prepare_launch', side_effect=lambda p, prefix, engine, env: (env, False)) as prepare, \
                patch.object(service, 'run_streamed') as setup, \
                patch.object(service.runtime_compat, 'launch') as run, \
                patch.object(sys, 'argv', ['launcher_service', '--profile', profile['id'], 'play', '--game-dir', str(self.data)]):
            service.main()
        self.assertEqual(run.call_args.args[1]['BOM_XODUS_PROFILE'], a)
        self.assertEqual(prepare.call_args.args[0], profile['id'])
        self.assertIn('--install-gameinput', run.call_args.args[0])
        command = run.call_args.args[0]
        self.assertEqual(command[command.index('--graphics') + 1], 'dxmt')  # a new profile's automatic renderer

    def test_cancelled_add_does_not_change_global_account(self):
        self.linked('default'); accounts.select('default')
        with patch.object(xbox, 'sign_in', return_value=None): xbox.add_account(lambda event: None)
        self.assertEqual(accounts.resolve('default'), 'default')
        self.assertEqual(len(accounts.accounts()), 1)

    def test_duplicate_identity_selects_existing_and_keeps_its_keychain_entry(self):
        self.linked('default')
        def sign_in(identifier, emit): self.linked(identifier, 'Player', '12345')
        with patch.object(xbox, 'sign_in', side_effect=sign_in), patch.object(xbox, 'credential') as credential:
            xbox.add_account(lambda event: None)
        self.assertEqual(len(accounts.accounts()), 1)
        self.assertEqual(accounts.resolve('default'), 'default')
        self.assertEqual(credential.call_count, 1)
        self.assertEqual(credential.call_args.args[0], 'delete')
        self.assertNotEqual(credential.call_args.args[1], 'default')


if __name__ == '__main__': unittest.main()
