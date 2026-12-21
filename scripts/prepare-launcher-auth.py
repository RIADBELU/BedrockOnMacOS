"""Install Xbox signing dependencies into a project-local virtual environment.

  scripts/prepare-launcher-auth.py                         artifacts/launcher-python (arm64, Homebrew's pinned bottle)
  scripts/prepare-launcher-auth.py --architecture x86_64   artifacts/launcher-python-x86_64, for Blockintosh Intel:
      python.org's pinned installer (Homebrew has no Intel bottle for macOS 15), its framework thinned to x86_64
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import os
import tarfile
import tempfile

root = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--architecture', choices=('arm64', 'x86_64'), default='arm64')
architecture = parser.parse_args().architecture
suffix = '' if architecture == 'arm64' else '-x86_64'
folder = root / ('artifacts/launcher-python' + suffix)
base = root / ('artifacts/launcher-python' + suffix + '-base')
record = json.loads((root / 'sources.lock.json').read_text())['launcher_python' + suffix.replace('-', '_')]


def is_macho(path):
    try:
        with path.open('rb') as stream:
            return stream.read(4) in (bytes.fromhex('cffaedfe'), bytes.fromhex('feedfacf'),
                                      bytes.fromhex('cafebabe'), bytes.fromhex('bfbafeca'))
    except OSError:
        return False


def remove_tree(path):
    """Bottles ship read-only directories, which a plain rmtree cannot enter."""
    def writable(function, failed, _error):
        Path(failed).chmod(Path(failed).stat().st_mode | 0o700)
        function(failed)
    shutil.rmtree(path, onexc=writable)


def extract_pinned_libraries(destination):
    """The native libraries the interpreter links, from their pinned bottles.

    Taking them from the build machine instead would bake that machine's
    deployment target into the app: Homebrew's current sqlite, for one, is
    built for macOS 26 and packaging rejects it against release.json.
    """
    records = json.loads((root / 'sources.lock.json').read_text())['launcher_native_libraries']
    names = {}
    for record in records:
        archive = root / 'artifacts' / record['archive']
        if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != record['sha256']:
            raise SystemExit('Download the pinned launcher library archive to ' + str(archive) +
                             ': ' + record['url'])
        with tarfile.open(archive) as payload:
            for name, member in record['libraries'].items():
                target = destination / 'lib' / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with payload.extractfile(payload.getmember(member)) as stream:
                    target.write_bytes(stream.read())
                target.chmod(0o755)
                # A bottle names a dependency with the unversioned symlink
                # (libsqlite3.dylib) while the file it ships is versioned, so
                # match on the stem and keep the pinned file's own name, which
                # is what packaging substitutes on.
                names[name.split('.', 1)[0]] = target
    return names


def link_framework(version):
    """Add the symlinks a framework bundle needs and a bottle leaves out.

    Homebrew creates Versions/Current and the top-level aliases when it pours a
    bottle. Without them codesign rejects the framework as "bundle format
    unrecognized", which stops packaging at the signing step.
    """
    framework = version.parent.parent
    (framework / 'Versions/Current').symlink_to(version.name)
    for name in ('Python', 'Resources', 'Headers'):
        if (version / name).exists():
            (framework / name).symlink_to(Path('Versions/Current') / name)
    # Packaging runs Versions/Current/bin/python3; the bottle ships only the
    # version-suffixed name.
    unsuffixed = version / 'bin/python3'
    if not unsuffixed.exists():
        unsuffixed.symlink_to('python' + version.name)
    for stray in framework.rglob('.DS_Store'):
        stray.unlink()


def pour(archive, destination):
    """Rewrite Homebrew's relocation placeholders, the way `brew` does on install.

    A bottle records its dependencies as @@HOMEBREW_PREFIX@@/@@HOMEBREW_CELLAR@@
    rather than real paths, so an extracted bottle cannot run until they are
    replaced. The framework's own paths point inside this directory, and the
    libraries it links point at the pinned copies beside it.
    """
    with tarfile.open(archive) as payload:
        for member in payload.getmembers():
            if member.name.startswith('/') or '..' in Path(member.name).parts:
                raise RuntimeError('Unexpected bottle member: ' + member.name)
        payload.extractall(destination, filter='tar')
    version = destination / Path(record['interpreter']).parents[1]
    link_framework(version)
    pinned = extract_pinned_libraries(destination)
    # Both placeholders name the framework; it lives here, not under Homebrew.
    pinned['Python'] = version / 'Python'
    cellar, prefix = str(destination.resolve()), '/opt/homebrew'
    for path in sorted(destination.rglob('*')):
        if path.is_symlink() or not path.is_file() or not is_macho(path):
            continue
        listed = subprocess.run(['/usr/bin/otool', '-L', str(path)],
                                capture_output=True, text=True).stdout.splitlines()[1:]
        changes = []
        for line in listed:
            if ' (compatibility version' not in line:
                continue  # Per-architecture headers from universal binaries.
            dependency = line.strip().split(' (compatibility version', 1)[0]
            if '@@HOMEBREW' not in dependency:
                continue
            library = pinned.get(Path(dependency).name.split('.', 1)[0])
            changes += ['-change', dependency,
                        str(library.resolve()) if library and path != library
                        else (dependency.replace('@@HOMEBREW_CELLAR@@', cellar)
                              .replace('@@HOMEBREW_PREFIX@@', prefix))]
        identity = subprocess.run(['/usr/bin/otool', '-D', str(path)],
                                  capture_output=True, text=True).stdout.splitlines()[1:]
        if identity and '@@HOMEBREW' in identity[0]:
            library = pinned.get(Path(identity[0]).name.split('.', 1)[0])
            changes += ['-id', str(library.resolve()) if library
                        else (identity[0].replace('@@HOMEBREW_CELLAR@@', cellar)
                              .replace('@@HOMEBREW_PREFIX@@', prefix))]
        if not changes:
            continue
        path.chmod(path.stat().st_mode | 0o200)
        subprocess.run(['/usr/bin/install_name_tool', *changes, str(path)],
                       capture_output=True, check=True)
        # install_name_tool invalidates the bottle's signature.
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(path)],
                       capture_output=True, check=True)


def pinned_interpreter():
    """The pinned Python, not the build machine's.

    A Python built for the machine's own macOS carries that deployment target
    into the app bundle, which packaging rejects against release.json.
    """
    interpreter = base / record['interpreter']
    if interpreter.is_file():
        return interpreter
    archive = root / 'artifacts' / record['archive']
    if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != record['sha256']:
        raise SystemExit('Download the pinned launcher Python bottle to ' + str(archive) +
                         ': ' + record['url'])
    if base.exists():
        remove_tree(base)
    try:
        pour(archive, base)
    except Exception:
        remove_tree(base)
        raise
    return interpreter


def python_org_interpreter():
    """python.org's pinned framework (universal2, macOS 11), unpacked from its signed installer without installing
    it, thinned to x86_64, and pointed at itself instead of /Library/Frameworks: relative names (@executable_path,
    @loader_path), which fit where the installer's binaries have no room for a longer absolute path."""
    version = record['version'].rsplit('.', 1)[0]
    framework = base / 'Python.framework'
    interpreter = framework / 'Versions' / version / 'bin' / ('python' + version)
    if interpreter.is_file():
        return interpreter
    archive = root / 'artifacts' / record['archive']
    if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != record['sha256']:
        raise SystemExit('Download the pinned python.org installer to ' + str(archive) + ': ' + record['url'])
    signature = subprocess.run(['/usr/sbin/pkgutil', '--check-signature', str(archive)], capture_output=True, text=True)
    if signature.returncode or record['signer'] not in signature.stdout:
        raise SystemExit(str(archive) + ' is not signed by ' + record['signer'] + '.')
    if base.exists():
        remove_tree(base)
    with tempfile.TemporaryDirectory(prefix='.python-org-', dir=root / 'artifacts') as work:
        expanded = Path(work) / 'expanded'
        subprocess.run(['/usr/sbin/pkgutil', '--expand-full', str(archive), str(expanded)], check=True)
        base.mkdir(parents=True)
        subprocess.run(['/usr/bin/ditto', str(expanded / record['package'] / 'Payload'), str(framework)], check=True)
    # Tcl/Tk is for tkinter, which the launcher doesn't use (packaging leaves tkinter out)
    shutil.rmtree(framework / 'Versions' / version / 'Frameworks', ignore_errors=True)
    installed = '/Library/Frameworks/Python.framework'

    def relative(binary, name, executable):
        target = framework / name.removeprefix(installed + '/')
        return ('@executable_path/' if executable else '@loader_path/') + os.path.relpath(target, binary.parent)
    for path in sorted(framework.rglob('*')):
        if path.is_symlink() or not path.is_file() or not is_macho(path):
            continue
        path.chmod(path.stat().st_mode | 0o200)
        archs = subprocess.run(['/usr/bin/lipo', '-archs', str(path)], capture_output=True, text=True).stdout.split()
        if 'x86_64' not in archs:
            raise SystemExit('The python.org framework has no x86_64 slice: ' + str(path))
        if len(archs) > 1:
            subprocess.run(['/usr/bin/lipo', '-thin', 'x86_64', str(path), '-output', str(path)], check=True)
        executable = 'EXECUTE' in subprocess.run(['/usr/bin/otool', '-hv', str(path)], capture_output=True, text=True).stdout
        listed = subprocess.run(['/usr/bin/otool', '-L', str(path)], capture_output=True, text=True).stdout.splitlines()[1:]
        changes = []
        for line in listed:
            dependency = line.strip().split(' (compatibility version', 1)[0]
            if dependency.startswith(installed + '/'):
                changes += ['-change', dependency, relative(path, dependency, executable)]
        identity = subprocess.run(['/usr/bin/otool', '-D', str(path)], capture_output=True, text=True).stdout.splitlines()[1:]
        if identity and identity[0].startswith(installed + '/'):
            changes += ['-id', '@loader_path/' + path.name]
        if changes:
            subprocess.run(['/usr/bin/install_name_tool', *changes, str(path)], capture_output=True, check=True)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(path)], capture_output=True, check=True)
    for stray in framework.rglob('.DS_Store'):
        stray.unlink()
    return interpreter


