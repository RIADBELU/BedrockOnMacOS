#!/usr/bin/env python3
"""Build the static OpenSSL that blockintosh-engine links in (via eappx's package decryption).

Players' Macs have no OpenSSL, so the engine must carry it, built for release.json's minimumMacOS. Homebrew no
longer publishes bottles for that macOS, so this builds the release pinned in sources.lock.json
(openssl_static), checked against its SHA-256, and prints the folder to use as OPENSSL_DIR with
OPENSSL_STATIC=1 (build-unified-auth.py picks it up on its own).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'artifacts/openssl-static'


def pin():
    return json.loads((ROOT / 'sources.lock.json').read_text())['openssl_static']


def prefix(architecture='arm64'):
    # arm64 for Blockintosh, x86_64 for Blockintosh Intel's sign-in engine
    return OUTPUT / (pin()['version'] + ('' if architecture == 'arm64' else '-' + architecture))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def ready(folder):
    return all((folder / relative).is_file() for relative in ('lib/libssl.a', 'lib/libcrypto.a', 'include/openssl/ssl.h'))


def build(archive=None, architecture='arm64'):
    lock = pin()
    minimum = json.loads((ROOT / 'release.json').read_text())['minimumMacOS']
    destination = prefix(architecture)
    record = destination / 'blockintosh-openssl.json'
    expected = {**lock, 'minimumMacOS': minimum, **({} if architecture == 'arm64' else {'architecture': architecture})}
    if ready(destination) and record.is_file() and json.loads(record.read_text()) == expected:
        return destination
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.openssl-', dir=OUTPUT) as work:
        work = Path(work)
        if archive is None:
            archive = work / Path(lock['url']).name
            with urllib.request.urlopen(lock['url'], timeout=300) as response, open(archive, 'wb') as handle:
                shutil.copyfileobj(response, handle)
        if sha256(archive) != lock['sha256']:
            raise SystemExit('The OpenSSL archive does not match sources.lock.json (openssl_static).')
        with tarfile.open(archive) as source:
            source.extractall(work, filter='data')
        tree = work / ('openssl-' + lock['version'])
        staged = work / 'prefix'
        env = dict(os.environ, MACOSX_DEPLOYMENT_TARGET=minimum)
        flags = '-mmacosx-version-min=' + minimum
        subprocess.run(['perl', 'Configure', 'darwin64-' + architecture + '-cc', 'no-shared', 'no-tests', 'no-docs', 'no-apps',
                        '--prefix=' + str(staged), '--libdir=lib', flags], cwd=tree, env=env, check=True)
        subprocess.run(['make', '-j', str(os.cpu_count() or 4)], cwd=tree, env=env, check=True)
        subprocess.run(['make', 'install_sw'], cwd=tree, env=env, check=True)
        if not ready(staged):
            raise SystemExit('The OpenSSL build did not produce static libraries.')
        (staged / 'blockintosh-openssl.json').write_text(json.dumps(expected, indent=2) + '\n')
        if destination.exists():
            shutil.rmtree(destination)
        staged.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--archive', type=Path, help='A downloaded openssl-<version>.tar.gz instead of fetching it')
    parser.add_argument('--architecture', choices=('arm64', 'x86_64'), default='arm64')
    args = parser.parse_args()
    print(build(args.archive.resolve() if args.archive else None, args.architecture))


if __name__ == '__main__':
    main()
