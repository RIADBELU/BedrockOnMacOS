import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_defaults as defaults
import launcher_fex_features as fex
import launcher_fex_metalfx as fex_metalfx
import launcher_gptk_dlss as gptk_dlss
import launcher_graphics as graphics
import launcher_metalfx as gptk
import launcher_profiles as profiles


class DefaultsTests(unittest.TestCase):
    def test_chip_generation(self):
        for name, expected in (('Apple M1', 1), ('Apple M2 Pro', 2), ('Apple M4 Max', 4), ('Apple M5', 5),
                               ('Apple M6 Ultra', 6), ('Apple M12', 12), ('Apple A18 Pro', None),
                               ('Intel(R) Core(TM) i9-9980HK CPU @ 2.40GHz', None), ('', None)):
            self.assertEqual(defaults.generation(name), expected, name)

    def test_every_mac_gets_the_settings_chosen_for_it(self):
        # Mullion on both runtimes, ray tracing and DLSS off, MetalFX at 1.5x on every renderer; FEX from macOS 28
        common = {'metalHUD': False, 'graphicsBackend': 'dxmt', 'fexGraphicsBackend': 'fex-mullion',
                  'mullionRayTracing': False, 'mullionDLSS': False, 'mullionMetalFXScale': '1.5',
                  'fexRayTracing': False, 'fexDLSS': False, 'fexMetalFXScale': '1.5',
                  'gptk3RayTracing': False, 'gptk4RayTracing': False, 'gptkDLSS': False, 'gptkMetalFXScale': '1.5'}
        for chip in (1, 2, 3, 4, 5, 6):
            quality = 'performance' if chip >= 5 else 'ultra_performance'
            for version in (15, 26, 27, 28, 29):
                chosen = defaults.recommended(chip, version)
                self.assertEqual({key: chosen[key] for key in common}, common, (chip, version))
                self.assertEqual(chosen['engine'], 'metalsharp-fex' if version >= 28 else 'mcsoda-x64')
                for key in ('mullionDLSSQuality', 'fexDLSSQuality', 'gptkDLSSQuality'):
                    self.assertEqual(chosen[key], quality, (chip, key))
        # a chip that is not an M-series one is treated as the slowest
        self.assertEqual(defaults.recommended(None, 26)['gptkDLSSQuality'], 'ultra_performance')

    def profile(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        scope = patch.object(profiles, 'DATA', Path(temp.name)); scope.start(); self.addCleanup(scope.stop)
        return profiles.create_profile('New')['id']

    def mac(self, chip, version):
        for name, result in (('generation', chip), ('macos', version)):
            scope = patch.object(defaults, name, return_value=result); scope.start(); self.addCleanup(scope.stop)

    def test_a_new_profile_follows_them_and_keeps_following_once_it_has_a_settings_file(self):
        identifier = self.profile(); self.mac(3, 26)
        self.assertFalse(graphics.settings_path(identifier).exists())
        self.assertEqual(graphics.read_backend(identifier), 'dxmt')
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-mullion')
        for lane in ('mullion', 'fex'):
            self.assertFalse(fex.enabled(identifier, 'rtx', lane))
            self.assertFalse(fex.enabled(identifier, 'dlss', lane))
            self.assertEqual(fex_metalfx.scale(identifier, lane), '1.5')
        self.assertFalse(gptk.enabled(identifier))
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal-gptk3'))
        self.assertEqual(gptk.scale(identifier), '1.5')
        self.assertEqual(gptk_dlss.quality(identifier), 'ultra_performance')
        graphics.save_settings(identifier, {'highDPI': True})
        self.assertIs(graphics.read_settings(identifier)[defaults.AUTOMATIC], True)
        self.assertEqual(graphics.read_backend(identifier), 'dxmt')
        self.assertEqual(fex_metalfx.scale(identifier, 'mullion'), '1.5')

    def test_the_players_own_choice_wins(self):
        identifier = self.profile(); self.mac(6, 27)
        self.assertEqual(gptk_dlss.quality(identifier), 'performance')
        graphics.save_backend(identifier, 'd3dmetal')
        gptk.save(identifier, True)
        gptk_dlss.save_quality(identifier, 'balanced')
        gptk.save_ray_tracing(identifier, 'd3dmetal', True)
        fex.save(identifier, 'rtx', True, 'mullion')
        fex_metalfx.save(identifier, 'off', 'mullion')
        with patch.object(graphics, 'game_macos_supported', return_value=True):
            self.assertEqual(graphics.read_backend(identifier), 'd3dmetal')
        self.assertTrue(gptk.enabled(identifier))
        # turning DLSS on turns GPTK's spatial upscaling off
        self.assertEqual(gptk.scale(identifier), 'off')
        self.assertEqual(gptk_dlss.quality(identifier), 'balanced')
        self.assertTrue(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal-gptk3'))
        self.assertTrue(fex.enabled(identifier, 'rtx', 'mullion'))
        self.assertEqual(fex_metalfx.scale(identifier, 'mullion'), 'off')
        self.assertEqual(fex_metalfx.scale(identifier, 'fex'), '1.5')

    def test_macos_28_starts_on_fex_with_mullion(self):
        identifier = self.profile(); self.mac(1, 28)
        self.assertEqual(defaults.recommended()['engine'], 'metalsharp-fex')
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-mullion')
        self.assertFalse(fex.enabled(identifier, 'rtx'))
        self.assertFalse(fex.enabled(identifier, 'dlss'))
        self.assertEqual(fex_metalfx.scale(identifier), '1.5')

    def test_a_profile_with_settings_from_before_keeps_the_defaults_it_had(self):
        identifier = self.profile(); self.mac(1, 28)
        profiles.atomic_json(graphics.settings_path(identifier), {'highDPI': True})
        self.assertFalse(gptk.enabled(identifier))
        self.assertEqual(gptk_dlss.quality(identifier), 'quality')
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-vkd3d')
        self.assertEqual(fex_metalfx.scale(identifier, 'mullion'), 'off')
        self.assertFalse(fex.enabled(identifier, 'dlss'))
        graphics.save_settings(identifier, {'highDPI': False})
        self.assertNotIn(defaults.AUTOMATIC, graphics.read_settings(identifier))

    def played(self, identifier):
        record = profiles.find_profile(identifier)
        folder = graphics.settings_path(identifier).parent / 'prefixes/mcsoda-x64'
        folder.mkdir(parents=True)
        (folder / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        return record

    def test_profiles_played_before_this_launcher_keep_the_defaults_they_had(self):
        self.mac(3, 26)
        played = self.profile()
        unplayed = profiles.create_profile('Not played yet')['id']
        chosen = profiles.create_profile('Saved a setting')['id']
        self.played(played)
        self.played(chosen)
        profiles.atomic_json(graphics.settings_path(chosen), {defaults.AUTOMATIC: True, 'highDPI': True})
        # the Default profile, played, in the data folder's own prefixes
        default = profiles.DATA / 'default/prefixes/mcsoda-x64'
        default.mkdir(parents=True)
        (default / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        self.assertEqual(graphics.read_backend(played), 'dxmt')
        self.assertEqual(sorted(defaults.keep_existing_defaults(profiles.DATA)), sorted(['default', played]))
        # played without a saved setting: the defaults it always had, and a first save keeps them
        self.assertEqual(graphics.read_backend(played), graphics.default_backend())
        self.assertFalse(gptk.enabled(played))
        self.assertFalse(gptk.ray_tracing(played, 'd3dmetal'))
        self.assertEqual(graphics.read_fex_backend(played), 'fex-vkd3d')
        self.assertFalse(fex.enabled(played, 'dlss'))
        graphics.save_settings(played, {'highDPI': True})
        self.assertEqual(graphics.read_backend(played), graphics.default_backend())
        self.assertEqual(graphics.read_backend('default'), graphics.default_backend())
        # not played yet, or already following them: the automatic defaults
        self.assertEqual(graphics.read_backend(unplayed), 'dxmt')
        self.assertEqual(graphics.read_backend(chosen), 'dxmt')
        # once only: a profile played from now on, without a saved setting, keeps following them
        self.played(unplayed)
        self.assertEqual(defaults.keep_existing_defaults(profiles.DATA), [])
        self.assertFalse(graphics.settings_path(unplayed).exists())
        self.assertEqual(graphics.read_backend(unplayed), 'dxmt')

    def test_reset_launcher_keeps_the_record_that_profiles_were_settled(self):
        import launcher_profile_lifecycle as lifecycle
        self.assertIn(defaults.SETTLED, lifecycle.RESET_KEEP)

    def test_a_development_checkout_leaves_its_data_alone(self):
        self.profile()
        with patch('launcher_paths.USER_STORAGE', False):
            self.assertEqual(defaults.settle_on_start(profiles.DATA), [])
        self.assertFalse((profiles.DATA / defaults.SETTLED).exists())

    def test_blockintosh_intel_has_none(self):
        identifier = self.profile(); self.mac(None, 15)
        with patch.object(defaults, 'INTEL', True):
            self.assertFalse(gptk.enabled(identifier))
            self.assertEqual(gptk_dlss.quality(identifier), 'quality')


if __name__ == '__main__':
    unittest.main()
