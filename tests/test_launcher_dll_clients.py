"""Latite and Flarial from their own release pages, with every download mocked (no network)."""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dll_clients as clients
import launcher_dll_injection as injection


def pe(machine=0x8664):
    data = bytearray(0x200)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3c, 0x80)
    data[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<H', data, 0x84, machine)
    struct.pack_into('<H', data, 0x96, 0x2022)
    return bytes(data)

LATITE_URL = 'https://github.com/LatiteClient/Latite/releases/download/v2.9.1/Latite.dll'
ASSETS = 'https://release-assets.githubusercontent.com/github-production-release-asset/1/2?sig=x'


class Response(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


def latite_release(dll, tag='v2.9.1'):
    return json.dumps({'tag_name': tag, 'assets': [
        {'name': 'Latite.dll', 'browser_download_url': LATITE_URL.replace('v2.9.1', tag),
         'digest': 'sha256:' + hashlib.sha256(dll).hexdigest()}]}).encode()


class DLLClientTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.prefix, self.game = root / 'prefix', root / 'game'
        self.prefix.mkdir()
        self.game.mkdir()
        self.data = patch.object(clients, 'DATA', root / 'data')
        self.data.start()
        self.dll = pe() + b'latite one'
        self.flarial = pe() + b'flarial one'
        self.served = {}
        self.requested = []
        self.serve_latite(self.dll)
        self.serve_flarial(self.flarial)
        self.open = patch.object(clients, '_open', self.fake_open)
        self.open.start()

    def tearDown(self):
        self.open.stop()
        self.data.stop()
        self.temporary.cleanup()

    def serve_latite(self, dll, tag='v2.9.1', published=None):
        self.served[clients.LATITE_RELEASE] = latite_release(published or dll, tag)
        # GitHub's release download redirects to its asset storage, as it does live
        self.served[LATITE_URL.replace('v2.9.1', tag)] = (ASSETS, dll)

    def serve_flarial(self, dll, published=None):
        self.served[clients.FLARIAL_HASHES] = json.dumps(
            {'Release': hashlib.sha256(published or dll).hexdigest(), 'Beta': '0' * 64}).encode()
        self.served[clients.FLARIAL_VERSIONS] = b'["1.26.50", "1.26.60", "1.26.70"]'
        self.served[clients.FLARIAL_DLL] = dll

    def fake_open(self, request, timeout=None):
        url = request.full_url if isinstance(request, Request) else request
        self.requested.append(url)
        body = self.served[url]
        if isinstance(body, tuple):
            target, body = body
            self.assertTrue(clients.allowed(target))
            return Response(body, target)
        return Response(body, url)

    def test_only_the_clients_own_downloads_are_allowed(self):
        for url in (LATITE_URL, clients.LATITE_RELEASE, clients.FLARIAL_DLL, clients.FLARIAL_HASHES,
                    clients.FLARIAL_VERSIONS, ASSETS):
            self.assertTrue(clients.allowed(url), url)
        for url in ('http://cdn.flarial.xyz/dll/latest.dll', 'https://cdn.flarial.xyz/dll/beta.dll',
                    'https://github.com/someone/Latite/releases/download/v1/Latite.dll',
                    'https://api.github.com/repos/someone/else/releases/latest',
                    'https://mirror.example/Latite.dll', 'https://user@cdn.flarial.xyz/dll/latest.dll',
                    'https://cdn.flarial.xyz:8443/dll/latest.dll'):
            self.assertFalse(clients.allowed(url), url)
        with self.assertRaisesRegex(RuntimeError, 'own release page'):
            clients.fetch('https://mirror.example/Latite.dll')
        self.assertEqual(self.requested, [])

    def test_a_redirect_to_another_site_is_refused(self):
        handler = clients._Redirects()
        with self.assertRaisesRegex(RuntimeError, 'mirror.example'):
            handler.redirect_request(Request(LATITE_URL), None, 302, 'Found', {}, 'https://mirror.example/Latite.dll')
        self.assertIsNotNone(handler.redirect_request(Request(LATITE_URL), None, 302, 'Found', {}, ASSETS))

    def test_a_release_linking_elsewhere_is_refused(self):
        release = json.loads(latite_release(self.dll))
        release['assets'][0]['browser_download_url'] = 'https://mirror.example/Latite.dll'
        self.served[clients.LATITE_RELEASE] = json.dumps(release).encode()
        with self.assertRaisesRegex(RuntimeError, 'other than its GitHub releases'):
            clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'], [])

    def test_hash_mismatch_is_rejected(self):
        self.serve_latite(self.dll, published=pe() + b'what GitHub says')
        with self.assertRaisesRegex(RuntimeError, 'does not match the SHA-256 GitHub publishes'):
            clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        self.serve_flarial(self.flarial, published=pe() + b'what flarial.xyz says')
        with self.assertRaisesRegex(RuntimeError, 'does not match the SHA-256 flarial.xyz publishes'):
            clients.install(self.prefix, self.game, 'flarial', '1.26.5001.0')
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'], [])

    def test_a_checked_download_still_has_to_be_an_x64_dll(self):
        self.serve_flarial(pe(machine=0x014c))
        with self.assertRaisesRegex(RuntimeError, '32-bit'):
            clients.install(self.prefix, self.game, 'flarial', '1.26.5001.0')
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'], [])

    def test_install_records_where_it_came_from(self):
        clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        clients.install(self.prefix, self.game, 'flarial', '1.26.5001.0')
        dlls = injection.status(self.prefix, self.game)['dlls']
        self.assertEqual([d['file'] for d in dlls], ['Latite.dll', 'Flarial.dll'])
        self.assertEqual(dlls[0]['source']['label'], 'Latite v2.9.1')
        self.assertEqual(dlls[0]['source']['origin'], 'GitHub')
        self.assertEqual(dlls[0]['source']['sha256'], hashlib.sha256(self.dll).hexdigest())
        self.assertEqual(dlls[1]['source']['label'], 'Flarial Release')
        self.assertEqual(dlls[1]['source']['supports'], ['1.26.50', '1.26.60', '1.26.70'])
        self.assertTrue(injection.status(self.prefix, self.game)['enabled'])
        # the download went through GitHub's own redirect
        self.assertIn(LATITE_URL, self.requested)
        # a DLL the player adds over it is theirs again
        own = Path(self.temporary.name) / 'Latite.dll'
        own.write_bytes(pe())
        injection.add(self.prefix, self.game, own)
        self.assertNotIn('source', injection.status(self.prefix, self.game)['dlls'][0])

    def test_update_detection_and_update(self):
        clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        injection.configure(self.prefix, self.game, dll='Latite.dll', dll_enabled=False)
        latite = next(c for c in clients.catalogue(self.prefix, self.game, '1.26.4101.0', 'force')['clients']
                      if c['id'] == 'latite')
        self.assertEqual((latite['installedLabel'], latite['updateAvailable']), ('Latite v2.9.1', False))
        # up to date: nothing is downloaded again
        before = len(self.requested)
        clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        self.assertNotIn(LATITE_URL, self.requested[before:])

        newer = pe() + b'latite two'
        self.serve_latite(newer, tag='v2.9.2')
        # within the hour, the page reads the last check
        catalogue = clients.catalogue(self.prefix, self.game, '1.26.4101.0', 'auto')
        self.assertFalse(catalogue['clients'][0]['updateAvailable'])
        latite = clients.catalogue(self.prefix, self.game, '1.26.4101.0', 'force')['clients'][0]
        self.assertTrue(latite['updateAvailable'])
        self.assertEqual(latite['latestLabel'], 'Latite v2.9.2')
        flarial = clients.catalogue(self.prefix, self.game, '1.26.4101.0', 'never')['clients'][1]
        self.assertIsNone(flarial['installedFile'])
        self.assertFalse(flarial['updateAvailable'])

        clients.install(self.prefix, self.game, 'latite', '1.26.4101.0')
        dll, = injection.status(self.prefix, self.game)['dlls']
        self.assertEqual((dll['source']['label'], dll['sha256']), ('Latite v2.9.2', hashlib.sha256(newer).hexdigest()))
        # the player's choice to skip it is kept through the update
        self.assertFalse(dll['enabled'])
        self.assertFalse(clients.catalogue(self.prefix, self.game, '1.26.4101.0', 'never')['clients'][0]['updateAvailable'])

    def test_a_failed_check_keeps_the_last_answer(self):
        clients.catalogue(self.prefix, self.game, '1.26.5001.0', 'force')
        with patch.object(clients, '_open', side_effect=OSError('offline')):
            found = clients.catalogue(self.prefix, self.game, '1.26.5001.0', 'force')['clients']
        self.assertEqual([c['latestLabel'] for c in found], ['Latite v2.9.1', 'Flarial Release'])
        self.assertTrue(all('connection' in c['error'] for c in found))

    def test_flarial_warns_on_a_build_it_does_not_list(self):
        for package, fits in (('1.26.5001.0', True), ('1.26.7203.0', True), ('1.26.8001.0', False), ('1.26.80', None)):
            flarial = clients.catalogue(self.prefix, self.game, package, 'force')['clients'][1]
            self.assertEqual(flarial['fits'], fits, package)
            self.assertEqual(flarial['warning'] is not None, fits is False)
        warning = clients.catalogue(self.prefix, self.game, '1.26.8001.0', 'never')['clients'][1]['warning']
        self.assertIn('Flarial lists Minecraft 1.26.50, 1.26.60, 1.26.70, not 1.26.80', warning)
        with patch('builtins.print') as said:
            clients.install(self.prefix, self.game, 'flarial', '1.26.8001.0')
        self.assertTrue(any('Warning: Flarial lists' in call.args[0] for call in said.call_args_list))
        # installed anyway
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'][0]['file'], 'Flarial.dll')

    def test_latite_wildcards(self):
        self.assertTrue(clients.fits('latite', ['1.26.4x'], '1.26.4101.0'))
        self.assertFalse(clients.fits('latite', ['1.26.4x'], '1.26.5001.0'))
        self.assertTrue(clients.fits('latite', ['1.26.30', '1.26.31'], '1.26.3101.0'))
        self.assertFalse(clients.fits('latite', ['1.26.30'], '1.26.3101.0'))
        self.assertIsNone(clients.fits('latite', [], '1.26.3101.0'))


def latite_image(version=b'v2.9.1', supported=(b'1.26.4x',)):
    """A minimal PE32+ with Latite's three exports, compiled the way Latite's releases are."""
    base, text_rva, data_rva = 0x180000000, 0x1000, 0x2000
    image = bytearray(0x3000)
    image[:2] = b'MZ'
    struct.pack_into('<I', image, 0x3c, 0x80)
    image[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HH', image, 0x84, 0x8664, 2)
    struct.pack_into('<HH', image, 0x94, 0xf0, 0x2022)
    optional = 0x98
    struct.pack_into('<H', image, optional, 0x20b)
    struct.pack_into('<Q', image, optional + 24, base)
    struct.pack_into('<I', image, optional + 112, data_rva)
    for i, rva in enumerate((text_rva, data_rva)):
        struct.pack_into('<IIII', image, optional + 0xf0 + 40 * i + 8, 0x1000, rva, 0x1000, rva)
    # the export directory at the start of the data section
    names = [b'LatiteGetDllVersion', b'LatiteGetSupportedMinecraftVersion', b'LatiteGetSupportedMinecraftVersionCount']
    functions, name_rvas, ordinals = data_rva + 0x40, data_rva + 0x60, data_rva + 0x80
    struct.pack_into('<IIIII', image, data_rva + 20, 3, 3, functions, name_rvas, ordinals)
    at = data_rva + 0x100
    for i, name in enumerate(names):
        image[at:at + len(name)] = name
        struct.pack_into('<I', image, name_rvas + 4 * i, at)
        struct.pack_into('<H', image, ordinals + 2 * i, i)
        at += len(name) + 1
    version_text, version_pointer, table = data_rva + 0x200, data_rva + 0x220, data_rva + 0x240
    image[version_text:version_text + len(version)] = version
    struct.pack_into('<Q', image, version_pointer, base + version_text)
    strings = data_rva + 0x300
    for i, entry in enumerate(supported):
        image[strings:strings + len(entry)] = entry
        struct.pack_into('<QQ', image, table + 16 * i, base + strings, len(entry))
        strings += 0x20
    code = text_rva
    struct.pack_into('<I', image, functions, code)
    image[code:code + 8] = b'\x48\x8b\x05' + struct.pack('<i', version_pointer - (code + 7)) + b'\xc3'
    code = text_rva + 0x10
    struct.pack_into('<I', image, functions + 4, code)
    image[code:code + 25] = (b'\x83\xf9' + bytes([len(supported)]) + b'\x72\x03\x33\xc0\xc3\x8b\xc1\x48\x8d\x0d' +
                             struct.pack('<i', table - (code + 17)) + b'\x48\x03\xc0\x48\x8b\x04\xc1\xc3')
    code = text_rva + 0x30
    struct.pack_into('<I', image, functions + 8, code)
    image[code:code + 6] = b'\xb8' + struct.pack('<I', len(supported)) + b'\xc3'
    return bytes(image)


class LatiteExportTests(unittest.TestCase):
    def test_reads_the_builds_latite_reports(self):
        injection.check_dll(latite_image())
        self.assertEqual(clients.latite_info(latite_image()), ('v2.9.1', ['1.26.4x']))
        self.assertEqual(clients.latite_info(latite_image(supported=(b'1.26.30', b'1.26.31'))),
                         ('v2.9.1', ['1.26.30', '1.26.31']))

    def test_unknown_shapes_give_no_answer(self):
        self.assertEqual(clients.latite_info(pe()), (None, []))
        self.assertEqual(clients.latite_info(latite_image(supported=(b'not a version',))), ('v2.9.1', []))
        changed = bytearray(latite_image())
        changed[0x1010] = 0x90
        self.assertEqual(clients.latite_info(bytes(changed)), ('v2.9.1', []))

    def test_install_reads_latites_builds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'prefix').mkdir()
            (root / 'game').mkdir()
            dll = latite_image()
            served = {clients.LATITE_RELEASE: latite_release(dll), LATITE_URL: dll}
            with patch.object(clients, 'DATA', root / 'data'), \
                    patch.object(clients, '_open', lambda request, timeout=None: Response(served[request.full_url],
                                                                                          request.full_url)), \
                    patch('builtins.print') as said:
                clients.install(root / 'prefix', root / 'game', 'latite', '1.26.7001.0')
                latite = clients.catalogue(root / 'prefix', root / 'game', '1.26.7001.0')['clients'][0]
            self.assertEqual(latite['supports'], ['1.26.4x'])
            self.assertIn('Latite lists Minecraft 1.26.4x, not 1.26.70', latite['warning'])
            self.assertTrue(any('Warning: Latite lists' in call.args[0] for call in said.call_args_list))


if __name__ == '__main__':
    unittest.main()
