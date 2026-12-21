"""Initialize changed runners before restoring user paths and display settings."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_engine as engine


class EngineTests(unittest.TestCase):
    def test_transition_flushes_old_server_updates_prefix_and_reuses_same_core(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            core = root / 'runtime/lib/wine/x86_64-unix/ntdll.so'
            core.parent.mkdir(parents=True); core.write_bytes(b'gamehub')
            wine, prefix = root / 'runtime/bin/wine', root / 'prefix'
            with patch.object(engine.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
                self.assertTrue(engine.prepare(wine, prefix, {}))
                self.assertEqual([call.args[0][1:] for call in run.call_args_list],
                                 [['-k'], ['-w'], ['wineboot', '-u'], ['-k'], ['-w']])
                run.reset_mock()
                self.assertFalse(engine.prepare(wine, prefix, {}))
                run.assert_not_called()
                core.write_bytes(b'updated runner')
                self.assertTrue(engine.prepare(wine, prefix, {}))

    def test_failed_update_does_not_mark_transition_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            core = root / 'runtime/lib/wine/x86_64-unix/ntdll.so'
            core.parent.mkdir(parents=True); core.write_bytes(b'gamehub')
            def run(command, **kwargs):
                if 'wineboot' in command:
                    raise RuntimeError('update failed')
                return SimpleNamespace(returncode=0)
            with patch.object(engine.subprocess, 'run', side_effect=run):
                with self.assertRaisesRegex(RuntimeError, 'update failed'):
                    engine.prepare(root / 'runtime/bin/wine', root / 'prefix', {})
            self.assertFalse((root / 'prefix/.blockintosh-engine.json').exists())

    def test_sync_change_stops_the_selected_server_without_rerunning_wineboot(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            core = root / 'runtime/lib/wine/x86_64-unix/ntdll.so'
            core.parent.mkdir(parents=True); core.write_bytes(b'core')
            wine, prefix = root / 'runtime/bin/wine', root / 'prefix'
            with patch.object(engine.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
                engine.prepare(wine, prefix, {'WINEMSYNC': '1'})
                run.reset_mock()
                self.assertTrue(engine.prepare(wine, prefix, {'WINEMSYNC': '0'}))
                self.assertEqual([call.args[0][1:] for call in run.call_args_list], [['-k'], ['-w']])
                run.reset_mock()
                self.assertFalse(engine.prepare(wine, prefix, {'WINEMSYNC': '0'}))
                run.assert_not_called()
                self.assertTrue(engine.prepare(wine, prefix, {'WINEMSYNC': '1'}))
                self.assertEqual([call.args[0][1:] for call in run.call_args_list], [['-k'], ['-w']])
                run.reset_mock()
                self.assertFalse(engine.prepare(wine, prefix, {'WINEMSYNC': '1'}))
                run.assert_not_called()


class SelfHealTests(unittest.TestCase):
    """A prefix a stopped or failed setup left unable to start Windows is rebuilt around the player's worlds."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        scope = patch.object(engine.profiles, 'DATA', self.root / 'data')
        scope.start(); self.addCleanup(scope.stop)
        runtime = self.root / 'runtime'
        self.wine = runtime / 'bin/wine'
        self.wine.parent.mkdir(parents=True)
        self.wine.touch(); (runtime / 'bin/wineserver').touch()
        core = runtime / 'lib/wine/x86_64-unix/ntdll.so'
        core.parent.mkdir(parents=True); core.write_bytes(b'core')
        windows = runtime / 'lib/wine/x86_64-windows'
        windows.mkdir(parents=True)
        for name in engine.CORE_LIBRARIES:
            (windows / name).write_bytes(b'MZ')
        self.profile = engine.profiles.create_profile('Survival')
        self.prefix = Path(self.profile['prefixes']['mcsoda-x64'])
        self.world = (self.prefix / 'drive_c/users/player/AppData/Roaming/Minecraft Bedrock/Users/1/games'
                      / 'com.mojang/minecraftWorlds/Home')
        self.world.mkdir(parents=True)
        (self.world / 'level.dat').write_bytes(b'world')
        (self.prefix / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        system = self.prefix / 'drive_c/windows/system32'
        system.mkdir(parents=True)
        for name in engine.CORE_LIBRARIES:
            (system / name).write_bytes(b'MZ\x90\x00')
        (self.prefix / 'dosdevices').mkdir()
        (self.prefix / 'dosdevices/c:').symlink_to('../drive_c')
        scope = patch.object(engine.launcher_setup.diagnostics, 'record')
        scope.start(); self.addCleanup(scope.stop)
        import launcher_profile_lifecycle as lifecycle
        scope = patch.object(lifecycle, 'repair_backup', return_value=self.root / 'backup.bomprofile')
        self.backup = scope.start(); self.addCleanup(scope.stop)

    def prepared(self):
        engine.profiles.atomic_json(self.prefix / engine.MARKER, {'coreSHA256': engine.core_digest(self.wine),
                                                                  'synchronization': 'server'})

    def wineboots(self, run):
        return [call for call in run.call_args_list if 'wineboot' in call.args[0]]

    def test_a_complete_prefix_has_no_problem_and_needs_no_setup(self):
        self.prepared()
        self.assertIsNone(engine.prefix_problem(self.prefix))
        self.assertFalse(engine.needs_setup(self.wine, self.prefix))
        (self.wine.parent.parent / 'lib/wine/x86_64-unix/ntdll.so').write_bytes(b'updated runtime')
        self.assertTrue(engine.needs_setup(self.wine, self.prefix))
        (self.prefix / engine.MARKER).unlink()
        self.assertFalse(engine.needs_setup(self.wine, self.prefix))   # older prefixes: the launch updates them

    def test_damage_wine_does_not_repair_itself_is_found(self):
        kernel32 = self.prefix / 'drive_c/windows/system32/kernel32.dll'
        kernel32.write_bytes(b'')
        self.assertEqual(engine.prefix_problem(self.prefix), 'kernel32.dll is damaged')
        kernel32.unlink()
        self.assertIsNone(engine.prefix_problem(self.prefix))            # missing: Wine loads its own
        drive = self.prefix / 'dosdevices/c:'
        drive.unlink(); drive.symlink_to('../elsewhere')
        self.assertEqual(engine.prefix_problem(self.prefix), 'drive C: does not lead to drive_c')
        drive.unlink(); drive.symlink_to('../drive_c')
        (self.prefix / engine.PENDING).touch()
        self.assertEqual(engine.prefix_problem(self.prefix), 'an earlier Windows setup did not finish')
        self.assertTrue(engine.needs_setup(self.wine, self.prefix))

    def test_an_unfinished_setup_is_rebuilt_keeping_worlds_without_signing_out(self):
        self.prepared()
        (self.prefix / engine.PENDING).touch()
        legacy = self.prefix / '.blockintosh-enhancements/build/levilamina/receipt.json'
        legacy.parent.mkdir(parents=True); legacy.write_text('{}')
        output = io.StringIO()
        with patch.object(engine.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                contextlib.redirect_stdout(output):
            self.assertTrue(engine.prepare(self.wine, self.prefix, {}))
        self.assertEqual((self.world / 'level.dat').read_bytes(), b'world')
        self.assertFalse((self.prefix / 'system.reg').exists())              # the Windows files went
        self.assertFalse((self.prefix / engine.PENDING).exists())
        self.assertTrue((self.prefix / engine.MARKER).is_file())
        self.backup.assert_called_once_with(self.profile['id'])
        self.assertEqual(len(self.wineboots(run)), 1)
        self.assertEqual(self.wineboots(run)[0].kwargs['timeout'], engine.FIRST_BOOT_TIMEOUT)
        self.assertIn({'type': 'self-heal', 'what': 'wine-prefix-rebuilt'},
                      [json.loads(line) for line in output.getvalue().splitlines() if line.startswith('{')])
        self.assertFalse(list(self.prefix.parent.glob('.reset-*')))
        self.assertEqual((self.prefix.parent.parent / 'enhancements/build/levilamina/receipt.json').read_text(), '{}')

    def test_exit_53_with_a_complete_runtime_rebuilds_once(self):
        def run(command, **kwargs):
            if 'wineboot' in command and not any('wineboot' in c.args[0] for c in calls.call_args_list[:-1]):
                raise subprocess.CalledProcessError(53, command)
            return SimpleNamespace(returncode=0)
        with patch.object(engine.subprocess, 'run', side_effect=run) as calls, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(engine.prepare(self.wine, self.prefix, {}))
        self.assertEqual(len(self.wineboots(calls)), 2)
        self.assertEqual(self.wineboots(calls)[0].kwargs['timeout'], engine.UPDATE_TIMEOUT)
        self.assertEqual((self.world / 'level.dat').read_bytes(), b'world')
        self.assertIn('wine-prefix-rebuilt', output.getvalue())
        self.assertFalse((self.prefix / engine.PENDING).exists())

    def test_a_second_failure_after_the_rebuild_is_reported_not_retried(self):
        with patch.object(engine.subprocess, 'run', side_effect=lambda command, **kwargs:
                          (_ for _ in ()).throw(subprocess.CalledProcessError(53, command)) if 'wineboot' in command
                          else SimpleNamespace(returncode=0)) as run, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(subprocess.CalledProcessError):
                engine.prepare(self.wine, self.prefix, {})
        self.assertEqual(len(self.wineboots(run)), 2)
        self.assertTrue((self.prefix / engine.PENDING).exists())          # the next launch tries again
        self.assertFalse((self.prefix / engine.MARKER).exists())
        self.assertEqual((self.world / 'level.dat').read_bytes(), b'world')

    def test_exit_53_from_an_incomplete_runtime_keeps_the_prefix(self):
        (self.wine.parent.parent / 'lib/wine/x86_64-windows/kernel32.dll').unlink()
        def run(command, **kwargs):
            if 'wineboot' in command:
                raise subprocess.CalledProcessError(53, command)
            return SimpleNamespace(returncode=0)
        with patch.object(engine.subprocess, 'run', side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(subprocess.CalledProcessError):
                engine.prepare(self.wine, self.prefix, {})
        self.assertTrue((self.prefix / 'system.reg').is_file())
        self.backup.assert_not_called()

    def test_other_failures_are_not_rebuilds(self):
        def run(command, **kwargs):
            if 'wineboot' in command:
                raise subprocess.CalledProcessError(1, command)
            return SimpleNamespace(returncode=0)
        with patch.object(engine.subprocess, 'run', side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(subprocess.CalledProcessError):
                engine.prepare(self.wine, self.prefix, {})
        self.assertTrue((self.prefix / 'system.reg').is_file())

    def test_a_development_prefix_is_never_removed(self):
        prefix = self.root / 'development-prefix'
        prefix.mkdir()
        (prefix / 'system.reg').write_text('registry')
        (prefix / engine.PENDING).touch()
        with patch.object(engine.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(engine.prepare(self.wine, prefix, {}))
        self.assertTrue((prefix / 'system.reg').is_file())
        self.assertEqual(len(self.wineboots(run)), 1)
        self.assertFalse(engine.clear(self.wine, prefix, {}))

    def test_a_new_prefix_gets_longer_to_set_up(self):
        prefix = self.prefix.parent / 'metalsharp-fex'
        with patch.object(engine.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            engine.prepare(self.wine, prefix, {})
        self.assertEqual(self.wineboots(run)[0].kwargs['timeout'], engine.FIRST_BOOT_TIMEOUT)
