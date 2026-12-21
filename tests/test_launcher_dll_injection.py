"""DLL injection: validation, per-build settings and the launch plan, without Wine."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dll_injection as injection


def pe(machine=0x8664, dll=True):
    data = bytearray(0x200)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3c, 0x80)
    data[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<H', data, 0x84, machine)
    struct.pack_into('<H', data, 0x96, 0x2022 if dll else 0x0022)
    return bytes(data)


class DLLInjectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.prefix, self.game, self.downloads = root / 'prefix', root / 'game', root / 'downloads'
        for folder in (self.prefix, self.game, self.downloads):
            folder.mkdir()
        # whatever this checkout has built is not part of these tests
        self.web_http = patch.object(injection, 'WEB_HTTP', self.downloads / 'missing' / 'Windows.Web.Http.dll')
        self.web_http.start()

    def tearDown(self):
        self.web_http.stop()
        self.temporary.cleanup()

    def dll(self, name, data=None):
        path = self.downloads / name
        path.write_bytes(data or pe())
        return path

    def test_only_x64_dlls_are_accepted(self):
        injection.check_dll(pe())
        for data, reason in ((pe(0x014c), '32-bit'), (pe(0xaa64), 'ARM'), (pe(dll=False), 'not a DLL'),
                             (b'not a pe' * 10, 'not a Windows DLL')):
            with self.assertRaisesRegex(RuntimeError, reason):
                injection.check_dll(data)

    def test_first_dll_turns_injection_on_and_plan_keeps_order(self):
        self.assertIsNone(injection.plan(self.prefix, self.game))
        injection.add(self.prefix, self.game, self.dll('b.dll'))
        injection.add(self.prefix, self.game, self.dll('a.dll'))
        dlls, delay = injection.plan(self.prefix, self.game)
        self.assertEqual([d.name for d in dlls], ['b.dll', 'a.dll'])
        self.assertEqual(delay, injection.DEFAULT_DELAY)

    def test_copy_survives_the_original_being_deleted(self):
        source = self.dll('mod.dll')
        injection.add(self.prefix, self.game, source)
        source.unlink()
        dlls, _ = injection.plan(self.prefix, self.game)
        self.assertTrue(dlls[0].is_file())

    def test_disabled_dll_and_disabled_feature_are_skipped(self):
        injection.add(self.prefix, self.game, self.dll('a.dll'))
        injection.add(self.prefix, self.game, self.dll('b.dll'))
        injection.configure(self.prefix, self.game, dll='a.dll', dll_enabled=False, delay=0)
        dlls, delay = injection.plan(self.prefix, self.game)
        self.assertEqual(([d.name for d in dlls], delay), (['b.dll'], 0))
        injection.configure(self.prefix, self.game, enabled=False)
        self.assertIsNone(injection.plan(self.prefix, self.game))

    def test_directx11_applies_only_while_dlls_load(self):
        self.assertFalse(injection.status(self.prefix, self.game)['directx11'])
        injection.configure(self.prefix, self.game, directx11=True)
        # nothing loads yet: the launch keeps its renderer
        self.assertTrue(injection.status(self.prefix, self.game)['directx11'])
        self.assertFalse(injection.directx11(self.prefix, self.game))
        injection.add(self.prefix, self.game, self.dll('client.dll'))
        self.assertTrue(injection.directx11(self.prefix, self.game))
        injection.configure(self.prefix, self.game, enabled=False)
        self.assertFalse(injection.directx11(self.prefix, self.game))
        injection.configure(self.prefix, self.game, enabled=True, directx11=False)
        self.assertFalse(injection.directx11(self.prefix, self.game))

    def test_builds_are_separate(self):
        other = self.game.parent / 'other'
        other.mkdir()
        injection.add(self.prefix, self.game, self.dll('a.dll'))
        self.assertEqual(injection.status(self.prefix, other)['dlls'], [])

    def test_remove_and_unknown_names(self):
        injection.add(self.prefix, self.game, self.dll('a.dll'))
        injection.remove(self.prefix, self.game, 'a.dll')
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'], [])
        with self.assertRaises(RuntimeError):
            injection.remove(self.prefix, self.game, '../a.dll')

    def test_name_cannot_escape_the_store(self):
        injection.add(self.prefix, self.game, self.dll('we ird$name.dll'))
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'][0]['file'], 'we ird_name.dll')

    def test_start_runs_helper_without_game_host_routing(self):
        injection.add(self.prefix, self.game, self.dll('a.dll'))
        env = {'WINEPREFIX': str(self.prefix), 'BOM_GAME_HOST_EXEC': '/host', 'DYLD_INSERT_LIBRARIES': '/x.dylib'}
        with patch.object(injection, 'HELPER', self.downloads / 'a.dll'), \
                patch.object(injection.subprocess, 'Popen') as popen:
            popen.return_value.stdout = []
            injection.start(self.prefix, self.game, Path('/wine'), env, emit=lambda _: None)
        command, kwargs = popen.call_args.args[0], popen.call_args.kwargs
        self.assertEqual(command[:5], ['/wine', str(self.downloads / 'a.dll'), 'inject',
                                       str(injection.GAME_TIMEOUT), str(injection.DEFAULT_DELAY * 1000)])
        self.assertTrue(command[5].startswith('Z:\\') and command[5].endswith('\\a.dll'))
        self.assertNotIn('BOM_GAME_HOST_EXEC', kwargs['env'])
        self.assertNotIn('DYLD_INSERT_LIBRARIES', kwargs['env'])

    def test_gptk_directx12_launch_loads_d3d11on12_first(self):
        injection.add(self.prefix, self.game, self.dll('client.dll'))
        compat = self.downloads / 'd3d11on12.dll'
        compat.write_bytes(b'MZ')
        lines = []
        with patch.object(injection, 'HELPER', self.downloads / 'client.dll'), patch.object(injection, 'D3D11ON12', compat), \
                patch.object(injection.subprocess, 'Popen') as popen, \
                patch.object(injection.threading, 'Thread') as thread:
            popen.return_value.stdout = ['ok ' + injection.windows_path(compat), 'ok Z:\\x\\client.dll']
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append, d3d11on12=True)
            thread.call_args.kwargs['target']()
            command = popen.call_args.args[0]
            self.assertEqual(command[5], injection.windows_path(compat))
            self.assertTrue(command[6].endswith('\\client.dll'))
            self.assertIn('loading 1 DLL', lines[0])
            self.assertIn('DirectX 11 drawing on DirectX 12 is ready', lines[1])
            # not on a DirectX 11 launch or another renderer, and not when this build lacks it
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append)
            self.assertEqual(len(popen.call_args.args[0]), 6)
            compat.unlink()
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append, d3d11on12=True)
            self.assertEqual(len(popen.call_args.args[0]), 6)

    def test_web_http_loads_ahead_of_the_players_dlls_on_every_launch(self):
        injection.add(self.prefix, self.game, self.dll('client.dll'))
        compat, web = self.downloads / 'd3d11on12.dll', self.downloads / 'Windows.Web.Http.dll'
        compat.write_bytes(b'MZ')
        web.write_bytes(b'MZ')
        lines = []
        with patch.object(injection, 'HELPER', self.downloads / 'client.dll'), patch.object(injection, 'D3D11ON12', compat), \
                patch.object(injection, 'WEB_HTTP', web), patch.object(injection.subprocess, 'Popen') as popen, \
                patch.object(injection.threading, 'Thread') as thread:
            popen.return_value.stdout = ['ok ' + injection.windows_path(web), 'ok Z:\\x\\client.dll']
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append)
            thread.call_args.kwargs['target']()
            command = popen.call_args.args[0]
            self.assertEqual(command[5], injection.windows_path(web))
            self.assertTrue(command[5].endswith('\\Windows.Web.Http.dll'))
            self.assertTrue(command[6].endswith('\\client.dll'))
            # it loads without a line of its own; only the player's DLL is reported
            self.assertEqual(len(lines), 2)
            self.assertIn('loaded ', lines[1])
            self.assertIn('client.dll', lines[1])
            # after D3D11On12 on a GPTK DirectX 12 launch
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append, d3d11on12=True)
            self.assertEqual(popen.call_args.args[0][5:7], [injection.windows_path(compat), injection.windows_path(web)])
            # and a failure to load it is said
            del lines[:]
            popen.return_value.stdout = ['fail ' + injection.windows_path(web) + ': error 126']
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lines.append)
            thread.call_args.kwargs['target']()
            self.assertIn('web requests for client DLLs are unavailable (error 126)', lines[1])

    def test_nothing_starts_when_off(self):
        with patch.object(injection.subprocess, 'Popen') as popen:
            self.assertIsNone(injection.start(self.prefix, self.game, Path('/wine'), {}, emit=lambda _: None))
        popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
