"""The committed WinRT DLLs are used only while they match WineGDK's pin, patches/winegdk and native/winrt."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import winrt_cache


class WinRTCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'patches/winegdk').mkdir(parents=True)
        (self.root / 'patches/winegdk/0001-a.patch').write_text('a\n')
        (self.root / 'native/winrt').mkdir(parents=True)
        (self.root / 'native/winrt/a.h').write_text('a\n')
        self.pin('abc')
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        for name in winrt_cache.DLLS:
            (self.cache / name).write_bytes(b'MZ ' + name.encode())
        winrt_cache.write_record(self.cache, self.root)

    def pin(self, commit):
        (self.root / 'sources.lock.json').write_text(json.dumps({'WineGDK': {'commit': commit}}))

    def found(self):
        return ' '.join(winrt_cache.problems(self.cache, self.root))

    def test_a_matching_cache_passes(self):
        self.assertEqual(self.found(), '')

    def test_changed_sources_make_it_stale(self):
        (self.root / 'patches/winegdk/0002-b.patch').write_text('b\n')
        self.assertIn('patches/winegdk', self.found())
        (self.root / 'native/winrt/a.h').write_text('changed\n')
        self.assertIn('native/winrt', self.found())
        self.pin('def')
        self.assertIn('WineGDK', self.found())

    def test_another_or_missing_dll_is_refused(self):
        (self.cache / winrt_cache.DLLS[0]).write_bytes(b'MZ other')
        self.assertIn('does not match its record', self.found())
        (self.cache / winrt_cache.DLLS[0]).unlink()
        self.assertIn('missing', self.found())

    def test_the_committed_cache_matches_this_checkout(self):
        self.assertEqual(winrt_cache.problems(winrt_cache.CACHE), [])

    def test_it_holds_what_a_launch_installs(self):
        launch = (ROOT / 'scripts/launch-experiment.py').read_text()
        for name in winrt_cache.DLLS:
            self.assertIn('"' + name.removesuffix('.dll') + '"', launch)

    def test_packaging_replaces_a_stale_build_with_the_committed_one(self):
        build = self.root / 'build'
        build.mkdir()
        (build / winrt_cache.DLLS[0]).write_bytes(b'MZ old')
        with mock.patch.object(winrt_cache, 'BUILD', build):
            self.assertEqual(winrt_cache.ensure(), build)
        self.assertEqual(winrt_cache.problems(build), [])

    def test_releases_package_this_checkouts_dlls(self):
        # build-beta-app.py assembles through build-feature-debug.py, on a copy of the published app
        assembler = (ROOT / 'scripts/build-feature-debug.py').read_text()
        self.assertGreater(assembler.index('winrt_cache.ensure()'),
                           assembler.index("shutil.copytree(base / 'Contents/Resources/backend', backend"))
        intel = (ROOT / 'scripts/build-intel-app.py').read_text()
        self.assertIn('winrt_cache.ensure()', intel)
        self.assertNotIn('artifacts/winrt-build', intel)
        self.assertIn('scripts/winrt_cache.py install', (ROOT / '.github/workflows/release.yml').read_text())


class JavaWineMetalGLPackagingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        spec = importlib.util.spec_from_file_location('feature_builder', ROOT / 'scripts/build-feature-debug.py')
        self.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)

    def test_a_release_needs_the_pinned_build_whole(self):
        self.assertIn('missing', self.builder.winemetalgl_problems(self.folder, 'abc')[0])
        names = ('libwinemetalgl.dylib', 'libwmglhost.dylib', 'glfw/libglfw.dylib', 'sdl/libSDL3.dylib', 'wmgl-shader-os.jar')
        for name in names:
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_bytes(name.encode())
        (self.folder / 'winemetalgl-java.json').write_text(json.dumps(
            {'commit': 'abc', 'sha256': {name: self.builder.digest(self.folder / name) for name in names}}))
        self.assertEqual(self.builder.winemetalgl_problems(self.folder, 'abc'), [])
        self.assertIn('the lock pins def', self.builder.winemetalgl_problems(self.folder, 'def')[0])
        (self.folder / 'glfw/libglfw.dylib').write_bytes(b'other')
        self.assertEqual(len(self.builder.winemetalgl_problems(self.folder, 'abc')), 1)

    def test_the_release_workflow_builds_it(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        self.assertLess(workflow.index('scripts/build-winemetalgl-java.py'), workflow.index('scripts/build-beta-app.py'))


if __name__ == '__main__':
    unittest.main()
