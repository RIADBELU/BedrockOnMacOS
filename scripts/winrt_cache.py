#!/usr/bin/env python3
"""The prebuilt WinRT DLLs (twinapi.appcore, wintypes, the file pickers and others) every Minecraft launch installs.

build-winrt.py needs Wine's widl, winebuild and Windows headers, which Blockintosh Wine releases leave out, so a new
checkout can't build them, and Bedrock stops before it starts without them. Like the GDK runtime (gdk_cache.py), they
are built on a Mac and committed with the record build-winrt.py writes. A cache only counts when that record names
this checkout's WineGDK commit, every patch in patches/winegdk and every header in native/winrt, byte for byte, and
the DLLs match the record.

  check    verify assets/compiled-winrt (pull request CI)
  install  verify it and copy it to artifacts/winrt-build, where a development app and packaging take it
  update   after scripts/build-winrt.py, verify its output and copy it into assets/compiled-winrt to commit
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / 'assets/compiled-winrt'
BUILD = ROOT / 'artifacts/winrt-build'
RECORD = 'winrt-build.json'
DLLS = tuple(name + '.dll' for name in
             ('twinapi.appcore', 'wintypes', 'windows.ui.core.textinput', 'windows.web', 'blockintosh.pickers'))
REBUILD = ('. Run scripts/build-winrt.py --engine (a Wine with widl, winebuild and its headers) on a Mac, then '
           'scripts/winrt_cache.py update, and commit it.')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sources(root=ROOT):
    """What the DLLs are built from, as this checkout has it."""
    root = Path(root)
    return {'wineGDK': json.loads((root / 'sources.lock.json').read_text())['WineGDK']['commit'],
            'localPatches': {path.name: digest(path) for path in sorted((root / 'patches/winegdk').glob('*.patch'))},
            'headers': {path.name: digest(path) for path in sorted((root / 'native/winrt').glob('*.h'))}}


def write_record(folder, root=ROOT):
    folder = Path(folder)
    record = {**sources(root), 'sha256': {name: digest(folder / name) for name in DLLS}}
    (folder / RECORD).write_text(json.dumps(record, indent=2) + '\n')


def problems(folder, root=ROOT):
    """Why the WinRT build in folder doesn't match this checkout; empty when it does."""
    folder = Path(folder)
    missing = [name for name in (*DLLS, RECORD) if not (folder / name).is_file() or (folder / name).is_symlink()]
    if missing:
        return ['missing ' + ', '.join(missing) + ' in ' + str(folder)]
    record, expected = json.loads((folder / RECORD).read_text()), sources(root)
    found = []
    if record.get('wineGDK') != expected['wineGDK']:
        found.append('built from WineGDK ' + str(record.get('wineGDK')) + ', the lock pins ' + expected['wineGDK'])
    if record.get('localPatches') != expected['localPatches']:
        found.append('built with other patches than patches/winegdk')
    if record.get('headers') != expected['headers']:
        found.append('built with other headers than native/winrt')
    found += [name + ' does not match its record' for name in DLLS
              if record.get('sha256', {}).get(name) != digest(folder / name)]
    return found


def copy(source, destination):
    found = problems(source)
    if found:
        raise SystemExit('WinRT DLLs not usable: ' + '; '.join(found) + REBUILD)
    destination.mkdir(parents=True, exist_ok=True)
    for name in (*DLLS, RECORD):
        shutil.copy2(source / name, destination / name)


def ensure():
    """Packaging: artifacts/winrt-build holds DLLs made from this checkout's sources, from the committed cache if needed."""
    if problems(BUILD):
        copy(CACHE, BUILD)
    return BUILD


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=('check', 'install', 'update'))
    action = parser.parse_args().action
    if action == 'check':
        found = problems(CACHE)
        if found:
            raise SystemExit('assets/compiled-winrt is stale: ' + '; '.join(found) + REBUILD)
    elif action == 'install':
        copy(CACHE, BUILD)
    else:
        copy(BUILD, CACHE)
    print('WinRT DLLs match WineGDK, patches/winegdk and native/winrt.')


if __name__ == '__main__':
    main()
