import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_graphics as graphics
import launcher_gptk_dlss as gptk_dlss


class GPTKDLSSQualityTests(unittest.TestCase):
    def test_quality_defaults_to_what_the_game_asks_and_saves_only_known_modes(self):
        # a profile from before the automatic defaults (test_launcher_defaults covers those), whatever this Mac has saved
        with patch.object(graphics, 'read_settings', return_value={}), \
                patch('launcher_defaults.automatic', return_value=False):
            self.assertEqual(gptk_dlss.quality('default'), 'quality')
        with patch.object(graphics, 'read_settings', return_value={'gptkDLSSQuality': 'dlaa'}):
            self.assertEqual(gptk_dlss.quality('default'), 'quality')
        with patch.object(graphics, 'save_settings') as saved:
            gptk_dlss.save_quality('default', 'ultra_performance')
        saved.assert_called_once_with('default', {'gptkDLSSQuality': 'ultra_performance'})
        with self.assertRaises(ValueError):
            gptk_dlss.save_quality('default', 'ultra')

    def test_launch_gets_the_mode_only_with_dlss_on_and_a_mode_other_than_quality(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(gptk_dlss, 'DATA', Path(folder)):
            for dlss, saved, expected in ((True, 'ultra_performance', 'ultra_performance'), (True, 'balanced', 'balanced'),
                                          (True, 'quality', None), (False, 'performance', None)):
                env = {gptk_dlss.ENVIRONMENT: 'stale', gptk_dlss.LOG_ENVIRONMENT: 'stale'}
                with patch.object(graphics, 'read_settings', return_value={'gptkDLSSQuality': saved}), \
                        contextlib.redirect_stdout(io.StringIO()):
                    gptk_dlss.configure_launch('default', env, dlss)
                self.assertEqual(env.get(gptk_dlss.ENVIRONMENT), expected)
                self.assertEqual(gptk_dlss.LOG_ENVIRONMENT in env, expected is not None)

    def test_injection_needs_gptks_dlss_bridge_and_reports_what_the_dll_did(self):
        self.assertIsNone(gptk_dlss.start('wine', {gptk_dlss.ENVIRONMENT: 'performance'}))  # bridge not selected
        self.assertIsNone(gptk_dlss.start('wine', {'D3DM_ENABLE_METALFX': '1'}))  # Quality: nothing to change
        with tempfile.TemporaryDirectory() as folder, patch.object(gptk_dlss, 'DATA', Path(folder)), \
                patch.object(gptk_dlss.injection, 'stop'):
            gptk_dlss.log_path().parent.mkdir(parents=True)
            gptk_dlss.log_path().write_text('quality performance (mode 0); GetProcAddress imports followed: 1\n'
                                            'PerfQualityValue 2 -> 0 (performance)\nPerfQualityValue 2 -> 0 (performance)\n')
            messages = []
            gptk_dlss.stop(object(), emit=messages.append)
        self.assertEqual(messages[-1], "GPTK DLSS quality: replaced the game's DLSS mode 2 times.")


if __name__ == '__main__':
    unittest.main()
