#!/usr/bin/env python3
"""Copy the beta's runtime inputs into a relocatable, private app backend.

With --intel, Blockintosh Intel's backend (scripts/build-intel-app.py): Blockintosh Wine Intel (install it with
install-metalsharp.py --arch intel) and the x86_64 Python (prepare-launcher-auth.py --architecture x86_64), without
the Apple-silicon runtimes, game hosts, Windows 10 Edition components or Xodus.

External runtime paths are build inputs only. Never copy player prefixes,
Minecraft downloads, tokens, Keychain entries, logs, or launcher caches.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from launcher_paths import ENGINE_VERSION, ENGINE_LOCK, DIAGNOSTIC
from build_runtime import prune_optional_game_shims, stage_fex_runtime

ROOT = Path(__file__).resolve().parents[1]
MACHO = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf',
         b'\xfe\xed\xfa\xce', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca'}


def run(command, **kwargs):
    return subprocess.run(list(map(str, command)), check=True, **kwargs)


def is_macho(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as stream:
        return stream.read(4) in MACHO


def validate_links(folder):
    folder = Path(folder).resolve()
    for path in folder.rglob('*'):
        if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(folder)):
            raise RuntimeError('Runtime link escapes the bundle or is broken: ' + str(path))


def minimum_os_for(binary, folder, minimum_os, game_minimum_os=None):
    """The separately gated Wine/GPTK runtime may exceed the launcher minimum."""
    runtime_paths = ('runtime/wine', 'runtime/downloads/gptk-4.0-3')
    if game_minimum_os and any(Path(binary).is_relative_to(Path(folder) / path) for path in runtime_paths):
        return game_minimum_os
    return minimum_os


def package_python_libraries(destination):
    """Use pinned macOS 15 bottles without changing the build machine's libraries."""
    libraries = {}
    records = json.loads((ROOT / 'sources.lock.json').read_text())['launcher_native_libraries']
    for record in records:
        source = ROOT / 'artifacts' / record['archive']
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != record['sha256']:
            raise RuntimeError('Download the pinned launcher library archive to ' + str(source) + ': ' + record['url'])
        with tarfile.open(source) as archive:
            for name, member in {**record['libraries'], **record['notices']}.items():
                entry = archive.getmember(member)
                if not entry.isfile():
                    raise RuntimeError('Pinned launcher library member is not a regular file: ' + member)
                target = destination / ('python/lib' if name in record['libraries'] else 'licenses') / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as stream:
                    target.write_bytes(stream.read())
                if name in record['libraries']:
                    target.chmod(0o755)
                    libraries[name] = target
    return libraries


