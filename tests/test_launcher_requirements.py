import errno
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_requirements as requirements


class RequirementsTests(unittest.TestCase):
    def setUp(self):
        for name, result in [('system', 'Darwin'), ('machine', 'arm64')]:
            scope = patch.object(requirements.platform, name, return_value=result)
            scope.start(); self.addCleanup(scope.stop)

    def test_gameplay_rejects_older_macos_before_starting_runtime(self):
        for version in ('14.7.8', '15.6', '26.3', ''):
            with self.subTest(version=version), patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                with self.assertRaisesRegex(RuntimeError, 'gameplay requires macOS 27.0'):
                    requirements.require_game_macos()

    def test_gameplay_accepts_minimum_and_newer_macos(self):
        for version in ('27.0', '27.0.0', '27.2', '28.0'):
            with self.subTest(version=version), patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                requirements.require_game_macos()

    def test_gptk3_uses_its_own_minimum_while_gptk4_stays_gated(self):
        for version in ('15.4', '15.7.8', '26.3'):
            with self.subTest(version=version), patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                requirements.require_game_macos('d3dmetal-gptk3')
                with self.assertRaisesRegex(RuntimeError, 'gameplay requires macOS 27.0'):
                    requirements.require_game_macos('d3dmetal')
        for version in ('14.7', '15.0', '15.3'):
            with patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                with self.assertRaisesRegex(RuntimeError, 'macOS 15.4'):
                    requirements.require_game_macos('d3dmetal-gptk3')

    def test_the_fex_runtime_starts_at_macos_27(self):
        import launcher_metalsharp
        for backend in ('fex-vkd3d', 'fex-mullion'):
            for version, plays in (('15.7.8', False), ('26.5', False), ('', False), ('27.0', True), ('28.1', True)):
                with self.subTest(backend=backend, version=version), patch.object(launcher_metalsharp, 'require_supported') as runtime, \
                        patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                    self.assertEqual(requirements.game_macos_supported(backend), plays)
                    if plays:
                        requirements.require_game_macos(backend)
                        runtime.assert_called_once()
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'FEX runtime requires macOS 27.0 or later. Select Rosetta'):
                            requirements.require_game_macos(backend)
                        runtime.assert_not_called()

    def test_missing_rosetta_has_install_instructions_without_installing_it(self):
        with patch.object(requirements.subprocess, 'run', return_value=SimpleNamespace(returncode=1)) as run:
            with self.assertRaisesRegex(RuntimeError, 'softwareupdate --install-rosetta'):
                requirements.require_rosetta()
        self.assertEqual(run.call_args.args[0], ['/usr/bin/arch', '-x86_64', '/usr/bin/true'])

    def test_dxmt_uses_wine_minimum_instead_of_gptk4_minimum(self):
        for version in ('15.0', '15.4', '15.7.8', '26.3'):
            with self.subTest(version=version), patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                requirements.require_game_macos('dxmt')
        for version in ('14.7.8', '14.3', ''):
            with self.subTest(version=version), patch.object(requirements.platform, 'mac_ver', return_value=(version, (), '')):
                with self.assertRaisesRegex(RuntimeError, 'macOS 15.0.*Mullion'):
                    requirements.require_game_macos('dxmt')

    def test_rosetta_execution_probe_succeeds(self):
        with patch.object(requirements.subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
            requirements.require_rosetta()

    def test_bad_cpu_error_and_timeout_are_actionable(self):
        for error, message in [(OSError(86, 'Bad CPU type'), 'Rosetta 2 is required'),
                               (subprocess.TimeoutExpired('arch', 10), 'check timed out')]:
            with patch.object(requirements.subprocess, 'run', side_effect=error):
                with self.assertRaisesRegex(RuntimeError, message):
                    requirements.require_rosetta()
        self.assertIn('Rosetta 2', requirements.runtime_os_error(OSError(86, 'Bad CPU type')))
        self.assertIn('Permission denied', requirements.runtime_os_error(OSError(errno.EACCES, 'Permission denied')))

    def test_intel_or_translated_python_does_not_require_another_probe(self):
        with patch.object(requirements.platform, 'machine', return_value='x86_64'), \
                patch.object(requirements.subprocess, 'run') as run:
            requirements.require_rosetta()
        run.assert_not_called()


class LoadableRuntimeTests(unittest.TestCase):
    """A runner that imports a symbol this macOS lacks must say so plainly."""

    JACK = ("wine: could not load ntdll.so: dlopen(/Applications/Blockintosh-Beta 2.app/Contents/"
            "Resources/backend/runtime/wine/bin/../lib/wine/x86_64-unix/ntdll.so, 0x0002): "
            "Symbol not found: _pipe2\n"
            "  Referenced from: <36514E63> .../ntdll.so\n"
            "  Expected in: <1412F0E1> /usr/lib/libSystem.B.dylib\n")

    def test_missing_symbol_reports_macos_not_the_renderer_path(self):
        result = SimpleNamespace(returncode=1, stdout='', stderr=self.JACK)
        with patch.object(requirements.subprocess, 'run', return_value=result):
            with self.assertRaises(RuntimeError) as caught:
                requirements.require_loadable_runtime('/wine')
        message = str(caught.exception)
        assert '_pipe2' in message
        assert 'newer macOS' in message
        assert 'gptk' not in message.lower()

    def test_working_runner_passes(self):
        result = SimpleNamespace(returncode=0, stdout='wine-11.0\n', stderr='')
        with patch.object(requirements.subprocess, 'run', return_value=result):
            requirements.require_loadable_runtime('/wine')

    def test_other_failure_still_surfaces_its_first_line(self):
        result = SimpleNamespace(returncode=1, stdout='', stderr='wine: something else broke\n')
        with patch.object(requirements.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(RuntimeError, 'something else broke'):
                requirements.require_loadable_runtime('/wine')
