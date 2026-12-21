"""Validate both architecture records and failed-install rollback."""
from pathlib import Path
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_metalsharp as runtime
import launcher_graphics as graphics
import launcher_paths as paths
from build_runtime import install_runtime_app, stage_fex_runtime

spec = importlib.util.spec_from_file_location('wine_installer', Path(runtime.ROOT) / 'scripts/install-metalsharp.py')
installer = importlib.util.module_from_spec(spec); spec.loader.exec_module(installer)


class WineUpdateTests(unittest.TestCase):
    def test_pins_and_runtime_paths_use_one_release_for_both_architectures(self):
        lock = json.loads((runtime.ROOT / 'sources.lock.json').read_text())
        self.assertEqual(paths.ENGINE_VERSION, runtime.RUNTIME_NAME + '-x86_64')
        for architecture, suffix in (('arm64', ''), ('x86_64', '_x86_64'), ('intel', '_intel')):
            with self.subTest(architecture=architecture):
                pin = lock['blockintosh_wine_release' + suffix]
                integration = lock['metalsharp_blockintosh' + suffix]
                version = runtime.INTEL_VERSION if architecture == 'intel' else runtime.VERSION
                self.assertEqual(pin['version'], version)
                self.assertEqual(pin['tag'], 'v' + version)
                self.assertEqual(pin['asset'], 'Blockintosh-Wine-' + version + '-' + architecture + '.zip')
                self.assertEqual(integration['blockintoshWine'], version)
                self.assertEqual(integration['integration'], 'blockintosh-wine-' + version)
                self.assertEqual(integration['architecture'], architecture)
                self.assertEqual(integration['release'], pin['url'])
                if architecture == 'arm64':
                    self.assertEqual(runtime.SHA256, pin['sha256'])
                    self.assertEqual(runtime.ARCHIVE, pin['asset'])

    def fixture(self, root, architecture):
        unix = 'aarch64' if architecture == 'arm64' else 'x86_64'
        files = {f'lib/wine/{unix}-unix/ntdll.so': b'core', f'lib/wine/{unix}-unix/winemac.so': b'driver',
                 'lib/graphics.dll': b'graphics'}
        for name, data in files.items():
            target = root / name; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
        record = dict(blockintoshWine='4.0', integration='blockintosh-wine-4.0', metalsharpVersion='8.0',
                      wineCommit='pin', architecture=architecture, coreSHA256=hashlib.sha256(b'core').hexdigest(),
                      driverSHA256=hashlib.sha256(b'driver').hexdigest(), graphicsSHA256={'lib/graphics.dll': hashlib.sha256(b'graphics').hexdigest()})
        data = json.dumps(record).encode(); (root / '.blockintosh-runtime.json').write_bytes(data)
        (root / '.blockintosh-install.json').write_text(json.dumps(dict(archiveSHA256='archive',recordSHA256=hashlib.sha256(data).hexdigest())))
        suffix = '_x86_64' if architecture == 'x86_64' else ''
        (root / 'sources.lock.json').write_text(json.dumps({'metalsharp_blockintosh'+suffix:{**record, 'recordSHA256': hashlib.sha256(data).hexdigest()},'blockintosh_wine_release'+suffix:{'sha256':'archive'}}))
        return files

    def test_both_architectures_validate_payload_and_reject_tampered_graphics(self):
        for architecture in ('arm64','x86_64'):
            with self.subTest(architecture=architecture), tempfile.TemporaryDirectory() as folder:
                root=Path(folder).resolve(); self.fixture(root,architecture)
                with patch.object(runtime,'ROOT',root):
                    runtime.require_integration(root,architecture)
                    (root/'lib/graphics.dll').write_bytes(b'changed')
                    with self.assertRaisesRegex(RuntimeError,'missing or changed'):
                        runtime.require_integration(root,architecture)

    def test_record_changes_cannot_be_accepted_without_archive_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve(); self.fixture(root,'arm64')
            record=json.loads((root/'.blockintosh-runtime.json').read_text()); record['architecture']='x86_64'
            (root/'.blockintosh-runtime.json').write_text(json.dumps(record))
            with patch.object(runtime,'ROOT',root), self.assertRaisesRegex(RuntimeError,'missing or changed'):
                runtime.require_integration(root)

    def test_x86_bundle_without_libexec_preserves_receipt_in_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve(); app=root/'input/Blockintosh Wine x86_64.app'
            for name in ('bin','lib','share','Resources'):
                (app/'Contents'/name).mkdir(parents=True,exist_ok=True)
            (app/'Contents/Resources/.blockintosh-runtime.json').write_text('{}')
            install_runtime_app(app,root/'installed')
            (root/'installed/.blockintosh-install.json').write_text('{"archive":"pin"}')
            stage_fex_runtime(root/'installed',root/'packaged')
            self.assertEqual((root/'packaged/.blockintosh-install.json').read_text(),'{"archive":"pin"}')
            self.assertTrue((root/'packaged/bin').resolve().is_relative_to(root/'packaged'))

    def test_host_verification_failure_restores_runtime_and_both_hosts(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve(); destination=root/'engines/runtime'; destination.mkdir(parents=True)
            (destination/'previous').write_text('runtime')
            source=root/'release'; app=source/'Blockintosh Wine.app'
            for name in ('bin','lib','share','libexec','Resources'):
                (app/'Contents'/name).mkdir(parents=True,exist_ok=True)
            (app/'Contents/Resources/.blockintosh-runtime.json').write_text('{}')
            for name in installer.hosts('arm64'):
                (source/name).mkdir(); target=root/'artifacts'/name; target.mkdir(parents=True)
                (target/'previous').write_text(name)
            archive=root/'runtime.zip'; archive.write_bytes(b'archive')
            pin=dict(sha256=hashlib.sha256(b'archive').hexdigest(),asset='runtime.zip')
            def run(command,**kwargs):
                if command[0]=='/usr/bin/ditto':
                    shutil.copytree(source,Path(command[-1])/'release')
                elif command[0]=='/bin/cp':
                    shutil.copytree(command[-2],command[-1],symlinks=True)
                return subprocess.CompletedProcess(command,0)
            with patch.object(installer,'ROOT',root), patch.object(runtime,'installed_root',return_value=destination), \
                    patch.object(runtime,'require_integration'), patch.object(installer,'release',return_value=pin), \
                    patch.object(installer.subprocess,'run',side_effect=run), patch.object(installer,'hosts_ready',return_value=False):
                with self.assertRaisesRegex(RuntimeError,'hosts do not match'):
                    installer.install(archive)
            self.assertEqual((destination/'previous').read_text(),'runtime')
            for name in installer.hosts('arm64'):
                self.assertEqual((root/'artifacts'/name/'previous').read_text(),name)

    def test_renderer_default_uses_gptk3_before_macos27(self):
        with patch.object(graphics.platform,'system',return_value='Darwin'):
            for version,expected in (('15.0','d3dmetal-gptk3'),('26.5','d3dmetal-gptk3'),('27.0','d3dmetal')):
                with patch.object(graphics.platform,'mac_ver',return_value=(version,(),'')):
                    self.assertEqual(graphics.default_backend(),expected)

    def test_gptk4_is_offered_and_kept_from_macos27_on(self):
        plan=lambda backend: {'id':backend,'experimental':False,'description':'','available':True}
        with tempfile.TemporaryDirectory() as folder, patch.object(graphics.profiles,'DATA',Path(folder)), \
                patch.object(graphics,'INTEL',False), patch.object(graphics,'SELECTABLE_BACKENDS',graphics.APPLE_SILICON_BACKENDS), \
                patch.object(graphics,'runtime_plan',plan), patch.object(graphics.platform,'system',return_value='Darwin'):
            profile=graphics.profiles.create_profile('Saved on macOS 27')['id']
            graphics.save_backend(profile,'d3dmetal')
            for version,plays in (('15.7','d3dmetal-gptk3'),('26.5','d3dmetal-gptk3'),('27.0','d3dmetal'),('28.0','d3dmetal')):
                with patch.object(graphics.platform,'mac_ver',return_value=(version,(),'')):
                    self.assertEqual(graphics.read_backend(profile),plays)
                    offered={b['id']:b['available'] for b in graphics.available_backends()}
                    self.assertEqual(offered['d3dmetal'],plays=='d3dmetal')
                    self.assertTrue(offered['d3dmetal-gptk3'] and offered['dxmt'])
