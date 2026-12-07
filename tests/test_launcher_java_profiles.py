"""Local Java profiles: a username and a skin with no Microsoft sign-in, and the launch they feed.

A local profile is an entry of kind "local" in DATA/java/accounts.json: Minecraft's offline UUID for the name,
the literal "0" token, and a skin PNG kept in DATA/java/skins. It must reach a launch with no Keychain helper and
no network, while a signed-in (kind "microsoft") account keeps going through the Keychain as before.
"""
import hashlib
import struct
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_auth as auth
import launcher_java_meta as meta
import launcher_java_service as service


def png(width=64, height=64):
    """A PNG-shaped file: the signature and IHDR are all the skin check reads."""
    return (b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', width, height)
            + b'\x08\x06\x00\x00\x00' + b'\x00' * 32)


class LocalProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        for module, attribute, target in ((meta, 'JAVA', self.data / 'java'),
                                          (auth, 'ACCOUNTS', self.data / 'java' / 'accounts.json'),
                                          (auth, 'SKINS', self.data / 'java' / 'skins')):
            scope = patch.object(module, attribute, target)
            scope.start(); self.addCleanup(scope.stop)
        self.skins = self.data / 'java' / 'skins'

    def skin_file(self, width=64, height=64, name='skin.png'):
        path = self.data / name
        path.write_bytes(png(width, height))
        return path

    def microsoft(self, name='Real'):
        identifier = str(uuid.uuid4())
        auth.save({'version': 1, 'selected': identifier, 'offline': False, 'accounts': [
            {'id': identifier, 'name': name, 'uuid': str(uuid.uuid4()), 'kind': 'microsoft'}]})
        return identifier

    def test_offline_uuid_is_the_games_md5_uuid_for_the_name(self):
        digest = bytearray(hashlib.md5(b'OfflinePlayer:Alex').digest())
        digest[6] = (digest[6] & 0x0F) | 0x30
        digest[8] = (digest[8] & 0x3F) | 0x80
        self.assertEqual(auth.offline_uuid('Alex'), str(uuid.UUID(bytes=bytes(digest))))
        self.assertNotEqual(auth.offline_uuid('Alex'), auth.offline_uuid('Steve'))

    def test_create_local_profile_is_selected_and_needs_no_keychain(self):
        with patch.object(auth, 'credential', side_effect=AssertionError('the Keychain must not be used')):
            entry = auth.create_local('Steve')
        self.assertEqual(entry['kind'], 'local')
        self.assertEqual(entry['uuid'], auth.offline_uuid('Steve'))
        self.assertEqual(auth.state()['selected'], entry['id'])
        listed = auth.listing()
        self.assertEqual([account['name'] for account in listed['accounts']], ['Steve'])
        self.assertTrue(listed['accounts'][0]['kind'] == 'local')
        with patch.object(auth, 'credential', side_effect=AssertionError('the Keychain must not be used')):
            credentials = auth.credentials()
        self.assertEqual(credentials['name'], 'Steve')
        self.assertEqual(credentials['uuid'], auth.offline_uuid('Steve'))
        self.assertEqual(credentials['accessToken'], '0')
        self.assertTrue(credentials['local'])
        self.assertEqual(credentials['userType'], 'legacy')

    def test_usernames_follow_minecraft_rules_and_local_duplicates_are_rejected(self):
        for bad in ('', 'two words', 'name-that-is-far-too-long', 'émigré', 'semi;colon'):
            with self.assertRaises(RuntimeError):
                auth.create_local(bad)
        auth.create_local('Steve')
        with self.assertRaises(RuntimeError):
            auth.create_local('steve')
        self.assertEqual(auth.create_local('Player_9')['name'], 'Player_9')

    def test_skin_is_validated_stored_and_cleared(self):
        entry = auth.create_local('Skinful', str(self.skin_file()))
        stored = Path(entry['skin'])
        self.assertEqual(stored.parent, self.skins)
        self.assertTrue(stored.is_file())
        not_png = self.data / 'text.png'
        not_png.write_bytes(b'not a png at all')
        for bad in (not_png, self.skin_file(63, 63, 'odd.png'), self.data / 'nope.png'):
            with self.assertRaises(RuntimeError):
                auth.edit_local(entry['id'], skin=str(bad))
        kept = auth.edit_local(entry['id'], clear_skin=True)
        self.assertIsNone(kept['skin'])
        self.assertFalse(stored.exists())

    def test_rename_follows_the_name_and_keeps_the_skin(self):
        entry = auth.create_local('Original', str(self.skin_file()))
        renamed = auth.edit_local(entry['id'], name='Renamed')
        self.assertEqual(renamed['name'], 'Renamed')
        self.assertEqual(renamed['uuid'], auth.offline_uuid('Renamed'))
        self.assertNotEqual(renamed['uuid'], entry['uuid'])
        self.assertTrue(Path(entry['skin']).is_file())
        with self.assertRaises(RuntimeError):
            auth.edit_local(entry['id'], name='two words')

    def test_deleting_a_local_profile_skips_the_keychain_and_takes_the_skin(self):
        entry = auth.create_local('Gone', str(self.skin_file()))
        stored = Path(entry['skin'])
        with patch.object(auth, 'credential', side_effect=AssertionError('the Keychain must not be used')):
            listed = auth.sign_out(entry['id'])
        self.assertEqual(listed['accounts'], [])
        self.assertIsNone(listed['selected'])
        self.assertFalse(stored.exists())

    def test_a_signed_in_account_still_reads_its_refresh_token_from_the_keychain(self):
        identifier = self.microsoft()
        with patch.object(auth, 'credential', return_value=None) as keychain:
            with self.assertRaises(RuntimeError):
                auth.credentials()
            keychain.assert_called_with('read', identifier)
        with patch.object(auth, 'credential') as keychain:
            auth.sign_out(identifier)
            keychain.assert_called_once_with('delete', identifier)

    def test_only_a_local_profile_can_be_edited_as_one(self):
        identifier = self.microsoft()
        with self.assertRaises(RuntimeError):
            auth.edit_local(identifier, name='Changed')

    def test_the_service_exposes_the_profile_commands(self):
        parsed = service.parser().parse_args(
            ['java-profile-create', '--name', 'Steve', '--skin', '/tmp/skin.png'])
        self.assertEqual((parsed.command, parsed.name, parsed.skin), ('java-profile-create', 'Steve', '/tmp/skin.png'))
        parsed = service.parser().parse_args(['java-profile-edit', '--profile', str(uuid.uuid4()), '--no-skin'])
        self.assertEqual(parsed.command, 'java-profile-edit')
        self.assertTrue(parsed.no_skin)
        parsed = service.parser().parse_args(['java-profile-delete', '--profile', str(uuid.uuid4())])
        self.assertEqual(parsed.command, 'java-profile-delete')


if __name__ == '__main__':
    unittest.main()
