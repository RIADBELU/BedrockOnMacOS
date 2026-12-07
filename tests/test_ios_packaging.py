"""Every way the app is packaged ships the iOS edition's backend script and PearRuntime."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IOSPackagingTests(unittest.TestCase):
    def test_launcher_ios_imports_the_script_packaging_must_ship(self):
        self.assertIn('import ios_native_poc as native', (ROOT / 'scripts/launcher_ios.py').read_text())

    def test_every_packaging_path_ships_the_script_and_builds_pearruntime(self):
        # package-native-backend.py: build-native-app.py's candidates. build-feature-debug.py: build-beta-app.py, which
        # the Release workflow runs, on top of an older base app that has neither.
        for script in ('package-native-backend.py', 'build-feature-debug.py'):
            with self.subTest(script=script):
                source = (ROOT / 'scripts' / script).read_text()
                self.assertIn("'ios_native_poc.py'", source)
                self.assertIn("'scripts/ios_native_poc.py', 'build', '--output'", source)
                self.assertIn("'runtime/pearruntime'", source)

    def test_blockintosh_intel_has_no_pearruntime(self):
        # Minecraft for iOS is arm64; build-intel-app.py refuses any Mach-O without an x86_64 slice.
        source = (ROOT / 'scripts/package-native-backend.py').read_text()
        self.assertIn("    if not intel:\n        run([sys.executable, ROOT / 'scripts/ios_native_poc.py', 'build'", source)
        self.assertIn('if !model.intelBuild {\n                IOSEditionToggle',
                      (ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS/LauncherPages.swift').read_text())


if __name__ == '__main__':
    unittest.main()