def relocate_libraries(folder, mappings, minimum_os=None, game_minimum_os=None, python_libraries=None):
    """Vendor absolute non-system dependencies and rewrite only copied Mach-O files."""
    queue = [path for path in folder.rglob('*') if is_macho(path)]
    vendored = {}
    processed = set()
    while queue:
        binary = queue.pop()
        if binary in processed:
            continue
        processed.add(binary)
        dependencies = run(['/usr/bin/otool', '-L', binary], capture_output=True, text=True).stdout.splitlines()[1:]
        changes = []
        for line in dependencies:
            if ' (compatibility version' not in line:
                continue  # Ignore per-architecture headers from universal dylibs.
            dependency = line.strip().split(' (compatibility version', 1)[0]
            replacement = (python_libraries or {}).get(Path(dependency).name) if binary.is_relative_to(folder / 'python') else None
            if replacement:
                changes += ['-change', dependency, '@loader_path/' + os.path.relpath(replacement, binary.parent)]
                continue
            if not dependency.startswith('/') or dependency.startswith(('/usr/lib/', '/System/Library/', '/System/iOSSupport/')):
                continue
            source = Path(dependency).resolve()
            destination = next((target / source.relative_to(origin)
                                for origin, target in mappings if source.is_relative_to(origin)), None)
            if destination is None:
                if source not in vendored:
                    if not source.is_file():
                        raise RuntimeError('Missing native dependency: ' + str(source))
                    destination = folder / 'python/lib' / (hashlib.sha256(str(source).encode()).hexdigest()[:12] + '-' + source.name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
                    vendored[source] = destination
                    queue.append(destination)
                destination = vendored[source]
            if not destination.is_file():
                raise RuntimeError('Missing copied native dependency: ' + str(destination))
            replacement = '@loader_path/' + os.path.relpath(destination, binary.parent)
            changes += ['-change', dependency, replacement]
        # Remove absolute dylib identities as well as absolute load commands.
        identity = run(['/usr/bin/otool', '-D', binary], capture_output=True, text=True).stdout.splitlines()[1:]
        if identity and (identity[0].startswith('/') or binary in (python_libraries or {}).values()):
            changes += ['-id', '@loader_path/' + binary.name]
        commands = run(['/usr/bin/otool', '-l', binary], capture_output=True, text=True).stdout.splitlines()
        required_minimum = minimum_os_for(binary, folder, minimum_os, game_minimum_os)
        if required_minimum:
            required = re.findall(r'^\s*minos (\d+(?:\.\d+)*)', '\n'.join(commands), re.M)
            for value in required:
                if tuple(map(int, value.split('.'))) > tuple(map(int, required_minimum.split('.'))):
                    raise RuntimeError(str(binary) + ' requires macOS ' + value + '; revise release.json or use a compatible runtime.')
        for index, line in enumerate(commands):
            if line.strip() == 'cmd LC_RPATH':
                value = commands[index + 2].strip().removeprefix('path ').split(' (offset', 1)[0]
                if value.startswith('/') and not value.startswith(('/usr/lib/', '/System/Library/')):
                    changes += ['-delete_rpath', value]
        if changes:
            run(['/usr/bin/install_name_tool', *changes, binary], capture_output=True)
        run(['/usr/bin/codesign', '--force', '--sign', '-', binary], capture_output=True)
    return processed


def runtime_tree_sha256(folder):
    """Pin every shipped file/link without storing thousands of lock entries."""
    folder = Path(folder)
    digest = hashlib.sha256()
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder)
        if 'prefix' in relative.parts or path.name == '.DS_Store':
            continue  # These are excluded from the packaged engine.
        if path.is_symlink():
            value = b'link\0' + os.readlink(path).encode()
        elif path.is_file():
            with path.open('rb') as stream:
                value = b'file\0' + hashlib.file_digest(stream, 'sha256').digest()
        else:
            continue
        digest.update(relative.as_posix().encode() + b'\0' + value + b'\0')
    return digest.hexdigest()


def verify_runtime_inputs(runtime_source, lock=None):
    """Reject changed or mixed runtime inputs before relocation/signing."""
    if lock is None and not DIAGNOSTIC:
        import launcher_metalsharp
        launcher_metalsharp.require_integration(Path(runtime_source) / 'engines' / ENGINE_VERSION, 'x86_64')
        return
    lock = lock or json.loads((ROOT / 'sources.lock.json').read_text())['runtime_downloads']
    if DIAGNOSTIC:
        for name, digest in lock[ENGINE_LOCK].get('local_patches', {}).items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('Rebuild and pin the diagnostic Wine runtime before packaging changed instrumentation: ' + name)
        expected_gdk = lock[ENGINE_LOCK].get('gdk_async_dll_sha256')
        actual_gdk = hashlib.sha256((ROOT / 'artifacts/gdk-diagnostic-build/xgameruntime.dll').read_bytes()).hexdigest()
        if not expected_gdk or actual_gdk != expected_gdk:
            raise RuntimeError('Diagnostic GDK input differs from its recorded build.')
    relative_engine = 'engines/' + ENGINE_VERSION
    engine = Path(runtime_source) / relative_engine
    expected = lock[ENGINE_LOCK].get('tree_sha256')
    if expected and runtime_tree_sha256(engine) != expected:
        raise RuntimeError('Pinned runtime input tree has changed: ' + str(engine))
    for relative, hashes in (
            (relative_engine, lock[ENGINE_LOCK]['input_sha256']),
            ('downloads/gptk-4.0-3', lock['gptk_4_beta_3']['sha256'])):
        for name, digest in hashes.items():
            source = Path(runtime_source) / relative / name
            if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                raise RuntimeError('Pinned runtime input is missing or changed: ' + str(source))


def verify_launcher_features(xodus, native_helper):
    if b'BOM_XODUS_PACKAGE_PRODUCT' not in Path(xodus).read_bytes():
        raise RuntimeError('Xodus is missing Minecraft bundle selection. Rebuild with scripts/build-xodus.py before packaging 0.6.6.')
    if b'bom_command_shortcut_event' not in Path(native_helper).read_bytes():
        raise RuntimeError('The native helper is missing Command editing shortcuts. Rebuild with scripts/build-metal-frame-pacing.py before packaging 0.6.6.')


