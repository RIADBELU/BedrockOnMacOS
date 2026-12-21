"""Retina preferences are per-profile and restart only the selected Wine session."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_display as display
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_accounts as accounts
import launcher_profile_lifecycle as lifecycle
from prefix_setup import configure_registry, registration_text

class DisplayTests(unittest.TestCase):
    def setUp(self):
        # These tests assume a macOS that allows every renderer (GPTK 4 needs 27); tests of other versions patch it
        # again themselves. Without this the default renderer depends on the Mac running the tests.
        mac_ver = patch('platform.mac_ver', return_value=('27.0.1', (), 'arm64'))
        mac_ver.start()
        self.addCleanup(mac_ver.stop)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module in (profiles, accounts):
            scope = patch.object(module, 'DATA', self.root)
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Retina')['id']

    def test_selection_is_per_profile_and_retains_other_settings(self):
        other = profiles.create_profile('Other')['id']
        graphics.save_settings(self.profile, {'graphicsBackend': 'd3dmetal', 'future': 42})
        display.save(self.profile, True)
        self.assertTrue(display.enabled(self.profile))
        self.assertFalse(display.enabled(other))
        self.assertEqual(graphics.read_settings(self.profile)['future'], 42)
        self.assertEqual(graphics.read_backend(self.profile), 'd3dmetal')
        display.save(self.profile, False)
        self.assertFalse(display.enabled(self.profile))

    def test_first_hidpi_preference_keeps_default_graphics(self):
        display.save(self.profile, True)
        self.assertEqual(graphics.read_backend(self.profile), 'dxmt')  # still the automatic default

    def test_invalid_preference_and_symlink_are_rejected(self):
        graphics.save_settings(self.profile, {'highDPI': 'true'})
        with self.assertRaises(RuntimeError): display.enabled(self.profile)
        with self.assertRaises(ValueError): display.save(self.profile, 1)
        path = graphics.settings_path(self.profile)
        target = self.root / 'external.json'; target.write_text('{}')
        path.unlink(); path.symlink_to(target)
        with self.assertRaises(RuntimeError): display.save(self.profile, True)
        self.assertEqual(target.read_text(), '{}')

    def test_hkcu_check_reads_user_hive_and_preserves_machine_hive(self):
        machine = self.root / 'system.reg'; machine.write_text('machine untouched')
        entries = {r'Software\Wine\Mac Driver': {'RetinaMode': 'y'}}
        (self.root / 'user.reg').write_text('[Software\\\\Wine\\\\Mac Driver]\n"RetinaMode"="y"\n')
        with patch('prefix_setup.subprocess.run') as run:
            self.assertFalse(configure_registry('wine', self.root, {}, entries, hive='HKEY_CURRENT_USER'))
            run.assert_not_called()
        self.assertIn('[HKEY_CURRENT_USER\\Software\\Wine\\Mac Driver]', registration_text(entries, hive='HKEY_CURRENT_USER'))
        self.assertEqual(machine.read_text(), 'machine untouched')

    def test_display_change_flushes_then_stops_only_selected_prefix(self):
        env = {'WINEPREFIX': str(self.root)}
        with patch.object(display, 'configure_registry', return_value=True) as configure, patch.object(display.subprocess, 'run', return_value=Mock(returncode=0)) as run:
            self.assertTrue(display.apply('/runner/bin/wine', self.root, env, True))
        self.assertEqual(configure.call_args.kwargs, {'hive': 'HKEY_CURRENT_USER'})
        self.assertEqual(configure.call_args.args[-1][r'Software\Wine\Mac Driver']['RetinaMode'], 'y')
        self.assertEqual([c.args[0] for c in run.call_args_list], [['/runner/bin/wineserver', '-k'], ['/runner/bin/wineserver', '-w']])
        self.assertTrue(all(c.kwargs['env'] is env for c in run.call_args_list))
        with patch.object(display, 'configure_registry', return_value=False), patch.object(display.subprocess, 'run') as run:
            self.assertFalse(display.apply('/runner/bin/wine', self.root, env, False))
            run.assert_not_called()

    def test_archive_roundtrip_preserves_hidpi_and_old_archives_default_off(self):
        display.save(self.profile, True)
        archive = self.root / 'retina.bomprofile'
        with patch.object(lifecycle, 'stop_profile'): lifecycle.archive_profile(self.profile, archive)
        restored = lifecycle.restore_profile(archive)
        self.assertTrue(display.enabled(restored['id']))
