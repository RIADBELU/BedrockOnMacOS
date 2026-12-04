"""Install Xbox signing dependencies into a project-local virtual environment."""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

root = Path(__file__).resolve().parent.parent
folder = root / 'artifacts/launcher-python'
base = root / 'artifacts/launcher-python-base'
record = json.loads((root / 'sources.lock.json').read_text())['launcher_python']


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


def built_from(interpreter):
    """Whether the existing environment already uses the pinned interpreter."""
    config = folder / 'pyvenv.cfg'
    if not (folder / 'bin/python3').is_file() or not config.is_file():
        return False
    home = str(interpreter.parent.resolve())
    return any(line.strip() == 'home = ' + home for line in config.read_text().splitlines())


def target_command(architecture, executable, *arguments):
    prefix = ['/usr/bin/arch', '-' + architecture] if architecture == 'x86_64' else []
    return [*prefix, str(executable), *map(str, arguments)]


def local_interpreter(architecture):
    candidates = [root / 'artifacts/launcher-python/bin/python3']
    for location in ('/Library/Frameworks/Python.framework/Versions',
                     '/usr/local/Frameworks/Python.framework/Versions'):
        candidates.extend(sorted(Path(location).glob('*/bin/python3'), reverse=True))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        result = subprocess.run(target_command(architecture, candidate, '-c',
                                               'import platform; print(platform.machine())'),
                                capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip().lower() == architecture:
            return candidate
    raise SystemExit('Install a Python.framework with an ' + architecture +
                     ' slice, or use artifacts/launcher-python/bin/python3 as the base interpreter.')


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--architecture', choices=('arm64', 'x86_64'),
                    default='arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x86_64')
parser.add_argument('--index-url', help='Python package index for the pinned binary wheels')
args = parser.parse_args()
architecture = args.architecture
index_url = args.index_url
folder = root / ('artifacts/launcher-python' if architecture == 'arm64' else 'artifacts/launcher-python-x86_64')
interpreter = pinned_interpreter() if architecture == 'arm64' else local_interpreter(architecture)
if not built_from(interpreter):
    # The venv records its base interpreter, so one built from the machine's own
    # Python has to be replaced rather than reused.
    shutil.rmtree(folder, ignore_errors=True)
    subprocess.run(target_command(architecture, interpreter, '-m', 'venv', '--copies', folder), check=True)
pip_command = target_command(architecture, folder / 'bin/python3', '-m', 'pip', 'install', '--only-binary=:all:')
if index_url:
    pip_command.extend(('--index-url', index_url))
pip_command.extend(('-r', root / 'scripts/requirements-auth.txt'))
subprocess.run(pip_command, check=True)
print('Xbox signing environment ready:', folder)
