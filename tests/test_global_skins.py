"""Global skin packs: import, launch-time restore into premium_cache, and what is never touched."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_content_migration as migration
import launcher_global_skins as skins
import launcher_profile_lifecycle as lifecycle
import launcher_profiles as profiles
import launcher_service as service
import launcher_shared_content as shared

PACK = '11111111-2222-3333-4444-555555555555'
OTHER = '66666666-7777-8888-9999-000000000000'


class GlobalSkinPackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.data = self.root / 'data'
        for module in (profiles, service):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        self.messages = []
        # An explicit development prefix: not a managed profile, so no shared library.
        self.prefix = self.root / 'prefix'
        self.namespace(self.prefix).mkdir(parents=True)

    def namespace(self, prefix, user='crossover', edition='release'):
        return prefix / 'drive_c/users' / user / 'AppData/Roaming' / skins.NAMESPACES[edition]

    def cache(self, prefix=None, user='crossover', edition='release'):
        return self.namespace(prefix or self.prefix, user, edition) / 'premium_cache/skin_packs'

    def pack(self, folder, identifier=PACK, kind='skin_pack', geometry=True, label='Robots'):
        folder.mkdir(parents=True)
        (folder / 'manifest.json').write_text(json.dumps({
            'format_version': 1, 'header': {'name': 'pack.name', 'uuid': identifier, 'version': [1, 0, 0]},
            'modules': [{'type': kind, 'uuid': str(uuid.uuid4()), 'version': [1, 0, 0]}]}))
        (folder / 'skins.json').write_text(json.dumps({'localization_name': 'robots', 'skins': [{}, {}]}))
        (folder / 'texts').mkdir()
        (folder / 'texts/en_US.lang').write_text('skinpack.robots=' + label + '\n')
        if geometry:
            (folder / 'geometry.json').write_text('{"geometry.robot": {}}')
        return folder

    def archive(self, name='robots.mcpack', **options):
        folder = self.pack(self.root / 'sources' / uuid.uuid4().hex / 'Robots', **options)
        path = self.root / name
        with zipfile.ZipFile(path, 'w') as archive:
            for file in folder.rglob('*'):
                archive.write(file, file.relative_to(folder.parent).as_posix())
        return path

    def restore(self, prefix=None, edition='release'):
        return skins.restore(prefix or self.prefix, edition, emit=self.messages.append)

    def service(self, *args):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['launcher_service.py', *args]), contextlib.redirect_stdout(output):
            service.main()
        return json.loads(output.getvalue())

    def test_import_reads_the_pack_and_reports_custom_geometry(self):
        result = skins.add(self.archive())
        self.assertEqual(result['imported'], [PACK])
        [pack] = result['packs']
        self.assertEqual((pack['name'], pack['version'], pack['skins']), ('Robots', '1.0.0', 2))
        self.assertTrue(pack['hasGeometry'] and pack['enabled'] and pack['release'] and pack['preview'])
        stored = self.data / skins.STORE / PACK
        self.assertEqual(Path(pack['path']), stored / skins.PAYLOAD)
        source = json.loads((stored / skins.SOURCE).read_text())
        self.assertEqual(source['signature'], migration.signature(stored / skins.PAYLOAD))
        self.assertFalse(skins.add(self.archive(geometry=False, name='plain.zip'), replace=True)['packs'][0]['hasGeometry'])

    def test_a_folder_imports_and_other_pack_types_are_refused(self):
        folder = self.pack(self.root / 'folder/Robots')
        self.assertEqual(skins.add(folder)['imported'], [PACK])
        with self.assertRaisesRegex(RuntimeError, 'not a skin pack'):
            skins.add(self.archive(name='resources.mcpack', identifier=OTHER, kind='resources'))
        self.assertEqual([p['uuid'] for p in skins.packs()], [PACK])

    def test_a_duplicate_uuid_waits_for_replace_and_keeps_the_players_choices(self):
        skins.add(self.archive())
        skins.configure(PACK, preview=False)
        result = skins.add(self.archive(name='new.mcpack', label='Robots 2'))
        self.assertEqual((result['imported'], result['duplicates']), ([], [{'uuid': PACK, 'name': 'Robots 2'}]))
        self.assertEqual(skins.packs()[0]['name'], 'Robots')
        result = skins.add(self.archive(name='new.mcpack', label='Robots 2'), replace=True)
        self.assertEqual(result['imported'], [PACK])
        self.assertEqual((result['packs'][0]['name'], result['packs'][0]['preview']), ('Robots 2', False))

    def test_restore_copies_missing_and_changed_packs_back_into_premium_cache(self):
        skins.add(self.archive())
        library = self.data / skins.STORE / PACK / skins.PAYLOAD
        self.assertEqual(self.restore(), 1)
        copy = self.cache() / PACK
        self.assertEqual(migration.signature(copy), migration.signature(library))
        self.assertFalse(copy.is_symlink())
        self.assertIn('Restored 1 global skin pack.', self.messages)
        self.assertEqual(self.restore(), 0)  # already in place
        # The game deleted it: it comes back.
        for file in sorted(copy.rglob('*'), reverse=True):
            file.rmdir() if file.is_dir() else file.unlink()
        copy.rmdir()
        self.assertEqual(self.restore(), 1)
        # A partly pruned copy is replaced with a whole one.
        (copy / 'geometry.json').unlink()
        self.assertEqual(self.restore(), 1)
        self.assertEqual(migration.signature(copy), migration.signature(library))
        # The library itself is never changed by a restore.
        self.assertTrue((library / 'geometry.json').is_file())

    def test_restore_never_touches_the_players_own_folders(self):
        skins.add(self.archive())
        cache = self.cache()
        own = self.pack(cache / 'MySkins', identifier=OTHER)
        same_pack = self.pack(self.cache(edition='preview') / 'ManualCopy', label='Manual')
        squatter = cache / PACK
        squatter.mkdir(parents=True)
        (squatter / 'notes.txt').write_text('mine')
        before = {path: migration.signature(path) for path in (own, same_pack, squatter)}
        self.namespace(self.prefix, edition='preview').mkdir(parents=True, exist_ok=True)
        self.assertEqual(self.restore(), 0)
        # The player already has this pack in Preview: no second copy beside it.
        self.assertEqual(self.restore(edition='preview'), 0)
        self.assertFalse((self.cache(edition='preview') / PACK).exists())
        skins.remove(PACK)
        self.restore(); self.restore(edition='preview')
        self.assertEqual({path: migration.signature(path) for path in before}, before)

    def test_removed_or_disabled_packs_leave_only_the_copies_the_launcher_placed(self):
        skins.add(self.archive())
        skins.add(self.archive(name='other.mcpack', identifier=OTHER, label='Knights'))
        self.namespace(self.prefix, edition='preview').mkdir(parents=True)
        self.assertEqual(self.restore(), 2)
        self.assertEqual(self.restore(edition='preview'), 2)
        own = self.pack(self.cache() / 'MySkins', identifier=str(uuid.uuid4()))
        skins.configure(OTHER, release=False)
        skins.remove(PACK)
        self.restore(); self.restore(edition='preview')
        self.assertEqual(sorted(p.name for p in self.cache().iterdir() if not p.name.startswith('.')), ['MySkins'])
        self.assertEqual(sorted(p.name for p in self.cache(edition='preview').iterdir() if not p.name.startswith('.')), [OTHER])
        self.assertTrue((own / 'manifest.json').is_file())
        self.assertIn('Removed 2 skin packs no longer in your global skin packs.', self.messages)
        skins.configure(OTHER, enabled=False)
        self.restore(edition='preview')
        self.assertFalse((self.cache(edition='preview') / OTHER).exists())

    def test_a_linked_premium_cache_is_not_followed(self):
        skins.add(self.archive())
        outside = self.root / 'outside'
        outside.mkdir()
        (self.namespace(self.prefix) / 'premium_cache').symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.restore(), 0)
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_managed_profile_gets_one_copy_in_its_shared_library(self):
        skins.add(self.archive())
        record = profiles.create_profile('Survival')
        prefix = Path(record['prefixes']['mcsoda-x64'])
        for user in ('crossover', 'steamuser'):
            self.namespace(prefix, user).mkdir(parents=True)
        with patch.object(shared, 'game_closed'):
            shared.prepare(prefix, emit=lambda _: None)
        self.assertTrue(self.namespace(prefix).is_symlink())
        self.assertEqual(self.restore(prefix), 1)
        library = self.data / 'profiles' / record['id'] / shared.LIBRARY / 'Minecraft Bedrock/premium_cache/skin_packs' / PACK
        self.assertTrue((library / 'geometry.json').is_file())

    def test_lru_is_left_alone_unless_the_setting_is_on(self):
        skins.add(self.archive())
        lru = self.cache().parent / '.lru.json'
        lru.parent.mkdir(parents=True)
        original = {'version': 1, 'entries': [{'id': 'marketplace', 'last_used_sec': 5}]}
        lru.write_text(json.dumps(original))
        self.restore()
        self.assertEqual(json.loads(lru.read_text()), original)
        skins.configure(touch_lru=True)
        self.restore()
        entries = {entry['id']: entry for entry in json.loads(lru.read_text())['entries']}
        self.assertEqual(entries['marketplace'], original['entries'][0])
        self.assertGreater(entries[PACK]['last_used_sec'], 5)

    def test_reset_keeps_the_library(self):
        self.assertIn(skins.STORE, lifecycle.RESET_KEEP)

    def test_service_commands(self):
        source = self.archive()
        self.assertEqual(self.service('global-skins-list')['packs'], [])
        self.assertEqual(self.service('global-skins-add', '--source', str(source))['imported'], [PACK])
        self.assertEqual(self.service('global-skins-add', '--source', str(source))['duplicates'][0]['uuid'], PACK)
        changed = self.service('global-skins-setting', '--pack', PACK, '--enabled', 'off', '--preview', 'off')
        self.assertEqual((changed['packs'][0]['enabled'], changed['packs'][0]['preview'], changed['touchLRU']), (False, False, False))
        self.assertEqual(self.service('global-skins-remove', '--pack', PACK)['packs'], [])


if __name__ == '__main__':
    unittest.main()
