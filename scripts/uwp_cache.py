#!/usr/bin/env python3
"""The prebuilt Windows 10 Edition (UWP) DLLs that release CI packages.

scripts/build-uwp-overlay.py builds them from the pinned Blockintosh Wine's source, wine-uwp and patches/uwp: x86_64 DLLs
for Rosetta (x86_64-windows, overlay.json, which must name ROSETTA_WINE_COMMIT) and, with --arch arm64, ARM64X DLLs for FEX (aarch64-windows,
overlay-aarch64.json, which must name the pinned FEX runtime's Wine commit). CI
has neither that source tree nor Wine's tools, so, like the GDK runtime (assets/compiled-gdk), they are built on a Mac
and committed: assets/compiled-uwp holds them as one deterministic uwp-build.tar.xz with the record the build writes.
The cache only counts when the record names every patch in patches/uwp byte for byte and every DLL matches it.

  check    verify assets/compiled-uwp (pull request CI)
  install  verify it and unpack it to artifacts/uwp-build, where packaging takes it (release CI)
  update   after scripts/build-uwp-overlay.py, verify artifacts/uwp-build and store it in assets/compiled-uwp to commit
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / 'assets/compiled-uwp'
BUILD = ROOT / 'artifacts/uwp-build'
ARCHIVE = 'uwp-build.tar.xz'
RECORD = 'overlay.json'
# Each lane's DLL folder and record: Rosetta's x86_64 DLLs, and FEX's ARM64X ones (build-uwp-overlay.py --arch arm64).
LANES = {'x86_64-windows': RECORD, 'aarch64-windows': 'overlay-aarch64.json'}
# Rosetta's Blockintosh Wine 9.0 is built from this commit of MetalSharp Wine's x86_64 Wine (blockintosh-wine BASES.txt).
ROSETTA_WINE_COMMIT = 'b966080aa955b3914899a8a69c7919221cb86ca2'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def patches(root=ROOT):
    return {path.name: digest(path.read_bytes()) for path in sorted((root / 'patches/uwp').glob('*.patch'))}


def build_problems(folder, root=ROOT):
    """Why an unpacked build (each lane's DLL folder and record) doesn't match this checkout; empty when it does."""
    folder = Path(folder)
    found = []
    for lane, record_name in LANES.items():
        found += [lane + ': ' + problem for problem in lane_problems(folder, lane, record_name, root)]
    return found


def lane_problems(folder, lane, record_name, root=ROOT):
    record_path = folder / record_name
    if not record_path.is_file():
        return ['missing ' + str(record_path)]
    record = json.loads(record_path.read_text())
    found = []
    if record.get('blockintoshPatches') != patches(root):
        found.append('built with other patches than patches/uwp')
    # Each set replaces the runtime's own system DLLs (kernelbase, combase, ws2_32), so it must come from the pinned
    # Blockintosh Wine's source: rebuild it whenever that runtime changes. (A ws2_32 from an earlier Wine could not
    # send a datagram on Blockintosh Wine 8.0, and Minecraft crashed on its Play screen.)
    if lane == 'aarch64-windows':
        pinned = json.loads((root / 'sources.lock.json').read_text())['metalsharp_blockintosh']['wineCommit']
        if record.get('sourceCommit') != pinned:
            found.append('built from Wine ' + str(record.get('sourceCommit')) + ', not the pinned FEX runtime\'s ' + pinned)
    elif record.get('sourceCommit') != ROSETTA_WINE_COMMIT:
        found.append('built from Wine ' + str(record.get('sourceCommit')) + ', not the pinned Rosetta runtime\'s '
                     + ROSETTA_WINE_COMMIT)
    files = record.get('files') or {}
    present = {path.name for path in (folder / lane).glob('*.dll')}
    if not files or present != set(files):
        found.append('the DLLs present do not match the record')
    for name, expected in files.items():
        path = folder / lane / name
        if path.is_file() and digest(path.read_bytes()) != expected:
            found.append(name + ' does not match its record')
    return found


def unpack(archive, destination):
    with tarfile.open(archive, 'r:xz') as tar:
        for member in tar.getmembers():
            if not member.isfile() or member.name.startswith('/') or '..' in Path(member.name).parts:
                raise SystemExit('Unexpected entry in ' + ARCHIVE + ': ' + member.name)
        # every member was checked above; Python 3.12+ also applies its own data filter
        if hasattr(tarfile, 'data_filter'):
            tar.extractall(destination, filter='data')
        else:
            tar.extractall(destination)


def cache_problems(root=ROOT):
    archive = root / 'assets/compiled-uwp' / ARCHIVE
    if not archive.is_file():
        return ['missing ' + str(archive)]
    with tempfile.TemporaryDirectory() as folder:
        unpack(archive, folder)
        return build_problems(folder, root)


def pack(source, archive):
    """A byte-for-byte reproducible archive: sorted names, no owners or times."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w', format=tarfile.PAX_FORMAT) as tar:
        paths = [source / record for record in sorted(LANES.values())]
        for lane in sorted(LANES):
            paths += sorted((source / lane).glob('*.dll'))
        for path in paths:
            info = tarfile.TarInfo(path.relative_to(source).as_posix())
            data = path.read_bytes()
            info.size, info.mode, info.mtime, info.uid, info.gid, info.uname, info.gname = len(data), 0o644, 0, 0, 0, '', ''
            tar.addfile(info, io.BytesIO(data))
    import lzma
    archive.write_bytes(lzma.compress(buffer.getvalue(), format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=('check', 'install', 'update'))
    action = parser.parse_args().action
    advice = ('. Run scripts/build-uwp-overlay.py on a Mac (and again with --arch arm64 for FEX), then '
              'scripts/uwp_cache.py update, and commit it.')
    if action == 'update':
        found = build_problems(BUILD)
        if found:
            raise SystemExit('artifacts/uwp-build is not usable: ' + '; '.join(found) + advice)
        CACHE.mkdir(parents=True, exist_ok=True)
        pack(BUILD, CACHE / ARCHIVE)
    found = cache_problems()
    if found:
        raise SystemExit('assets/compiled-uwp is stale: ' + '; '.join(found) + advice)
    if action == 'install':
        if BUILD.exists():
            shutil.rmtree(BUILD)
        BUILD.mkdir(parents=True)
        unpack(CACHE / ARCHIVE, BUILD)
    print('UWP DLLs match patches/uwp:', digest((CACHE / ARCHIVE).read_bytes()))


if __name__ == '__main__':
    main()
