"""The release disk image: the drag-to-Applications layout and its background artwork agree."""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('build_dmg', ROOT / 'scripts' / 'build-dmg.py')
build_dmg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_dmg)


class BuildDmgTest(unittest.TestCase):
    def test_layout(self):
        app = Path('/tmp/Blockintosh Intel.app')
        settings = build_dmg.settings(app, 'Blockintosh Intel')
        self.assertEqual(settings['files'], [str(app)])
        self.assertEqual(settings['symlinks'], {'Applications': '/Applications'})
        self.assertEqual(settings['icon_locations'], {'Blockintosh Intel.app': build_dmg.APP_POSITION,
                                                      'Applications': build_dmg.APPLICATIONS_POSITION})
        self.assertEqual(settings['window_rect'][1], build_dmg.WINDOW)
        self.assertTrue(build_dmg.BACKGROUND.is_file())

    def test_background_matches_the_layout(self):
        # the renderer draws its arrow between the icon slots build-dmg.py places the icons in
        source = (ROOT / 'scripts' / 'render-dmg-background.swift').read_text()
        self.assertIn(f'let width = {build_dmg.WINDOW[0]}.0, height = {build_dmg.WINDOW[1]}.0', source)
        centers = re.search(r'let appCenter = CGPoint\(x: (\d+), y: (\d+)\), applicationsCenter = CGPoint\(x: (\d+), y: (\d+)\)',
                            source)
        self.assertEqual(tuple(map(int, centers.groups())), build_dmg.APP_POSITION + build_dmg.APPLICATIONS_POSITION)


if __name__ == '__main__':
    unittest.main()
