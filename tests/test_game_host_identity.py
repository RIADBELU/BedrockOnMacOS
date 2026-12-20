import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import game_host_identity  # noqa: E402


class GameHostIdentityTests(unittest.TestCase):
    def test_process_executable_follows_the_running_image(self):
        with subprocess.Popen(['/bin/sleep', '5']) as child:
            try:
                self.assertEqual(game_host_identity.process_executable(child.pid), os.path.realpath('/bin/sleep'))
            finally:
                child.kill()
        self.assertIsNone(game_host_identity.process_executable(child.pid))

    def test_a_host_that_wine_replaces_fails_the_check(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            # stands in for a host whose Wine execs another loader in the same process
            host = folder / 'MinecraftGameHost.app/Contents/MacOS/MinecraftGameHost'
            host.parent.mkdir(parents=True)
            host.write_text('#!/bin/sh\nexec /bin/sleep 3\n')
            host.chmod(0o755)
            server = folder / 'bin/wineserver'
            server.parent.mkdir()
            server.write_text('#!/bin/sh\nexit 0\n')
            server.chmod(0o755)
            with self.assertRaisesRegex(game_host_identity.HostIdentityError, 'replaced the host process'):
                game_host_identity.check(host, folder / 'bin/wine', timeout=20)


if __name__ == '__main__':
    unittest.main()
