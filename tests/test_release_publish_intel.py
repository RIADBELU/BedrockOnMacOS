"""Blockintosh Intel's release: its own zip name and Sparkle feed, without Apple silicon's hardware requirement."""
import argparse
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import release_publish as publish

RELEASE = {'version': '9.9.9', 'build': '999', 'channel': 'beta', 'minimumMacOS': '15.0'}
NEWS = {'publishedAt': '2026-12-01T00:00:00Z'}


class IntelPublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'news').mkdir()
        (self.root / 'release.json').write_text(__import__('json').dumps(RELEASE))
        (self.root / 'news/launcher.json').write_text(__import__('json').dumps(NEWS))
        self.releases = self.root / 'releases'
        self.releases.mkdir()
        (self.releases / 'sparkle-public-key.txt').write_text('KEY\n')
        self.app = self.root / 'Blockintosh Intel.app'
        (self.app / 'Contents').mkdir(parents=True)
        self.stem, self.tag, _ = publish.identity(RELEASE)
        scope = patch.object(publish, 'ROOT', self.root)
        scope.start(); self.addCleanup(scope.stop)

    def info(self, **changes):
        info = {'CFBundleVersion': '999', 'CFBundleShortVersionString': '9.9.9', 'LSArchitecturePriority': ['x86_64'],
                'SUPublicEDKey': 'KEY',
                'SUFeedURL': 'https://raw.githubusercontent.com/multision/blockintosh-releases/main/updates/appcast-intel.xml'}
        info.update(changes)
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))

    def args(self, name=None):
        zip_path = self.root / (name or publish.intel_stem(self.stem) + '.zip')
        zip_path.write_bytes(b'zip')
        out = self.root / 'out'
        out.mkdir(exist_ok=True)
        (out / 'release-body.md').write_text('Notes.\n')
        return argparse.Namespace(zip=zip_path, app=self.app, releases=self.releases, out=out,
                                  ed_key_file=self.root / 'key', sparkle_bin=self.root / 'bin')

    def run_publish(self, args):
        with patch.object(publish, 'sign', return_value=('SIG', 3)), patch.object(publish, 'verify_signature'):
            publish.publish_intel(args)

    def test_stem_names_the_intel_app(self):
        self.assertEqual(publish.intel_stem('Blockintosh-9.9.9-build999'), 'Blockintosh-Intel-9.9.9-build999')

    def test_intel_item_goes_to_its_own_feed_without_a_hardware_requirement(self):
        self.info()
        args = self.args()
        self.run_publish(args)
        appcast = (self.releases / 'updates/appcast-intel.xml').read_text()
        self.assertIn('<sparkle:version>999</sparkle:version>', appcast)
        self.assertNotIn('hardwareRequirements', appcast)
        self.assertIn(f'/releases/download/{self.tag}/{args.zip.name}"', appcast)
        # the notes are the release's own
        self.assertIn(f'updates/{self.stem}.html</sparkle:releaseNotesLink>', appcast)
        self.assertEqual((args.out / 'appcast-intel.xml').read_text(), appcast)
        body = (args.out / 'release-body.md').read_text()
        self.assertIn(publish.intel_stem(self.stem) + '.dmg', body)
        self.assertIn(self.stem + '.dmg', body)
        self.assertFalse((self.releases / 'updates/appcast.xml').exists())
        # the same build only once
        with self.assertRaises(SystemExit):
            self.run_publish(args)

    def test_refuses_an_app_or_zip_that_is_not_blockintosh_intel(self):
        self.info()
        with self.assertRaises(SystemExit):
            self.run_publish(self.args(self.stem + '.zip'))
        for changes in ({'LSArchitecturePriority': ['arm64']}, {'SUFeedURL': 'https://example.invalid/updates/appcast.xml'},
                        {'SUPublicEDKey': 'OTHER'}, {'CFBundleVersion': '998'}):
            self.info(**changes)
            with self.assertRaises(SystemExit):
                self.run_publish(self.args())
        self.assertFalse((self.releases / 'updates/appcast-intel.xml').exists())

    def test_apple_silicon_item_keeps_its_hardware_requirement(self):
        item = publish.appcast_item(RELEASE, NEWS, 'T', 'https://x/' + self.stem + '.zip', 3, 'SIG', '')
        self.assertIn('<sparkle:hardwareRequirements>arm64</sparkle:hardwareRequirements>', item)


if __name__ == '__main__':
    unittest.main()