def python_site_packages(details):
    # A relocated Homebrew framework can retain its bottle placeholder in
    # sysconfig while site correctly reports its bundled dependency directory.
    for candidate in [details['sites'], *details.get('siteCandidates', [])]:
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    raise RuntimeError('The selected build Python has no accessible site-packages directory. Recreate its environment before packaging.')


INTEL_ENGINE = 'blockintosh-wine-7.0-intel'


def package(destination, runtime_source, python_source, intel=False):
    import launcher_metalsharp
    if intel:
        launcher_metalsharp.require_integration(Path(runtime_source) / 'engines' / INTEL_ENGINE, 'intel')
        if b'bom_command_shortcut_event' not in (ROOT / 'artifacts/libBlockintoshMetal.dylib').read_bytes():
            raise RuntimeError('Rebuild the native helper with scripts/build-metal-frame-pacing.py before packaging.')
    else:
        verify_runtime_inputs(runtime_source)
        verify_launcher_features(ROOT / 'upstream/xodus/target/release/xodus-cli',
                                 ROOT / 'artifacts/libBlockintoshMetal.dylib')
    details = json.loads(run([python_source, '-c',
        'import json,sys,sysconfig,ssl,site; print(json.dumps({"prefix":sys.base_prefix,"version":sysconfig.get_python_version(),"sites":sysconfig.get_path("purelib"),"siteCandidates":site.getsitepackages(),"cert":ssl.get_default_verify_paths().cafile}))'],
        capture_output=True, text=True).stdout)
    source_sites = python_site_packages(details)
    destination = destination.resolve()
    if destination.exists():
        raise RuntimeError('Backend destination already exists; build into a new staging app.')
    destination.mkdir(parents=True)
    # An explicit list prevents accidental inclusion of account caches or experiments.
    scripts = destination / 'scripts'
    scripts.mkdir()
    for path in ROOT.joinpath('scripts').glob('*.py'):
        if path.name.startswith('launcher_') or path.name in (
                'launch-experiment.py', 'wine-handoff.py', 'dungeons-handoff.py', 'install-metalsharp.py', 'prefix_setup.py',
                'threading_runtime.py', 'offline_registry.py', 'xbox_preauth.py', 'build_runtime.py', 'ios_native_poc.py'):
            shutil.copy2(path, scripts / path.name)
    for name in ('sources.lock.json', 'levilamina-index.json', 'release.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
        shutil.copy2(ROOT / name, destination / name)
    shutil.copytree(ROOT / 'licenses', destination / 'licenses')
    shutil.copytree(ROOT / 'news', destination / 'news')
    (destination / 'docs').mkdir()
    shutil.copy2(ROOT / 'docs/optional-enhancements.md', destination / 'docs/optional-enhancements.md')
    shutil.copy2(ROOT / 'docs/beta-release.md', destination / 'docs/beta-release.md')
    for name in ('build72-release-notes.md', 'runtime-selection.md'):
        shutil.copy2(ROOT / 'docs' / name, destination / 'docs' / name)
    shutil.copy2(ROOT / 'docs/gptk3-fallback.md', destination / 'docs/gptk3-fallback.md')
    shutil.copy2(ROOT / 'docs/gptk4-macos27-ui.md', destination / 'docs/gptk4-macos27-ui.md')
    shutil.copy2(ROOT / 'docs/frame-pacing.md', destination / 'docs/frame-pacing.md')
    shutil.copy2(ROOT / 'docs/mcsoda.md', destination / 'docs/mcsoda.md')
    shutil.copy2(ROOT / 'docs/controllers.md', destination / 'docs/controllers.md')
    shutil.copy2(ROOT / 'docs/mcsoda-compatibility.md', destination / 'docs/mcsoda-compatibility.md')
    shutil.copy2(ROOT / 'docs/discord-presence.md', destination / 'docs/discord-presence.md')
    shutil.copy2(ROOT / 'docs/treatment-cache-workaround.md', destination / 'docs/treatment-cache-workaround.md')
    shutil.copy2(ROOT / 'docs/fullscreen-memory-audit.md', destination / 'docs/fullscreen-memory-audit.md')
    shutil.copy2(ROOT / 'docs/native-game-icon.md', destination / 'docs/native-game-icon.md')
    shutil.copy2(ROOT / 'docs/mouse-input-audit.md', destination / 'docs/mouse-input-audit.md')
    if DIAGNOSTIC:
        shutil.copy2(ROOT / 'docs/freeze-diagnostics.md', destination / 'docs/freeze-diagnostics.md')
        symbols = ROOT / 'artifacts/diagnostic-wait-symbols.json'
        if not symbols.is_file():
            raise RuntimeError('Build the diagnostic wait symbol map before packaging.')
        (destination / 'artifacts').mkdir(exist_ok=True)
        shutil.copy2(symbols, destination / 'artifacts/diagnostic-wait-symbols.json')
    shutil.copytree(ROOT / 'patches', destination / 'patches')
    for origin, relative in (
            *(() if intel else ((ROOT / 'upstream/xodus/target/release/xodus-cli', 'upstream/xodus/target/release/xodus-cli'),)),
            (ROOT / 'artifacts/libBlockintoshMetal.dylib', 'artifacts/libBlockintoshMetal.dylib'),
            (ROOT / ('artifacts/gdk-diagnostic-build/xgameruntime.dll' if DIAGNOSTIC else 'artifacts/gdk-build/xgameruntime.dll'), 'artifacts/gdk-build/xgameruntime.dll'),
            (ROOT / 'artifacts/gdk-runtime/xgameruntime.dll.threading', 'artifacts/gdk-runtime/xgameruntime.dll.threading'),
            (ROOT / 'artifacts/dll-injector/blockintosh-injector.exe', 'artifacts/dll-injector/blockintosh-injector.exe'),
            (ROOT / 'artifacts/dll-injector/gptk_dlss_quality.dll', 'artifacts/dll-injector/gptk_dlss_quality.dll'),
            (ROOT / 'artifacts/dll-injector/dungeons_version.dll', 'artifacts/dll-injector/dungeons_version.dll'),
            (ROOT / 'artifacts/dll-injector/legends_d3d12.dll', 'artifacts/dll-injector/legends_d3d12.dll'),
            (ROOT / 'artifacts/dll-injector/directx11_d3d12.dll', 'artifacts/dll-injector/directx11_d3d12.dll'),
            (ROOT / 'artifacts/dll-injector/d3d11on12.dll', 'artifacts/dll-injector/d3d11on12.dll'),
            (ROOT / 'artifacts/dll-injector/Windows.Web.Http.dll', 'artifacts/dll-injector/Windows.Web.Http.dll'),
            (ROOT / 'artifacts/dll-injector/gameinput_forward.dll', 'artifacts/dll-injector/gameinput_forward.dll'),
            *((ROOT / 'artifacts/winrt-build' / (name + '.dll'), 'artifacts/winrt-build/' + name + '.dll')
              for name in ('twinapi.appcore', 'wintypes', 'windows.ui.core.textinput', 'windows.web', 'blockintosh.pickers'))):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, target)
    shutil.copytree(ROOT / 'artifacts/BlockintoshFilePicker.app', destination / 'artifacts/BlockintoshFilePicker.app', symlinks=True)
    # Minecraft for iOS (Blockintosh Native): PearRuntime at its pinned commit with Blockintosh's own modules, built for
    # Mac Catalyst here and shipped in the app (scripts/ios_native_poc.py), so players need no Xcode. Minecraft for iOS
    # is arm64, so Blockintosh Intel has none.
    if not intel:
        run([sys.executable, ROOT / 'scripts/ios_native_poc.py', 'build', '--output', destination / 'runtime/pearruntime'])
    # Windows 10 Edition (UWP) experiment: the DLLs scripts/uwp_cache.py installs, and the pinned Microsoft root
    # certificate Windows Update downloads are checked with (scripts/launcher_uwp.py)
    if not intel:
        shutil.copytree(ROOT / 'artifacts/uwp-build', destination / 'artifacts/uwp-build')
        (destination / 'assets/uwp').mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'assets/uwp/microsoft-root-2011.pem', destination / 'assets/uwp/microsoft-root-2011.pem')
    # Controller mappings for SDL in every Windows game's Wine session (scripts/launcher_controllers.py)
    (destination / 'assets/controllers').mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / 'assets/controllers/gamecontrollerdb.txt', destination / 'assets/controllers/gamecontrollerdb.txt')
    # Java Edition's WineMetalGL glue (scripts/build-winemetalgl-java.py); without it Java Edition uses Apple's OpenGL
    glue = ROOT / 'artifacts/winemetalgl-java'
    if not intel and (glue / 'winemetalgl-java.json').is_file():
        shutil.copytree(glue, destination / 'java/winemetalgl', symlinks=True)
    for project in ('xodus', 'WineGDK'):
        for name in ('LICENSE', 'COPYING.LIB', 'COPYING'):
            source = ROOT / 'upstream' / project / name
            if source.is_file():
                shutil.copy2(source, destination / 'licenses' / (project + '-' + name))

    source_engine = runtime_source / 'engines' / (INTEL_ENGINE if intel else ENGINE_VERSION)
    # Keep Wine's built-in Windows module paths below MAX_PATH even when macOS
    # launches the app from a deep App Translocation directory.
    engine = destination / 'runtime/wine'
    if DIAGNOSTIC:
        shutil.copytree(source_engine, engine, symlinks=True,
                        ignore=shutil.ignore_patterns('prefix', '.DS_Store'))
    source_graphics = runtime_source / 'downloads/gptk-4.0-3'
    graphics = destination / 'runtime/downloads/gptk-4.0-3'
    if DIAGNOSTIC:
        shutil.copytree(source_graphics, graphics, symlinks=True)
    fex = runtime_source / 'engines' / launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME
    if not intel:
        launcher_metalsharp.require_integration(fex)
    fex_runtime = None if intel else destination / 'runtime' / launcher_metalsharp.RUNTIME_NAME

    framework_source = Path(details['prefix']).resolve().parents[1]
    if framework_source.name != 'Python.framework':
        raise RuntimeError('Packaging requires a macOS Python.framework interpreter.')
    framework = destination / 'python/Python.framework'
    shutil.copytree(framework_source, framework, symlinks=True,
                    ignore=shutil.ignore_patterns('site-packages', '__pycache__', 'test', 'tests',
                                                 '_test*', '_tkinter*', 'idlelib', 'tkinter'))
    site = framework / 'Versions' / details['version'] / 'lib' / ('python' + details['version']) / 'site-packages'
    shutil.copytree(source_sites, site, symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__', 'pip', 'pip-*', 'setuptools', 'setuptools-*'))
    # Keep the CA store local; OpenSSL's compiled Homebrew path is machine-specific.
    certificates = Path(details['cert'] or '/etc/ssl/cert.pem')
    shutil.copy2(certificates, destination / 'python/cert.pem')
    if intel:
        # python.org's framework: its license, which covers the OpenSSL, SQLite and xz it bundles
        version = details['version']
        shutil.copy2(framework_source / 'Versions' / version / 'lib' / ('python' + version) / 'LICENSE.txt',
                     destination / 'licenses/python-org-LICENSE.txt')
    # Preserve available dependency notices from Homebrew's source installations.
    for source in (framework_source.parents[1], Path('/opt/homebrew/opt/openssl@3').resolve(),
                   Path('/opt/homebrew/opt/libffi').resolve(), Path('/opt/homebrew/opt/xz').resolve()):
        for path in source.glob('*'):
            if path.is_file() and any(word in path.name.upper() for word in ('LICENSE', 'COPYING', 'NOTICE')):
                shutil.copy2(path, destination / 'licenses' / (source.parent.name + '-' + path.name))
    mappings = [(source_engine.resolve(), engine), (source_graphics.resolve(), graphics),
                (framework_source.resolve(), framework)]
    release = json.loads((ROOT / 'release.json').read_text())
    if DIAGNOSTIC:
        release.update(build=release['build'] + '.3', diagnosticBuild=True, diagnosticID='freeze3')
        (destination / 'release.json').write_text(json.dumps(release, indent=2) + '\n')
    python_libraries = {} if intel else package_python_libraries(destination)
    relocate_libraries(destination, mappings, release['minimumMacOS'], release['minimumGameMacOS'], python_libraries)
    # Blockintosh Wine is relocatable and signed (Developer ID, with the provisioning profile FEX's entitlement
    # needs). Copy it whole, keep its signatures and the pinned patched-core digest, and leave its bundles out of
    # the ad-hoc re-signing below, which would drop that profile.
    if not intel:
        stage_fex_runtime(fex, fex_runtime)
    if not DIAGNOSTIC:
        stage_fex_runtime(source_engine, engine)
    validate_links(destination)
    nested_bundles = [path for path in destination.rglob('*')
                      if path.is_dir() and not path.is_symlink() and path.suffix in ('.app', '.framework')
                      and not (fex_runtime and path.is_relative_to(fex_runtime)) and not path.is_relative_to(engine)]
    for nested in sorted(nested_bundles, key=lambda path: len(path.parts), reverse=True):
        run(['/usr/bin/codesign', '--force', '--sign', '-', nested], capture_output=True)
    if intel:
        # Blockintosh Intel: no Xodus (unified sign-in, scripts/build-intel-app.py) and no game hosts (Game Mode is
        # Apple silicon's; the game runs on Wine's own loader). The receipt pins the runtime as install-metalsharp.py
        # installed it.
        shutil.copy2(source_engine / '.blockintosh-install.json', engine / '.blockintosh-install.json')
        launcher_metalsharp.require_integration(engine, 'intel')
        alias = destination / 'artifacts/runtime/engines' / INTEL_ENGINE
        alias.parent.mkdir(parents=True, exist_ok=True)
        alias.symlink_to(os.path.relpath(engine, alias.parent), target_is_directory=True)
        finish(destination, framework, details, release, {'engine': INTEL_ENGINE, 'architecture': 'x86_64',
                                                          'graphics': 'dxvk-3.1.1-and-vkd3d-proton'})
        return
    # relocate_libraries ad-hoc signed every Mach-O; restore Xodus's stable Keychain identity.
    from build_signing import sign_keychain_client
    sign_keychain_client(destination / 'upstream/xodus/target/release/xodus-cli')
    # Hosts pin the final ntdll digest and resolve it relative to their own executable.
    run([sys.executable, ROOT / 'scripts/build-game-host.py', '--engine-root', engine,
         '--output-root', destination / 'artifacts', '--relative-runtime'])
    from build_runtime import stage_signed_fex_hosts
    stage_signed_fex_hosts(ROOT / 'artifacts', destination / 'artifacts', fex_runtime,
                           launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME)
    # Windows 10 Edition on FEX: its host isn't in the Wine archive either (signed with Wine's profile here when this
    # Mac has a Developer ID identity, otherwise by sign_release_app.py).
    run([sys.executable, ROOT / 'scripts/build-game-host.py', '--engine-root', fex_runtime, '--architecture', 'arm64',
         '--uwp-only', '--output-root', destination / 'artifacts', '--relative-runtime'])
    # Minecraft Dungeons and Dungeons II hosts on both lanes, each once its icon can be compiled
    for root, architecture in ((engine, 'x86_64'), (fex_runtime, 'arm64')):
        run([sys.executable, ROOT / 'scripts/build-game-host.py', '--engine-root', root, '--architecture', architecture,
             '--dungeons', '--output-root', destination / 'artifacts', '--relative-runtime'])
    finish(destination, framework, details, release, {'engine': ENGINE_VERSION, 'graphics': 'gptk-4.0-3'})


def finish(destination, framework, details, release, manifest):
    """bundle.json, a check of the bundled Python, and the payload inventory."""
    (destination / 'bundle.json').write_text(json.dumps({**release, **manifest,
        'pythonVersion': details['version'], 'signingStatus': 'ad-hoc; Developer ID and notarization pending',
        'redistributionStatus': 'see THIRD_PARTY_NOTICES.md and docs/beta-release.md'}, indent=2) + '\n')
    interpreter = framework / 'Versions/Current/bin/python3'
    environment = dict(os.environ, PYTHONHOME=str(framework / 'Versions/Current'), PYTHONNOUSERSITE='1',
                       SSL_CERT_FILE=str(destination / 'python/cert.pem'), PYTHONDONTWRITEBYTECODE='1')
    environment.pop('PYTHONPATH', None)
    run([interpreter, '-B', '-c', 'import ssl,ctypes,sqlite3,decimal,lzma,cryptography,cffi,websocket,olefile; '
         'assert sqlite3.connect(":memory:").execute("select 1").fetchone() == (1,); '
         'assert decimal.Decimal("0.1") + decimal.Decimal("0.2") == decimal.Decimal("0.3"); '
         'print("Bundled Python dependencies verified")'], env=environment)
    # Record final payload hashes, including code signatures, for local auditing.
    inventory = {path.relative_to(destination).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in sorted(destination.rglob('*')) if path.is_file() and not path.is_symlink()}
    (destination / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
    print('Self-contained backend:', destination, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--runtime-source', type=Path, default=ROOT / 'artifacts/runtime')
    parser.add_argument('--python-source', type=Path, help='Default: artifacts/launcher-python/bin/python3, '
                        'or artifacts/launcher-python-x86_64/bin/python3 with --intel')
    parser.add_argument('--intel', action='store_true', help="Blockintosh Intel's backend (x86_64, Intel Macs)")
    args = parser.parse_args()
    python = args.python_source or ROOT / ('artifacts/launcher-python-x86_64/bin/python3' if args.intel
                                           else 'artifacts/launcher-python/bin/python3')
    package(args.destination, args.runtime_source, python, args.intel)
