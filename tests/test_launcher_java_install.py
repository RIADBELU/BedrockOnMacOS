"""Java libraries: natives-only libraries never become classpath jars."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_install as install
import launcher_java_meta as meta


def twitch_libraries(version):
    """Minecraft 1.7.10/1.8.9 Twitch libraries: a Java jar and macOS natives with no arm64 build."""
    base = 'tv/twitch/'
    java = {
        'name': 'tv.twitch:twitch:' + version,
        'downloads': {'artifact': {
            'path': base + 'twitch/{0}/twitch-{0}.jar'.format(version),
            'sha1': '0' * 40,
            'size': 1,
            'url': 'https://libraries.minecraft.net/' + base + 'twitch/{0}/twitch-{0}.jar'.format(version),
        }},
        'include_in_classpath': True,
        'downloadable': True,
    }
    native_path = base + 'twitch-platform/{0}/twitch-platform-{0}-natives-osx.jar'.format(version)
    platform = {
        'name': 'tv.twitch:twitch-platform:' + version,
        'downloads': {'classifiers': {'natives-osx': {
            'path': native_path,
            'sha1': '5f9d1ee26257b3a33f0ca06fed335ef462af659f',
            'size': 455359,
            'url': 'https://libraries.minecraft.net/' + native_path,
        }}},
        'natives': {'linux': 'natives-linux', 'osx': 'natives-osx', 'windows': 'natives-windows-${arch}'},
        'extract': {'exclude': ['META-INF/']},
        'include_in_classpath': True,
        'downloadable': True,
        'rules': [{'action': 'allow'}, {'action': 'disallow', 'os': {'name': 'linux'}}],
    }
    return [java, platform]


class LibraryResolutionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(meta, 'LIBRARIES', Path(directory.name) / 'libraries')
        patcher.start()
        self.addCleanup(patcher.stop)

    def resolve(self, libraries, platform, updated=False):
        info = {'id': '1.8.9', 'libraries': libraries}
        with patch.object(meta, 'os_key', return_value=platform), \
                patch.object(meta, 'is_updated', return_value=updated):
            return meta.resolve_libraries(info)

    def test_twitch_platform_is_not_a_classpath_jar_without_arm64_natives(self):
        for version in ('5.16', '6.5'):
            with self.subTest(version=version):
                classpath, natives = self.resolve(twitch_libraries(version), 'osx-arm64')
                self.assertEqual([file['path'] for file in classpath],
                                 ['tv/twitch/twitch/{0}/twitch-{0}.jar'.format(version)])
                self.assertEqual(natives, [])
                items = install._library_items(classpath + natives)
                self.assertEqual([item['destination'].name for item in items],
                                 ['twitch-{0}.jar'.format(version)])
                self.assertFalse(any(item.get('unverified') for item in items))

    def test_natives_only_library_still_resolves_for_a_supported_platform(self):
        classpath, natives = self.resolve(twitch_libraries('6.5'), 'osx')
        self.assertEqual([file['path'] for file in classpath], ['tv/twitch/twitch/6.5/twitch-6.5.jar'])
        self.assertEqual([file['path'] for file in natives],
                         ['tv/twitch/twitch-platform/6.5/twitch-platform-6.5-natives-osx.jar'])
        self.assertEqual(natives[0]['sha1'], '5f9d1ee26257b3a33f0ca06fed335ef462af659f')

    def test_maven_library_without_downloads_metadata_keeps_its_classpath_jar(self):
        library = {'name': 'net.minecraftforge:forge:1.12.2-14.23.5.2859',
                   'url': 'https://maven.minecraftforge.net/'}
        classpath, natives = self.resolve([library], 'osx-arm64')
        self.assertEqual(natives, [])
        self.assertEqual(classpath, [{
            'path': 'net/minecraftforge/forge/1.12.2-14.23.5.2859/forge-1.12.2-14.23.5.2859.jar',
            'url': 'https://maven.minecraftforge.net/net/minecraftforge/forge/1.12.2-14.23.5.2859/forge-1.12.2-14.23.5.2859.jar',
            'sha1': None,
            'size': None,
        }])


if __name__ == '__main__':
    unittest.main()
