"""Setup errors must retain Wine output and identify the failed operation."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_diagnostics as diagnostics
from launcher_process import run_streamed
import launcher_setup as setup


class SetupTests(unittest.TestCase):
    def test_setup_output_and_failure_survive_in_persistent_log(self):
        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()) as output:
            env = diagnostics.new_launch(dict(os.environ), profile='test', engine='mcsoda-x64',
                                         backend='d3dmetal', data=temporary, operation='setup')
            scripts = str(Path(setup.__file__).parent)
            code = ('import sys; sys.path.insert(0, sys.argv[1]); import launcher_setup; '
                    'launcher_setup.run([sys.executable, "-c", '
                    '"import sys; print(\'loader failure\', file=sys.stderr); sys.exit(7)"], '
                    'env=__import__("os").environ, stage="Wine initialization", timeout=10)')
            self.assertNotEqual(run_streamed([sys.executable, '-c', code, scripts], env=env), 0)
            contents = Path(env['BOM_LAUNCH_LOG']).read_text()
            self.assertIn('loader failure', contents)
            self.assertIn('Runtime setup failed during Wine initialization', contents)
            events = [json.loads(line) for line in Path(env['BOM_LAUNCH_EVENTS']).read_text().splitlines()]
            self.assertEqual(events[-1]['returncode'], 7)
            self.assertEqual(events[-1]['stage'], 'Wine initialization')
            self.assertIn('loader failure', output.getvalue())

    def test_a_failure_with_an_incomplete_runtime_says_which_file_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / 'wine'
            (runtime / 'bin').mkdir(parents=True)
            wine = runtime / 'bin/wine'
            wine.touch()
            self.assertEqual(setup.missing_runtime_files(wine), [])       # a layout it does not know
            libraries = runtime / 'lib/wine/x86_64-windows'
            libraries.mkdir(parents=True)
            for name in setup.CORE_LIBRARIES:
                (libraries / name).touch()
            self.assertEqual(setup.missing_runtime_files(wine), [])
            (libraries / 'kernel32.dll').unlink()
            self.assertEqual(setup.missing_runtime_files(wine), [str(libraries.resolve() / 'kernel32.dll')])
            for complete in (False, True):
                if complete:
                    (libraries / 'kernel32.dll').touch()
                with patch.object(setup.subprocess, 'run', side_effect=subprocess.CalledProcessError(53, ['wine'])), \
                        contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(subprocess.CalledProcessError):
                        setup.run([str(wine), 'wineboot', '-u'], env={}, stage='wineboot', timeout=90)
                self.assertEqual('runtime is incomplete' in output.getvalue(), not complete)
                self.assertEqual('kernel32.dll is missing' in output.getvalue(), not complete)

    def test_setup_uses_error_channels_without_changing_game_environment(self):
        env = {'WINEDEBUG': '-all,+seh', 'PRIVATE_TOKEN': 'do-not-record'}
        with patch.object(setup.subprocess, 'run', return_value=subprocess.CompletedProcess(['wine'], 0)) as run, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            setup.run(['wine', 'wineboot', '-u'], env=env, stage='wineboot', timeout=90)
        self.assertEqual(env['WINEDEBUG'], '-all,+seh')
        self.assertEqual(run.call_args.kwargs['env']['WINEDEBUG'], '-all,err+all,warn+seh')
        self.assertIsNone(run.call_args.kwargs['stdout'])
        self.assertNotIn('stderr', run.call_args.kwargs)
        self.assertNotIn('do-not-record', output.getvalue())

    def test_captured_command_output_is_shown_on_timeout_and_signal_failure(self):
        for error in (subprocess.TimeoutExpired(['wine'], 30), subprocess.CalledProcessError(-11, ['wine'])):
            with self.subTest(error=error), tempfile.TemporaryFile(mode='w+t') as captured, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                captured.write('whoami diagnostic\n')
                with patch.object(setup.subprocess, 'run', side_effect=error):
                    with self.assertRaises(type(error)):
                        setup.run(['wine', 'whoami.exe'], env={}, stage='user identification',
                                  timeout=30, stdout=captured)
                self.assertIn('whoami diagnostic', output.getvalue())
                self.assertIn('user identification', output.getvalue())
                if isinstance(error, subprocess.CalledProcessError):
                    self.assertIn('SIGSEGV', output.getvalue())

    def test_a_timeout_stops_the_prefix_wine_session_so_the_next_launch_starts_clean(self):
        with tempfile.TemporaryDirectory() as temporary:
            wine = Path(temporary) / 'bin/wine'
            wine.parent.mkdir()
            wine.touch(); (wine.parent / 'wineserver').touch()
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                if 'wineboot' in command:
                    raise subprocess.TimeoutExpired(command, 90)
                return subprocess.CompletedProcess(command, 0)
            with patch.object(setup.subprocess, 'run', side_effect=run), \
                    patch.object(setup.diagnostics, 'record'), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(subprocess.TimeoutExpired):
                    setup.run([str(wine), 'wineboot', '-u'], env={'WINEPREFIX': '/prefix'}, stage='wineboot', timeout=90)
            self.assertEqual(calls[-1], [str(wine.parent / 'wineserver'), '-k'])

