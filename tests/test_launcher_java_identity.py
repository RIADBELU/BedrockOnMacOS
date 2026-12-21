import hashlib
from contextlib import closing
import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_identity as identity
import launcher_java_content as content


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.mods = self.root / 'minecraft' / 'mods'
        self.mods.mkdir(parents=True)
        self.path = self.mods / 'renamed.jar'
        with zipfile.ZipFile(self.path, 'w') as jar:
            jar.writestr('fabric.mod.json', json.dumps({'id': 'example', 'name': 'Actual name', 'version': '1.2.3'}))

    def test_embedded_and_prism_hash_verified(self):
        self.assertEqual(identity._embedded(self.path, 'mod')['title'], 'Actual name')
        if identity.tomllib is None:
            self.skipTest('TOML needs packaged Python')
        index = self.mods / '.index'
        index.mkdir()
        digest = hashlib.sha512(self.path.read_bytes()).hexdigest()
        sidecar = index / 'example.pw.toml'
        sidecar.write_text(f"""filename = "renamed.jar"
name = "Official example"
[download]
hash-format = "sha512"
hash = "{digest}"
[update.modrinth]
mod-id = "abcdefgh"
version = "12345678"
""")
        files = {'renamed.jar': self.path}
        self.assertEqual(identity._packwiz(self.mods, files)['renamed.jar']['project'], 'abcdefgh')
        self.path.write_bytes(b'different contents')
        self.assertEqual(identity._packwiz(self.mods, files), {})

    def test_modrinth_batch_checks_actual_file_hash_and_kind(self):
        digest = hashlib.sha512(self.path.read_bytes()).hexdigest()
        version = {'project_id': 'abcdefgh', 'version_number': '1.2.3', 'files': [{'hashes': {'sha512': digest}}]}
        project = {'id': 'abcdefgh', 'project_type': 'mod', 'title': 'Actual', 'icon_url': 'https://cdn.modrinth.com/icon.png'}
        with patch.object(identity.http, 'post_json', return_value={digest: version}) as send, patch.object(identity.http, 'fetch_json', return_value=[project]):
            self.assertEqual(identity._mr_lookup([digest], 'mod')[digest]['title'], 'Actual')
            self.assertEqual(send.call_args.args[1], {'hashes': [digest], 'algorithm': 'sha512'})
            self.assertEqual(identity._mr_lookup([digest], 'shader'), {})

    def test_curseforge_fingerprint_and_sha1(self):
        fingerprint = identity.murmur2(self.path.read_bytes())
        sha = hashlib.sha1(self.path.read_bytes()).hexdigest()
        item = {'fileFingerprint': fingerprint, 'modId': 123, 'displayName': '1.2.3', 'hashes': [{'algo': 1, 'value': sha}]}
        project = {'data': {'gameId': 432, 'classId': 6, 'name': 'Actual'}}
        payload = {'data': {'exactMatches': [{'id': 123, 'file': item}]}}
        with patch.object(identity.http, 'post_json', return_value=payload), patch.object(identity.http, 'fetch_json', return_value=project):
            self.assertEqual(identity._cf_lookup({'renamed.jar': self.path}, 'mod')['renamed.jar']['project'], 'cf:123')
            item['hashes'][0]['value'] = '0' * 40
            self.assertEqual(identity._cf_lookup({'renamed.jar': self.path}, 'mod'), {})
        self.assertEqual(identity.murmur2(b'abc'), identity.murmur2(b'a \tb\rc\n'))

    def test_curseforge_local_manifest(self):
        sha = hashlib.sha1(self.path.read_bytes()).hexdigest()
        (self.mods.parent / 'minecraftinstance.json').write_text(json.dumps({'installedAddons': [
            {'addonID': 123, 'name': 'Example', 'installedFile': {'fileNameOnDisk': 'renamed.jar', 'hashes': [{'algo': 1, 'value': sha}], 'displayName': 'v1'}}]}))
        result = identity._curse_index(self.mods.parent, {'renamed.jar': self.path})
        self.assertEqual(result['renamed.jar']['project'], 'cf:123')

    def test_modrinth_sqlite_cached_version(self):
        game = self.root / 'ModrinthApp' / 'profiles' / 'example'
        game.mkdir(parents=True)
        digest = hashlib.sha1(self.path.read_bytes()).hexdigest()
        with closing(sqlite3.connect(game.parent.parent / 'app.db')) as db:
            db.execute('CREATE TABLE cache (id TEXT, data_type TEXT, expires INTEGER, data TEXT)')
            db.execute('INSERT INTO cache VALUES (?,?,?,?)', ('version1', 'version', 1, json.dumps({
                'project_id': 'abcdefgh', 'version_number': '1.2', 'files': [{'hashes': {'sha1': digest}}]})))
            db.execute('INSERT INTO cache VALUES (?,?,?,?)', ('abcdefgh', 'project', 1, json.dumps({'title': 'Cached'})))
            db.commit()
        self.assertEqual(identity._modrinth_db(game, {'renamed.jar': self.path})['renamed.jar']['title'], 'Cached')

    def test_identity_cache_does_not_claim_file_ownership(self):
        record = {'id': 'fixture', 'loader': 'fabric'}
        files = {'renamed.jar': self.path}
        digest = hashlib.sha512(self.path.read_bytes()).hexdigest()
        with patch.object(identity.meta, 'JAVA', self.root / 'private-cache'), patch.object(identity, '_mr_lookup', return_value={digest: {
            'project': 'abcdefgh', 'title': 'Online', 'icon': 'https://cdn.modrinth.com/icon.png', 'version': '1.2.3'}}):
            identity.enrich(record, self.mods, 'mod', files, {})
            details, pending, _ = identity.local(record, self.mods, 'mod', files, {})
            self.assertEqual(details['renamed.jar']['title'], 'Online')
            self.assertFalse(pending)
            self.assertFalse((self.mods / content.MANIFEST).exists())
            self.path.write_bytes(b'changed')
            details, pending, _ = identity.local(record, self.mods, 'mod', files, {})
            self.assertNotIn('project', details['renamed.jar'])
            self.assertIn('renamed.jar', pending)


if __name__ == '__main__':
    unittest.main()
