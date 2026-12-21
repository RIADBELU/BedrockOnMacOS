"""The hosting partner's link: one address, shown by both of the launcher's looks."""
import re
import unittest
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS'


class PartnerLinkTests(unittest.TestCase):
    def test_both_looks_open_the_one_partner_link(self):
        sources = {path.name: path.read_text() for path in SOURCES.glob('*.swift')}
        links = [(name, link) for name, text in sources.items() for link in re.findall(r'https://[^"\s]*voltra\.gg[^"\s]*', text)]
        self.assertEqual(links, [('VoltraPartner.swift', 'https://voltra.gg/minecraft-hosting?ref=blockintosh')])
        self.assertIn('action: VoltraPartner.open', sources['LauncherChrome.swift'])
        for page in ('ClassicDashboard.swift', 'ClassicJavaPage.swift'):
            self.assertIn('VoltraBanner()', sources[page])

    def test_the_logo_the_launcher_names_is_bundled(self):
        name = re.search(r'case voltraMark = "([^"]+)"', (SOURCES / 'LauncherImages.swift').read_text()).group(1)
        self.assertTrue((SOURCES / 'Resources' / name).is_file())


if __name__ == '__main__':
    unittest.main()
