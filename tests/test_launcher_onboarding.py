import contextlib
import fcntl
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_onboarding as onboarding
import launcher_service as service


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.xodus = self.folder / 'xodus'
        self.xodus.write_bytes(b'BOM_XODUS_PROFILE')
        for target, value in [('store_scope', 'default'), ('store_status', {'saved': True, 'available': True}),
                              ('scope_environment', {'scope': 'default'}), ('resolve', None),
                              ('metadata', {})]:
            mock = patch.object(onboarding.accounts, target, return_value=value)
            mock.start(); self.addCleanup(mock.stop)
        mock = patch.object(onboarding, 'require_rosetta')
        self.require_rosetta = mock.start(); self.addCleanup(mock.stop)

    def test_status_checks_metadata_without_starting_sign_in_or_installer(self):
        with patch.object(onboarding.subprocess, 'run') as run:
            result = onboarding.snapshot('default', self.xodus)
        self.assertTrue(result['store']['saved'])
        self.assertTrue(result['rosetta']['ready'])
        self.assertTrue(result['xodusAvailable'])
        run.assert_not_called()

    def test_missing_rosetta_is_a_setup_state(self):
        self.require_rosetta.side_effect = RuntimeError('Rosetta 2 is required')
        self.assertEqual(onboarding.snapshot('default', self.xodus)['rosetta'],
                         {'ready': False, 'message': 'Rosetta 2 is required'})

    def test_login_uses_expected_account_and_suppresses_authentication_output(self):
        with patch.object(onboarding.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            result = onboarding.sign_in('default', 'default', self.xodus)
        self.assertTrue(result['store']['saved'])
        run.assert_called_once_with([str(self.xodus), 'login'], env={'scope': 'default'},
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_unified_mode_signs_in_once_and_assigns_the_combined_account(self):
        import launcher_auth
        with patch.object(launcher_auth, 'enabled', return_value=True), \
                patch.object(launcher_auth, 'unified_sign_in_enabled', return_value=True), \
                patch.object(launcher_auth, 'core_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'engine_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'helper_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'add_account', return_value='combined-id') as add, \
                patch.object(onboarding.accounts, 'assign') as assign, \
                patch.object(onboarding.accounts, 'assign_store_scope') as assign_store, \
                patch.object(onboarding, 'snapshot', return_value={'store': {'saved': True}}):
            result = onboarding.sign_in('default', 'default', self.xodus)
        self.assertTrue(result['store']['saved'])
        add.assert_called_once()
        self.assertIsNone(add.call_args.kwargs['replace'])
        assign.assert_called_once_with('default', 'combined-id')
        assign_store.assert_called_once_with('default', 'combined-id')

    def test_separate_mode_signs_in_to_store_without_adding_an_xbox_account(self):
        import launcher_auth
        with patch.object(launcher_auth, 'enabled', return_value=True), \
                patch.object(launcher_auth, 'unified_sign_in_enabled', return_value=False), \
                patch.object(launcher_auth, 'core_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'engine_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'helper_path', return_value=self.xodus), \
                patch.object(launcher_auth, 'sign_in_store_only') as store_login, \
                patch.object(launcher_auth, 'add_account') as add, \
                patch.object(onboarding.accounts, 'assign_store_scope', return_value='default') as assign_store, \
                patch.object(onboarding, 'snapshot', return_value={'store': {'saved': True}}):
            onboarding.sign_in('default', 'default', self.xodus)
        assign_store.assert_called_once_with('default', 'default')
        store_login.assert_called_once_with('default')
        add.assert_not_called()

    def test_successful_exit_without_saved_credentials_does_not_complete(self):
        for store, message in [({'saved': False, 'available': True}, 'not complete'),
                               ({'saved': False, 'available': False}, 'could not be checked')]:
            with self.subTest(store=store), patch.object(onboarding.accounts, 'store_status', return_value=store), \
                    patch.object(onboarding.subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
                with self.assertRaisesRegex(RuntimeError, message):
                    onboarding.sign_in('default', 'default', self.xodus)

    def test_closed_sign_in_is_retryable(self):
        with patch.object(onboarding.subprocess, 'run', return_value=SimpleNamespace(returncode=1)):
            with self.assertRaisesRegex(RuntimeError, 'closed or could not finish'):
                onboarding.sign_in('default', 'default', self.xodus)

    def test_changed_account_or_missing_xodus_never_starts_login(self):
        with patch.object(onboarding.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'account changed'):
                onboarding.sign_in('default', 'other', self.xodus)
            with self.assertRaisesRegex(RuntimeError, 'Microsoft sign-in components are missing'):
                onboarding.sign_in('default', 'default', self.folder / 'missing')
        run.assert_not_called()

    def test_install_requires_explicit_license_consent(self):
        with patch.object(onboarding.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Agree to Apple'):
                onboarding.install_rosetta(False)
        run.assert_not_called()

    def test_ready_rosetta_never_runs_installer(self):
        with patch.object(onboarding.subprocess, 'run') as run:
            onboarding.install_rosetta(True)
        run.assert_not_called()

    def test_install_uses_macos_authorization_and_verifies_afterward(self):
        self.require_rosetta.side_effect = [RuntimeError('Rosetta 2 is required'), None]
        with patch.object(onboarding.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            onboarding.install_rosetta(True)
        self.assertEqual(self.require_rosetta.call_count, 2)
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ['/usr/bin/osascript', '-e'])
        self.assertIn('with administrator privileges', command[2])
        self.assertIn('--install-rosetta --agree-to-license', command[2])

    def test_cancel_failed_install_and_failed_verification_stay_incomplete(self):
        for outcome, message in [(SimpleNamespace(returncode=1, stderr='cancelled (-128)'), 'cancelled'),
                                 (SimpleNamespace(returncode=1, stderr='failure'), 'could not be installed')]:
            self.require_rosetta.side_effect = RuntimeError('Rosetta 2 is required')
            with self.subTest(outcome=outcome), patch.object(onboarding.subprocess, 'run', return_value=outcome):
                with self.assertRaisesRegex(RuntimeError, message): onboarding.install_rosetta(True)
        with patch.object(onboarding.subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, 'Rosetta 2 is required'): onboarding.install_rosetta(True)

    def test_probe_timeout_does_not_trigger_install(self):
        self.require_rosetta.side_effect = RuntimeError('The Rosetta 2 check timed out')
        with patch.object(onboarding.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'timed out'): onboarding.install_rosetta(True)
        run.assert_not_called()

    def test_service_mutations_refuse_active_game(self):
        for command in [['onboarding-login', '--expected-store-scope', 'default'],
                        ['install-rosetta', '--agree-to-license']]:
            with self.subTest(command=command), patch.object(service, 'DATA', self.folder), \
                    patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.folder)}}), \
                    patch.object(service, 'game_running', return_value=True), \
                    patch.object(service.onboarding, 'sign_in') as login, \
                    patch.object(service.onboarding, 'install_rosetta') as install, \
                    patch.object(sys, 'argv', ['launcher_service'] + command):
                with self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft'): service.main()
                login.assert_not_called(); install.assert_not_called()

    def test_service_sign_in_holds_shared_operation_lock(self):
        def login(*args):
            with (self.folder / 'operation.lock').open('a') as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return {'checked': True}
        with patch.object(service, 'DATA', self.folder), \
                patch.object(service, 'find_profile', return_value={'prefixes': {'mcsoda-x64': str(self.folder)}}), \
                patch.object(service, 'game_running', return_value=False), \
                patch.object(service.onboarding, 'sign_in', side_effect=login), \
                patch.object(sys, 'argv', ['launcher_service', 'onboarding-login', '--expected-store-scope', 'default']), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            service.main()
        self.assertEqual(json.loads(output.getvalue()), {'checked': True})


if __name__ == '__main__':
    unittest.main()
