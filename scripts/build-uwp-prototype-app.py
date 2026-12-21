#!/usr/bin/env python3
"""Assemble "Blockintosh UWP Prototype.app" for local testing of Minecraft for Windows 10 (UWP) builds.

Starts from an installed Blockintosh.app (its packaged Python and dependencies), and puts in this checkout's launcher
(scripts, a freshly built native app), the pinned Blockintosh Wine 6.0 release archives with their matched game hosts
(checksums from sources.lock.json), and the UWP DLLs from scripts/build-uwp-overlay.py. The result has its own bundle
identifier, no automatic updates, and its own data folder (~/Library/Application Support/Blockintosh-UWP-Prototype),
so the installed app's profiles and prefixes are never touched. It is then signed with scripts/sign_release_app.py.
Nothing is published or notarized. See docs/uwp-feasibility.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_runtime import install_runtime_app  # noqa: E402
import launcher_metalsharp  # noqa: E402

NAME = 'Blockintosh UWP Prototype'
IDENTIFIER = 'dev.bedrockonmacos.launcher.uwp-prototype'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def run(command, **options):
    return subprocess.run([str(part) for part in command], check=True, **options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-app', type=Path, default=Path('/Applications/Blockintosh.app'))
    parser.add_argument('--products', type=Path, required=True,
                        help='swift build products: BedrockOnMacOS, BedrockCredentials, BlockintoshFilePicker')
    parser.add_argument('--archive-directory', type=Path, default=ROOT / 'artifacts/wine6-release')
    parser.add_argument('--overlay', type=Path, default=ROOT / 'artifacts/uwp-build')
    parser.add_argument('--output', type=Path, default=ROOT / ('artifacts/' + NAME + '.app'))
    parser.add_argument('--identity', help='Developer ID Application identity; omit to leave the app ad hoc signed')
    parser.add_argument('--team', help='Team ID of the identity')
    args = parser.parse_args()

    base, products, output = args.base_app.resolve(), args.products.resolve(), args.output.resolve()
    if output.exists():
        raise SystemExit('Choose a new output; existing apps are never replaced: ' + str(output))
    overlay = args.overlay.resolve()
    record = json.loads((overlay / 'overlay.json').read_text())
    for name, expected in record['files'].items():
        if digest(overlay / 'x86_64-windows' / name) != expected:
            raise SystemExit('UWP DLL changed since it was built: ' + name)
    release = json.loads((ROOT / 'release.json').read_text())
    lock = json.loads((ROOT / 'sources.lock.json').read_text())

    with tempfile.TemporaryDirectory(prefix='.uwp-prototype-', dir=output.parent) as directory:
        app = Path(directory) / output.name
        contents = app / 'Contents'
        backend = contents / 'Resources/backend'

        def ignore(folder, names):
            skipped = {'.DS_Store', '__pycache__', 'payload-sha256.json'}
            if Path(folder) == base / 'Contents/Resources/backend':
                skipped.add('runtime')
            if Path(folder) == base / 'Contents/Resources/backend/artifacts':
                skipped.update(('runtime', 'MinecraftGameHost.app', 'MinecraftPreviewGameHost.app',
                                'MinecraftFEXGameHost.app', 'MinecraftPreviewFEXGameHost.app'))
            return skipped.intersection(names)
        shutil.copytree(base, app, symlinks=True, ignore=ignore)

        # this checkout's launcher
        for name in ('BedrockOnMacOS', 'BedrockCredentials'):
            (contents / 'MacOS' / name).unlink()
            shutil.copy2(products / name, contents / 'MacOS' / name)
        picker = backend / 'artifacts/BlockintoshFilePicker.app/Contents/MacOS/BlockintoshFilePicker'
        picker.unlink()
        shutil.copy2(products / 'BlockintoshFilePicker', picker)

        def replace(source, target):
            Path(target).unlink(missing_ok=True)
            return shutil.copy2(source, target)
        for file in (ROOT / 'scripts').glob('*.py'):
            if file.name.startswith('launcher_') or (backend / 'scripts' / file.name).exists() or \
                    file.name in ('install-metalsharp.py', 'build_runtime.py'):
                replace(file, backend / 'scripts' / file.name)
        for name in ('sources.lock.json', 'release.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
            replace(ROOT / name, backend / name)
        for name in ('docs', 'licenses', 'news', 'patches'):
            shutil.copytree(ROOT / name, backend / name, dirs_exist_ok=True, copy_function=replace,
                            ignore=shutil.ignore_patterns('.DS_Store', '__pycache__'))
        (backend / 'assets/uwp').mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'assets/uwp/microsoft-root-2011.pem', backend / 'assets/uwp/microsoft-root-2011.pem')
        shutil.copytree(overlay, backend / 'artifacts/uwp-build')
        xodus = ROOT / 'upstream/xodus/target/release/xodus-cli'
        if b'BOM_XODUS_PACKAGE_PRODUCT' not in xodus.read_bytes():
            raise SystemExit('Rebuild Xodus with Minecraft bundle selection first.')
        replace(xodus, backend / 'upstream/xodus/target/release/xodus-cli')

        # the pinned Blockintosh Wine 6.0 runtimes and their matched game hosts
        for arch, suffix in (('arm64', ''), ('x86_64', '_x86_64')):
            pin = lock['blockintosh_wine_release' + suffix]
            archive = args.archive_directory / pin['asset']
            if digest(archive) != pin['sha256']:
                raise SystemExit('Runtime archive SHA-256 mismatch: ' + pin['asset'])
            unpacked = Path(directory) / ('unpacked-' + arch)
            run(['/usr/bin/ditto', '-x', '-k', archive, unpacked])
            source = unpacked / pin['folder']
            app_name = 'Blockintosh Wine' + (' x86_64' if arch == 'x86_64' else '') + '.app'
            destination = backend / 'runtime' / (launcher_metalsharp.RUNTIME_NAME if arch == 'arm64' else 'wine')
            install_runtime_app(source / app_name, destination)
            (destination / '.blockintosh-install.json').write_text(json.dumps({
                'archiveSHA256': pin['sha256'], 'recordSHA256': digest(destination / '.blockintosh-runtime.json')}))
            launcher_metalsharp.require_integration(destination, arch)
            hosts = (('MinecraftFEXGameHost.app', 'MinecraftPreviewFEXGameHost.app') if arch == 'arm64'
                     else ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app'))
            for host in hosts:
                shutil.copytree(source / host, backend / 'artifacts' / host, symlinks=True)
            alias = backend / 'artifacts/runtime/engines' / (launcher_metalsharp.RUNTIME_NAME + '-' + arch)
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.symlink_to(os.path.relpath(destination, alias.parent), target_is_directory=True)
            print('Staged Blockintosh Wine', launcher_metalsharp.VERSION, arch, 'and its game hosts.', flush=True)

        manifest = json.loads((backend / 'bundle.json').read_text())
        manifest.update(release, channel='development', featureDebugBuild=True, localTestCandidate=True,
                        uwpPrototype=True, engine=launcher_metalsharp.RUNTIME_NAME + '-x86_64',
                        metalsharpVersion=lock['metalsharp_blockintosh']['metalsharpVersion'],
                        graphics='bundled-gptk3-and-gptk4-beta4', uwpOverlay=record)
        (backend / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
        info = plistlib.loads((contents / 'Info.plist').read_bytes())
        for key in list(info):
            if key.startswith('SU') or key in ('BlockintoshCanonicalAppName', 'BlockintoshDiagnosticBuild'):
                del info[key]
        info.update(CFBundleIdentifier=IDENTIFIER, CFBundleName=NAME, CFBundleDisplayName=NAME,
                    CFBundleShortVersionString=release['version'], CFBundleVersion=release['build'],
                    BlockintoshReleaseChannel='development', BlockintoshFeatureDebugBuild=True,
                    BlockintoshLocalTestCandidate=True, BlockintoshUWPPrototype=True)
        (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
        for path in backend.rglob('*'):
            if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(backend)):
                raise SystemExit('Broken or external backend link: ' + str(path))
        inventory = {p.relative_to(backend).as_posix(): digest(p) for p in sorted(backend.rglob('*'))
                     if p.is_file() and not p.is_symlink() and p.name != 'payload-sha256.json'}
        (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')

        if args.identity:
            run([sys.executable, ROOT / 'scripts/sign_release_app.py', app, '--identity', args.identity,
                 '--team', args.team])
        else:
            run(['/usr/bin/codesign', '--force', '--sign', '-', contents / 'MacOS/BedrockOnMacOS'])
            run(['/usr/bin/codesign', '--force', '--sign', '-', app])
        run(['/usr/bin/codesign', '--verify', '--strict', app])
        app.rename(output)
    print(output, flush=True)


if __name__ == '__main__':
    main()
