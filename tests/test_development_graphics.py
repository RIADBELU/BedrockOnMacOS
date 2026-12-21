"""Production promotion and migration of retired graphics selections."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_paths as paths

class PromotedGraphicsTests(unittest.TestCase):
    def test_current_stack_and_optional_stable_are_exposed_in_both_launchers(self):
        for packaged in (True, False):
            with patch.object(paths, 'PACKAGED', packaged), patch.object(graphics, 'PACKAGED', packaged):
                self.assertEqual([x['id'] for x in graphics.available_backends()],
                                 ['d3dmetal', 'd3dmetal-gptk3', 'dxmt', 'fex-vkd3d', 'fex-mullion', 'fex-d3dmetal'])
                plan = graphics.runtime_plan('d3dmetal')
                self.assertFalse(plan['experimental'])
                self.assertEqual(plan['components'][0], str(graphics.bundled_gptk() / 'wine'))
                self.assertIn('WINE_GPTK_LIBD3DSHARED_PATH', plan['environment'])

    def test_play_passing_the_launcher_runtime_root_uses_the_bundled_d3dmetal(self):
        # launch-experiment.py passes RUNTIME_ROOT explicitly; packaged builds ship no downloads/gptk-4.0-3.
        for root in (graphics.RUNTIME_ROOT, Path(str(graphics.RUNTIME_ROOT) + '/')):
            plan = graphics.runtime_plan('d3dmetal', root)
            self.assertEqual(plan['components'], graphics.runtime_plan('d3dmetal')['components'])
            self.assertNotIn('downloads/gptk-4.0-3', plan['environment']['WINE_GPTK_LIBD3DSHARED_PATH'])

    def test_retired_preferences_fall_back_without_mutating_data(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(profiles, 'DATA', Path(folder)), \
                patch.object(graphics, 'game_macos_supported', return_value=True):
            profile = profiles.create_profile('Migration')
            path = graphics.settings_path(profile['id'])
            overlay = path.with_name('development-launch-settings.json')
            overlay.write_text('{"graphicsBackend":"d3dmetal-gptk4b3"}')
            for retired in graphics.RETIRED_BACKENDS:
                path.write_text(json.dumps({'graphicsBackend': retired, 'future': True}))
                original = path.read_bytes()
                self.assertEqual(graphics.read_backend(profile['id']), 'd3dmetal')
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(graphics.canonical_backend(retired), 'd3dmetal')
                with self.assertRaises(RuntimeError):
                    graphics.save_backend(profile['id'], retired)
            graphics.save_backend(profile['id'], 'd3dmetal')
            self.assertEqual(json.loads(path.read_text())['future'], True)

    def test_missing_beta_three_does_not_use_old_renderer(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / 'downloads/gptk-4.0-2/wine'
            old.mkdir(parents=True)
            env = {'KEEP': 'yes'}
            with self.assertRaisesRegex(RuntimeError, 'Missing D3DMETAL'):
                graphics.apply_environment('d3dmetal', env, Path(folder))
            self.assertEqual(env, {'KEEP': 'yes'})

    def test_storage_id_resolves_to_community_mcsoda(self):
        with patch.object(paths, 'PACKAGED', False):
            self.assertEqual(paths.engine_root('mcsoda-x64'), paths.RUNTIME_ROOT / 'engines' / paths.ENGINE_VERSION)
        with patch.object(paths, 'PACKAGED', True):
            self.assertEqual(paths.engine_root('mcsoda-x64'), paths.RUNTIME_ROOT / 'wine')
