#!/usr/bin/env python3
"""Build the UWP prototype's DLLs for Blockintosh Wine 9.0: x86_64 for Rosetta, or ARM64X for FEX (--arch arm64).

Inputs: the runtime's own x86_64 Wine source (MetalSharp Wine's src/wine-x86_64 at uwp_cache.ROSETTA_WINE_COMMIT, a git
checkout with blockintosh-wine's wine-x86_64.patch applied and uncommitted; pass it with --source), geoffwoollams/wine-uwp
at the pinned commit, and patches/uwp. The
wine-uwp series is applied in order, without 0107 (it makes Xbox Live hosts unresolvable) and with 0038's one-line
include port; then Blockintosh's patches remove made-up sign-in, licences and privileges and add the dxgi CoreWindow
shim. FEX's Wine has only aarch64-windows (ARM64X) and i386-windows builtins, so its set is built from the arm64
tree (wine.patch applied) with llvm-mingw as ARM64X (aarch64 + arm64ec), the way blockintosh-wine builds that
runtime, and staged in artifacts/uwp-build/aarch64-windows. The DLLs are built with MinGW-w64, stripped of debug information, checked so that every function they import
from a runtime DLL they don't replace exists in that runtime DLL, and staged in artifacts/uwp-build; scripts/uwp_cache.py update then stores them in assets/compiled-uwp to commit.
See docs/uwp-feasibility.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import uwp_cache

ROOT = Path(__file__).resolve().parents[1]
WINE_UWP = 'https://github.com/geoffwoollams/wine-uwp.git'
WINE_UWP_COMMIT = '8ffa810850c6620085886e87bead6f1824a8ab09'  # tag 11.22-uwp6
# Rosetta's Blockintosh Wine 9.0: MetalSharp Wine 15.0's x86_64 Wine. The set replaces system DLLs (ws2_32,
# kernelbase, combase), so it is rebuilt from the runtime's own source whenever that changes.
SOURCE_COMMIT = uwp_cache.ROSETTA_WINE_COMMIT
LOCK = json.loads((ROOT / 'sources.lock.json').read_text())
# FEX's Blockintosh Wine 9.0: the arm64 tree at the runtime's own Wine commit, built by llvm-mingw 20261020.
ARM64_SOURCE_COMMIT = LOCK['metalsharp_blockintosh']['wineCommit']
LLVM_MINGW = Path(os.environ.get('BOM_LLVM_MINGW', '/Volumes/AverySSD/MetalSharp-Wine-Arm64-FEX/toolchain/'
                                 'llvm-mingw-20261020-ucrt-macos-universal'))
SKIPPED = {'0107'}
# Modules the series and patches/uwp change, as staged. Left out: ntdll (it must match the runtime's ntdll.so), dxgi
# (each renderer brings its own; the shim covers them), windows.ui.xaml (Minecraft 1.16+ doesn't use XAML).
MODULES = ('actxprxy', 'apisetschema', 'combase', 'coremessaging', 'cryptowinrt', 'gamingtcui', 'kernel32',
           'kernelbase', 'msxml3', 'msxml6', 'threadpoolwinrt', 'twinapi.appcore', 'windows.applicationmodel',
           'windows.devices.enumeration', 'windows.gaming.input', 'windows.gaming.ui.gamebar', 'windows.globalization',
           'windows.graphics', 'windows.media.devices', 'windows.media.playback.mediaplayer', 'windows.networking',
           'windows.networking.connectivity', 'windows.networking.hostname', 'windows.storage.applicationdata',
           'windows.ui', 'windows.ui.core.textinput', 'windows.ui.xaml', 'windows.web', 'winhttp', 'wintypes', 'wpnapps', 'ws2_32')
CONFIGURE = ['--build=x86_64-apple-darwin', '--host=x86_64-apple-darwin', '--enable-archs=x86_64', '--disable-tests',
             '--disable-winemenubuilder', '--with-mingw'] + ['--without-' + name for name in (
             'alsa', 'capi', 'dbus', 'gphoto', 'inotify', 'krb5', 'netapi', 'oss', 'pulse', 'sane', 'udev', 'usb', 'v4l2',
             'wayland', 'x', 'gnutls', 'freetype', 'gstreamer', 'ffmpeg', 'sdl', 'cups', 'pcap', 'gettext', 'opencl',
             'vulkan', 'coreaudio')] + [
             'CC=clang -arch x86_64 -mmacosx-version-min=15.0', 'CXX=clang++ -arch x86_64 -mmacosx-version-min=15.0',
             'CPP=clang -arch x86_64 -mmacosx-version-min=15.0 -E']
# arm64: native aarch64 Unix side, ARM64X PE side (aarch64 and arm64ec objects in one DLL), as blockintosh-wine.
CONFIGURE_ARM64 = ['--build=aarch64-apple-darwin', '--host=aarch64-apple-darwin', '--enable-archs=arm64ec,aarch64',
                   '--with-mingw=llvm-mingw'] + [option for option in CONFIGURE[3:]
                                                 if option != '--with-mingw' and not option.startswith(('CC=', 'CXX=', 'CPP='))] + [
                   # Xcode's clang for the macOS side: llvm-mingw's bin (first in PATH) has a clang without the macOS SDK.
                   'CC=/usr/bin/clang -arch arm64 -mmacosx-version-min=15.0',
                   'CXX=/usr/bin/clang++ -arch arm64 -mmacosx-version-min=15.0',
                   'CPP=/usr/bin/clang -arch arm64 -mmacosx-version-min=15.0 -E']


def run(command, **options):
    return subprocess.run([str(part) for part in command], check=True, **options)


def git(tree, *arguments, **options):
    return run(['git', '-C', tree, '-c', 'user.name=Blockintosh', '-c', 'user.email=noreply@blockintosh.invalid',
                *arguments], **options)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def apply_series(tree, patches):
    for patch in sorted(patches.glob('*.patch')):
        if patch.name[:4] in SKIPPED:
            continue
        if patch.name.startswith('0038-'):
            # MetalSharp added #include "launchers.h" where 0038's first hunk expects "wine/list.h"; that hunk only
            # adds #include "appmodel.h". Apply the rest, then add that line.
            subprocess.run(['patch', '-p1', '-F3', '-s', '-i', patch], cwd=tree, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            for leftover in list(tree.rglob('*.rej')) + list(tree.rglob('*.orig')):
                leftover.unlink()
            loader = tree / 'dlls/kernelbase/loader.c'
            text = loader.read_text()
            if '#include "appmodel.h"' not in text:
                loader.write_text(text.replace('#include "kernelbase.h"\n', '#include "kernelbase.h"\n#include "appmodel.h"\n', 1))
            if 'GetCurrentPackagePath( &len, path )' not in loader.read_text():
                raise RuntimeError('0038 did not apply as expected')
            git(tree, 'add', '-A')
            git(tree, 'commit', '-qm', patch.name)
            continue
        try:
            git(tree, 'apply', '--index', patch, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError:
            # MetalSharp's ws2_32 differs in context only (0114)
            git(tree, 'apply', '--index', '-C1', patch)
        git(tree, 'commit', '-qm', patch.name)


def exports(dll, objdump):
    text = subprocess.run([objdump, '-p', dll], capture_output=True, text=True, check=True).stdout
    names, inside = set(), False
    for line in text.splitlines():
        if line.startswith('[Ordinal/Name Pointer] Table'):
            inside = True
            continue
        if inside:
            match = re.match(r'\s*\[\s*\d+\]\s+(\S+)', line)
            if match:
                names.add(match.group(1))
            elif line.strip() == '':
                inside = False
    return names


def imports(dll, objdump):
    text = subprocess.run([objdump, '-p', dll], capture_output=True, text=True, check=True).stdout
    result, current = {}, None
    for line in text.splitlines():
        match = re.match(r'\s*DLL Name: (\S+)', line)
        if match:
            current = match.group(1).lower()
            result.setdefault(current, set())
            continue
        match = re.match(r'\s+[0-9a-f]+\s+\d+\s+(\S+)$', line)
        if current and match:
            result[current].add(match.group(1))
    return result


def check_imports(staged, runtime_windows, objdump):
    ours = {path.name.lower() for path in staged.glob('*.dll')}
    cache, problems = {}, []
    for dll in sorted(staged.glob('*.dll')):
        for library, names in imports(dll, objdump).items():
            if library in ours or library.startswith(('api-ms-', 'ext-ms-')):
                continue
            target = runtime_windows / library
            if not target.is_file():
                problems.append(dll.name + ' imports ' + library + ', which the runtime does not have')
                continue
            available = cache.setdefault(library, exports(target, objdump))
            missing = sorted(names - available)
            if missing:
                problems.append(dll.name + ' needs ' + library + ' ' + ', '.join(missing[:8]))
    if problems:
        raise RuntimeError('The UWP DLLs do not match the runtime:\n  ' + '\n  '.join(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch', choices=('x86_64', 'arm64'), default='x86_64',
                        help='x86_64 for Rosetta (default), or arm64 for FEX (ARM64X DLLs)')
    parser.add_argument('--source', type=Path,
                        help='Blockintosh Wine source checkout with its wine patch applied, uncommitted '
                             '(default artifacts/bw6/src/wine-x86_64-6.0 or wine-6.0)')
    parser.add_argument('--runtime', type=Path,
                        help='the installed Blockintosh Wine runtime the DLLs must match')
    parser.add_argument('--work', type=Path, help='a build folder to reuse (default: a new temporary one)')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/uwp-build')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 8)
    args = parser.parse_args()
    arm64 = args.arch == 'arm64'
    pe = 'aarch64-windows' if arm64 else 'x86_64-windows'
    expected = ARM64_SOURCE_COMMIT if arm64 else SOURCE_COMMIT
    args.source = args.source or ROOT / ('artifacts/bw6/src/wine-6.0' if arm64 else 'artifacts/bw6/src/wine-x86_64-6.0')
    args.runtime = args.runtime or ROOT / ('artifacts/runtime/engines/blockintosh-wine-' + LOCK['metalsharp_blockintosh']['blockintoshWine'] + '-' + ('arm64' if arm64 else 'x86_64'))

    source = args.source.resolve()
    head = subprocess.run(['git', '-C', source, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
    if head != expected:
        raise RuntimeError('The Wine source is at ' + head + ', not ' + expected)
    path = '/opt/homebrew/opt/bison/bin:/opt/homebrew/bin:' + os.environ.get('PATH', '')
    if arm64:
        path = str(LLVM_MINGW / 'bin') + ':' + path
    environment = dict(os.environ, PATH=path)
    triplet = 'aarch64-w64-mingw32' if arm64 else 'x86_64-w64-mingw32'
    objdump = shutil.which(triplet + '-objdump', path=environment['PATH'])
    strip = shutil.which(triplet + '-strip', path=environment['PATH'])
    compiler = 'arm64ec-w64-mingw32-clang' if arm64 else 'x86_64-w64-mingw32-gcc'
    if not objdump or not strip or not shutil.which(compiler, path=environment['PATH']):
        raise SystemExit('llvm-mingw 20261020 is required (BOM_LLVM_MINGW), and bison 3 (Homebrew bison).' if arm64 else
                         'MinGW-w64 for x86_64 is required (Homebrew mingw-w64), and bison 3 (Homebrew bison).')
    work = (args.work or Path(tempfile.mkdtemp(prefix='uwp-overlay-'))).resolve()
    work.mkdir(parents=True, exist_ok=True)
    tree, upstream, build = work / 'wine', work / 'wine-uwp', work / 'build'
    if not tree.is_dir():
        # The checkout's state as blockintosh-wine builds it: its commit plus wine-x86_64.patch, uncommitted there.
        run(['git', 'clone', '-q', '--shared', source, tree])
        diff = subprocess.run(['git', '-C', source, 'diff', 'HEAD', '--binary'], capture_output=True, check=True).stdout
        subprocess.run(['git', '-C', tree, 'apply'], input=diff, check=True)
        git(tree, 'add', '-A')
        git(tree, 'commit', '-qm', 'Blockintosh Wine ' + LOCK['metalsharp_blockintosh']['blockintoshWine'] + ' (' + ('wine.patch' if arm64 else 'wine-x86_64.patch') + ')')
        if not upstream.is_dir():
            run(['git', 'clone', '-q', WINE_UWP, upstream])
        git(upstream, 'checkout', '-q', WINE_UWP_COMMIT)
        apply_series(tree, upstream / 'patches/wine')
        for patch in sorted((ROOT / 'patches/uwp').glob('*.patch')):
            git(tree, 'am', '-q', '--keep-cr', patch)
        print('Applied wine-uwp', WINE_UWP_COMMIT[:7], 'and', len(list((ROOT / 'patches/uwp').glob('*.patch'))),
              'Blockintosh patches.', flush=True)
    if not (build / 'Makefile').is_file():
        build.mkdir(exist_ok=True)
        run([tree / 'configure', *(CONFIGURE_ARM64 if arm64 else CONFIGURE)], cwd=build, env=environment,
            stdout=subprocess.DEVNULL)
    targets = ['dlls/%s/%s/%s.dll' % (module, pe, module) for module in MODULES]
    run(['make', '-j', str(args.jobs), *targets], cwd=build, env=environment, stdout=subprocess.DEVNULL)

    output = args.output.resolve()
    staged = output / pe
    if staged.exists():
        shutil.rmtree(staged)
    staged.mkdir(parents=True)
    for target in targets:
        destination = staged / Path(target).name
        shutil.copy2(build / target, destination)
        run([strip, '--strip-debug', destination])
    runtime_windows = next(path for path in (args.runtime / 'lib/wine' / pe,
                                             *args.runtime.glob('*.app/Contents/lib/wine/' + pe)) if path.is_dir())
    check_imports(staged, runtime_windows, objdump)
    record = {'sourceCommit': expected, **({'architecture': pe} if arm64 else {}), 'wineUwpCommit': WINE_UWP_COMMIT, 'skipped': sorted(SKIPPED),
              'blockintoshPatches': {p.name: digest(p) for p in sorted((ROOT / 'patches/uwp').glob('*.patch'))},
              'files': {p.name: digest(p) for p in sorted(staged.glob('*.dll'))}}
    # Rosetta's record stays overlay.json (uwp_cache, prefix stamps); FEX's is overlay-aarch64.json.
    (output / ('overlay-aarch64.json' if arm64 else 'overlay.json')).write_text(json.dumps(record, indent=2) + '\n')
    print('Staged', len(record['files']), 'DLLs in', staged, flush=True)


if __name__ == '__main__':
    main()
