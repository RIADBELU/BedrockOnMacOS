#!/usr/bin/env python3
"""Install the pinned Blockintosh Wine release and matching hosts for both runtimes.

Use --arch arm64 or --arch x86_64 for one lane, --arch intel for Blockintosh Wine Intel (Blockintosh Intel.app's
runtime, which has no game hosts), or --archive <release.zip> offline.
Packaged launchers carry immutable runtimes and are updated as a complete app.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import launcher_metalsharp as runtime
from build_runtime import install_runtime_app
from launcher_paths import INTEL, PACKAGED, ROOT

APP_NAMES = {'arm64': 'Blockintosh Wine.app', 'x86_64': 'Blockintosh Wine x86_64.app',
             'intel': 'Blockintosh Wine Intel.app'}


def release(architecture='arm64'):
    return json.loads((ROOT / 'sources.lock.json').read_text())['blockintosh_wine_release' +
                                                                 runtime.LOCK_SUFFIX[architecture]]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def hosts(architecture):
    if architecture == 'intel':
        return ()  # no Game Mode on Intel Macs: the game runs on Wine's own loader
    suffix = 'FEX' if architecture == 'arm64' else ''
    return ('Minecraft' + suffix + 'GameHost.app', 'MinecraftPreview' + suffix + 'GameHost.app')


def hosts_ready(architecture='arm64'):
    for name in hosts(architecture):
        binary = ROOT / 'artifacts' / name / 'Contents/MacOS/MinecraftGameHost'
        if not binary.is_file() or subprocess.run([str(binary), '--verify'], capture_output=True).returncode:
            return False
    return True


def ready(architecture='arm64'):
    try:
        runtime.require_integration(runtime.installed_root(architecture), architecture)
    except RuntimeError:
        return False
    return PACKAGED or hosts_ready(architecture)


def download(pin, folder):
    if not shutil.which('gh'):
        raise RuntimeError('Download ' + pin['asset'] + ' from ' + pin['url'] +
                           ' and run: python3 scripts/install-metalsharp.py --archive <zip>. '
                           'Automatic development downloads require the GitHub CLI (gh).')
    print('Downloading', pin['asset'], flush=True)
    subprocess.run(['gh', 'release', 'download', pin['tag'], '--repo', pin['repository'],
                    '--pattern', pin['asset'], '--dir', str(folder)], check=True)
    return Path(folder) / pin['asset']


def install(archive=None, architecture='arm64'):
    pin = release(architecture)
    if PACKAGED:
        if archive is not None:
            raise RuntimeError('Update the complete Blockintosh app to update its bundled Wine runtime.')
        runtime.require_integration(runtime.installed_root(architecture), architecture)
        return
    if archive is None and ready(architecture):
        print('Blockintosh Wine ' + runtime.VERSION + ' is ready:', architecture)
        return
    destination = runtime.installed_root(architecture)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.blockintosh-wine-', dir=destination.parent) as work:
        work = Path(work)
        archive = Path(archive).resolve() if archive else download(pin, work)
        if sha256(archive) != pin['sha256']:
            raise RuntimeError('The archive differs from the pinned ' + pin['asset'] + '. Download it again.')
        unpacked = work / 'unpacked'
        subprocess.run(['/usr/bin/ditto', '-x', '-k', str(archive), str(unpacked)], check=True)
        app_name = APP_NAMES[architecture]
        apps = list(unpacked.rglob(app_name))
        if len(apps) != 1:
            raise RuntimeError('The release must contain exactly one ' + app_name)
        app = apps[0]
        source = app.parent
        for bundle in (app, *(source / name for name in hosts(architecture))):
            result = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(bundle)],
                                    capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError('The archive checksum matched, but macOS could not validate ' + bundle.name +
                                   '. The existing runtime and hosts were kept. codesign: ' + (result.stderr or '').strip())
        staged = work / 'runtime'
        install_runtime_app(app, staged)
        (staged / '.blockintosh-install.json').write_text(json.dumps({
            'archiveSHA256': pin['sha256'], 'recordSHA256': sha256(staged / '.blockintosh-runtime.json')}))
        runtime.require_integration(staged, architecture)
        replacements = [(staged, destination)]
        for name in hosts(architecture):
            host_stage = work / name
            subprocess.run(['/bin/cp', '-cR', str(source / name), str(host_stage)], check=True)
            replacements.append((host_stage, ROOT / 'artifacts' / name))
        installed, previous = [], []
        try:
            for index, (new, target) in enumerate(replacements):
                if target.exists() or target.is_symlink():
                    old = work / ('previous-' + str(index))
                    target.rename(old)
                    previous.append((old, target))
                new.rename(target)
                installed.append(target)
            if not hosts_ready(architecture):
                raise RuntimeError('The installed hosts do not match Blockintosh Wine ' + runtime.VERSION + ' (' + architecture + ').')
        except BaseException:
            for target in reversed(installed):
                if target.is_symlink():
                    target.unlink()
                else:
                    shutil.rmtree(target)
            for old, target in reversed(previous):
                old.rename(target)
            raise
    print('Blockintosh Wine ' + runtime.VERSION + ' is ready:', architecture, destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--arch', choices=('arm64', 'x86_64', 'intel', 'all'), default='all')
    args = parser.parse_args()
    try:
        architectures = (('intel',) if INTEL else ('arm64', 'x86_64')) if args.arch == 'all' else (args.arch,)
        if args.archive and args.arch == 'all':
            architectures = (next((a for a in ('intel', 'x86_64') if a in args.archive.name), 'arm64'),)
        for architecture in architectures:
            install(args.archive, architecture)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
