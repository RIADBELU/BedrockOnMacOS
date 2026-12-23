#!/usr/bin/env python3
"""Add the Intel Wine pipe fallback patch to a local mcSoda recipe checkout."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import json

from launcher_paths import ROOT


PATCH_NAME = '0015-server-use-legacy-pipe-on-macos.patch'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='mcSoda recipe checkout')
    args = parser.parse_args()
    source = args.source.resolve()
    patch = ROOT / 'patches/mcsoda' / PATCH_NAME
    lock = json.loads((ROOT / 'sources.lock.json').read_text())['mcsoda']['local_intel_patch']
    if hashlib.sha256(patch.read_bytes()).hexdigest() != lock['sha256']:
        raise SystemExit('Intel pipe fallback patch checksum mismatch')
    recipe_patch = source / 'patches' / PATCH_NAME
    series = source / 'patches/series'
    if not series.is_file():
        parser.error('--source must be an mcSoda recipe checkout')
    if recipe_patch.exists() and recipe_patch.read_bytes() != patch.read_bytes():
        raise SystemExit('Recipe already has a different ' + PATCH_NAME)
    if not recipe_patch.exists():
        shutil.copy2(patch, recipe_patch)
    wine = source / 'work/wine'
    subprocess.run(['git', 'apply', '--check', str(recipe_patch)], cwd=wine, check=True)
    entries = series.read_text().splitlines()
    if PATCH_NAME not in entries:
        entries.append(PATCH_NAME)
        series.write_text('\n'.join(entries) + '\n')
    print('Enabled Intel pipe fallback in', source)


if __name__ == '__main__':
    main()
