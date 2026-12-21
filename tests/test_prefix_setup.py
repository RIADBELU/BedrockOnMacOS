"""Regression checks for persisted setup and safe DLL replacement."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from prefix_setup import (configure_registry, install_dll, install_gameinput,
                          registry_matches, ensure_gameinput_registration)


class PrefixSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.prefix = Path(self.temporary.name)
        self.registry = self.prefix / 'system.reg'
        self.entries = {
            r'Software\Microsoft\Windows NT\CurrentVersion\OEM': {'ConsoleMode': 8},
            r'Software\Microsoft\WindowsRuntime\ActivatableClassId\Example': {
                'DllPath': r'C:\windows\system32\example.dll', 'ThreadingModel': 'Both'},
            r'Software\Microsoft\Wow64\amd64': {'': 'libarm64ecfex.dll'},
        }
        self.fixture = r'''WINE REGISTRY Version 2

[Software\\Microsoft\\Windows NT\\CurrentVersion\\OEM] 123
#time=abcd
"ConsoleMode"=dword:00000008

[Software\\Microsoft\\WindowsRuntime\\ActivatableClassId\\Example] 456
"DllPath"="C:\\windows\\system32\\example.dll"
"ThreadingModel"="Both"
"Unrelated"="preserve me"

[Software\\Microsoft\\Wow64\\amd64] 789
@="libarm64ecfex.dll"
'''
        self.registry.write_text(self.fixture)

    def test_complete_setup_never_starts_wine(self):
        with patch('prefix_setup.subprocess.run') as run:
            self.assertFalse(configure_registry('wine', self.prefix, {}, self.entries))
            run.assert_not_called()
        self.assertFalse((self.prefix / '.bedrock-setup.reg').exists())

    def test_missing_or_changed_values_require_setup(self):
        for old, new in [('00000008', '00000000'), ('example.dll', 'stock.dll'),
                         ('"ThreadingModel"="Both"', ''), ('libarm64ecfex.dll', 'other.dll')]:
            with self.subTest(value=old):
                self.registry.write_text(self.fixture.replace(old, new))
                self.assertFalse(registry_matches(self.registry, self.entries))
        self.assertFalse(registry_matches(self.prefix / 'absent.reg', self.entries))
        self.assertFalse(registry_matches(self.registry, {r'Software\Missing': {'Mode': 8}}))

    def test_stalled_import_stops_before_game_launch(self):
        self.registry.write_text('WINE REGISTRY Version 2\n')
        with patch('prefix_setup.subprocess.run', side_effect=subprocess.TimeoutExpired('wine', 60)) as run:
            with self.assertRaisesRegex(SystemExit, 'timed out before the game'):
                configure_registry('wine', self.prefix, {}, self.entries)
            self.assertEqual(run.call_args.kwargs['timeout'], 60)
        exported = (self.prefix / '.bedrock-setup.reg').read_text(encoding='utf-16')
        self.assertIn('[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Wow64\\amd64]', exported)
        self.assertIn('@="libarm64ecfex.dll"', exported)
        self.assertIn('"DllPath"="C:\\\\windows\\\\system32\\\\example.dll"', exported)

    def test_current_control_set_matches_active_persisted_service_key(self):
        entries = {r'System\CurrentControlSet\Services\GameInputRedistService': {'Start': 3}}
        self.registry.write_text('[System\\\\Select]\n"Current"=dword:00000002\n\n[System\\\\ControlSet002\\\\Services\\\\GameInputRedistService]\n"Start"=dword:00000003\n')
        self.assertTrue(registry_matches(self.registry, entries))
        self.registry.write_text(self.registry.read_text().replace('00000002', '00000001'))
        self.assertFalse(registry_matches(self.registry, entries))

    def test_reused_gameinput_requires_both_registry_views_and_native_service(self):
        payload = self.prefix / 'drive_c/Program Files/Microsoft GameInput/x64'
        payload.mkdir(parents=True)
        for name in ('GameInputRedist.dll', 'GameInputRedistService.exe'):
            (payload / name).write_bytes(b'installed native runtime')
        with patch('prefix_setup.configure_registry', return_value=True) as configure:
            self.assertTrue(ensure_gameinput_registration('wine', self.prefix, {}))
        entries = configure.call_args.args[-1]
        for key in (r'Software\Microsoft\GameInput', r'Software\Wow6432Node\Microsoft\GameInput'):
            self.assertEqual(entries[key]['RedistDir'], r'C:\Program Files\Microsoft GameInput\x64')
        service = entries[r'System\CurrentControlSet\Services\GameInputRedistService']
        self.assertEqual(service['Start'], 3)
        self.assertTrue(service['ImagePath'].endswith('GameInputRedistService.exe'))
        self.assertEqual((payload / 'GameInputRedist.dll').read_bytes(), b'installed native runtime')
        (payload / 'GameInputRedistService.exe').unlink()
        with patch('prefix_setup.configure_registry') as configure:
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                ensure_gameinput_registration('wine', self.prefix, {})
            configure.assert_not_called()

    def test_changed_dll_replaced_but_identical_file_retained(self):
        source, target = self.prefix / 'source.dll', self.prefix / 'target.dll'
        source.write_bytes(b'new DLL')
        target.write_bytes(b'old DLL')  # Same size: content must be checked.
        self.assertTrue(install_dll(source, target))
        inode = target.stat().st_ino
        self.assertFalse(install_dll(source, target))
        self.assertEqual(target.stat().st_ino, inode)
        self.assertEqual(target.read_bytes(), b'new DLL')

    def test_symlink_replaced_without_editing_installed_engine(self):
        source, engine, target = [self.prefix / name for name in ('source.dll', 'engine.dll', 'target.dll')]
        source.write_bytes(b'new DLL')
        engine.write_bytes(b'new DLL')
        target.symlink_to(engine)
        self.assertTrue(install_dll(source, target))
        self.assertFalse(target.is_symlink())
        self.assertEqual(engine.read_bytes(), b'new DLL')
        self.assertEqual(target.read_bytes(), b'new DLL')


class GameInputSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.prefix = self.root / 'Player profile'
        self.installer = self.root / 'Licensed game é/Installers/GameInputRedist.msi'
        self.installer.parent.mkdir(parents=True)
        self.installer.write_bytes(b'installer fixture')
        self.env = {'WINEPREFIX': str(self.prefix), 'WINEDEBUG': '-all,+bomruntime'}
        self.destination = self.prefix / 'drive_c/Program Files/Microsoft GameInput'
        self.files = {Path('x64/GameInputRedist.dll'): b'licensed DLL',
                      Path('x86/GameInputRedist.dll'): b'licensed x86 DLL',
                      Path('x64/GameInputRedistService.exe'): b'licensed service'}

    def extract(self, installer, staging):
        self.assertEqual(installer, self.installer)
        for path, data in self.files.items():
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return list(self.files)

    def test_manual_workaround_is_reused_without_extraction_or_wine(self):
        redist = self.destination / 'x64/GameInputRedist.dll'
        redist.parent.mkdir(parents=True)
        redist.write_bytes(b'working manual copy')
        (redist.parent / 'GameInputRedistService.exe').write_bytes(b'installed native service')
        self.installer.unlink()
        with patch('launcher_gameinput.extract_payload') as extract, patch('prefix_setup.subprocess.run') as run:
            self.assertEqual(install_gameinput('wine', self.prefix, self.installer, self.env), redist)
            extract.assert_not_called()
            run.assert_not_called()
        self.assertEqual(redist.read_bytes(), b'working manual copy')

    def test_fresh_setup_copies_tree_and_registers_service_without_msiexec(self):
        with patch('launcher_gameinput.extract_payload', side_effect=self.extract), patch('prefix_setup.subprocess.run') as run:
            install_gameinput('wine', self.prefix, self.installer, self.env)
        self.assertNotIn('msiexec', run.call_args.args[0])
        self.assertEqual(run.call_args.args[0][-1], '/serviceconfig')
        self.assertIn('C:', run.call_args.args[0][1])
        self.assertNotIn('%SystemDrive%', run.call_args.args[0][1])
        for path, data in self.files.items():
            self.assertEqual((self.destination / path).read_bytes(), data)
        self.assertEqual(list(self.prefix.glob('.gameinput-*')), [])

    def test_repair_restores_corrupt_missing_and_symlinked_runtime_without_touching_world(self):
        redist = self.destination / 'x64/GameInputRedist.dll'
        redist.parent.mkdir(parents=True)
        redist.write_bytes(b'corrupt DLL')
        outside = self.root / 'external.dll'
        outside.write_bytes(b'external file stays intact')
        (self.destination / 'x86').mkdir()
        (self.destination / 'x86/GameInputRedist.dll').symlink_to(outside)
        world = self.prefix / 'drive_c/users/player/world/level.dat'
        world.parent.mkdir(parents=True)
        world.write_bytes(b'world data')
        with patch('launcher_gameinput.extract_payload', side_effect=self.extract), patch('prefix_setup.subprocess.run'):
            install_gameinput('wine', self.prefix, self.installer, self.env, repair=True)
        for path, data in self.files.items():
            self.assertEqual((self.destination / path).read_bytes(), data)
            self.assertFalse((self.destination / path).is_symlink())
        self.assertEqual(world.read_bytes(), b'world data')
        self.assertEqual(outside.read_bytes(), b'external file stays intact')

    def test_invalid_payload_does_not_modify_existing_runtime(self):
        redist = self.destination / 'x64/GameInputRedist.dll'
        redist.parent.mkdir(parents=True)
        redist.write_bytes(b'working manual copy')
        with patch('launcher_gameinput.extract_payload', side_effect=RuntimeError('invalid cabinet')), patch('prefix_setup.subprocess.run') as run:
            with self.assertRaisesRegex(RuntimeError, 'invalid cabinet'):
                install_gameinput('wine', self.prefix, self.installer, self.env, repair=True)
            run.assert_not_called()
        self.assertEqual(redist.read_bytes(), b'working manual copy')

    def test_missing_licensed_installer_never_starts_wine(self):
        self.installer.unlink()
        with patch('prefix_setup.subprocess.run') as run:
            with self.assertRaisesRegex(SystemExit, 'licensed game has no bundled GameInput'):
                install_gameinput('wine', self.prefix, self.installer, self.env, repair=True)
            run.assert_not_called()

    def test_service_registration_failure_reports_restored_files(self):
        with patch('launcher_gameinput.extract_payload', side_effect=self.extract), patch('prefix_setup.subprocess.run', side_effect=[None, subprocess.CalledProcessError(1, ['wine'])]):
            with self.assertRaisesRegex(SystemExit, 'files were restored, but service registration failed'):
                install_gameinput('wine', self.prefix, self.installer, self.env, repair=True)
        self.assertEqual((self.destination / 'x64/GameInputRedist.dll').read_bytes(), b'licensed DLL')


if __name__ == '__main__':
    unittest.main()
