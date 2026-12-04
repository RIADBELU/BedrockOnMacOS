"""Graphics preferences must not move saves or change runtime/account scope."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_graphics as graphics
import launcher_gptk as gptk3
import launcher_profiles as profiles
import launcher_profile_lifecycle as lifecycle
import launcher_accounts as accounts
import launcher_service as service
import launcher_uwp as uwp
import launcher_runtime_compat as runtime_compat
import launcher_presence as presence
import io
from contextlib import redirect_stderr


class GraphicsTests(unittest.TestCase):
    def setUp(self):
        # These tests assume a macOS that allows every renderer (GPTK 4 needs 27); tests of other versions patch it
        # again themselves. Without this the default renderer depends on the Mac running the tests.
        mac_ver = patch('platform.mac_ver', return_value=('27.0.1', (), 'arm64'))
        mac_ver.start()
        self.addCleanup(mac_ver.stop)
        requirements = patch.object(service, 'require_rosetta')
        requirements.start(); self.addCleanup(requirements.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        for module in (profiles, accounts, gptk3):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Graphics test')

    def test_selection_is_per_profile_and_retains_runtime_data_and_future_preferences(self):
        other = profiles.create_profile('Other')
        prefix = Path(self.profile['prefixes']['gamehub-fex'])
        prefix.mkdir(parents=True)
        save = prefix / 'retained-world'
        save.write_bytes(b'precious legacy data')
        metadata = self.data / 'profiles' / self.profile['id'] / 'profile.json'
        original = metadata.read_bytes()
        path = graphics.settings_path(self.profile['id'])
        profiles.atomic_json(path, {'futureSetting': True})
        graphics.save_backend(self.profile['id'], 'd3dmetal')
        self.assertEqual(json.loads(path.read_text()), {'futureSetting': True, 'graphicsBackend': 'd3dmetal'})
        self.assertEqual(metadata.read_bytes(), original)
        self.assertEqual(save.read_bytes(), b'precious legacy data')
        self.assertEqual(graphics.read_backend(other['id']), 'd3dmetal')
        self.assertFalse(graphics.settings_path(other['id']).exists())
        self.assertEqual(profiles.SUPPORTED_ENGINES, ('mcsoda-x64', 'metalsharp-fex'))
        self.assertIn('gamehub-fex', profiles.find_profile(self.profile['id'])['prefixes'])




    def test_app_wide_compatibility_preserves_profile_backend(self):
        self.assertFalse(runtime_compat.enabled())
        graphics.save_backend(self.profile['id'], 'd3dmetal')
        before = graphics.settings_path(self.profile['id']).read_bytes()
        runtime_compat.save(True)
        self.assertTrue(runtime_compat.enabled())
        self.assertEqual(graphics.settings_path(self.profile['id']).read_bytes(), before)
        runtime_compat.save(False)
        self.assertFalse(runtime_compat.enabled())

    def test_each_renderer_uses_its_complete_pair_and_clears_inherited_graphics(self):
        for backend in (b for b in graphics.BACKENDS if b not in (*graphics.INTEL_BACKENDS, 'fex-vkd3d')):
            plan = graphics.runtime_plan(backend, self.data)
            for name in plan['missing']:
                if name == 'GPTK 3.0 stable version metadata':
                    continue
                path = Path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'component')
            if backend == 'd3dmetal-gptk3':
                import plistlib
                (gptk3.installed_root() / gptk3.VERSION_PLIST).write_bytes(plistlib.dumps({'CFBundleVersion': '3.0'}))
            env = {'WINE_GPTK_LIBD3DSHARED_PATH': 'old-gptk', 'WINEDLLPATH': 'old-gptk',
                   'WINE_SONAME_LIBVULKAN': 'old-vulkan', 'VK_ICD_FILENAMES': 'inherited-driver', 'KEEP': 'yes',
                   'D3DM_ENABLE_METALFX': '1', 'BOM_PROBE_METALFX': '1', 'BOM_METALFX_TRACE': '1',
                   'BOM_METALFX_PRIVATE_OUTPUT': '1', 'D3DM_VENDOR_ID': '0x10de',
                   'D3DM_DEVICE_ID': '0x2684', 'BOM_PROBE_NVIDIA_IDENTITY': '1'}
            configured = graphics.apply_environment(backend, env, self.data)
            self.assertEqual(env['KEEP'], 'yes')
            if backend.startswith('fex-'):
                self.assertEqual(env['GRAPHICS_BACKEND'], 'vkd3d' if backend == 'fex-vkd3d' else 'dxmt')
                self.assertNotEqual(env.get('WINE_SONAME_LIBVULKAN'), 'old-vulkan')
                self.assertNotIn('WINE_GPTK_LIBD3DSHARED_PATH', env)
                self.assertNotIn('WINEDLLPATH_PREPEND', env)
                continue
            self.assertNotIn('VK_ICD_FILENAMES', env)
            self.assertNotIn('CX_APPLEGPTK_LIBD3DSHARED_PATH', env)
            self.assertEqual(env['WINEDLLPATH_PREPEND'], env['WINEDLLPATH'])
            self.assertNotIn('WINE_SONAME_LIBVULKAN', env)
            self.assertNotIn('D3DM_ENABLE_METALFX', env)
            self.assertNotIn('BOM_PROBE_METALFX', env)
            self.assertNotIn('BOM_METALFX_TRACE', env)
            self.assertNotIn('BOM_METALFX_PRIVATE_OUTPUT', env)
            self.assertNotIn('D3DM_VENDOR_ID', env)
            self.assertNotIn('D3DM_DEVICE_ID', env)
            self.assertNotIn('BOM_PROBE_NVIDIA_IDENTITY', env)
            if backend == 'dxmt':
                self.assertNotIn('WINE_GPTK_LIBD3DSHARED_PATH', env)
                self.assertEqual(env['CX_ACTIVE_GRAPHICS_BACKEND'], 'dxmt')
                # Rosetta's Mullion serves DirectX 12 and 11 from its matched lane
                self.assertIn('d3d12,d3d12core,d3d11,dxgi,d3d10core,winemetal=b', configured['overrides'])
                self.assertNotIn('d3d12,d3d12core=d', configured['overrides'])
                self.assertIn('amd_ags_x64=d', configured['overrides'])
                self.assertEqual(configured['native'], {})
                # and DirectX 11 alone where a launch asks for it
                d3d11 = graphics.runtime_plan('dxmt', self.data, d3d11_only=True)
                self.assertIn('d3d12,d3d12core=d', d3d11['overrides'])
                self.assertIn('d3d11,dxgi,d3d10core,winemetal=b', d3d11['overrides'])
                continue
            self.assertIn('WINE_GPTK_LIBD3DSHARED_PATH', env)
            pair = Path(env['WINEDLLPATH']).parent
            self.assertEqual(Path(env['WINE_GPTK_LIBD3DSHARED_PATH']).parent.parent, pair)
            self.assertEqual(pair, gptk3.installed_root() if backend.endswith('gptk3') else self.data / 'downloads/gptk-4.0-3')

    def test_intel_renderers_use_bundled_vulkan_and_never_enable_ray_tracing(self):
        engine = self.data / 'engines' / graphics.ENGINE_VERSION
        dxvk = engine / 'share/metalsharp/vkd3d/dxvk/x86_64-windows'
        vkd3d = engine / 'share/metalsharp/vkd3d/vkd3d-proton/x86_64-windows'
        vulkan = engine / 'lib/wine/x86_64-unix/libvulkan.1.dylib'
        icd = engine / 'lib/moltenvk-vkmt/MoltenVK_icd.json'
        moltenvk = icd.parent / 'libMoltenVK.dylib'
        for folder, names in ((dxvk, ('d3d11.dll', 'd3d10core.dll', 'dxgi.dll')),
                              (vkd3d, ('d3d12.dll', 'd3d12core.dll', 'dxgi.dll'))):
            folder.mkdir(parents=True, exist_ok=True)
            for name in names:
                (folder / name).touch()
        vulkan.parent.mkdir(parents=True, exist_ok=True)
        vulkan.touch()
        icd.parent.mkdir(parents=True, exist_ok=True)
        moltenvk.touch()
        icd.write_text(json.dumps({'ICD': {'library_path': './libMoltenVK.dylib'}}))
        with patch.object(graphics, 'is_intel_mac', return_value=True):
            self.assertEqual(graphics.default_backend(), 'intel-vkd3d')
            for backend, expected in (
                    ('intel-vkd3d', ('d3d12.dll', 'd3d12core.dll', 'dxgi.dll')),
                    ('intel-dxvk', ('d3d11.dll', 'd3d10core.dll', 'dxgi.dll'))):
                plan = graphics.runtime_plan(backend, self.data)
                self.assertTrue(plan['available'])
                self.assertEqual(set(plan['native']), set(expected))
                self.assertEqual(plan['environment']['WINE_SONAME_LIBVULKAN'], str(vulkan))
                self.assertEqual(plan['environment']['VK_DRIVER_FILES'], str(icd))
                self.assertEqual(graphics.resolve_vulkan_icd_library(icd, engine), moltenvk.resolve())
                self.assertEqual(plan['environment']['MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING'], '0')
                env = {'D3DM_ENABLE_METALFX': '1', 'VKD3D_CONFIG': 'dxr'}
                graphics.apply_environment(backend, env, self.data)
                self.assertNotIn('D3DM_ENABLE_METALFX', env)
                self.assertNotIn('VKD3D_CONFIG', env)
                self.assertEqual(env['MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING'], '0')
            with self.assertRaisesRegex(ValueError, 'Direct3D 12'):
                graphics.runtime_plan('intel-vkd3d', self.data, d3d11_only=True)
            icd.write_text(json.dumps({'ICD': {'library_path': '../../../../outside.dylib'}}))
            plan = graphics.runtime_plan('intel-vkd3d', self.data)
            self.assertFalse(plan['available'])
            self.assertTrue(any('invalid bundled MoltenVK library path' in item for item in plan['missing']))
        with patch.object(graphics, 'is_intel_mac', return_value=False):
            plan = graphics.runtime_plan('intel-dxvk', self.data)
            self.assertFalse(plan['available'])
            self.assertIn('Intel x86_64 build required', plan['missing'])

    def test_packaged_intel_mode_uses_bundle_architecture_not_host_hardware(self):
        with patch.object(graphics, 'PACKAGED', True), \
                patch.object(graphics, 'BUNDLE_ARCHITECTURE', 'x86_64'), \
                patch.object(graphics, 'is_intel_mac', return_value=False), \
                patch.object(uwp, 'rosetta_available', return_value=True), \
                patch.object(uwp, 'fex_available', return_value=True), \
                patch.dict('os.environ', {'BOM_UWP_PROTOTYPE': '1'}):
            self.assertTrue(graphics.is_intel_build())
            self.assertEqual(graphics.default_backend(), 'intel-vkd3d')
            profiles.atomic_json(graphics.settings_path(self.profile['id']), {'graphicsBackend': 'intel-dxvk'})
            self.assertEqual(graphics.read_backend(self.profile['id']), 'intel-vkd3d')
            dxvk = graphics.runtime_plan('intel-dxvk', self.data)
            self.assertFalse(dxvk['available'])
            self.assertIn('geometryShader', dxvk['description'])
            vkd3d = graphics.runtime_plan('intel-vkd3d', self.data)
            self.assertFalse(vkd3d['available'])
            self.assertIn('12_1', vkd3d['description'])
            env = {'KEEP': 'yes'}
            with self.assertRaisesRegex(RuntimeError, '12_1'):
                graphics.apply_environment('intel-vkd3d', env, self.data)
            self.assertEqual(env, {'KEEP': 'yes'})
            self.assertFalse(uwp.available())
            self.assertFalse(uwp.enabled())
            self.assertIn('This renderer is unavailable in the Intel x86_64 build',
                          graphics.runtime_plan('d3dmetal', self.data)['missing'])
            self.assertIn('This renderer is unavailable in the Intel x86_64 build',
                          graphics.runtime_plan('fex-vkd3d', self.data)['missing'])
            with self.assertRaisesRegex(RuntimeError, 'supported by this Blockintosh build'):
                graphics.save_backend(self.profile['id'], 'd3dmetal')
            with self.assertRaisesRegex(RuntimeError, 'geometryShader'):
                graphics.save_backend(self.profile['id'], 'intel-dxvk')
            with self.assertRaisesRegex(RuntimeError, '12_1'):
                graphics.save_backend(self.profile['id'], 'intel-vkd3d')
            with self.assertRaisesRegex(RuntimeError, 'not supported in the Intel x86_64 build'):
                uwp.resolve_backend('d3dmetal-gptk3')

    def test_missing_components_fail_before_changing_environment(self):
        env = {'KEEP': 'yes'}
        with self.assertRaisesRegex(RuntimeError, 'Missing D3DMETAL'):
            graphics.apply_environment('d3dmetal', env, self.data)
        self.assertEqual(env, {'KEEP': 'yes'})

    def test_dxmt_selection_roundtrip_and_missing_components(self):
        graphics.save_backend(self.profile['id'], 'dxmt')
        self.assertEqual(graphics.read_backend(self.profile['id']), 'dxmt')
        self.assertEqual(graphics.canonical_backend('dxmt'), 'dxmt')
        for packaged, relative in ((False, 'engines/' + graphics.ENGINE_VERSION), (True, 'wine')):
            with patch.object(graphics, 'PACKAGED', packaged):
                plan = graphics.runtime_plan('dxmt', self.data)
            self.assertFalse(plan['available'])
            self.assertTrue(plan['experimental'])
            self.assertEqual(plan['components'], [str(self.data / relative / 'lib/wine')])
            self.assertTrue(any(path.endswith('winemetal.so') for path in plan['missing']))
        env = {'WINE_GPTK_LIBD3DSHARED_PATH': 'inherited'}
        with self.assertRaisesRegex(RuntimeError, 'Missing DXMT'):
            graphics.apply_environment('dxmt', env, self.data)
        self.assertEqual(env, {'WINE_GPTK_LIBD3DSHARED_PATH': 'inherited'})

    def test_macos27_uses_gptk4_metal3_without_mixing_runtime_generations(self):
        for version in ('27.0.1', '28.0'):
            with patch.object(graphics.platform, 'mac_ver', return_value=(version, (), 'arm64')):
                plan = graphics.runtime_plan('d3dmetal', self.data)
            self.assertEqual(plan['environment']['D3DM_MTL4'], '0')
            self.assertIn('Metal 3 compatibility', plan['description'])
            self.assertTrue(all('gptk-4.0-3' in path for path in plan['components']))
            self.assertIn('gptk-4.0-3', plan['environment']['WINE_GPTK_LIBD3DSHARED_PATH'])
        for version in ('26.5.2', ''):
            with patch.object(graphics.platform, 'mac_ver', return_value=(version, (), 'arm64')):
                self.assertNotIn('D3DM_MTL4', graphics.runtime_plan('d3dmetal', self.data)['environment'])

    def test_inherited_metal4_cannot_reenable_corrupt_ui_on_normal_launch(self):
        with patch.object(graphics.platform, 'mac_ver', return_value=('27.0.1', (), 'arm64')):
            plan = graphics.runtime_plan('d3dmetal', self.data)
            for name in plan['missing']:
                path = Path(name); path.parent.mkdir(parents=True, exist_ok=True); path.touch()
            env = {'D3DM_MTL4': '1'}
            graphics.apply_environment('d3dmetal', env, self.data)
            self.assertEqual(env['D3DM_MTL4'], '0')
            graphics.apply_environment('d3dmetal', env, self.data, metal4=True)
            self.assertEqual(env['D3DM_MTL4'], '1')
        with patch.object(graphics.platform, 'mac_ver', return_value=('26.5.2', (), 'arm64')):
            graphics.apply_environment('d3dmetal', env, self.data)
            self.assertNotIn('D3DM_MTL4', env)
        self.assertNotIn('D3DM_MTL4', graphics.runtime_plan('d3dmetal-gptk3')['environment'])
        with self.assertRaisesRegex(ValueError, 'requires GPTK 4'):
            graphics.runtime_plan('d3dmetal-gptk3', metal4=True)

    def test_native_components_are_staged_per_launch_without_changing_prefix(self):
        plan = {'native': {name: str(self.data / name) for name in ('dxgi.dll', 'd3d12.dll', 'd3d12core.dll')}}
        for source in plan['native'].values():
            path = Path(source)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'native DLL')
        stage = self.data / 'stage'
        stage.mkdir()
        graphics.stage_native(plan, stage)
        self.assertEqual(set(path.name for path in stage.iterdir()), {'dxgi.dll', 'd3d12.dll', 'd3d12core.dll'})
        for name, source in plan['native'].items():
            self.assertTrue((stage / name).is_symlink())
            self.assertEqual((stage / name).resolve(), Path(source).resolve())

    def test_native_staging_preserves_game_dlls_and_checks_all_before_writing(self):
        plan = {'native': {name: str(self.data / name) for name in ('dxgi.dll', 'd3d12.dll', 'd3d12core.dll')}}
        for source in plan['native'].values():
            path = Path(source)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'native DLL')
        stage = self.data / 'stage'
        stage.mkdir()
        original = stage / 'D3D12CORE.DLL'
        original.write_bytes(b'game DLL')
        with self.assertRaisesRegex(RuntimeError, 'already contains'):
            graphics.stage_native(plan, stage)
        self.assertEqual(list(stage.iterdir()), [original])
        self.assertEqual(original.read_bytes(), b'game DLL')


    def test_saved_unknown_backend_is_not_silently_replaced(self):
        profiles.atomic_json(graphics.settings_path(self.profile['id']), {'graphicsBackend': 'unknown'})
        with self.assertRaisesRegex(RuntimeError, 'unknown graphics'):
            graphics.read_backend(self.profile['id'])

    def test_symlink_is_not_written_through(self):
        target = self.data / 'untouched.json'
        target.write_text('{}')
        graphics.settings_path(self.profile['id']).symlink_to(target)
        with self.assertRaises(RuntimeError):
            graphics.save_backend(self.profile['id'], 'd3dmetal')
        self.assertEqual(target.read_text(), '{}')

    def test_archive_roundtrip_preserves_graphics_and_old_archives_get_baseline(self):
        archive = self.data / 'test.bomprofile'
        graphics.save_backend(self.profile['id'], 'd3dmetal')
        runtime_compat.save(True)
        presence.save(self.profile['id'], False)
        with patch.object(lifecycle, 'stop_profile'):
            lifecycle.archive_profile(self.profile['id'], archive)
        restored = lifecycle.restore_profile(archive)
        self.assertEqual(graphics.read_backend(restored['id']), 'd3dmetal')
        self.assertTrue(runtime_compat.enabled())
        self.assertFalse(presence.enabled(restored['id']))
        self.assertEqual(accounts.selection(restored['id']), 'offline')
        import zipfile
        old = self.data / 'old.bomprofile'
        with zipfile.ZipFile(old, 'w') as output:
            output.writestr('profile.json', json.dumps({'format': 'BedrockOnMacOS-profile', 'version': 1, 'name': 'Old'}))
        restored_old = lifecycle.restore_profile(old)
        self.assertEqual(graphics.read_backend(restored_old['id']), 'd3dmetal')
        self.assertTrue(runtime_compat.enabled())
        self.assertTrue(presence.enabled(restored_old['id']))

    def test_service_refuses_legacy_runtime_before_opening_a_prefix(self):
        for runtime in ('gamehub-fex', 'gamehub-10'):
            with patch.object(sys, 'argv', ['launcher_service', '--runtime', runtime, 'status']), \
                    patch.object(service, 'find_profile') as find, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    service.main()
                self.assertEqual(failure.exception.code, 2)
                find.assert_not_called()

    def test_store_sign_in_required_never_prepares_xbox_credentials_or_starts_wine(self):
        binary = self.data / 'xodus'; binary.write_bytes(b'BOM_XODUS_PROFILE')
        for backend in ('dxvk', 'dxmt', 'd3dmetal-gptk4b3', 'd3dmetal'):
            with patch.object(service, 'DATA', self.data), patch.object(service, 'XODUS', binary), \
                    patch.object(service, 'game_running', return_value=False), \
                    patch.object(service, 'game_record', return_value={'edition': 'preview'}), \
                    patch.object(accounts, 'store_status', return_value={'saved': False, 'available': True}), \
                    patch.object(service.xbox, 'prepare_launch') as prepare, \
                    patch.object(service.subprocess, 'run') as launch, \
                    patch.object(sys, 'argv', ['launcher_service', '--profile', self.profile['id'],
                                              'play', '--graphics-backend', backend]):
                with self.assertRaisesRegex(RuntimeError, 'Microsoft Store sign-in'):
                    service.main()
                prepare.assert_not_called()
                launch.assert_not_called()


    def test_launch_check_uses_current_account_scope_and_unknown_status_is_not_ready(self):
        account = accounts.add(); accounts.select(account)
        with patch.object(service, 'game_record', return_value={'edition': 'preview'}), \
                patch.object(accounts, 'store_status', return_value={'saved': False, 'available': False}) as status:
            result = service.launch_check(self.profile['id'], self.data)
        status.assert_called_once_with(account)
        self.assertFalse(result['ready'])
        self.assertEqual(result['effectiveAccount'], account)
        self.assertEqual(result['storeScope'], account)
        self.assertNotIn('token', json.dumps(result).lower())

    def test_gptk4_never_advertises_ray_tracing_and_gptk3_is_untouched(self):
        # GPTK 4 aborts while building acceleration structures, so the game
        # must not be offered the setting; an inherited value cannot re-enable it.
        for backend, expected in (('d3dmetal', '0'), ('d3dmetal-gptk3', None), ('dxmt', None)):
            with self.subTest(backend=backend):
                plan = graphics.runtime_plan(backend)
                self.assertEqual(plan['environment'].get('D3DM_SUPPORT_DXR'), expected)
        # Probes may still re-advertise it deliberately.
        self.assertIsNone(graphics.runtime_plan('d3dmetal', dxr=True)['environment'].get('D3DM_SUPPORT_DXR'))
        # An inherited value is cleared before the renderer is selected.
        for name in graphics.runtime_plan('d3dmetal', self.data)['missing']:
            path = Path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'component')
        env = {'D3DM_SUPPORT_DXR': '1'}
        graphics.apply_environment('d3dmetal', env, self.data)
        self.assertEqual(env['D3DM_SUPPORT_DXR'], '0')
        env = {'D3DM_SUPPORT_DXR': '1'}
        graphics.apply_environment('d3dmetal', env, self.data, dxr=True)
        self.assertNotIn('D3DM_SUPPORT_DXR', env)

    def test_each_gptk_follows_its_ray_tracing_preference(self):
        # dxr is the profile's preference: on offers DXR, off refuses it, on either GPTK
        for backend in ('d3dmetal', 'd3dmetal-gptk3'):
            with self.subTest(backend=backend):
                self.assertIsNone(graphics.runtime_plan(backend, dxr=True)['environment'].get('D3DM_SUPPORT_DXR'))
                self.assertEqual(graphics.runtime_plan(backend, dxr=False)['environment'].get('D3DM_SUPPORT_DXR'), '0')
        import launcher_metalfx as gptk
        with mock.patch.object(graphics, 'read_settings', return_value={}):
            self.assertFalse(gptk.ray_tracing('default', 'd3dmetal'))
            self.assertTrue(gptk.ray_tracing('default', 'd3dmetal-gptk3'))
        with mock.patch.object(graphics, 'read_settings', return_value={'gptk4RayTracing': True, 'gptk3RayTracing': False}):
            self.assertTrue(gptk.ray_tracing('default', 'd3dmetal'))
            self.assertFalse(gptk.ray_tracing('default', 'd3dmetal-gptk3'))
        with self.assertRaises(ValueError):
            gptk.ray_tracing('default', 'dxmt')

    def test_gptk_metalfx_scale_reaches_wine_and_the_metal_helper_only_on_gptk(self):
        import launcher_metalfx as gptk
        with mock.patch.object(graphics, 'read_settings', return_value={'gptkMetalFXScale': '1.75'}):
            for backend in ('d3dmetal', 'd3dmetal-gptk3'):
                env = {}
                gptk.configure_launch('default', env, backend)
                self.assertEqual(env['BOM_METALFX_SPATIAL_FACTOR'], '1.75')
                self.assertIn('d3d12.metalSpatialUpscaleFactor=1.75', env['D3DMETAL_METALFX_CONFIG'])
                self.assertEqual(env['BOM_METALFX_SHARPNESS'], '0.1')  # automatic: 10% at 1.75x
            # another renderer neither gets the factor nor inherits one
            env = {'BOM_METALFX_SPATIAL_FACTOR': '2', 'D3DMETAL_METALFX_CONFIG': 'x'}
            gptk.configure_launch('default', env, 'dxmt')
            self.assertEqual(env, {})
        with mock.patch.object(graphics, 'read_settings', return_value={}):
            env = {'BOM_METALFX_SPATIAL_FACTOR': '2'}
            gptk.configure_launch('default', env, 'd3dmetal')
            self.assertEqual(env, {'BOM_GPTK_METALFX_SCALE': 'off'})

    def test_gptk_automatic_sharpening_follows_the_scale_and_a_chosen_amount_wins(self):
        import launcher_metalfx as gptk
        for scale, expected in (('1.5', '0'), ('1.75', '0.1'), ('2', '0.15')):
            with mock.patch.object(graphics, 'read_settings', return_value={'gptkMetalFXScale': scale}):
                env = {}
                gptk.configure_launch('default', env, 'd3dmetal')
                self.assertEqual(env['BOM_METALFX_SHARPNESS'], expected)
        with mock.patch.object(graphics, 'read_settings', return_value={'gptkMetalFXScale': '2', 'gptkMetalFXSharpness': '15'}):
            env = {}
            gptk.configure_launch('default', env, 'd3dmetal-gptk3')
            self.assertEqual(env['BOM_METALFX_SHARPNESS'], '0.15')
        with mock.patch.object(graphics, 'read_settings', return_value={'gptkMetalFXScale': '2', 'gptkMetalFXSharpness': '65'}):
            self.assertEqual(gptk.sharpness('default'), 'auto')

    def test_gptk_spatial_factor_and_dlss_turn_each_other_off(self):
        import launcher_metalfx as gptk
        with mock.patch.object(graphics, 'save_settings') as save:
            gptk.save_scale('default', '2')
            save.assert_called_with('default', {'gptkMetalFXScale': '2', 'gptkDLSS': False})
            gptk.save('default', True)
            save.assert_called_with('default', {'gptkDLSS': True, 'gptkMetalFXScale': 'off'})
            with self.assertRaises(ValueError):
                gptk.save_scale('default', '3')

    def test_gptk_metalfx_turns_the_games_own_upscaling_off(self):
        import launcher_content as content
        import launcher_metalfx as gptk
        options = Path(self.data) / 'options.txt'
        options.write_bytes(b'gfx_vsync:1\r\ngfx_upscaling:1\r\nupscaling_mode:1\r\n')
        with mock.patch.object(content, 'options_files', return_value=[options]):
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'dxmt', {'BOM_METALFX_SPATIAL_FACTOR': '2'}), 0)
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'd3dmetal', {}), 0)
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'd3dmetal', {'BOM_METALFX_SPATIAL_FACTOR': '2'}), 1)
            self.assertEqual(options.read_bytes(), b'gfx_vsync:1\r\ngfx_upscaling:0\r\nupscaling_mode:1\r\n')
            self.assertEqual(len(list(Path(self.data).glob('options.before-launcher-*.txt'))), 1)
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'd3dmetal-gptk3', {'BOM_METALFX_SPATIAL_FACTOR': '2'}), 0)
            # another launch turns it back on, once, where the launcher turned it off
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'dxmt', {}), 1)
            self.assertIn(b'gfx_upscaling:1', options.read_bytes())
            self.assertFalse((Path(self.data) / gptk.UPSCALING_MARKER).exists())
            # the player's own choice is left alone
            options.write_bytes(b'gfx_upscaling:0\n')
            self.assertEqual(gptk.prepare_options('prefix', 'release', 'dxmt', {}), 0)
            self.assertEqual(options.read_bytes(), b'gfx_upscaling:0\n')

    def test_every_mullion_launch_carries_the_shader_metal_version(self):
        self.assertEqual(graphics.with_mullion_shader_version(None), 'mullion.shaderMetalVersion=320')
        self.assertEqual(graphics.with_mullion_shader_version('dxgi.customVendorId=10de'),
                         'dxgi.customVendorId=10de;mullion.shaderMetalVersion=320')
        self.assertEqual(graphics.with_mullion_shader_version('mullion.shaderMetalVersion=310'), 'mullion.shaderMetalVersion=310')
        for backend in ('dxmt', 'fex-mullion'):
            plan = {'id': backend, 'missing': [], 'environment': {}, 'components': []}
            with mock.patch.object(graphics, 'runtime_plan', return_value=plan):
                env = {}
                graphics.apply_environment(backend, env, self.data)
                self.assertIn('mullion.shaderMetalVersion=320', env['MULLION_CONFIG'])
                self.assertEqual(env['MULLION_D3D12_METAL4'], '0')  # the Metal 3 renderer
                self.assertNotIn('METALSHARP_METAL_VERSION', env)
        plan = {'id': 'fex-vkd3d', 'missing': [], 'environment': {}, 'components': []}
        with mock.patch.object(graphics, 'runtime_plan', return_value=plan):
            env = {'MULLION_D3D12_METAL4': '0'}
            graphics.apply_environment('fex-vkd3d', env, self.data)
            self.assertEqual(env['METALSHARP_METAL_VERSION'], '3')  # MoltenVK on Metal 3, MSL 3.2
            self.assertNotIn('MULLION_D3D12_METAL4', env)
        plan = {'id': 'd3dmetal', 'missing': [], 'environment': {}, 'components': []}
        with mock.patch.object(graphics, 'runtime_plan', return_value=plan):
            env = {'MULLION_D3D12_METAL4': '0', 'METALSHARP_METAL_VERSION': '3'}
            graphics.apply_environment('d3dmetal', env, self.data)
            self.assertNotIn('MULLION_CONFIG', env)
            self.assertNotIn('MULLION_D3D12_METAL4', env)
            self.assertNotIn('METALSHARP_METAL_VERSION', env)


if __name__ == '__main__':
    unittest.main()
