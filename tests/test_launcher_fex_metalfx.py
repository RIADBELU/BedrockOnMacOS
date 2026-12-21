"""Saved scales reach the selected renderer without changing game assets."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_fex_metalfx as metalfx
import launcher_fex_features as features
import launcher_graphics as graphics
import launcher_profiles as profiles
import launcher_service as service


class FEXMetalFXTests(unittest.TestCase):
    def setUp(self):
        # the defaults a profile always had, not this Mac's automatic ones (test_launcher_defaults has those)
        scope = patch('launcher_defaults.automatic', return_value=False); scope.start(); self.addCleanup(scope.stop)

    def test_input_scale_changes_restart_only_the_selected_prefix(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(graphics.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            for value in ('off', '1.5', '1.5', '2', 'off'):
                graphics.prepare_session('/runtime/bin/wine', folder, {metalfx.ENVIRONMENT: value}, 'fex-mullion')
            self.assertEqual(run.call_count, 8)  # Initial backend + three scale changes; unchanged 1.5 stays warm.
            self.assertTrue(all(call.kwargs['env'][metalfx.ENVIRONMENT] in metalfx.SCALES for call in run.call_args_list))

    def test_cli_save_persists_per_profile_and_reaches_launch_environment(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(profiles, 'DATA', Path(folder)), \
                patch.object(service, 'DATA', Path(folder)), patch.object(service, 'game_running', return_value=False):
            identifier = profiles.create_profile('Upscaling')['id']
            other = profiles.create_profile('Other')['id']
            graphics.save_settings(identifier, {'graphicsBackend': 'dxmt', 'future': 42})
            with patch.object(sys, 'argv', ['launcher_service', '--profile', identifier, '--runtime', 'metalsharp-fex',
                                         'fex-metalfx-setting', '--scale', '1.75']), contextlib.redirect_stdout(io.StringIO()):
                service.main()
            env = {}
            metalfx.configure_launch(identifier, env)
            self.assertEqual(env[metalfx.ENVIRONMENT], '1.75')
            self.assertEqual(metalfx.scale(other), 'off')
            self.assertEqual(graphics.read_backend(identifier), 'dxmt')
            self.assertEqual(graphics.read_settings(identifier)['future'], 42)
            for invalid in ('1.25', '2x', 2, None):
                with self.assertRaises(ValueError):
                    metalfx.save(identifier, invalid)
            self.assertEqual(metalfx.scale(identifier), '1.75')

    def test_rosetta_mullion_keeps_its_own_preferences_and_reaches_its_launch(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(profiles, 'DATA', Path(folder)), \
                patch.object(service, 'DATA', Path(folder)), patch.object(service, 'game_running', return_value=False):
            identifier = profiles.create_profile('Rosetta Mullion')['id']
            for command in (['fex-metalfx-setting', '--scale', '2', '--lane', 'mullion'],
                            ['fex-feature-setting', '--feature', 'rtx', '--enabled', 'on', '--lane', 'mullion'],
                            ['gptk-dlss-setting', '--enabled', 'on']):
                with patch.object(sys, 'argv', ['launcher_service', '--profile', identifier, '--runtime', 'mcsoda-x64'] + command), \
                        contextlib.redirect_stdout(io.StringIO()):
                    service.main()
            # FEX's preferences are untouched
            self.assertEqual(metalfx.scale(identifier), 'off')
            self.assertFalse(features.enabled(identifier, 'rtx'))
            self.assertEqual(metalfx.scale(identifier, 'mullion'), '2')
            self.assertTrue(features.enabled(identifier, 'rtx', 'mullion'))
            import launcher_metalfx as gptk
            self.assertTrue(gptk.enabled(identifier))
            env = {}
            metalfx.configure_launch(identifier, env, 'dxmt')
            self.assertEqual(env[metalfx.ENVIRONMENT], '2')
            self.assertEqual(env[features.ENVIRONMENT['rtx']], '1')
            env = {}
            metalfx.configure_launch(identifier, env, 'fex-mullion')
            self.assertEqual(env[metalfx.ENVIRONMENT], 'off')
            self.assertEqual(env[features.ENVIRONMENT['rtx']], '0')
            # turning DLSS on turns the lane's spatial scaler off, as on FEX
            features.save(identifier, 'dlss', True, 'mullion')
            self.assertEqual(metalfx.scale(identifier, 'mullion'), 'off')

    def test_rosetta_mullion_stages_its_lanes_ngx_and_config(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            lane = Path(folder) / 'lane'
            (lane / 'x86_64-windows').mkdir(parents=True)
            for name in ('nvngx.dll', 'nvapi64.dll'):
                (lane / 'x86_64-windows' / name).write_bytes(b'MZ')
            stage = Path(folder) / 'stage'
            stage.mkdir()
            env = {metalfx.ENVIRONMENT: '1.5', features.ENVIRONMENT['rtx']: '1', features.ENVIRONMENT['dlss']: '1',
                   'DXMT_RUNTIME_DIR': str(lane)}
            metalfx.prepare('dxmt', stage, env)
            self.assertTrue((stage / '.blockintosh-graphics/mullion.conf').is_file())
            self.assertEqual(env['MULLION_D3D12_RAYTRACING'], '1')
            self.assertEqual(env['MULLION_ENABLE_NVEXT'], '1')
            self.assertIn('nvngx,_nvngx,nvapi64=b', env['WINEDLLOVERRIDES'])
            self.assertIn('dxgi.customVendorId=10de', env['MULLION_CONFIG'])
            for name in ('nvngx.dll', '_nvngx.dll'):
                self.assertEqual((stage / name).resolve(), (lane / 'x86_64-windows/nvngx.dll').resolve())
            self.assertEqual((stage / 'nvapi64.dll').resolve(), (lane / 'x86_64-windows/nvapi64.dll').resolve())

    def test_mullion_generates_both_api_configs_and_off_clears_inherited_enabling(self):
        for value in metalfx.SCALES:
            with self.subTest(scale=value), tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
                env = {metalfx.ENVIRONMENT: value, 'MULLION_CONFIG': 'd3d12.metalSpatialUpscale=True',
                       'MULLION_METALFX_SPATIAL_SWAPCHAIN': '1'}
                metalfx.prepare('fex-mullion', folder, env)
                path = Path(folder) / '.blockintosh-graphics/mullion.conf'
                config = path.read_text()
                for api in (11, 12):
                    self.assertIn(f'd3d{api}.metalSpatialUpscale = {"False" if value == "off" else "True"}', config)
                    self.assertIn(f'd3d{api}.metalSpatialUpscaleFactor = {"1.0" if value == "off" else value}', config)
                self.assertIn('mullion.shaderMetalVersion = 320', config)
                self.assertIn('mullion.shaderMetalVersion=320', env['MULLION_CONFIG'])
                self.assertEqual(env['MULLION_CONFIG_FILE'], 'Z:' + str(path.resolve()).replace('/', '\\'))
                self.assertIn('d3d12.metalSpatialUpscaleFactor=' + ('1.0' if value == 'off' else value), env['MULLION_CONFIG'])
                self.assertNotIn('MULLION_METALFX_SPATIAL_SWAPCHAIN', env)

    def test_vkd3d_scale_controls_config_and_environment_and_rosetta_is_untouched(self):
        for value in metalfx.SCALES:
            with self.subTest(scale=value), tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
                env = {metalfx.ENVIRONMENT: value, 'MULLION_CONFIG_FILE': 'old', 'VKD3D_METALFX_SPATIAL': 'inherited'}
                metalfx.prepare('fex-vkd3d', folder, env)
                path = Path(folder) / '.blockintosh-graphics/vkd3d.conf'
                config = path.read_text()
                self.assertIn('d3d12.metalSpatialUpscale = ' + ('False' if value == 'off' else 'True'), config)
                self.assertIn('d3d12.metalSpatialUpscaleFactor = ' + ('1.0' if value == 'off' else value), config)
                self.assertEqual(env['VKD3D_CONFIG_FILE'], str(path.resolve()))
                self.assertEqual(env['VKD3D_METALFX_SPATIAL'], '0' if value == 'off' else '1')
                self.assertNotIn('MULLION_CONFIG_FILE', env)
        with tempfile.TemporaryDirectory() as folder:
            env = {'KEEP': 'yes'}
            metalfx.prepare('d3dmetal', folder, env)
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertEqual(env, {'KEEP': 'yes'})

    def test_dlss_and_spatial_scaling_are_mutually_exclusive_and_profile_scoped(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(profiles, 'DATA', Path(folder)):
            identifier = profiles.create_profile('DLSS')['id']
            other = profiles.create_profile('Other')['id']
            metalfx.save(identifier, '1.75')
            features.save(identifier, 'dlss', True)
            features.save(identifier, 'rtx', True)
            self.assertEqual(metalfx.scale(identifier), 'off')
            self.assertTrue(features.enabled(identifier, 'dlss'))
            metalfx.save(identifier, '1.5')
            self.assertFalse(features.enabled(identifier, 'dlss'))
            self.assertTrue(features.enabled(identifier, 'rtx'))
            self.assertFalse(features.enabled(other, 'rtx'))

    def test_renderer_scaling_gets_the_helpers_sharpening_by_its_amount(self):
        cases = (('off', 'auto', None), ('1.5', 'auto', None), ('1.75', 'auto', '0.1'), ('2', 'auto', '0.15'),
                 ('2', '25', '0.25'), ('2', '0', None))
        for backend in ('fex-mullion', 'fex-vkd3d', 'dxmt'):
            for scale, amount, expected in cases:
                with self.subTest(backend=backend, scale=scale, amount=amount), tempfile.TemporaryDirectory() as folder, \
                        contextlib.redirect_stdout(io.StringIO()):
                    env = {metalfx.ENVIRONMENT: scale, metalfx.SHARPNESS_ENVIRONMENT: amount,
                           'BOM_METALFX_SHARPNESS': '1', 'BOM_METALFX_SHARPEN_ONLY': '1'}
                    metalfx.prepare(backend, folder, env)
                    self.assertEqual(env.get('BOM_METALFX_SHARPNESS'), expected)
                    self.assertEqual(env.get('BOM_METALFX_SHARPEN_ONLY'), '1' if expected else None)

    def test_dlss_quality_sets_every_lanes_scale_and_the_override_wins(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(features.metalsharp, 'installed_root', return_value=Path(folder)), \
                patch.object(graphics, 'read_settings', return_value={'mullionDLSSQuality': 'quality'}):
            env = {}
            features.configure_launch('default', env, 'mullion')
            self.assertEqual(env[features.QUALITY_ENVIRONMENT], 'quality')
            env = {}
            features.configure_launch('default', env, 'fex')
            self.assertEqual(env[features.QUALITY_ENVIRONMENT], 'performance')  # the default
            root = Path(folder)
            (root / 'lib/wine/aarch64-windows').mkdir(parents=True)
            (root / 'lib/wine/aarch64-windows/nvapi64.dll').write_text('nvapi')
            (root / 'lib/mullion/aarch64-windows').mkdir(parents=True)
            (root / 'lib/mullion/aarch64-windows/nvngx.dll').write_text('ngx')
            for given, expected in ((('balanced', None), 'balanced'), (('quality', '0.5'), '0.5')):
                stage = root / ('stage-' + expected)
                stage.mkdir()
                env = {features.ENVIRONMENT['dlss']: '1', features.QUALITY_ENVIRONMENT: given[0]}
                if given[1]:
                    env['BOM_FEX_DLSS_SCALE'] = given[1]
                with contextlib.redirect_stdout(io.StringIO()):
                    metalfx.prepare('fex-mullion', stage, env)
                self.assertEqual(env['METALSHARP_DLSS_SCALE'], expected)
            with self.assertRaises(ValueError):
                features.save_quality('default', 'ultra', 'fex')

    def test_fex_ray_tracing_uses_dlss_at_the_profiles_quality_and_leaves_frame_pacing_to_the_profile(self):
        for quality in ('ultra_performance', 'performance', 'balanced'):
            settings = {'fexRayTracing': True, 'fexDLSS': True, 'fexMetalFXScale': '1.5', 'fexDLSSQuality': quality}
            with patch.object(graphics, 'read_settings', return_value=settings), \
                    patch.object(metalfx, 'fanless_macbook_air', return_value=False):
                env = {}
                with contextlib.redirect_stdout(io.StringIO()):
                    metalfx.configure_launch('default', env, 'fex-vkd3d')
            self.assertEqual(env[metalfx.ENVIRONMENT], 'off')  # no second, spatial upscaler
            self.assertEqual(env[features.ENVIRONMENT['dlss']], '1')
            self.assertEqual(env[features.QUALITY_ENVIRONMENT], quality)
            # no DLSS mode sets VSync or a frame limit: Performance capped a 144 Hz display at 60 FPS
            for name in ('BOM_METAL_VSYNC', 'BOM_METAL_MAX_FPS', 'BOM_FEX_DLSS_PERFORMANCE_TARGET'):
                self.assertNotIn(name, env)
        with patch.object(graphics, 'save_settings') as saved:
            features.save_quality('default', 'ultra_performance', 'fex')
        saved.assert_called_once_with('default', {'fexDLSSQuality': 'ultra_performance'})

    def test_fex_ray_tracing_keeps_the_profiles_spatial_factor_when_its_dlss_is_off(self):
        settings = {'fexRayTracing': True, 'fexDLSS': False, 'fexMetalFXScale': '1.75'}
        with patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(metalfx, 'fanless_macbook_air', return_value=False):
            env = {}
            with contextlib.redirect_stdout(io.StringIO()):
                metalfx.configure_launch('default', env, 'fex-mullion')
        self.assertEqual(env[metalfx.ENVIRONMENT], '1.75')
        self.assertEqual(env[features.ENVIRONMENT['dlss']], '0')
        self.assertEqual(env[features.ENVIRONMENT['rtx']], '1')

    def test_rosetta_mullion_ray_tracing_keeps_the_profiles_spatial_factor(self):
        settings = {'mullionRayTracing': True, 'mullionDLSS': False, 'mullionMetalFXScale': '1.75'}
        with patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(metalfx, 'fanless_macbook_air', return_value=False):
            env = {}
            with contextlib.redirect_stdout(io.StringIO()):
                metalfx.configure_launch('default', env, 'dxmt')
        self.assertEqual(env[metalfx.ENVIRONMENT], '1.75')
        self.assertEqual(env[features.ENVIRONMENT['dlss']], '0')
        self.assertEqual(env[features.ENVIRONMENT['rtx']], '1')

    def test_fanless_air_without_ray_tracing_keeps_spatial_upscaling(self):
        with patch.object(graphics, 'read_settings', return_value={'fexMetalFXScale': 'off'}), \
                patch.object(metalfx, 'fanless_macbook_air', return_value=True):
            env = {}
            with contextlib.redirect_stdout(io.StringIO()):
                metalfx.configure_launch('default', env, 'fex-mullion')
        self.assertEqual(env[metalfx.ENVIRONMENT], metalfx.FANLESS_FEX_SCALE)
        self.assertEqual(env[features.ENVIRONMENT['dlss']], '0')

    def test_fanless_air_keeps_spatial_upscaling_with_ray_tracing_unless_dlss_is_on(self):
        for dlss, scale, dlss_env in ((False, metalfx.FANLESS_FEX_SCALE, '0'), (True, 'off', '1')):
            settings = {'fexRayTracing': True, 'fexDLSS': dlss, 'fexMetalFXScale': 'off'}
            with self.subTest(dlss=dlss), patch.object(graphics, 'read_settings', return_value=settings), \
                    patch.object(metalfx, 'fanless_macbook_air', return_value=True):
                env = {}
                with contextlib.redirect_stdout(io.StringIO()):
                    metalfx.configure_launch('default', env, 'fex-mullion')
                self.assertEqual(env[metalfx.ENVIRONMENT], scale)
                self.assertEqual(env[features.ENVIRONMENT['dlss']], dlss_env)
                self.assertEqual(env[features.ENVIRONMENT['rtx']], '1')
        # a Mac with a fan still swaps the spatial scaler for DLSS whenever ray tracing is on
        settings = {'fexRayTracing': True, 'fexDLSS': False, 'fexMetalFXScale': 'off'}
        with patch.object(graphics, 'read_settings', return_value=settings), \
                patch.object(metalfx, 'fanless_macbook_air', return_value=False):
            env = {}
            with contextlib.redirect_stdout(io.StringIO()):
                metalfx.configure_launch('default', env, 'fex-vkd3d')
        self.assertEqual((env[metalfx.ENVIRONMENT], env[features.ENVIRONMENT['dlss']]), ('off', '1'))

    def test_mullion_lanes_stage_the_signed_core_ngx_checks(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(features.metalsharp, 'installed_root', return_value=Path(folder)):
            root = Path(folder)
            for lane, name in (('lib/mullion/aarch64-windows', 'lane'), ('lib/wine/aarch64-windows', 'signed'),
                               ('lib/dxmt/x86_64-windows', 'lane'), ('lib/wine/x86_64-windows', 'signed')):
                (root / lane).mkdir(parents=True, exist_ok=True)
                (root / lane / 'nvngx.dll').write_text(name)
            core, _ = features.ngx_sources('fex-mullion', {})
            self.assertEqual(core, root / 'lib/wine/aarch64-windows/nvngx.dll')
            core, _ = features.ngx_sources('dxmt', {'DXMT_RUNTIME_DIR': str(root / 'lib/dxmt')})
            self.assertEqual(core, root / 'lib/wine/x86_64-windows/nvngx.dll')
            (root / 'lib/wine/x86_64-windows/nvngx.dll').unlink()
            core, _ = features.ngx_sources('dxmt', {'DXMT_RUNTIME_DIR': str(root / 'lib/dxmt')})
            self.assertEqual(core, root / 'lib/dxmt/x86_64-windows/nvngx.dll')

    def test_dlss_stages_only_selected_lanes_core_and_rtx_follows_the_profile(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(features.metalsharp, 'installed_root', return_value=Path(folder)):
            root = Path(folder)
            (root / 'lib/wine/aarch64-windows').mkdir(parents=True)
            (root / 'lib/wine/aarch64-windows/nvapi64.dll').write_text('mullion-nvapi')
            for lane in ('lib/mullion/aarch64-windows', 'lib/vkd3d-proton/x86_64-windows'):
                (root / lane).mkdir(parents=True)
                for name in ('nvngx.dll', 'nvapi64.dll'):
                    (root / lane / name).write_text(lane)
            for backend in ('fex-mullion', 'fex-vkd3d'):
                stage = root / backend
                stage.mkdir()
                env = {features.ENVIRONMENT['dlss']: '1', features.ENVIRONMENT['rtx']: '1'}
                with contextlib.redirect_stdout(io.StringIO()):
                    metalfx.prepare(backend, stage, env)
                lane = 'mullion/aarch64-windows' if backend == 'fex-mullion' else 'vkd3d-proton/x86_64-windows'
                self.assertEqual((stage / 'nvngx.dll').resolve(), (root / 'lib' / lane / 'nvngx.dll').resolve())
                self.assertEqual((stage / '_nvngx.dll').resolve(), (stage / 'nvngx.dll').resolve())
                self.assertEqual(env['MULLION_D3D12_RAYTRACING'], '1')
                if backend == 'fex-vkd3d':
                    # VKD3D follows the RTX toggle (MoltenVK's ray tracing) and renders DLSS at Performance scale.
                    self.assertEqual(env['MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING'], '1')
                    self.assertEqual(env['METALSHARP_DLSS_SCALE'], 'performance')
                self.assertIn('gpu.vendorId = 10de', Path(env['WINEMAC_CONFIG_FILE']).read_text())
                self.assertEqual(env['MULLION_ENABLE_NVEXT'], '1')
            stage = root / 'off'
            stage.mkdir()
            env = {'MULLION_D3D12_RAYTRACING': '1', 'MULLION_ENABLE_NVEXT': '1', 'WINEMAC_CONFIG_FILE': 'old'}
            with contextlib.redirect_stdout(io.StringIO()):
                metalfx.prepare('fex-mullion', stage, env)
            self.assertFalse((stage / 'nvngx.dll').exists())
            self.assertEqual(env['MULLION_D3D12_RAYTRACING'], '0')
            self.assertEqual(env['MULLION_ENABLE_NVEXT'], '0')
            self.assertIn('nvngx,_nvngx,nvapi64=d', env['WINEDLLOVERRIDES'])
            self.assertNotIn('WINEMAC_CONFIG_FILE', env)
