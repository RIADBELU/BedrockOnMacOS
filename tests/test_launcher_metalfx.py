"""The experimental NGX bridge must not alter the pinned engine or leak to launches."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_metalfx


class MetalFXTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.wine = self.root / 'gptk/wine'
        for folder, suffix in (('x86_64-windows', '.dll'), ('x86_64-unix', '.so')):
            target = self.wine / folder
            target.mkdir(parents=True)
            for stem in ('nvngx-on-metalfx', 'nvapi64', 'd3d12'):
                (target / (stem + suffix)).write_bytes((folder + stem).encode())
        self.plan = {'id': 'd3dmetal', 'environment': {'WINEDLLPATH_PREPEND': str(self.wine)}}

    def snapshot(self):
        return {str(p.relative_to(self.wine)): p.read_bytes() for p in self.wine.rglob('*') if p.is_file()}

    def test_aliases_select_matched_pair_and_cleanup_on_failure(self):
        original = self.snapshot()
        env = {'KEEP': 'yes', 'WINEDLLPATH': str(self.wine), 'WINEDLLOVERRIDES': 'd3d12=b', 'D3DM_MTL4': '1'}
        with self.assertRaisesRegex(RuntimeError, 'child failed'):
            with launcher_metalfx.launch_environment(self.plan, env) as configured:
                overlay = Path(configured['WINEDLLPATH_PREPEND'])
                self.assertTrue(overlay.is_dir())
                self.assertEqual(configured['D3DM_ENABLE_METALFX'], '1')
                self.assertEqual(configured['BOM_METALFX_TRACE'], '1')
                self.assertEqual(configured['D3DM_MTL4'], '0')
                self.assertEqual(configured['WINEDLLPATH'], str(overlay) + ':' + str(self.wine))
                self.assertEqual(configured['WINEDLLOVERRIDES'], 'd3d12=b;nvngx,_nvngx,nvapi64=b')
                self.assertEqual(configured['KEEP'], 'yes')
                for folder, suffix in (('x86_64-windows', '.dll'), ('x86_64-unix', '.so')):
                    self.assertEqual((overlay / folder / ('nvngx' + suffix)).resolve(),
                                     self.wine / folder / ('nvngx-on-metalfx' + suffix))
                    self.assertEqual((overlay / folder / ('_nvngx' + suffix)).resolve(),
                                     self.wine / folder / ('nvngx-on-metalfx' + suffix))
                    self.assertEqual((overlay / folder / ('d3d12' + suffix)).resolve(),
                                     self.wine / folder / ('d3d12' + suffix))
                raise RuntimeError('child failed')
        self.assertFalse(overlay.exists())
        self.assertNotIn('D3DM_ENABLE_METALFX', env)
        self.assertEqual(env['D3DM_MTL4'], '1')
        self.assertEqual(self.snapshot(), original)

    def test_missing_unix_bridge_rejects_before_creating_environment(self):
        (self.wine / 'x86_64-unix/nvngx-on-metalfx.so').unlink()
        with self.assertRaisesRegex(RuntimeError, 'Missing matched GPTK'):
            with launcher_metalfx.launch_environment(self.plan, {}):
                self.fail('incomplete renderer was accepted')

    def test_nvidia_identity_is_explicit_complete_and_scoped(self):
        for backend in ('d3dmetal', 'd3dmetal-gptk3'):
            self.plan['id'] = backend
            inherited = {'D3DM_VENDOR_ID': '0x1002', 'D3DM_DEVICE_ID': '0x66af'}
            with launcher_metalfx.launch_environment(self.plan, inherited, nvidia=True) as env:
                self.assertEqual(env['D3DM_VENDOR_ID'], '0x10de')
                self.assertEqual(env['D3DM_DEVICE_ID'], '0x2684')
                self.assertNotIn('D3DM_SUPPORT_DXR', env)
            self.assertEqual(inherited, {'D3DM_VENDOR_ID': '0x1002', 'D3DM_DEVICE_ID': '0x66af'})
            with launcher_metalfx.launch_environment(self.plan, inherited) as env:
                self.assertNotIn('D3DM_VENDOR_ID', env)
                self.assertNotIn('D3DM_DEVICE_ID', env)

    def test_sdk_core_file_exists_only_in_temporary_game_stage(self):
        stage = self.root / 'staged-game'
        stage.mkdir()
        original = self.snapshot()
        with launcher_metalfx.launch_environment(self.plan, {}) as env:
            launcher_metalfx.stage_bridge(env, stage)
            self.assertEqual((stage / '_nvngx.dll').read_bytes(),
                             (stage / 'nvngx.dll').read_bytes())
            self.assertEqual((stage / 'nvngx.dll').read_bytes(),
                             (self.wine / 'x86_64-windows/nvngx-on-metalfx.dll').read_bytes())
        self.assertEqual(self.snapshot(), original)

    def test_stage_has_the_dlss_module_gptk4_beta4_turns_dlss_on_for(self):
        for supplied in (None, 'NVNGX_DLSS.dll'):
            with self.subTest(supplied=supplied):
                stage = self.root / ('stage-' + str(supplied))
                stage.mkdir()
                if supplied:
                    (stage / supplied).write_bytes(b'the game\'s own')
                with launcher_metalfx.launch_environment(self.plan, {}) as env:
                    launcher_metalfx.stage_bridge(env, stage)
                modules = [path for path in stage.iterdir() if path.name.casefold() == 'nvngx_dlss.dll']
                self.assertEqual([path.read_bytes() for path in modules], [b'the game\'s own' if supplied else b''])
        without = self.root / 'without-dlss'
        without.mkdir()
        launcher_metalfx.stage_bridge({}, without)
        self.assertEqual(list(without.iterdir()), [])

    def test_gptk4_on_fex_uses_its_arm64_bridge(self):
        wine = self.root / 'runtime/wine'
        for folder, suffix in (('aarch64-windows', '.dll'), ('aarch64-unix', '.so')):
            (wine / folder).mkdir(parents=True)
            for stem in ('nvngx-on-metalfx', 'nvapi64'):
                (wine / folder / (stem + suffix)).write_bytes((folder + stem).encode())
        plan = {'id': 'fex-d3dmetal', 'environment': {'D3DMETAL_RUNTIME_DIR': str(wine.parent)}}
        stage = self.root / 'fex-stage'
        stage.mkdir()
        with launcher_metalfx.launch_environment(plan, {}, nvidia=True) as env:
            launcher_metalfx.stage_bridge(env, stage)
            self.assertEqual((stage / '_nvngx.dll').read_bytes(), b'aarch64-windowsnvngx-on-metalfx')
            self.assertEqual(env['D3DM_VENDOR_ID'], '0x10de')

    def test_sdk_core_staging_preserves_game_supplied_core(self):
        for name in ('NVNGX.DLL', '_NVNGX.DLL'):
            with self.subTest(name=name):
                stage = self.root / name
                stage.mkdir()
                supplied = stage / name
                supplied.write_bytes(b'game supplied core')
                with launcher_metalfx.launch_environment(self.plan, {}) as env:
                    with self.assertRaisesRegex(RuntimeError, 'already contains'):
                        launcher_metalfx.stage_bridge(env, stage)
                self.assertEqual(list(stage.iterdir()), [supplied])
                self.assertEqual(supplied.read_bytes(), b'game supplied core')

    def test_non_gptk_backend_cannot_join_bridge(self):
        self.plan['id'] = 'builtin'
        with self.assertRaisesRegex(RuntimeError, 'requires a complete GPTK'):
            with launcher_metalfx.launch_environment(self.plan, {}):
                self.fail('different renderer was accepted')

    def test_metal4_remains_available_for_explicit_reproduction(self):
        with launcher_metalfx.launch_environment(self.plan, {'D3DM_MTL4': '0'}, metal4_diagnostic=True) as env:
            self.assertEqual(env['D3DM_MTL4'], '1')
            self.assertEqual(env['D3DM_ENABLE_METALFX'], '1')

    def test_gptk3_uses_its_own_complete_bridge_and_rejects_metal4(self):
        self.plan['id'] = 'd3dmetal-gptk3'
        with launcher_metalfx.launch_environment(self.plan, {}) as env:
            overlay = Path(env['WINEDLLPATH_PREPEND'])
            for folder, suffix in (('x86_64-windows', '.dll'), ('x86_64-unix', '.so')):
                self.assertEqual((overlay / folder / ('nvngx' + suffix)).resolve(),
                                 self.wine / folder / ('nvngx-on-metalfx' + suffix))
        with self.assertRaisesRegex(RuntimeError, 'Metal 4 diagnostics require GPTK 4'):
            with launcher_metalfx.launch_environment(self.plan, {}, metal4_diagnostic=True):
                self.fail('mixed renderer generations were accepted')


if __name__ == '__main__':
    unittest.main()
