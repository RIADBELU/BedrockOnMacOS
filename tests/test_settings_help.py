"""The settings' help text (Settings in the app, docs/settings.md and the website) agrees with what the code does."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_defaults as defaults
import launcher_fex_metalfx as fex_metalfx
import launcher_gptk_dlss as gptk_dlss
import launcher_metalfx as gptk

SOURCES = ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS'
GUIDE = (ROOT / 'docs/settings.md').read_text()
RUNTIME = (SOURCES / 'RuntimeSettingsView.swift').read_text()
HELP = (SOURCES / 'SettingsHelp.swift').read_text()
RENDERERS = {'d3dmetal': 'GPTK 4', 'd3dmetal-gptk3': 'GPTK 3', 'dxmt': 'Mullion', 'fex-mullion': 'Mullion',
             'fex-vkd3d': 'VKD3D-Proton'}


class SettingsHelpTests(unittest.TestCase):
    def test_renderer_notes_give_release_json_minimum_macos(self):
        release = json.loads((ROOT / 'release.json').read_text())
        gptk3 = release['minimumGameMacOSByBackend']['d3dmetal-gptk3']
        gptk4 = release['minimumGameMacOS'].split('.')[0]
        note = re.search(r'case "d3dmetal-gptk3":\s*return "([^"]+)"', RUNTIME).group(1)
        self.assertIn('needs macOS ' + gptk3, note)
        self.assertIn('needs macOS ' + gptk3, HELP)
        self.assertIn('| GPTK 3 | macOS ' + gptk3 + ' |', GUIDE)
        self.assertIn('| GPTK 4 | macOS ' + gptk4 + ' |', GUIDE)

    def test_the_app_and_guide_give_fex_the_macos_release_json_does(self):
        release = json.loads((ROOT / 'release.json').read_text())
        fex = {release['minimumGameMacOSByBackend'][backend] for backend in ('fex-vkd3d', 'fex-mullion')}
        self.assertEqual(fex, {release['minimumGameMacOS']})
        major = release['minimumGameMacOS'].split('.')[0]
        model = (SOURCES / 'LauncherModel.swift').read_text()
        self.assertIn('operatingSystemVersion.majorVersion) >= ' + major, model)
        self.assertIn('FEX and GPTK 4 need macOS ' + major, RUNTIME)
        self.assertIn('It needs macOS ' + major + ' or later and nothing else', HELP)
        self.assertIn('| VKD3D-Proton | macOS ' + major + ' |', GUIDE)

    def test_every_game_ends_its_tabs_with_settings(self):
        slots = (SOURCES / 'GameSlots.swift').read_text() + (SOURCES / 'LauncherChrome.swift').read_text()
        rows = [row for row in re.findall(r'\[(\.play[^\]]*)\]', slots)]
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertTrue(row.endswith('.gameSettings'), row)

    def test_general_settings_hold_no_game_settings(self):
        pages = (SOURCES / 'LauncherPages.swift').read_text()
        general = pages[pages.index('struct SettingsPage'):pages.index('struct GameSettingsPage')]
        for panel in ('VideoSettingsView', 'RuntimeSettingsView', 'JavaSettingsPanels', 'ExperimentalSettingsView',
                      'MINECRAFT STARTUP', 'QUICK LAUNCH', 'Repair Windows'):
            self.assertNotIn(panel, general)

    def test_new_player_table_matches_launcher_defaults(self):
        rows = re.findall(r'^\| macOS (\d+)[^|]*\| (Rosetta|FEX) \| ([^|]+) \| (On|Off) \| (On|Off) \| ([^|]+) \|', GUIDE, re.M)
        self.assertEqual(len(rows), 2)
        for version, runtime, renderer, rtx, dlss, scale in rows:
            chosen = defaults.recommended(chip=4, version=int(version))
            fex = chosen['engine'] == 'metalsharp-fex'
            self.assertEqual(runtime, 'FEX' if fex else 'Rosetta', version)
            backend = chosen['fexGraphicsBackend'] if fex else chosen['graphicsBackend']
            self.assertEqual(renderer.strip(), RENDERERS[backend], version)
            lane = 'fex' if fex else 'mullion'
            self.assertEqual(rtx == 'On', chosen[lane + 'RayTracing'], version)
            self.assertEqual(dlss == 'On', chosen[lane + 'DLSS'], version)
            self.assertEqual(scale.strip(), chosen[lane + 'MetalFXScale'] + 'x', version)

    def test_fex_renderer_notes_say_new_profiles_start_on_mullion(self):
        # automatic defaults pick Mullion on FEX; profiles from before them keep VKD3D-Proton
        self.assertEqual(defaults.recommended(chip=4, version=28)['fexGraphicsBackend'], 'fex-mullion')
        for backend in ('fex-vkd3d', 'fex-mullion'):
            note = re.search(r'case "' + backend + r'":\s*return "([^"]+)"', RUNTIME).group(1)
            self.assertIn('new profiles start on', note.lower())
        self.assertNotIn('default graphics pipeline for FEX', RUNTIME)

    def test_fex_launch_overrides_are_shown(self):
        self.assertEqual(fex_metalfx.FANLESS_FEX_SCALE, '1.5')
        note = re.search(r'fexLaunchNote = "([^"]+)"', RUNTIME).group(1)
        self.assertIn('DLSS is used even if its switch is off', note)
        self.assertIn('fanless MacBook Air with RTX off, 1.5×', note)
        self.assertIn('LauncherNote(fexLaunchNote)', RUNTIME)

    def test_dlss_quality_text_matches_the_defaults(self):
        self.assertEqual(gptk_dlss.DEFAULT_QUALITY, 'quality')
        self.assertEqual(defaults.dlss_quality(4), 'ultra_performance')
        self.assertEqual(defaults.dlss_quality(5), 'performance')
        self.assertIn('Ultra Performance on M1 to M4 Macs and Performance on M5 and later', HELP)
        # the VKD3D text no longer claims a fixed half resolution: the quality picker sets it
        self.assertNotIn('half resolution (Performance)', RUNTIME)

    def test_sharpening_text_matches_automatic_amounts(self):
        self.assertEqual(gptk.AUTOMATIC_SHARPNESS, {'1.5': '0', '1.75': '10', '2': '15'})
        self.assertIn('none at 1.5×, 10% at 1.75×, 15% at 2×', RUNTIME)

    def test_no_stale_menu_paths(self):
        stale = ('Settings → Performance', 'Settings → Display & Performance', 'Settings → Graphics',
                 'Advanced compatibility → **Use GPTK 3')
        for path in [ROOT / 'docs' / name for name in ('settings.md', 'frame-pacing.md', 'gptk4-macos27-ui.md',
                                                       'beta-release.md', 'gptk3-raytracing.md')] + \
                    [ROOT / 'scripts/launcher_service.py']:
            text = path.read_text()
            for phrase in stale:
                self.assertNotIn(phrase, text, path.name)
        # "About these settings" no longer mentions Metal 3, which moved to the GPTK 4 settings
        about = (SOURCES / 'LauncherPages.swift').read_text()
        self.assertNotIn('HiDPI and Metal 3 apply', about)

    def test_every_more_text_exists(self):
        used = set(re.findall(r'SettingsHelp\.(\w+)', ''.join(path.read_text() for path in SOURCES.glob('*.swift'))))
        defined = set(re.findall(r'static (?:let|func) (\w+)', HELP))
        self.assertTrue(used)
        self.assertLessEqual(used, defined)


if __name__ == '__main__':
    unittest.main()
