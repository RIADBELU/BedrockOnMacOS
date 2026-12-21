"""The Release workflow downloads each pinned Blockintosh Wine from the release that has it."""
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / '.github/workflows/release.yml').read_text()


def step_script(name):
    """A step's run: | block, as the runner gives it to bash."""
    step = WORKFLOW[WORKFLOW.index('      - name: ' + name + '\n'):]
    lines = step[step.index('        run: |\n') + len('        run: |\n'):].splitlines()
    block = []
    for line in lines:
        if line.strip() and not line.startswith(' ' * 10):
            break
        block.append(line)
    return textwrap.dedent('\n'.join(block)) + '\n'


class ReleaseWorkflowTests(unittest.TestCase):
    def test_each_pinned_wine_comes_from_its_own_release(self):
        # Blockintosh Intel stays on an earlier Blockintosh Wine than FEX and Rosetta
        lock = json.loads((ROOT / 'sources.lock.json').read_text())
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'sources.lock.json').write_text(json.dumps(lock))
            (folder / 'bin').mkdir()
            # stands in for gh: puts an empty file where each asset would go, under the release it was asked for
            stub = folder / 'bin/gh'
            stub.write_text('#!/bin/bash\ntag="$3"; shift 3\nwhile [ $# -gt 0 ]; do case "$1" in -p) assets+=("$2");; '
                            '-D) to="$2";; esac; shift 2; done\nmkdir -p "$to"\n'
                            'for asset in "${assets[@]}"; do touch "$to/$asset"; echo "$tag/$asset" >> asked; done\n')
            stub.chmod(0o755)
            environment = dict(os.environ, PATH=str(folder / 'bin') + os.pathsep + os.environ['PATH'], WINE_TOKEN='')
            subprocess.run(['/bin/bash', '-e', '-c', step_script('Download pinned Blockintosh Wine')], cwd=folder,
                           env=environment, check=True, capture_output=True)
            pins = [lock['blockintosh_wine_release' + suffix] for suffix in ('', '_x86_64', '_intel')]
            self.assertEqual((folder / 'asked').read_text().split(), [pin['tag'] + '/' + pin['asset'] for pin in pins])
            self.assertTrue((folder / 'work/wine-intel' / pins[2]['asset']).is_file())
            self.assertFalse((folder / 'work/wine' / pins[2]['asset']).exists())


if __name__ == '__main__':
    unittest.main()
