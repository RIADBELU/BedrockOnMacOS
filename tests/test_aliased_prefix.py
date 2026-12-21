"""A profile whose path Wine cannot use (a folder name ending in a period or space) must launch.

Wine is given an alias in a private directory. The profile's own checks compare paths with
the profile's folder, so they are given that folder; the alias stays what Wine sees.
"""
import ast
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_accounts as accounts
import launcher_content as content
import launcher_content_migration as migration
import launcher_profiles as profiles
import launcher_shared_content as shared
import launcher_user_paths as user_paths
import launcher_wine_paths as wine_paths


class AliasedPrefixTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        scope = patch.object(wine_paths, 'ALIAS_ROOT', self.root / 'aliases')
        scope.start(); self.addCleanup(scope.stop)

    def profile(self, home='player.'):
        """A launcher profile under a home folder Wine cannot name, and Wine's alias for its Rosetta prefix."""
        self.data = self.root / home / 'Library/Application Support/BedrockOnMacOS'
        for module in (profiles, accounts):
            scope = patch.object(module, 'DATA', self.data)
            scope.start(); self.addCleanup(scope.stop)
        for module, name in ((shared, 'game_closed'), (user_paths, 'configure_registry')):
            scope = patch.object(module, name, return_value=False)
            scope.start(); self.addCleanup(scope.stop)
        scope = patch.object(user_paths, 'profile_sid', return_value='S-1-5-21-0-0-0-1000')
        scope.start(); self.addCleanup(scope.stop)
        record = profiles.create_profile('Survival')
        self.profile_root = self.data / 'profiles' / record['id']
        self.prefix = Path(record['prefixes']['mcsoda-x64'])
        self.fex = Path(record['prefixes']['metalsharp-fex'])
        self.alias = wine_paths.wine_prefix(self.prefix)
        self.assertEqual(self.alias.parent, wine_paths.ALIAS_ROOT)
        return self.alias

    def world(self, prefix, user, name, value=b'world'):
        folder = (prefix / 'drive_c/users' / user / 'AppData/Roaming/Minecraft Bedrock/Users/123/games/com.mojang'
                  / 'minecraftWorlds' / name)
        (folder / 'db').mkdir(parents=True)
        (folder / 'db/data.ldb').write_bytes(value)
        (folder / 'level.dat').write_bytes(value)
        (folder / 'levelname.txt').write_text(name)
        return folder

    def launch(self, env):
        """The profile steps of a launch, in launch-experiment.py's order and with its arguments."""
        profile = wine_paths.profile_prefix(env['WINEPREFIX'])
        shared.prepare(profile, emit=lambda text: None)
        retained = user_paths.user_directory(profile)
        with patch('builtins.print'):
            roaming = user_paths.apply('/wine', env['WINEPREFIX'], env, user=retained)
        shared.prepare(profile, emit=lambda text: None)
        with patch.object(migration.subprocess, 'run', return_value=SimpleNamespace(returncode=1)):
            return roaming, migration.prepare('/wine', profile, env, roaming=roaming)

    def test_profile_prefix_follows_only_the_alias_made_for_that_prefix(self):
        for home in ('player.', 'player '):
            with self.subTest(home=home):
                prefix = self.root / home / 'prefix'
                alias = wine_paths.wine_prefix(prefix)
                self.assertNotEqual(alias, prefix)
                self.assertEqual(wine_paths.profile_prefix(alias), prefix)
                self.assertEqual(wine_paths.profile_prefix(str(alias)), prefix)
        ordinary = self.root / 'player/prefix'
        self.assertEqual(wine_paths.profile_prefix(wine_paths.wine_prefix(ordinary)), ordinary)
        # a prefix that is itself a link is not ours to follow: the profile checks must still see the link
        linked = self.root / 'linked-prefix'
        linked.symlink_to(self.root / 'player.' / 'prefix', target_is_directory=True)
        self.assertEqual(wine_paths.profile_prefix(linked), linked)

    def test_profile_prefix_refuses_an_alias_that_was_swapped(self):
        prefix = self.root / 'player.' / 'prefix'
        alias = wine_paths.wine_prefix(prefix)
        elsewhere = self.root / 'elsewhere'
        elsewhere.mkdir()
        alias.unlink()
        alias.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'unexpected data'):
            wine_paths.profile_prefix(alias)
        alias.unlink()
        alias.symlink_to('relative-target')
        with self.assertRaisesRegex(RuntimeError, 'unexpected data'):
            wine_paths.profile_prefix(alias)

    def test_a_launch_through_the_alias_reaches_the_game_and_keeps_every_world(self):
        alias = self.profile()
        old = self.world(self.prefix, 'steamuser', 'old', b'legacy')
        new = self.world(self.prefix, 'crossover', 'new', b'current')
        other = self.world(self.fex, 'crossover', 'fex', b'fex')
        before = {path: migration.signature(path.parents[5]) for path in (old, new, other)}
        env = {'WINEPREFIX': str(alias)}
        roaming, backups = self.launch(env)
        self.assertEqual(env['WINEPREFIX'], str(alias))  # Wine still gets the path it can use
        # the AppData path is worked out from the real prefix; that is the mismatch that stopped these launches
        self.assertTrue(roaming.is_relative_to(self.prefix))
        self.assertFalse(roaming.is_relative_to(alias))
        self.assertEqual(backups, [])
        # one library for the profile, with every world, and every original kept in a verified snapshot
        self.assertEqual({w['name'] for w in content.worlds(self.prefix)}, {'old', 'new', 'fex'})
        self.assertEqual({w['name'] for w in content.worlds(alias)}, {'old', 'new', 'fex'})
        self.assertEqual({w['name'] for w in content.worlds(self.fex)}, {'old', 'new', 'fex'})
        for world, digest in before.items():
            edition = world.parents[5]
            self.assertTrue(shared.managed_path(edition, edition.parents[5]))
            snapshots = list((self.profile_root / shared.BACKUPS).glob(
                '*/snapshots/' + edition.relative_to(self.profile_root).as_posix()))
            self.assertEqual([migration.signature(p) for p in snapshots], [digest])
        # a second launch finds nothing left to do and moves nothing
        sessions = sorted((self.profile_root / shared.BACKUPS).iterdir())
        self.assertEqual(self.launch(env)[1], [])
        self.assertEqual(sorted((self.profile_root / shared.BACKUPS).iterdir()), sessions)

    def test_the_alias_alone_is_not_a_profile(self):
        # why the launch passes the profile's folder: by the alias, the shared library is silently skipped
        alias = self.profile()
        self.assertIsNone(shared.context(alias))
        self.assertEqual(shared.context(wine_paths.profile_prefix(alias)), (self.profile_root, self.profile_root.name))

    def test_recovery_accepts_the_real_appdata_path_with_the_alias_as_the_prefix(self):
        # launch-experiment.py did exactly this: "Minecraft data recovery must stay inside the selected profile."
        prefix = self.root / 'player.' / 'prefix'
        alias = wine_paths.wine_prefix(prefix)
        old = self.world(prefix, 'steamuser', 'old', b'legacy')
        new = self.world(prefix, 'crossover', 'new', b'current')
        legacy, current = migration.signature(old), migration.signature(new.parents[5])
        roaming = prefix / 'drive_c/users/crossover/AppData/Roaming'
        with patch.object(migration.subprocess, 'run', return_value=SimpleNamespace(returncode=1)), \
                patch('builtins.print'):
            backups = migration.prepare('/wine', alias, {'WINEPREFIX': str(alias)}, roaming=roaming)
        self.assertEqual(migration.signature(old), legacy)
        self.assertEqual(migration.signature(Path(backups[0])), current)
        self.assertTrue(Path(backups[0]).is_relative_to(prefix / '.blockintosh-content-backups'))
        self.assertEqual({w['name'] for w in content.worlds(prefix)}, {'old', 'new'})
        # and the alias spelling of the same folder, as before
        self.assertEqual(migration.recover(alias, alias / 'drive_c/users/crossover/AppData/Roaming',
                                           emit=lambda text: None), [])

    def test_recovery_through_the_alias_still_refuses_anything_outside_the_profile(self):
        prefix = self.root / 'player.' / 'prefix'
        alias = wine_paths.wine_prefix(prefix)
        self.world(prefix, 'steamuser', 'old')
        outside = self.root / 'player.' / 'outside'
        outside.mkdir()
        other = self.root / 'player.' / 'other-prefix/drive_c/users/crossover/AppData/Roaming'
        other.mkdir(parents=True)
        users = prefix / 'drive_c/users'
        for roaming in (outside, other, self.root, users / '../../../outside',
                        alias / 'drive_c/users/../../../outside', alias.parent):
            with self.subTest(roaming=roaming), self.assertRaisesRegex(RuntimeError, 'inside the selected profile'):
                migration.recover(alias, roaming, emit=lambda text: None)
        # a Windows user folder linked out of the profile is refused by either spelling
        (users / 'crossover').symlink_to(outside, target_is_directory=True)
        for base in (prefix, alias):
            with self.subTest(base=base), self.assertRaisesRegex(RuntimeError, 'linked'):
                migration.recover(alias, base / 'drive_c/users/crossover/AppData/Roaming', emit=lambda text: None)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list(other.iterdir()), [])

    def test_the_launch_gives_wine_the_alias_and_the_profile_checks_the_profile(self):
        tree = ast.parse((ROOT / 'scripts/launch-experiment.py').read_text())
        calls = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                calls.setdefault(node.func.value.id + '.' + node.func.attr, []).append(
                    [ast.unparse(argument) for argument in node.args])
        alias = "env['WINEPREFIX']"
        self.assertEqual(calls['launcher_shared_content.prepare'], [['profile'], ['profile']])
        self.assertEqual(calls['launcher_user_paths.user_directory'], [['profile']])
        self.assertEqual(calls['launcher_content_migration.prepare'], [['wine', 'profile', 'env']])
        # what runs Wine keeps the path Wine can use
        self.assertEqual(calls['launcher_user_paths.apply'], [['wine', alias, 'env']])
        self.assertEqual(calls['launcher_engine.prepare'], [['wine', alias, 'env']])
        assignments = [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Assign)]
        self.assertIn("env['WINEPREFIX'] = str(wine_prefix(args.prefix or default_prefix(args.engine)))", assignments)
        self.assertIn("profile = profile_prefix(env['WINEPREFIX'])", assignments)
        self.assertEqual(sum("env['WINEPREFIX'] =" in line for line in assignments), 1)


if __name__ == '__main__': unittest.main()
