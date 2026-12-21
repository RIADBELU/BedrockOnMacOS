"""iOS edition acquisition (scripts/launcher_ios_acquire.py): only safe, decrypted Minecraft IPAs are kept, ipsw runs
without a terminal or credentials, and its output is redacted."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_ios_acquire as acquire

ARM64, ARMV7 = 0x0100000C, 12


def mach_o(*, cryptid=0, cputype=ARM64, subtype=0, platform=2):
    encryption = struct.pack('<IIIIII', 0x2C, 24, 0x4000, 0x8000, cryptid, 0)
    build = struct.pack('<IIIIII', 0x32, 24, platform, (15 << 16), (18 << 16), 0)
    commands = encryption + build
    header = struct.pack('<IiiIIIII', 0xFEEDFACF, cputype, subtype, 2, 2, len(commands), 0, 0)
    return header + commands + b'\0' * 64


def fat(*slices):
    offset, table, body = 4096, b'', b''
    for cputype, subtype, data in slices:
        table += struct.pack('>iiIII', cputype, subtype, offset + len(body), len(data), 12)
        body += data + b'\0' * (-len(data) % 4096)
    header = struct.pack('>II', 0xCAFEBABE, len(slices)) + table
    return header + b'\0' * (offset - len(header)) + body


def info(bundle_id=acquire.BUNDLE_ID, version='1.26.60'):
    return plistlib.dumps({'CFBundleIdentifier': bundle_id, 'CFBundleExecutable': 'minecraftpe',
                           'CFBundleShortVersionString': version, 'CFBundleVersion': '1.26.60.1',
                           'MinimumOSVersion': '15.0'})


def ipa(path, *, executable=None, plist=None, extra=(), links=()):
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('Payload/minecraftpe.app/Info.plist', plist if plist is not None else info())
        archive.writestr('Payload/minecraftpe.app/minecraftpe', executable if executable is not None else mach_o())
        archive.writestr('Payload/minecraftpe.app/SC_Info/minecraftpe.sinf', b'sinf')
        for name, data in extra:
            archive.writestr(name, data)
        for name, target in links:
            entry = zipfile.ZipInfo(name)
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(entry, target)
    return path


class InspectTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def test_a_decrypted_minecraft_ipa_is_described(self):
        details = acquire.require_decrypted(ipa(self.folder / 'a.ipa'))
        self.assertEqual(details['version'], '1.26.60')
        self.assertEqual(details['architecture'], 'arm64')
        self.assertFalse(details['encrypted'])
        self.assertEqual(details['minimumOS'], '15.0')
        self.assertTrue(details['licensed'])

    def test_an_encrypted_executable_is_refused(self):
        path = ipa(self.folder / 'a.ipa', executable=mach_o(cryptid=1))
        self.assertTrue(acquire.inspect_ipa(path)['encrypted'])
        with self.assertRaisesRegex(acquire.AcquireError, 'still encrypted'):
            acquire.require_decrypted(path)

    def test_an_encrypted_framework_is_refused_too(self):
        framework = 'Payload/minecraftpe.app/Frameworks/Xal.framework/Xal'
        clear = acquire.require_decrypted(ipa(self.folder / 'a.ipa', extra=[(framework, mach_o() + b'\0' * 8192)]))
        self.assertEqual((clear['binaries'], clear['encryptedBinaries']), (2, []))
        locked = ipa(self.folder / 'b.ipa', extra=[(framework, mach_o(cryptid=1) + b'\0' * 8192)])
        self.assertEqual(acquire.inspect_ipa(locked)['encryptedBinaries'], ['Frameworks/Xal.framework/Xal'])
        with self.assertRaisesRegex(acquire.AcquireError, 'Xal.framework'):
            acquire.require_decrypted(locked)

    def test_the_arm64_slice_of_a_universal_executable_is_read(self):
        executable = fat((ARMV7, 9, mach_o(cputype=ARMV7, cryptid=1)), (ARM64, 0, mach_o(cryptid=0)))
        self.assertFalse(acquire.inspect_ipa(ipa(self.folder / 'a.ipa', executable=executable))['encrypted'])
        executable = fat((ARMV7, 9, mach_o(cputype=ARMV7)), (ARM64, 0, mach_o(cryptid=1)))
        self.assertTrue(acquire.inspect_ipa(ipa(self.folder / 'b.ipa', executable=executable))['encrypted'])

    def test_executables_without_plain_arm64_are_refused(self):
        for name, executable in (('armv7', fat((ARMV7, 9, mach_o(cputype=ARMV7)))),
                                 ('arm64e', mach_o(subtype=2)), ('garbage', b'\x00' * 64), ('short', b'\xcf\xfa')):
            with self.subTest(name), self.assertRaises(acquire.AcquireError):
                acquire.inspect_ipa(ipa(self.folder / (name + '.ipa'), executable=executable))

    def test_other_platforms_are_refused(self):
        with self.assertRaisesRegex(acquire.AcquireError, 'built for iOS'):
            acquire.inspect_ipa(ipa(self.folder / 'a.ipa', executable=mach_o(platform=1)))

    def test_unsafe_names_are_refused(self):
        for name in ('Payload/../escape', '/etc/passwd', 'Payload\\minecraftpe.app\\x', 'Payload/./x',
                     'C:/Windows/x', 'Payload/minecraftpe.app/INFO.PLIST'):
            with self.subTest(name), self.assertRaises(acquire.AcquireError):
                acquire.inspect_ipa(ipa(self.folder / 'a.ipa', extra=[(name, b'x')]))

    def test_links_may_not_point_outside_the_ipa(self):
        inside = ipa(self.folder / 'in.ipa', links=[('Payload/minecraftpe.app/link', 'SC_Info/minecraftpe.sinf')])
        acquire.inspect_ipa(inside)
        for target in ('../../../etc/passwd', '/etc/passwd'):
            with self.subTest(target), self.assertRaisesRegex(acquire.AcquireError, 'outside'):
                acquire.inspect_ipa(ipa(self.folder / 'out.ipa', links=[('Payload/minecraftpe.app/link', target)]))

    def test_only_minecraft_is_accepted(self):
        with self.assertRaisesRegex(acquire.AcquireError, "isn't Minecraft"):
            acquire.inspect_ipa(ipa(self.folder / 'a.ipa', plist=info(bundle_id='com.example.game')))
        with self.assertRaisesRegex(acquire.AcquireError, 'exactly one app'):
            acquire.inspect_ipa(ipa(self.folder / 'b.ipa', extra=[('Payload/other.app/Info.plist', b'x')]))
        with self.assertRaisesRegex(acquire.AcquireError, 'readable IPA'):
            (self.folder / 'c.ipa').write_bytes(b'not a zip')
            acquire.inspect_ipa(self.folder / 'c.ipa')


class RedactionTests(unittest.TestCase):
    def test_account_details_and_secrets_are_removed(self):
        line = ('Signed in as player@example.com password=hunter2 X-Token: abc.def "passwordToken": "s3cret" '
                'dsid=123456 username=player')
        redacted = acquire.redact(line)
        for secret in ('player@example.com', 'hunter2', 'abc.def', 's3cret', '123456', 'username=player'):
            self.assertNotIn(secret, redacted)
        self.assertEqual(acquire.redact('Downloading 42% /tmp/a-b/c.ipa (exit code 1)'),
                         'Downloading 42% /tmp/a-b/c.ipa (exit code 1)')

    def test_the_download_never_carries_credentials_and_uses_the_owned_app_downloader(self):
        command = acquire.download_command(Path('/opt/homebrew/bin/ipsw'), Path('/tmp/out'), 'GB')
        self.assertEqual(command[1:5], ['download', 'ipa', '--store-front', 'GB'])
        self.assertEqual(command[-1], acquire.BUNDLE_ID)
        self.assertFalse(any(flag in command for flag in ('--password', '--username', '--vault-password')))


class ProgressTests(unittest.TestCase):
    def test_progress_lines_are_read(self):
        self.assertEqual(acquire.progress_of(' 42% 367.5 MiB / 874.0 MiB [====>   ] 63 MiB/s'),
                         (int(367.5 * 1024 ** 2), int(874.0 * 1024 ** 2)))
        self.assertEqual(acquire.progress_of('100% 1.2 GiB / 1.2 GiB'), (int(1.2 * 1024 ** 3), int(1.2 * 1024 ** 3)))
        self.assertIsNone(acquire.progress_of('Decrypted IPA written to /tmp/x'))

    def test_carriage_return_progress_goes_to_the_callback_not_the_output(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        script = folder / 'ipsw'
        script.write_text("#!/bin/sh\nprintf 'Starting for player@example.com\\n'\n"
                          "printf ' 10%% 1 MiB / 10 MiB\\r 50%% 5 MiB / 10 MiB\\r100%% 10 MiB / 10 MiB\\n'\n"
                          "printf 'Created x.ipa\\n'\n")
        script.chmod(0o755)
        seen = []
        with patch('builtins.print') as shown:
            lines = acquire.run_ipsw([str(script)], what='download', on_progress=lambda done, total: seen.append(done * 100 // total))
        self.assertEqual(seen, [10, 50, 100])
        self.assertEqual(lines, ['Starting for <apple-account>', 'Created x.ipa'])
        self.assertNotIn('MiB', ' '.join(str(call.args[0]) for call in shown.call_args_list))


FAKE_IPSW = textwrap.dedent('''\
    #!/bin/sh
    # A stand-in for ipsw that records how it was run and fails if a terminal or credentials reach it.
    echo "$@" >> "{log}"
    [ -t 0 ] && {{ echo "stdin is a terminal"; exit 9; }}
    case "$1 $2" in
      "version ") echo "Version: {version}, BuildCommit: abc" ;;
      "download ipa")
        out=""; while [ $# -gt 0 ]; do [ "$1" = "--output" ] && out="$2"; shift; done
        [ -n "{download_error}" ] && {{ echo "{download_error}"; exit 1; }}
        echo "Signed in as player@example.com"
        cp "{encrypted}" "$out/com.mojang.minecraftpe_479516143.v1.26.60.ipa" ;;
      "macho decrypt-ipa")
        out=""; while [ $# -gt 0 ]; do [ "$1" = "--output" ] && out="$2"; shift; done
        mkdir -p "$out"; cp "{decrypted}" "$out/repacked.ipa" ;;
      *) exit 3 ;;
    esac
    ''')


class AcquireTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        state = self.folder / 'data/ios'
        self.authorization = self.folder / 'authorization.fpauth'
        self.authorization.write_bytes(b'auth')
        for name, value in (('STATE', state), ('IPAS', state / 'ipas'), ('STAGING', state / 'staging'),
                            ('AUTHORIZATION', self.authorization)):
            patcher = patch.object(acquire, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.log = self.folder / 'ipsw.log'

    def fake_ipsw(self, *, version='3.1.758', decrypted_cryptid=0, download_error=''):
        encrypted = ipa(self.folder / 'encrypted.ipa', executable=mach_o(cryptid=1))
        decrypted = ipa(self.folder / 'decrypted.ipa', executable=mach_o(cryptid=decrypted_cryptid))
        script = self.folder / 'bin/ipsw'
        script.parent.mkdir(exist_ok=True)
        script.write_text(FAKE_IPSW.format(log=self.log, version=version, encrypted=encrypted, decrypted=decrypted,
                                           download_error=download_error))
        script.chmod(0o755)
        patcher = patch.dict(os.environ, {'BOM_IPSW': str(script)})
        patcher.start()
        self.addCleanup(patcher.stop)
        return script

    def test_acquire_downloads_decrypts_checks_and_keeps_the_ipa(self):
        self.fake_ipsw()
        kept = acquire.acquire('US')
        self.assertEqual(kept['version'], '1.26.60')
        self.assertFalse(kept['encrypted'])
        self.assertEqual(kept['source'], {'kind': 'ipsw', 'ipswVersion': '3.1.758', 'ipswTap': None,
                                          'storeFront': 'US'})
        self.assertTrue(Path(kept['path']).is_file())
        self.assertEqual(kept['sha256'], acquire.sha256(kept['path']))
        self.assertEqual([entry['version'] for entry in acquire.installed()], ['1.26.60'])
        self.assertEqual(list(acquire.STAGING.iterdir()), [])
        calls = self.log.read_text().splitlines()
        self.assertTrue(any(call.startswith('download ipa --store-front US --output') for call in calls))
        self.assertTrue(any(call.startswith('macho decrypt-ipa') for call in calls))

    def test_acquiring_again_replaces_the_same_version(self):
        self.fake_ipsw()
        first = acquire.acquire('US')
        second = acquire.acquire('US')
        self.assertEqual(first['path'], second['path'])
        self.assertEqual(len(acquire.installed()), 1)
        self.assertEqual([path.name for path in acquire.IPAS.iterdir()], ['1.26.60'])

    def test_output_is_redacted(self):
        self.fake_ipsw()
        with patch('builtins.print') as shown:
            acquire.acquire('US')
        printed = ' '.join(str(call.args[0]) for call in shown.call_args_list)
        self.assertNotIn('player@example.com', printed)
        self.assertIn('<apple-account>', printed)

    def test_a_still_encrypted_result_is_not_kept(self):
        self.fake_ipsw(decrypted_cryptid=1)
        with self.assertRaisesRegex(acquire.AcquireError, 'still encrypted'):
            acquire.acquire('US')
        self.assertEqual(acquire.installed(), [])
        self.assertEqual(list(acquire.STAGING.iterdir()), [])

    def test_a_needed_sign_in_points_to_terminal(self):
        self.fake_ipsw(download_error='? Please type your username: EOF')
        with self.assertRaisesRegex(acquire.AcquireError, 'Run this in Terminal'):
            acquire.acquire('US')

    def test_an_unowned_app_is_not_bought(self):
        self.fake_ipsw(download_error='failed to purchase app: paid apps cannot be purchased')
        with self.assertRaisesRegex(acquire.AcquireError, 'does not own Minecraft'):
            acquire.acquire('US')

    def test_nothing_runs_until_ipsw_is_set_up(self):
        self.fake_ipsw()
        self.authorization.unlink()
        with self.assertRaisesRegex(acquire.AcquireError, 'export-auth'):
            acquire.acquire('US')
        self.assertFalse(any('download' in call for call in self.log.read_text().splitlines()))

    def test_old_ipsw_is_not_used(self):
        self.fake_ipsw(version='3.1.700')
        state = acquire.status()
        self.assertFalse(state['ready'])
        self.assertEqual(state['steps'][0]['id'], 'update')

    def test_homebrew_cores_ipsw_cannot_decrypt(self):
        cellar = self.folder / 'Cellar/ipsw/3.1.757'
        (cellar / 'bin').mkdir(parents=True)
        (cellar / 'INSTALL_RECEIPT.json').write_text(json.dumps({'source': {'tap': 'homebrew/core'}}))
        self.assertEqual(acquire.ipsw_tap(cellar / 'bin/ipsw'), 'homebrew/core')
        script = self.fake_ipsw()
        with patch.object(acquire, 'ipsw_tap', return_value='homebrew/core'):
            state = acquire.status()
        self.assertEqual(state['ipsw'], str(script))
        self.assertFalse(state['ready'])
        self.assertEqual(state['steps'][0]['id'], 'tap')

    def test_store_front_must_be_a_country_code(self):
        self.fake_ipsw()
        for value in ('', 'usa', 'U$', '--password'):
            with self.subTest(value), self.assertRaisesRegex(acquire.AcquireError, 'two-letter'):
                acquire.acquire(value)

    def test_an_ipa_the_player_already_has_can_be_imported(self):
        kept = acquire.import_ipa(ipa(self.folder / 'mine.ipa'))
        self.assertEqual(kept['source'], {'kind': 'import'})
        self.assertTrue((self.folder / 'mine.ipa').is_file())
        with self.assertRaisesRegex(acquire.AcquireError, 'still encrypted'):
            acquire.import_ipa(ipa(self.folder / 'locked.ipa', executable=mach_o(cryptid=1)))


if __name__ == '__main__':
    unittest.main()
