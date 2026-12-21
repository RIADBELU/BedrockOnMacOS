"""iOS edition service (scripts/launcher_ios.py): kept copies as library builds, the guided setup steps, removal."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_ios as ios


class IOSServiceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        state = self.folder / 'ios'
        for target, name, value in ((ios, 'SETTINGS', self.folder / 'launcher-settings.json'),
                                    (ios, 'DATA', self.folder),
                                    (ios.acquire, 'IPAS', state / 'ipas'), (ios.native, 'APPS', state / 'apps'),
                                    (ios.native, 'HOMES', state / 'homes'),
                                    (ios.acquire, 'AUTHORIZATION', self.folder / 'config/ipsw/fairplay/authorization.fpauth')):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        environment = patch.dict(os.environ, {'BOM_IOS_EDITION': ''})
        environment.start()
        self.addCleanup(environment.stop)

    def keep(self, version):
        folder = ios.acquire.IPAS / version
        folder.mkdir(parents=True)
        (folder / 'Minecraft.ipa').write_bytes(b'ipa')
        (folder / 'receipt.json').write_text(json.dumps({'version': version, 'sha256': 'x'}))
        return folder

    def test_the_switch_is_saved_beside_other_launcher_settings(self):
        ios.SETTINGS.write_text(json.dumps({'uwpExperimental': True}))
        self.assertFalse(ios.enabled())
        ios.set_enabled(True)
        self.assertTrue(ios.enabled())
        self.assertEqual(json.loads(ios.SETTINGS.read_text()), {'uwpExperimental': True, 'iosExperimental': True})
        self.assertEqual(oct(ios.SETTINGS.stat().st_mode & 0o777), '0o600')

    def test_frame_pacing_defaults_to_vsync_unlimited_and_reaches_the_game(self):
        self.assertEqual((ios.vsync(), ios.frame_limit()), (True, 0))
        ios.set_frame_pacing(False, 144)
        self.assertEqual((ios.vsync(), ios.frame_limit()), (False, 144))
        saved = json.loads(ios.SETTINGS.read_text())
        self.assertEqual((saved['iosVSync'], saved['iosFrameLimit']), (False, 144))
        with self.assertRaises(RuntimeError):
            ios.set_frame_pacing(True, 59)
        self.keep('1.26.62')
        app = ios.native.APPS / '1.26.62' / 'Payload' / 'minecraftpe.app'
        app.mkdir(parents=True)
        (ios.native.APPS / '1.26.62' / 'prepared.json').write_text(json.dumps({'ipaSHA256': 'x'}))
        launched = {}
        def launch(path, wait=None, extra=()):
            launched.clear(); launched.update(extra)
            return {'running': True, 'log': 'log'}
        with patch.object(ios.acquire, 'installed', return_value=[{'version': '1.26.62', 'sha256': 'x', 'path': 'ipa'}]), \
                patch.object(ios, 'game_pid', return_value=None), patch.object(ios.native, 'launch', side_effect=launch), \
                patch.object(ios.native, 'RUNTIME', self.folder), patch('builtins.print'), patch.dict(os.environ):
            os.environ.pop('BOM_BACKGROUND_FPS', None)
            (self.folder / 'libPearRuntime.dylib').write_bytes(b'')
            ios.play('1.26.62')
            self.assertEqual(launched, {'BOM_VSYNC': 'off', 'BOM_FRAME_LIMIT': '144', 'BOM_BACKGROUND_FPS': '30'})
            # the launcher's own background cap, when it passes one
            os.environ['BOM_BACKGROUND_FPS'] = '45'
            ios.set_frame_pacing(True, 0)
            ios.play('1.26.62')
            self.assertEqual(launched, {'BOM_VSYNC': 'on', 'BOM_FRAME_LIMIT': '0', 'BOM_BACKGROUND_FPS': '45'})

    def test_kept_copies_are_library_builds_newest_first(self):
        for version in ('1.26.62', '1.26.100', '1.21.0'):
            self.keep(version)
        (ios.acquire.IPAS / '.1.27.0-partial').mkdir()
        stray = ios.acquire.IPAS / '1.20.0'
        stray.mkdir()
        self.assertEqual([build['version'] for build in ios.builds()], ['1.26.100', '1.26.62', '1.21.0'])
        self.assertEqual(ios.record(ios.acquire.IPAS / '1.26.62'),
                         {'path': str((ios.acquire.IPAS / '1.26.62').resolve()), 'version': '1.26.62', 'edition': 'ios'})
        for path in (stray, self.folder, ios.acquire.IPAS / '1.26.62' / 'Minecraft.ipa', '/etc'):
            self.assertIsNone(ios.record(path))

    def test_the_service_lists_and_deletes_ios_builds_only_while_enabled(self):
        import launcher_service as service
        folder = self.keep('1.26.62')
        with patch.object(service, 'ARTIFACTS', self.folder / 'artifacts'):
            self.assertEqual([game for game in service.installed_games() if game['edition'] == 'ios'], [])
            self.assertIsNone(service.game_record(folder))
            ios.set_enabled(True)
            self.assertEqual([game['version'] for game in service.installed_games() if game['edition'] == 'ios'],
                             ['1.26.62'])
            self.assertEqual(service.game_record(folder)['edition'], 'ios')

    def test_setup_steps_come_in_order(self):
        base = {'ipsw': '/opt/homebrew/bin/ipsw', 'ipswVersion': '3.1.758', 'ipswTap': 'blacktop/tap',
                'authorization': True, 'ready': True, 'steps': [], 'installed': []}
        cases = (({'ipsw': None, 'steps': [{'id': 'install'}]}, True, 'install'),
                 ({'steps': [{'id': 'tap'}]}, True, 'install'),
                 ({'authorization': False}, True, 'authorize'),
                 ({}, False, 'signin'),
                 ({}, True, None))
        for changes, logged_in, expected in cases:
            with self.subTest(expected=expected), patch.object(ios.acquire, 'status', return_value=dict(base, **changes)), \
                    patch.object(ios, 'signed_in', return_value=logged_in), patch.object(ios, 'IPSW_PREPARED', self.folder), \
                    patch.object(ios, 'game_pid', return_value=None):
                self.assertEqual(ios.status()['setupStep'], expected)

    def test_delete_removes_the_copy_and_its_prepared_app_and_reports_it(self):
        self.keep('1.26.62')
        (ios.native.APPS / '1.26.62').mkdir(parents=True)
        for bad in ('../1.0', '1', 'latest'):
            with self.subTest(bad), self.assertRaises(RuntimeError):
                ios.delete(bad)
        with patch.object(ios, 'game_pid', return_value=123), self.assertRaisesRegex(RuntimeError, 'Close'):
            ios.delete('1.26.62')
        with patch.object(ios, 'game_pid', return_value=None):
            deleted = ios.delete('1.26.62')
            self.assertEqual((deleted['version'], deleted['edition'], deleted['freedBytes']), ('1.26.62', 'ios', 3 + len(
                json.dumps({'version': '1.26.62', 'sha256': 'x'}))))
            self.assertEqual(list(ios.acquire.IPAS.iterdir()) + list(ios.native.APPS.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, 'not kept'):
                ios.delete('1.26.62')

    def test_terminal_fallback_never_carries_credentials(self):
        with patch.object(ios.acquire, 'find_ipsw', return_value=Path('/opt/homebrew/bin/ipsw')), \
                patch.object(ios.subprocess, 'run') as run:
            ios.open_terminal('signin', 'GB')
            ios.open_terminal('authorize', 'US')
        signin = (self.folder / 'ios/signin.command').read_text()
        self.assertIn('download ipa signin', signin)
        self.assertNotIn('--password', signin)
        self.assertIn('macho export-auth', (self.folder / 'ios/authorize.command').read_text())
        self.assertEqual(run.call_args_list[0].args[0][:3], ['/usr/bin/open', '-a', 'Terminal'])


class AuthorizeTests(IOSServiceTests.__base__):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        for target, name, value in ((ios, 'DATA', self.folder),
                                    (ios.acquire, 'AUTHORIZATION', self.folder / 'config/ipsw/fairplay/authorization.fpauth')):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(ios.acquire, 'find_ipsw', return_value=Path('/opt/homebrew/bin/ipsw'))
        patcher.start()
        self.addCleanup(patcher.stop)

    def osascript(self, *, returncode=0, stderr='', snapshot=b'AUTH', helper_error=''):
        def run(command, **options):
            script = command[-2]
            self.assertIn('with administrator privileges', ' '.join(command))
            self.assertIn('_export-auth-helper', script)
            snapshot_path = script.split('/bin/cat > ')[1].split(';')[0].strip("'")
            errors_path = script.split('2>')[1].split(' |')[0].strip("'")
            if snapshot is not None:
                Path(snapshot_path).write_bytes(snapshot)
            Path(errors_path).write_text(helper_error)
            return subprocess.CompletedProcess(command, returncode, '', stderr)
        return patch.object(ios.subprocess, 'run', side_effect=run)

    def test_the_authorization_is_saved_privately(self):
        with self.osascript():
            ios.authorize()
        saved = ios.acquire.AUTHORIZATION
        self.assertEqual(saved.read_bytes(), b'AUTH')
        self.assertEqual(oct(saved.stat().st_mode & 0o777), '0o600')
        self.assertEqual(oct(saved.parent.stat().st_mode & 0o777), '0o700')
        self.assertEqual([path.name for path in (self.folder / 'ios').iterdir()], [])

    def test_a_mac_without_app_store_authorization_is_told_what_to_do(self):
        with self.osascript(returncode=1, snapshot=b'', helper_error='   ⨯ offline operation could not read or write its files\n'):
            with self.assertRaises(ios.StepError) as raised:
                ios.authorize()
        self.assertEqual(raised.exception.reason, 'app-store')
        self.assertFalse(ios.acquire.AUTHORIZATION.exists())

    def test_cancelling_the_administrator_dialog_is_not_an_error_report(self):
        with self.osascript(returncode=1, stderr='execution error: User canceled. (-128)', snapshot=None):
            with self.assertRaises(ios.StepError) as raised:
                ios.authorize()
        self.assertEqual(raised.exception.reason, 'cancelled')

    def test_helper_output_that_could_be_authorization_material_is_never_shown(self):
        path = self.folder / 'errors'
        path.write_text('goroutine 1 [running]:\n' + 'QUJDRA' * 20 + '\n')
        self.assertEqual(ios._helper_error(path), 'goroutine 1 [running]:')
        path.write_text('QUJDRA' * 20 + '\n')
        self.assertEqual(ios._helper_error(path), '')


FAKE_SIGNIN = textwrap.dedent('''\
    #!/bin/sh
    echo "Anything typed before this prompt was discarded; type it now."
    printf 'Apple ID: '; read account
    printf 'Password (hidden): '; stty -echo; read password; stty echo; echo
    [ "$password" = "right" ] || { printf 'Password (hidden): '; read again; echo "Apple did not accept the Apple ID or password"; exit 1; }
    printf 'Verification code (hidden): '; stty -echo; read code; stty echo; echo
    [ "$code" = "123456" ] || exit 2
    echo "Signed in as $account"
    ''')


class SignInTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        script = self.folder / 'ipsw'
        script.write_text(FAKE_SIGNIN)
        script.chmod(0o755)
        for name, value in (('find_ipsw', script),):
            patcher = patch.object(ios.acquire, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def answers(self, *values):
        queue = list(values)
        return lambda: queue.pop(0) if queue else None

    def test_prompts_are_answered_and_nothing_secret_is_printed(self):
        with patch.object(ios, 'signed_in', return_value=True), patch('builtins.print') as shown:
            ios.signin(self.answers({'account': 'player@example.com', 'password': 'right'}, {'code': '123456'}))
        printed = '\n'.join(str(call.args[0]) for call in shown.call_args_list)
        self.assertIn('"need": "code"', printed)
        self.assertIn('Signed in as <apple-account>', printed)
        for secret in ('player@example.com', 'right', '123456'):
            self.assertNotIn(secret, printed.replace('"need": "code"', ''))

    def test_a_refused_password_stops_with_its_own_reason(self):
        with patch.object(ios, 'signed_in', return_value=False), patch('builtins.print'):
            with self.assertRaises(ios.StepError) as raised:
                ios.signin(self.answers({'account': 'player@example.com', 'password': 'wrong'}))
        self.assertEqual(raised.exception.reason, 'credentials')

    def test_nothing_runs_without_an_account_and_password(self):
        with self.assertRaises(ios.StepError) as raised:
            ios.signin(self.answers({'account': 'player@example.com'}))
        self.assertEqual(raised.exception.reason, 'missing')


if __name__ == '__main__':
    unittest.main()
