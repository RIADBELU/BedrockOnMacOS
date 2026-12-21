"""Blockintosh Intel: Blockintosh Wine Intel's DXVK and VKD3D-Proton lanes, apart from Apple silicon's renderers."""
import hashlib
import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_graphics as graphics
import launcher_metalsharp as runtime
import launcher_profiles as profiles
import launcher_accounts as accounts
import launcher_paths as paths
import launcher_service as service
import launcher_uwp as uwp

LANE = 'share/blockintosh/vkd3d/x86_64-windows'


def intel_runtime(root):
    """The files the Intel lanes check, in a source checkout's engines folder."""
    engine = Path(root) / 'engines' / graphics.ENGINE_VERSION
    names = ['lib/wine/x86_64-windows/' + name for name in ('d3d9.dll', 'd3d10core.dll', 'd3d11.dll', 'dxgi.dll')]
    names += ['lib/libMoltenVK.dylib', 'lib/moltenvk-vkmt/libMoltenVK.dylib']
    names += [LANE + '/' + name for name in graphics.INTEL_VKD3D_DLLS]
    for name in names:
        (engine / name).parent.mkdir(parents=True, exist_ok=True)
        (engine / name).write_bytes(b'component')
    return engine


class IntelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        for target, value in ((graphics, 'INTEL'), (service, 'INTEL'), (uwp, 'INTEL')):
            scope = patch.object(target, value, True)
            scope.start(); self.addCleanup(scope.stop)
        for name, value in (('SELECTABLE_BACKENDS', graphics.INTEL_BACKENDS), ('DEFAULT', 'intel-dxvk'),
                            ('PACKAGED', False)):
            scope = patch.object(graphics, name, value)
            scope.start(); self.addCleanup(scope.stop)
        for module in (profiles, accounts):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.profile = profiles.create_profile('Intel test')
        self.engine = intel_runtime(self.data)

    def vendors(self, vendors):
        scope = patch.object(graphics, 'gpu_vendors', return_value=set(vendors))
        scope.start(); self.addCleanup(scope.stop)

    def test_intel_lists_only_its_own_renderers_and_defaults_to_dxvk(self):
        self.vendors({graphics.AMD_VENDOR, graphics.INTEL_VENDOR})
        with patch.object(graphics, 'RUNTIME_ROOT', self.data):
            listed = graphics.available_backends()
            self.assertEqual([row['id'] for row in listed], ['intel-dxvk', 'intel-vkd3d'])
            self.assertTrue(all(row['available'] for row in listed))
            # GPTK, Mullion and FEX are Apple silicon's
            for backend in graphics.APPLE_SILICON_BACKENDS:
                plan = graphics.runtime_plan(backend, self.data)
                self.assertFalse(plan['available'])
                self.assertIn('Apple silicon', plan['missing'][0])
        self.assertEqual(graphics.default_backend(), 'intel-dxvk')
        self.assertEqual(graphics.read_backend(self.profile['id']), 'intel-dxvk')

    def test_dxvk_is_wines_direct3d_11_without_direct3d_12(self):
        env = {'BLOCKINTOSH_MOLTENVK': 'inherited', 'WINE_SONAME_LIBVULKAN': 'inherited', 'KEEP': 'yes'}
        plan = graphics.apply_environment('intel-dxvk', env, self.data)
        self.assertEqual(plan['native'], {})
        self.assertIn('d3d9,d3d10core,d3d11,dxgi=b', plan['overrides'])
        self.assertIn('d3d12,d3d12core=d', plan['overrides'])
        self.assertNotIn('BLOCKINTOSH_MOLTENVK', env)
        self.assertNotIn('WINE_SONAME_LIBVULKAN', env)
        self.assertEqual(env['KEEP'], 'yes')
        with self.assertRaises(ValueError):
            graphics.runtime_plan('intel-dxvk', self.data, dxr=True)

    def test_vkd3d_stages_its_lane_as_native_on_metalvulkans_moltenvk(self):
        self.vendors({graphics.AMD_VENDOR, graphics.INTEL_VENDOR})
        env = {}
        plan = graphics.apply_environment('intel-vkd3d', env, self.data)
        self.assertEqual(plan['overrides'], ['d3d12,d3d12core,dxgi,d3d11,d3d10core=n'])
        self.assertEqual(set(plan['native']), set(graphics.INTEL_VKD3D_DLLS))
        for name, source in plan['native'].items():
            self.assertEqual(Path(source), self.engine / LANE / name)
        self.assertEqual(env['BLOCKINTOSH_MOLTENVK'], str(self.engine / 'lib/moltenvk-vkmt/libMoltenVK.dylib'))
        stage = self.data / 'stage'; stage.mkdir()
        graphics.stage_native(plan, stage)
        self.assertEqual(sorted(path.name for path in stage.iterdir()), sorted(graphics.INTEL_VKD3D_DLLS))
        with self.assertRaises(ValueError):
            graphics.runtime_plan('intel-vkd3d', self.data, d3d11_only=True)

    def test_vkd3d_needs_an_amd_gpu_on_an_intel_mac(self):
        self.vendors({graphics.INTEL_VENDOR})
        plan = graphics.runtime_plan('intel-vkd3d', self.data)
        self.assertFalse(plan['available'])
        self.assertIn('AMD', plan['missing'][-1])
        self.assertTrue(graphics.runtime_plan('intel-dxvk', self.data)['available'])

    def test_selection_keeps_to_the_builds_renderers(self):
        graphics.save_backend(self.profile['id'], 'intel-vkd3d')
        self.assertEqual(graphics.read_backend(self.profile['id']), 'intel-vkd3d')
        with self.assertRaisesRegex(RuntimeError, 'renderer this Blockintosh build has'):
            graphics.save_backend(self.profile['id'], 'd3dmetal')
        # a profile last used on Apple silicon opens on DXVK
        profiles.atomic_json(graphics.settings_path(self.profile['id']), {'graphicsBackend': 'dxmt'})
        self.assertEqual(graphics.read_backend(self.profile['id']), 'intel-dxvk')
        with patch.object(graphics, 'INTEL', False):
            with self.assertRaises(RuntimeError):
                graphics.save_backend(self.profile['id'], 'intel-dxvk')
            profiles.atomic_json(graphics.settings_path(self.profile['id']), {'graphicsBackend': 'intel-vkd3d'})
            # Apple silicon's default for this macOS: GPTK 4 on macOS 27, GPTK 3 before it
            self.assertEqual(graphics.read_backend(self.profile['id']), graphics.default_backend())
            self.assertIn(graphics.default_backend(), graphics.APPLE_SILICON_BACKENDS)

    def test_intel_runs_only_the_x86_64_engine_without_uwp(self):
        with patch.object(service, 'require_game_macos'), patch.object(service, 'require_rosetta'):
            service.require_runtime(paths.ENGINE, 'intel-dxvk')
            with self.assertRaisesRegex(RuntimeError, 'Blockintosh Wine Intel'):
                service.require_runtime(runtime.ENGINE, 'fex-vkd3d')
        self.assertFalse(uwp.available())

    def test_integration_pins_the_intel_runtimes_files(self):
        lock = json.loads((runtime.ROOT / 'sources.lock.json').read_text())
        expected = lock['metalsharp_blockintosh_intel']
        root = self.data / 'installed'
        for relative in expected['fileSHA256']:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_bytes(relative.encode())
        record = {key: expected[key] for key in ('integration', 'blockintoshWine', 'wineVersion', 'architecture')}
        (root / '.blockintosh-runtime.json').write_text(json.dumps(record))
        digest = hashlib.sha256((root / '.blockintosh-runtime.json').read_bytes()).hexdigest()
        (root / '.blockintosh-install.json').write_text(json.dumps(
            {'archiveSHA256': lock['blockintosh_wine_release_intel']['sha256'], 'recordSHA256': digest}))
        hashes = {relative: hashlib.sha256(relative.encode()).hexdigest() for relative in expected['fileSHA256']}
        pinned = {**lock, 'metalsharp_blockintosh_intel': {**expected, 'recordSHA256': digest, 'fileSHA256': hashes}}
        original = Path.read_text

        def read_text(path, *args, **kwargs):
            if path == runtime.ROOT / 'sources.lock.json':
                return json.dumps(pinned)
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', read_text):
            runtime.require_integration(root, 'intel')
            (root / 'lib/wine/x86_64-windows/d3d11.dll').write_bytes(b'changed')
            with self.assertRaisesRegex(RuntimeError, 'missing or changed'):
                runtime.require_integration(root, 'intel')

    def test_gpu_vendors_reads_display_controllers_only(self):
        devices = [{'class-code': bytes([0, 0, 3, 0]), 'vendor-id': bytes([0x02, 0x10, 0, 0])},
                   {'class-code': bytes([0, 0, 3, 0]), 'vendor-id': bytes([0x86, 0x80, 0, 0])},
                   {'class-code': bytes([0, 4, 6, 0]), 'vendor-id': bytes([0xe4, 0x14, 0, 0])}]

        class Result:
            returncode = 0
            stdout = plistlib.dumps(devices)
        with patch.object(graphics.subprocess, 'run', return_value=Result()):
            self.assertEqual(graphics.gpu_vendors(), {graphics.AMD_VENDOR, graphics.INTEL_VENDOR})


if __name__ == '__main__':
    unittest.main()
