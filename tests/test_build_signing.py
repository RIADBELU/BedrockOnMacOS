"""Keychain clients must keep one code identity across builds so updates don't re-prompt."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import build_signing


LISTING = '''  1) 054E63C66B0A46EDCA4CF3A93C8AA230E41A5DF5 "Developer ID Application: Example (TEAM123456)"
  2) 12B20D96E85AC2E8FEA733F005DD39472DBD93C9 "Apple Development: Example (LBCH2XJ7UK)"
     2 valid identities found
'''


class SigningTests(unittest.TestCase):
    def setUp(self):
        build_signing.identity.cache_clear()
        build_signing.identities.cache_clear()
        self.addCleanup(build_signing.identity.cache_clear)
        self.addCleanup(build_signing.identities.cache_clear)

    def test_only_developer_id_application_identities_are_selected(self):
        self.assertEqual(build_signing.parse_identities(LISTING), ['054E63C66B0A46EDCA4CF3A93C8AA230E41A5DF5'])
        self.assertEqual(build_signing.parse_identities('     0 valid identities found\n'), [])

    def test_environment_identity_wins(self):
        with patch.dict(os.environ, {'BOM_CODESIGN_IDENTITY': 'Developer ID Application: Chosen'}):
            self.assertEqual(build_signing.identity(), 'Developer ID Application: Chosen')

    def test_identifiers_are_fixed_per_client(self):
        self.assertEqual(build_signing.KEYCHAIN_CLIENTS,
                         {'xodus-cli': 'dev.bedrockonmacos.xodus',
                          'BlockintoshAuth': 'dev.blockintosh.auth', 'blockintosh-engine': 'blockintosh-engine',
                          'BedrockCredentials': 'dev.bedrockonmacos.credentials'})

    def test_release_refuses_ad_hoc_keychain_clients(self):
        with patch.dict(os.environ, {'BOM_CODESIGN_IDENTITY': '-'}), \
                patch.object(build_signing.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                build_signing.sign_keychain_client(Path('/tmp/xodus-cli'), require_stable=True)
            run.assert_not_called()

    def test_ad_hoc_requirement_is_build_specific(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'BedrockCredentials'
            shutil.copyfile('/usr/bin/true', binary)
            binary.chmod(0o755)
            with patch.dict(os.environ, {'BOM_CODESIGN_IDENTITY': '-'}):
                build_signing.sign_keychain_client(binary)
            self.assertFalse(build_signing.is_stable(binary))
            info = subprocess.run(['/usr/bin/codesign', '-dv', str(binary)], capture_output=True, text=True).stderr
            self.assertIn('Identifier=dev.bedrockonmacos.credentials', info)


    def test_a_profile_covers_only_the_certificates_it_lists(self):
        import hashlib
        import plistlib
        listed, other = b'listed certificate', b'another certificate from the same team'
        decoded = plistlib.dumps({'DeveloperCertificates': [listed]})
        with patch.object(build_signing.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, decoded, b'')):
            self.assertTrue(build_signing.profile_covers('profile', hashlib.sha1(listed).hexdigest()))
            self.assertFalse(build_signing.profile_covers('profile', hashlib.sha1(other).hexdigest().upper()))

    def test_a_named_identity_resolves_to_its_one_certificate(self):
        found = 'SHA-1 hash: 6BEE662F5A0000000000000000000000000000AA\n    "labl"<blob>="Developer ID Application: X"\n'
        with patch.object(build_signing.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, found, '')) as run:
            self.assertEqual(build_signing.certificate_sha1('Developer ID Application: X', 'ci.keychain'),
                             '6BEE662F5A0000000000000000000000000000AA')
        self.assertEqual(run.call_args[0][0][-1], 'ci.keychain')
        with patch.object(build_signing.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            self.assertIsNone(build_signing.certificate_sha1('Developer ID Application: Missing'))

    def test_the_identity_the_profile_lists_signs_its_hosts(self):
        mine, theirs = 'A' * 40, 'B' * 40
        with patch.object(build_signing, 'identities', return_value=(mine, theirs)), \
                patch.object(build_signing, 'profile_certificates', return_value={theirs}):
            self.assertEqual(build_signing.covering_identity('profile'), theirs)
        with patch.object(build_signing, 'identities', return_value=(mine,)), \
                patch.object(build_signing, 'profile_certificates', return_value={theirs}):
            self.assertIsNone(build_signing.covering_identity('profile'))

if __name__ == '__main__':
    unittest.main()
