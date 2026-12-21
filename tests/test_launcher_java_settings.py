"""Java Edition's launcher settings: checked when saved, kept when one goes bad, and what each launch takes from them."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_glue as glue
import launcher_java_instances as instances
import launcher_java_launch as launch
import launcher_java_meta as meta
import launcher_java_settings as settings

CREDENTIALS = {'name': 'Steve', 'uuid': '00000000-0000-0000-0000-000000000001', 'accessToken': 'secret-token-value'}


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        patcher = patch.object(settings, 'PATH', self.root / 'settings.json')
        patcher.start()
        self.addCleanup(patcher.stop)

    def java(self, name='java'):
        path = self.root / name / 'bin/java'
        path.parent.mkdir(parents=True)
        path.write_text('#!/bin/sh\n')
        return path

    def test_defaults_until_something_is_saved(self):
        self.assertEqual(settings.read(), settings.DEFAULTS)
        saved = settings.write({'memory': 6144, 'fullscreen': True, 'jvmArguments': ['-XX:+UseZGC']})
        self.assertEqual(settings.read(), saved)
        self.assertEqual((saved['memory'], saved['fullscreen'], saved['preLaunch']), (6144, True, ''))
        # a later change keeps the rest
        self.assertEqual(settings.write({'wrapper': ' gamemoderun '})['memory'], 6144)
        self.assertEqual(settings.read()['wrapper'], 'gamemoderun')

    def test_values_that_cant_be_used_are_refused(self):
        for changes in ({'memory': 512}, {'memory': 70000}, {'jvmArguments': ['-Xmx8G']}, {'jvmArguments': ['-cp', 'x']},
                        {'environment': {'DYLD_INSERT_LIBRARIES': '/x'}}, {'environment': {'JAVA_HOME': '/x'}},
                        {'environment': {'1BAD': 'x'}}, {'width': 1280}, {'width': 100, 'height': 100},
                        {'java': {'17': 'relative/java'}}, {'java': {'11': '/usr/bin/java'}}, {'surprise': True},
                        {'preLaunch': 'x' * 5000}, {'wrapper': '"unclosed'}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                settings.write(changes)
        self.assertFalse(settings.PATH.exists())

    def test_a_chosen_java_is_checked_for_its_version(self):
        java = self.java('zulu17')
        with self.assertRaises(RuntimeError) as raised:
            settings.write({'java': {'21': str(java)}}, probe=lambda path: {'version': '17.0.12'})
        self.assertIn('is Java 17, not Java 21', str(raised.exception))
        # a JDK's folder is taken for its java; Java 8 calls itself 1.8
        saved = settings.write({'java': {'17': str(java.parents[1])}}, probe=lambda path: {'version': '17.0.12'})
        self.assertEqual(saved['java'], {'17': str(java)})
        java8 = self.java('zulu8')
        saved = settings.write({'java': {'8': str(java8)}}, probe=lambda path: {'version': '1.8.0_412'})
        self.assertEqual(settings.java_for(8), java8)
        self.assertEqual(settings.java_for('17'), java)
        # back to the downloaded one
        self.assertEqual(settings.write({'java': {'8': str(java8), '17': ''}})['java'], {'8': str(java8)})

    def test_a_java_since_removed_loses_only_that_choice(self):
        settings.PATH.write_text(json.dumps({'memory': 8192, 'java': {'17': str(self.root / 'gone/bin/java')},
                                             'environment': {'MESA_DEBUG': '1'}}))
        read = settings.read()
        self.assertEqual((read['memory'], read['java'], read['environment']), (8192, {}, {'MESA_DEBUG': '1'}))
        settings.PATH.write_text('[1, 2]')
        self.assertEqual(settings.read(), settings.DEFAULTS)

    def test_installations_without_their_own_memory_use_the_settings(self):
        record = instances._checked({'id': 'x', 'name': 'x', 'game': '1.21.1', 'loader': 'vanilla'})
        self.assertIsNone(record['memory'])
        self.assertEqual(instances._checked({**record, 'memory': 3072})['memory'], 3072)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        (root / 'versions/1.21.1').mkdir(parents=True)
        (root / 'versions/1.21.1/1.21.1.jar').write_bytes(b'')
        for name, value in (('VERSIONS', root / 'versions'), ('LIBRARIES', root / 'libraries'), ('NATIVES', root / 'natives'),
                            ('ASSETS', root / 'assets'), ('LOG_CONFIGS', root / 'logs')):
            patcher = patch.object(meta, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, name, value in ((meta, 'resolve_libraries', lambda info: ([], None)),
                                    (instances, 'game_directory', lambda identifier: root / 'game'),
                                    (glue, 'jvm_arguments', lambda info, renderer, java=None: [])):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.info = {'id': '1.21.1', 'mainClass': 'net.minecraft.client.main.Main',
                     'arguments': {'jvm': ['-cp', '${classpath}'], 'game': [
                         '--username', '${auth_player_name}',
                         {'rules': [{'action': 'allow', 'features': {'has_custom_resolution': True}}],
                          'value': ['--width', '${resolution_width}', '--height', '${resolution_height}']}]}}

    def command(self, record, **options):
        arguments, redacted = launch.command({'id': 'x', **record}, self.info, '/java/bin/java', CREDENTIALS, 'apple',
                                             options={**settings.DEFAULTS, **options})
        return arguments, redacted

    def test_settings_fill_in_what_the_installation_leaves_unset(self):
        arguments, _ = self.command({'jvmArguments': ['-XX:+UseZGC']}, memory=6144, jvmArguments=['-XX:+UseG1GC'],
                                    width=1600, height=900, fullscreen=True)
        self.assertIn('-Xmx6144M', arguments)
        self.assertLess(arguments.index('-XX:+UseG1GC'), arguments.index('-XX:+UseZGC'))
        self.assertEqual(arguments[arguments.index('--width') + 1], '1600')
        self.assertEqual(arguments[-1], '--fullscreen')

    def test_the_installations_own_settings_win(self):
        arguments, _ = self.command({'memory': 3072, 'width': 1280, 'height': 720}, memory=6144, width=1600, height=900,
                                    fullscreen=True)
        self.assertIn('-Xmx3072M', arguments)
        self.assertEqual(arguments[arguments.index('--width') + 1], '1280')
        self.assertNotIn('--fullscreen', arguments)

    def test_a_wrapper_starts_the_game_and_the_token_stays_redacted(self):
        arguments, redacted = self.command({}, wrapper='/usr/bin/env "MY VAR=1"')
        self.assertEqual(arguments[:3], ['/usr/bin/env', 'MY VAR=1', '/java/bin/java'])
        self.assertEqual(redacted[:3], arguments[:3])
        with self.assertRaises(RuntimeError):
            self.command({}, wrapper='"unclosed')

    def test_hooks_run_in_a_shell_with_the_instances_variables(self):
        environment = {**os.environ, 'INST_NAME': 'My pack'}
        with patch('builtins.print') as printed:
            self.assertEqual(launch.hook('echo "$INST_NAME"; exit 3', 'pre-launch', environment, self.directory.name,
                                         lambda event: None), 3)
        self.assertIn('My pack', [call.args[0] for call in printed.call_args_list])
        self.assertEqual(launch.hook('', 'post-exit', environment, self.directory.name, lambda event: None), 0)


if __name__ == '__main__':
    unittest.main()
