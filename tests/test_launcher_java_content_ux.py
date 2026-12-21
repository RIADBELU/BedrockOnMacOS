"""Project details and installed rendering mod detection."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_addons as addons
import launcher_java_content as content


class AddonDetectionTests(unittest.TestCase):
    def test_detects_metadata_not_filename_or_disabled_jar(self):
        with tempfile.TemporaryDirectory() as root:
            mods = Path(root) / 'mods'
            mods.mkdir()
            with zipfile.ZipFile(mods / 'renamed.jar', 'w') as jar:
                jar.writestr('fabric.mod.json', json.dumps({'id': 'sodium'}))
            with zipfile.ZipFile(mods / 'iris.jar.disabled', 'w') as jar:
                jar.writestr('fabric.mod.json', json.dumps({'id': 'iris'}))
            with zipfile.ZipFile(mods / 'iris.jar', 'w') as jar:
                jar.writestr('META-INF/neoforge.mods.toml', '[[mods]]\nmodId="another"\n[[dependencies.another]]\nmodId="iris"')
            (mods / 'broken.jar').write_bytes(b'invalid zip')
            self.assertEqual(addons.detected(root), ['sodium'])
            with zipfile.ZipFile(mods / 'actual-shaders.jar', 'w') as jar:
                jar.writestr('META-INF/neoforge.mods.toml', '[[mods]]\nmodId="iris"\n')
            self.assertEqual(addons.detected(root), ['sodium', 'iris'])

    def test_quilt_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            mods = Path(root) / 'mods'
            mods.mkdir()
            with zipfile.ZipFile(mods / 'unrelated-name.jar', 'w') as jar:
                jar.writestr('quilt.mod.json', json.dumps({'quilt_loader': {'id': 'iris'}}))
            self.assertEqual(addons.detected(root), ['iris'])

    def test_shader_install_uses_detected_iris(self):
        with tempfile.TemporaryDirectory() as root:
            mods = Path(root) / 'mods'
            mods.mkdir()
            with zipfile.ZipFile(mods / 'shaders.jar', 'w') as jar:
                jar.writestr('fabric.mod.json', json.dumps({'id': 'iris'}))
            with patch.object(content.instances, 'read', return_value={'id': 'x', 'loader': 'fabric', 'game': '1.21.1', 'addons': []}), \
                 patch.object(content.instances, 'game_directory', return_value=Path(root)), \
                 patch.object(content, '_release', return_value=None):
                # Reaches the release lookup instead of rejecting on managed settings.
                with self.assertRaisesRegex(RuntimeError, 'no version'):
                    content.install('x', 'shader', 'abcdefgh')


class DetailTests(unittest.TestCase):
    def test_modrinth_details_filter_gallery_and_report_compatible_releases(self):
        with patch.object(content.http, 'fetch_json', side_effect=[
            {'body': 'About the project', 'gallery': [{'url': 'https://cdn.modrinth.com/image.png'}, {'url': 'http://example.com/a'}]},
            [{'version_number': '1.2', 'dependencies': [{'dependency_type': 'required'}, {'dependency_type': 'optional'}]}],
        ]), patch.object(content.instances, 'read', return_value={'game': '1.21.1', 'loader': 'fabric'}):
            result = content.project_detail('abcdefgh', 'instance', 'mod')
            self.assertEqual(result['body'], 'About the project')
            self.assertEqual(result['images'], ['https://cdn.modrinth.com/image.png'])
            self.assertEqual(result['versions'], [{'name': '1.2', 'dependencies': 1}])

    def test_invalid_project_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'Invalid project'):
            content.project_detail('../invalid')


if __name__ == '__main__':
    unittest.main()
