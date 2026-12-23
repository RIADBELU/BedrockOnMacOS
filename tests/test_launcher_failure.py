"""A failed operation is described by its cause and the one thing to do about it, not by an exit code."""
import contextlib
import errno
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_failure as failure
from launcher_requirements import ROSETTA_MESSAGE, TRANSLOCATED_MESSAGE
import launcher_auth


# The output of the launch in GitHub issue #28: a prefix Windows could not start in
EXIT_53 = '''Runtime: /Applications/Blockintosh.app/Contents/Resources/backend/runtime/wine/bin/wine | Graphics: d3dmetal-gptk3
Runtime setup: Wine prefix initialization (wineboot -u) (timeout: 90 seconds)…
BOM_DIAGNOSTIC {"type": "setup-stage", "stage": "Wine prefix initialization (wineboot -u)"}
wine: could not load kernel32.dll, status c0000135
BOM_DIAGNOSTIC {"type": "process-exit", "stage": "Wine prefix initialization (wineboot -u)", "returncode": 53}
Runtime setup failed during Wine prefix initialization (wineboot -u) (raw return code 53, exit status 53).
Child command failed (raw return code 53, exit status 53): /Applications/Blockintosh.app/Contents/Resources/backend/runtime/wine/bin/wine'''.splitlines()


class ClassifyTests(unittest.TestCase):
    def test_issue_28_is_a_windows_environment_to_repair(self):
        result = failure.classify(subprocess.CalledProcessError(53, ['launch-experiment.py']), EXIT_53)
        self.assertEqual(result['class'], 'windows-environment')
        self.assertEqual(result['action'], failure.REPAIR_WINDOWS)
        self.assertNotIn('53', result['message'])
        self.assertIn('worlds', result['message'])
        self.assertTrue(result['detail'].startswith('Runtime setup failed during'))

    def test_an_incomplete_runtime_is_not_a_repair(self):
        lines = EXIT_53 + ['Blockintosh\'s Wine runtime is incomplete: /x/kernel32.dll is missing. Download again.']
        result = failure.classify(subprocess.CalledProcessError(53, ['launch']), lines)
        self.assertEqual((result['class'], result['action']), ('runtime-incomplete', None))

    def test_a_rebuild_that_fixed_the_prefix_leaves_its_earlier_failure_behind(self):
        lines = EXIT_53 + [json.dumps({'type': 'self-heal', 'what': 'wine-prefix-rebuilt'}), 'Starting licensed Minecraft.']
        result = failure.classify(subprocess.CalledProcessError(-11, ['launch']), lines)
        self.assertEqual((result['class'], result['action']), ('crash', failure.RUNTIME_SETTINGS))

    def test_crashes_by_signal_and_shell_status(self):
        for code in (-6, -11, 134, 137, 139):
            with self.subTest(code=code):
                self.assertEqual(failure.classify(subprocess.CalledProcessError(code, ['launch']),
                                                  ['Starting licensed Minecraft.'])['class'], 'crash')

    def test_timeouts(self):
        lines = ['Runtime setup timed out during Registry import (HKEY_LOCAL_MACHINE).']
        self.assertEqual(failure.classify(subprocess.CalledProcessError(1, ['launch']), lines)['class'], 'setup-timeout')
        self.assertEqual(failure.classify(subprocess.TimeoutExpired(['wine'], 90))['class'], 'setup-timeout')

    def test_errors_the_service_raises(self):
        cases = {
            ROSETTA_MESSAGE: ('rosetta-missing', failure.INSTALL_ROSETTA),
            TRANSLOCATED_MESSAGE: ('app-location', None),
            launcher_auth.DEVICE_GROUP_FULL: ('device-group-full', failure.MANAGE_DEVICES),
            launcher_auth.NOT_ENTITLED_DOWNLOAD: ('not-entitled', failure.STORE_SIGN_IN),
            'Another launcher operation is already running.': ('already-running', None),
            'Minecraft gameplay requires macOS 26.0 or later with the GPTK 4 renderer.': ('macos-too-old', failure.RUNTIME_SETTINGS),
            'Microsoft Store sign-in is still required for this profile.': ('store-sign-in', failure.STORE_SIGN_IN),
            'Microsoft no longer accepts this profile\'s saved Microsoft Store sign-in, so Minecraft could not get a license.':
                ('store-sign-in', failure.STORE_SIGN_IN),
            'The selected Xbox account needs sign-in. Open Accounts to prepare it.': ('xbox-sign-in', failure.XBOX_SIGN_IN),
            'Install the selected graphics runtime in Settings first.': ('graphics-missing', failure.RUNTIME_SETTINGS),
            'Minecraft has missing or incomplete game files. Reinstall this same build.': ('build-damaged', failure.REINSTALL_BUILD),
            'Something nobody has seen before.': ('unknown', None),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                result = failure.classify(RuntimeError(text))
                self.assertEqual((result['class'], result['action']), expected)
                self.assertTrue(result['message'])
        self.assertEqual(failure.classify(RuntimeError('Something nobody has seen before.'))['message'],
                         'Something nobody has seen before.')
        self.assertEqual(failure.classify(OSError(errno.ENOSPC, 'No space left on device'))['class'], 'disk-full')

    def test_runtime_preparation_after_a_download_is_classified_by_its_cause(self):
        try:
            try:
                raise subprocess.CalledProcessError(53, ['launch'])
            except subprocess.CalledProcessError as error:
                raise RuntimeError('Minecraft was downloaded, but runtime preparation failed.') from error
        except RuntimeError as error:
            self.assertEqual(failure.classify(error, EXIT_53)['class'], 'windows-environment')

    def test_an_unknown_child_failure_says_the_last_thing_it_reported(self):
        lines = ['Starting licensed Minecraft.', 'BOM_DIAGNOSTIC {"type": "x"}', 'GDK: services unavailable',
                 'Child command failed (raw return code 2, exit status 2): xodus-cli']
        result = failure.classify(subprocess.CalledProcessError(2, ['launch']), lines)
        self.assertEqual(result['class'], 'unknown')
        self.assertIn('GDK: services unavailable', result['message'])


class ReportTests(unittest.TestCase):
    def test_report_reads_the_output_it_follows(self):
        output = io.StringIO()
        tail = failure.OutputTail(output)
        with patch.object(sys, 'stdout', tail):
            for line in EXIT_53:
                print(line, flush=True)
            reported = failure.report(subprocess.CalledProcessError(53, ['launch']))
        self.assertEqual(reported['class'], 'windows-environment')
        last = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(last['type'], 'failure')
        self.assertEqual(last['action'], 'repair-windows')
        self.assertTrue(output.getvalue().startswith(EXIT_53[0]))

    def test_report_never_raises(self):
        with patch.object(failure, 'classify', side_effect=ValueError('bad')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(failure.report(RuntimeError('x')))
        self.assertEqual(output.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
