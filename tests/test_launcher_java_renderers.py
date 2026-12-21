"""Java Edition's renderers: which versions Vulkan plays, and what each renderer gives Java and Minecraft."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_glue as glue
import launcher_java_service as service
import launcher_java_settings as settings

GLFW = 'org/lwjgl/lwjgl-glfw/3.4.1/lwjgl-glfw-3.4.1.jar'
SDL = 'org/lwjgl/lwjgl-sdl/3.4.3/lwjgl-sdl-3.4.3.jar'
VULKAN = 'org/lwjgl/lwjgl-vulkan/3.4.3/lwjgl-vulkan-3.4.3.jar'
OLD, NEW = {'paths': [GLFW]}, {'paths': [SDL, VULKAN]}


class RendererTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = Path(directory.name).resolve() / 'lib/libMoltenVK.dylib'
        self.library.parent.mkdir()
        self.library.write_bytes(b'')
        for target, name, value in (
                (glue, 'INTEL', False), (glue, 'moltenvk', lambda: self.library), (glue, 'record', lambda: {'commit': 'c'}),
                (glue.meta, 'resolve_libraries', lambda info: ([{'path': path} for path in info['paths']], []))):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_vulkan_plays_the_versions_that_bring_its_bindings(self):
        self.assertEqual(glue.effective(NEW, 'vulkan'), 'vulkan')
        self.assertEqual(glue.effective(OLD, 'vulkan'), 'winemetalgl')
        self.assertIn('26.2', glue.vulkan_available(OLD)[1])

    def test_vulkan_needs_the_moltenvk_of_blockintosh_wine(self):
        self.library.unlink()
        self.assertEqual(glue.effective(NEW, 'vulkan'), 'winemetalgl')
        self.assertIn('MoltenVK', glue.vulkan_available()[1])

    def test_vulkan_is_for_apple_silicon(self):
        with patch.object(glue, 'INTEL', True):
            self.assertEqual(glue.effective(NEW, 'vulkan'), 'apple')
            self.assertEqual(glue.game_arguments(NEW, 'apple'), [])

    def test_vulkan_loads_that_moltenvk_and_starts_minecraft_on_vulkan(self):
        self.assertEqual(glue.jvm_arguments(NEW, 'vulkan'), ['-Dorg.lwjgl.vulkan.libname=' + str(self.library)])
        self.assertEqual(glue.game_arguments(NEW, 'vulkan'), ['--graphicsBackend', 'vulkan'])

    def test_the_opengl_renderers_keep_minecraft_on_opengl_where_it_has_a_choice(self):
        for renderer in ('winemetalgl', 'apple'):
            self.assertEqual(glue.game_arguments(NEW, renderer), ['--graphicsBackend', 'opengl'])
            self.assertEqual(glue.game_arguments(OLD, renderer), [])

    def test_moltenvk_logs_errors_alone_unless_the_player_set_it(self):
        self.assertEqual(glue.environment('vulkan', {}), {'MVK_CONFIG_LOG_LEVEL': '1'})
        self.assertEqual(glue.environment('vulkan', {'MVK_CONFIG_LOG_LEVEL': '3'}), {})
        self.assertEqual(glue.environment('winemetalgl', {}), {})

    def test_players_cannot_set_the_vulkan_library_themselves(self):
        with self.assertRaisesRegex(RuntimeError, 'set by Blockintosh'):
            settings.checked_arguments(['-Dorg.lwjgl.vulkan.libname=/tmp/other.dylib'])

    def test_the_version_list_says_which_versions_have_vulkan(self):
        for released, expected in (('2026-04-09T10:12:23+00:00', False), ('2026-04-09T12:26:35+00:00', True),
                                   ('2026-12-08T09:55:40+00:00', True), (None, False)):
            self.assertEqual(service._vulkan({'releaseTime': released}), expected, released)


if __name__ == '__main__':
    unittest.main()
