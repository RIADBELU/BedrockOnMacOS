"""Arke defaults run once, explain actual changes, and preserve player choices."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_arke_settings as arke
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_service as service


class ArkeSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module in (profiles, service):
            scope = patch.object(module, 'DATA', self.root); scope.start(); self.addCleanup(scope.stop)
        # these are Arke's requirements over the defaults a profile always had, not this Mac's automatic ones
        scope = patch('launcher_defaults.automatic', return_value=False); scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Shaders')
        self.identifier = self.profile['id']
        self.prefix = Path(self.profile['prefixes']['metalsharp-fex'])
        self.game = self.root / 'game'

    def install_arke(self, managed=True):
        if managed:
            base = arke.enhancements.root_for(self.prefix, self.game, 'levilamina')
            base.mkdir(parents=True); (base / 'receipt.json').write_text('{}')
            mod = base / 'payload/mods/arke/arke.dll'
        else:
            mod = self.game / 'mods/arke/arke.dll'
        mod.parent.mkdir(parents=True, exist_ok=True); mod.write_bytes(b'fixture')

    def prepare(self, backend='fex-mullion'):
        return arke.prepare(self.identifier, self.prefix, self.game, backend)

    def test_no_arke_leaves_all_preferences_untouched(self):
        self.assertFalse(self.prepare()['detected'])
        self.assertFalse(graphics.settings_path(self.identifier).exists())

    def test_fex_applies_defaults_once_and_shares_acknowledgment_with_mullion(self):
        self.install_arke()
        first = self.prepare('fex-vkd3d')
        self.assertEqual([r['id'] for r in first['changes']], ['fexRayTracing', 'fexDLSS'])
        self.assertEqual(first['notice']['renderer'], 'VKD3D')
        self.assertIs(first['notice']['updated'], True)
        arke.acknowledge(self.identifier, 'fex-vkd3d', first['notice']['id'])
        # VKD3D and FEX Mullion share the same preferences and first-run setup.
        second = self.prepare()
        self.assertEqual(second['changes'], [])
        self.assertIsNone(second['notice'])
        settings = graphics.read_settings(self.identifier)
        self.assertIs(settings['fexRayTracing'], True)
        self.assertIs(settings['fexDLSS'], True)
        self.assertEqual(arke.spatial.scale(self.identifier), 'off')
        self.assertNotIn('metal3Fallback', settings)

    def test_already_correct_preferences_need_no_popup(self):
        self.install_arke(False)
        graphics.save_settings(self.identifier, {'fexRayTracing': True, 'fexDLSS': True, 'fexMetalFXScale': 'off', 'fexMetalFXSharpness': '15',
                                                 'future': 'keep'})
        result = self.prepare()
        self.assertEqual(result['changes'], [])
        self.assertIsNone(result['notice'])
        settings = graphics.read_settings(self.identifier)
        self.assertEqual((settings['fexRayTracing'], settings['fexMetalFXScale'], settings['future']), (True, 'off', 'keep'))

    def test_actual_dlss_toggle_is_enabled_and_spatial_scaling_disabled(self):
        self.install_arke()
        graphics.save_settings(self.identifier, {'fexRayTracing': True, 'fexDLSS': False, 'fexMetalFXScale': '2',
                                                 'fexMetalFXSharpness': '15', 'fexDLSSQuality': 'balanced'})
        result = self.prepare()
        self.assertEqual([r['id'] for r in result['changes']], ['fexDLSS', 'fexMetalFXScale'])
        self.assertEqual(result['notice']['changes'], result['changes'])
        self.assertEqual([(r['title'], r['value']) for r in result['notice']['changes']],
                         [('DLSS via MetalFX', 'Enabled'), ('Spatial upscaling', 'Off')])
        settings = graphics.read_settings(self.identifier)
        self.assertEqual((settings['fexDLSS'], settings['fexMetalFXScale'], settings['fexMetalFXSharpness']), (True, 'off', '15'))
        self.assertEqual(settings['fexDLSSQuality'], 'balanced')

    def test_gptk4_gets_rtx_dlss_and_metal3_without_touching_other_renderers(self):
        self.install_arke()
        graphics.save_settings(self.identifier, {'metal3Fallback': False, 'gptkDLSS': False, 'gptkMetalFXScale': '1.75', 'gptkMetalFXSharpness': '15', 'future': 123})
        result = self.prepare('d3dmetal')
        self.assertEqual([r['id'] for r in result['changes']],
                         ['gptk4RayTracing', 'gptkDLSS', 'gptkMetalFXScale', 'metal3Fallback'])
        self.assertEqual(result['notice']['changes'], result['changes'])
        self.assertIs(result['notice']['updated'], True)
        settings = graphics.read_settings(self.identifier)
        self.assertIs(settings['gptk4RayTracing'], True)
        self.assertIs(settings['gptkDLSS'], True)
        self.assertEqual((settings['gptkMetalFXScale'], settings['gptkMetalFXSharpness']), ('off', '15'))
        self.assertIs(settings['metal3Fallback'], True)
        self.assertNotIn('fexRayTracing', settings)
        self.assertNotIn('mullionRayTracing', settings)
        self.assertEqual(settings['future'], 123)

    def test_gptk3_and_rosetta_mullion_get_their_own_requirements(self):
        self.install_arke()
        gptk3 = self.prepare('d3dmetal-gptk3')
        self.assertEqual([r['id'] for r in gptk3['changes']], ['gptkDLSS'])
        self.assertEqual(gptk3['notice']['changes'], gptk3['changes'])
        self.assertEqual(gptk3['notice']['renderer'], 'GPTK 3')
        mullion = self.prepare('dxmt')
        self.assertEqual([r['id'] for r in mullion['notice']['changes']],
                         ['mullionRayTracing', 'mullionDLSS'])
        self.assertEqual(mullion['notice']['renderer'], 'Mullion')
        settings = graphics.read_settings(self.identifier)
        self.assertTrue(settings['mullionRayTracing'])
        self.assertIs(settings['mullionDLSS'], True)
        self.assertEqual(arke.spatial.scale(self.identifier, 'mullion'), 'off')
        self.assertNotIn('fexRayTracing', settings)

    def test_gptk4_already_set_up_does_not_interrupt_launch(self):
        self.install_arke()
        graphics.save_settings(self.identifier, {'gptk4RayTracing': True, 'gptkDLSS': True, 'gptkMetalFXScale': 'off'})
        with patch.object(graphics, 'default_metal3_fallback', return_value=True):
            result = self.prepare('d3dmetal')
        self.assertEqual(result['changes'], [])
        self.assertIsNone(result['notice'])

    def test_notice_and_settings_are_isolated_from_other_profiles_and_renderer_families(self):
        self.install_arke()
        result = self.prepare()
        other = profiles.create_profile('Other')
        other_prefix = Path(other['prefixes']['metalsharp-fex'])
        self.assertFalse(arke.prepare(other['id'], other_prefix, self.game, 'fex-mullion')['detected'])
        self.assertFalse(graphics.settings_path(other['id']).exists())
        with self.assertRaises(RuntimeError):
            arke.acknowledge(other['id'], 'fex-mullion', result['notice']['id'])
        with self.assertRaises(RuntimeError):
            arke.acknowledge(self.identifier, 'd3dmetal', result['notice']['id'])

    def test_manual_changes_survive_following_launches(self):
        self.install_arke()
        result = self.prepare()
        arke.acknowledge(self.identifier, 'fex-vkd3d', result['notice']['id'])
        graphics.save_settings(self.identifier, {'fexRayTracing': False, 'fexDLSS': False, 'fexMetalFXScale': '2'})
        result = self.prepare()
        self.assertEqual(result['changes'], [])
        self.assertIsNone(result['notice'])
        settings = graphics.read_settings(self.identifier)
        self.assertFalse(settings['fexRayTracing'])
        self.assertFalse(settings['fexDLSS'])
        self.assertEqual(settings['fexMetalFXScale'], '2')

    def test_cli_uses_operation_lock_and_refuses_to_change_a_running_game(self):
        self.install_arke()
        arguments = ['launcher_service', '--profile', self.identifier, '--runtime', 'metalsharp-fex',
                     'arke-prepare', '--game-dir', str(self.game), '--graphics-backend', 'fex-mullion']
        with patch.object(sys, 'argv', arguments), patch.object(service, 'game_record', return_value={'path': str(self.game)}), \
                patch.object(service, 'game_running', return_value=True):
            with self.assertRaisesRegex(RuntimeError, 'Close the current Minecraft'):
                service.main()
        self.assertFalse(graphics.settings_path(self.identifier).exists())
        with patch.object(sys, 'argv', arguments), patch.object(service, 'game_record', return_value={'path': str(self.game)}), \
                patch.object(service, 'game_running', return_value=False), contextlib.redirect_stdout(io.StringIO()) as output:
            service.main()
        self.assertIsNotNone(json.loads(output.getvalue())['notice'])

    def test_pending_explanation_survives_repeated_prepare_without_reapplying_defaults(self):
        self.install_arke()
        first = self.prepare()
        graphics.save_settings(self.identifier, {'fexMetalFXScale': '2'})
        before = graphics.settings_path(self.identifier).read_bytes()
        second = self.prepare('fex-vkd3d')
        self.assertEqual(second['changes'], [])
        self.assertEqual(second['notice']['id'], first['notice']['id'])
        self.assertEqual(second['notice']['changes'], first['changes'])
        self.assertEqual(graphics.settings_path(self.identifier).read_bytes(), before)

    def test_old_notices_migrate_without_overwriting_preferences_or_showing_again(self):
        self.install_arke()
        for acknowledged in (False, True):
            with self.subTest(acknowledged=acknowledged):
                graphics.save_settings(self.identifier, {
                    'fexRayTracing': False, 'fexMetalFXScale': '2',
                    arke.NOTICE_KEY: {'fex': {'id': 'old-notice', 'acknowledged': acknowledged}}})
                before = graphics.settings_path(self.identifier).read_bytes()
                result = self.prepare()
                self.assertEqual(result['changes'], [])
                self.assertIsNone(result['notice'])
                self.assertEqual(graphics.settings_path(self.identifier).read_bytes(), before)

    def test_previous_automatic_spatial_preset_is_corrected_once_on_all_renderers(self):
        self.install_arke()
        cases = [('fex-vkd3d', 'fex', 'fexRayTracing', 'fexDLSS', 'fexMetalFXScale', 'fexMetalFXSharpness'),
                 ('fex-mullion', 'fex', 'fexRayTracing', 'fexDLSS', 'fexMetalFXScale', 'fexMetalFXSharpness'),
                 ('dxmt', 'mullion', 'mullionRayTracing', 'mullionDLSS', 'mullionMetalFXScale', 'mullionMetalFXSharpness'),
                 ('d3dmetal', 'gptk4', 'gptk4RayTracing', 'gptkDLSS', 'gptkMetalFXScale', 'gptkMetalFXSharpness'),
                 ('d3dmetal-gptk3', 'gptk3', 'gptk3RayTracing', 'gptkDLSS', 'gptkMetalFXScale', 'gptkMetalFXSharpness')]
        for backend, group, rtx, dlss, scale, sharpness in cases:
            with self.subTest(backend=backend):
                graphics.save_settings(self.identifier, {
                    rtx: True, dlss: False, scale: '1.75', sharpness: '0', 'metal3Fallback': True,
                    arke.NOTICE_KEY: {group: {'id': 'previous-spatial-notice', 'acknowledged': True}}})
                result = self.prepare(backend)
                self.assertEqual([row['id'] for row in result['changes']], [dlss, scale])
                self.assertEqual(result['notice']['changes'], result['changes'])
                settings = graphics.read_settings(self.identifier)
                self.assertTrue(settings[dlss])
                self.assertEqual(settings[scale], 'off')
                arke.acknowledge(self.identifier, backend, result['notice']['id'])
                # Even an explicit return to the old preset must never be reset again.
                graphics.save_settings(self.identifier, {dlss: False, scale: '1.75'})
                self.assertEqual(self.prepare(backend)['changes'], [])
                self.assertIsNone(self.prepare(backend)['notice'])

    def test_explicit_customization_blocks_old_spatial_preset_migration(self):
        self.install_arke()
        graphics.save_settings(self.identifier, {
            'fexRayTracing': True, 'fexDLSS': False, 'fexMetalFXScale': '1.75', 'fexMetalFXSharpness': '0',
            arke.NOTICE_KEY: {'fex': {'id': 'old-spatial-notice'}}, arke.CUSTOMIZED_KEY: True})
        before = graphics.settings_path(self.identifier).read_bytes()
        self.assertEqual(self.prepare()['changes'], [])
        self.assertEqual(graphics.settings_path(self.identifier).read_bytes(), before)

    def test_customization_warning_is_read_only_until_acknowledged_and_once_per_profile(self):
        self.assertFalse(arke.customization_warning(self.identifier, self.prefix, [self.game])['required'])
        self.install_arke()
        for _ in range(2):
            self.assertTrue(arke.customization_warning(self.identifier, self.prefix, [self.game])['required'])
        self.assertFalse(graphics.settings_path(self.identifier).exists())
        arke.customization_warning(self.identifier, self.prefix, [self.game], acknowledge=True)
        self.assertFalse(arke.customization_warning(self.identifier, self.prefix, [self.game])['required'])
        other = profiles.create_profile('Other')
        self.assertTrue(arke.customization_warning(other['id'], self.prefix, [self.game])['required'])

    def test_customization_before_first_launch_preserves_choices_on_every_renderer(self):
        self.install_arke()
        graphics.save_settings(self.identifier, {'gptkDLSS': True, 'gptkMetalFXScale': 'off', 'metal3Fallback': False})
        arke.customize(self.identifier)
        before = graphics.settings_path(self.identifier).read_bytes()
        for backend in ('fex-vkd3d', 'fex-mullion', 'dxmt', 'd3dmetal', 'd3dmetal-gptk3'):
            with self.subTest(backend=backend):
                result = self.prepare(backend)
                self.assertEqual(result['changes'], [])
                self.assertIsNone(result['notice'])
                self.assertEqual(graphics.settings_path(self.identifier).read_bytes(), before)

    def test_explicit_settings_command_opts_out_before_first_arke_launch(self):
        self.install_arke()
        arguments = ['launcher_service', '--profile', self.identifier, '--runtime', 'metalsharp-fex',
                     'fex-metalfx-setting', '--scale', '2']
        with patch.object(sys, 'argv', arguments), patch.object(service, 'game_running', return_value=False), \
                contextlib.redirect_stdout(io.StringIO()):
            service.main()
        self.assertTrue(graphics.read_settings(self.identifier)[arke.CUSTOMIZED_KEY])
        self.assertEqual(self.prepare()['changes'], [])
        self.assertEqual(graphics.read_settings(self.identifier)['fexMetalFXScale'], '2')

    def test_warning_service_acknowledgment_is_persistent_and_does_not_change_graphics(self):
        self.install_arke()
        arguments = ['launcher_service', '--profile', self.identifier, '--runtime', 'metalsharp-fex',
                     'arke-settings-warning']
        def request(extra):
            with patch.object(sys, 'argv', arguments + extra), patch.object(service, 'game_running', return_value=False), \
                    patch.object(service, 'installed_games', return_value=[{'path': str(self.game)}]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                service.main()
            return json.loads(output.getvalue())
        self.assertTrue(request([])['required'])
        self.assertFalse(request(['--acknowledge'])['required'])
        self.assertFalse(request([])['required'])
        self.assertEqual(graphics.read_settings(self.identifier), {arke.WARNING_KEY: True})

    def test_direct_gptk_launch_uses_first_run_defaults_then_keeps_custom_flags(self):
        self.install_arke(managed=False)
        prefix = Path(self.profile['prefixes']['mcsoda-x64'])
        prefix.mkdir(parents=True)
        (prefix / 'system.reg').write_text('prepared')
        graphics.save_settings(self.identifier, {'gptkDLSS': False, 'gptk4RayTracing': False, 'gptkMetalFXScale': '1.75'})
        arguments = ['launcher_service', '--profile', self.identifier, 'play',
                     '--game-dir', str(self.game), '--graphics-backend', 'd3dmetal']
        with patch.object(sys, 'argv', arguments), patch.object(service, 'game_running', return_value=False), \
                patch.object(service, 'require_runtime'), patch.object(service, 'launch_check', return_value={'ready': True}), \
                patch.object(service, 'game_record', return_value={'edition': 'release'}), \
                patch.object(service.launcher_installation, 'verify'), \
                patch.object(graphics, 'require_supported', return_value='d3dmetal'), \
                patch.object(service.accounts, 'store_scope', return_value='default'), \
                patch.object(service.accounts, 'scope_environment', side_effect=lambda _: {}), \
                patch.object(service.xbox, 'prepare_launch', side_effect=lambda *args: (args[-1], False)), \
                patch.object(service.runtime_compat, 'launch') as launch, contextlib.redirect_stdout(io.StringIO()):
            service.main()
            command, env = launch.call_args.args
            self.assertIn('--gptk-dlss', command)
            self.assertEqual(command[command.index('--gptk-dxr') + 1], 'on')
            self.assertEqual(env['BOM_GPTK_METALFX_SCALE'], 'off')
            # The same direct launch must retain an explicit choice to turn DLSS/RTX off.
            graphics.save_settings(self.identifier, {'gptkDLSS': False, 'gptk4RayTracing': False,
                                                     'gptkMetalFXScale': '2'})
            arke.customize(self.identifier)
            service.main()
            command, env = launch.call_args.args
            self.assertNotIn('--gptk-dlss', command)
            self.assertEqual(command[command.index('--gptk-dxr') + 1], 'off')
            self.assertEqual(env['BOM_GPTK_METALFX_SCALE'], '2')