def built_from(interpreter):
    """Whether the existing environment already uses the pinned interpreter."""
    config = folder / 'pyvenv.cfg'
    if not (folder / 'bin/python3').is_file() or not config.is_file():
        return False
    home = str(interpreter.parent.resolve())
    return any(line.strip() == 'home = ' + home for line in config.read_text().splitlines())


if architecture == 'x86_64':
    # No venv: a copied interpreter would lose the framework its relative names point at. The packages go into this
    # private framework's own site-packages, which packaging copies, and bin/python3 names its interpreter.
    interpreter = python_org_interpreter()
    subprocess.run([str(interpreter), '-m', 'ensurepip'], check=True, capture_output=True)
    subprocess.run([str(interpreter), '-m', 'pip', 'install', '--disable-pip-version-check', '--only-binary=:all:',
                    '-r', str(root / 'scripts/requirements-auth-x86_64.txt')], check=True)
    # (a script, not a link: the framework finds its libraries from the interpreter's own path)
    (folder / 'bin').mkdir(parents=True, exist_ok=True)
    (folder / 'bin/python3').unlink(missing_ok=True)
    (folder / 'bin/python3').write_text('#!/bin/sh\nexec "' + str(interpreter.resolve()) + '" "$@"\n')
    (folder / 'bin/python3').chmod(0o755)
    print('Xbox signing environment ready:', folder, '(x86_64)')
    raise SystemExit(0)
interpreter = pinned_interpreter()
if not built_from(interpreter):
    # The venv records its base interpreter, so one built from the machine's own
    # Python has to be replaced rather than reused.
    shutil.rmtree(folder, ignore_errors=True)
    subprocess.run([str(interpreter), '-m', 'venv', '--copies', str(folder)], check=True)
subprocess.run([str(folder / 'bin/python3'), '-m', 'pip', 'install', '--only-binary=:all:',
                '-r', str(root / 'scripts/requirements-auth.txt')], check=True)
print('Xbox signing environment ready:', folder)
