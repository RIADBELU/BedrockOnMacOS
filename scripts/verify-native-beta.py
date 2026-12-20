#!/usr/bin/env python3
"""Verify a copied beta without developer PATH entries or existing player data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import importlib.util
import plistlib
import re
import zipfile
import launcher_metalsharp
from launcher_paths import ENGINE, ENGINE_VERSION

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('packaging', ROOT / 'scripts/package-native-backend.py')
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)


def dylib_dependencies(binary):
    # otool -L includes LC_ID_DYLIB as its first entry for each architecture.
    # That identity is not a dependency the loader needs to find on this Mac.
    identities = {line.strip() for line in run(['/usr/bin/otool', '-D', binary]).stdout.splitlines()
                  if line.strip().startswith(('/', '@')) and not line.rstrip().endswith(':')
                  and ' (compatibility version' not in line}
    loads = run(['/usr/bin/otool', '-L', binary]).stdout.splitlines()[1:]
    return [line.strip().split(' (compatibility version', 1)[0]
            for line in loads if ' (compatibility version' in line
            and line.strip().split(' (compatibility version', 1)[0] not in identities]


def pinned_vendor_sdk_rpath(binary, backend, value):
    """Apple's pinned shader converter retains an unused internal SDK path.

    Preserve its vendor signature and exact input digest. This exception is
    restricted to pinned converter binaries, an absent Apple SDK directory, and a
    library whose dependencies are all absolute system libraries/frameworks.
    """
    relative = 'lib/libmetalirconverter.dylib'
    lock = json.loads((Path(backend) / 'sources.lock.json').read_text())
    pinned = None
    for directory, key in ((launcher_metalsharp.RUNTIME_NAME, 'metalsharp_blockintosh'),
                           ('wine', 'metalsharp_blockintosh_x86_64')):
        runtime = Path(backend) / 'runtime' / directory
        record_path = runtime / '.blockintosh-runtime.json'
        if record_path.is_file() and hashlib.sha256(record_path.read_bytes()).hexdigest() == lock[key]['recordSHA256']:
            record = json.loads(record_path.read_text())
            for name, digest in {**record['graphicsSHA256'], **lock[key].get('vendorSDKLibraries', {})}.items():
                if Path(name).name == 'libmetalirconverter.dylib' and Path(binary).resolve() == (runtime / name).resolve():
                    pinned = digest
    # The signed app layout exposes lib through an internal relative link.
    # The payload walk visits the real Contents/lib path instead of that link.
    if pinned is None and Path(binary).resolve() != (Path(backend) / 'runtime' / launcher_metalsharp.RUNTIME_NAME / relative).resolve():
        return False
    sdk = r'/AppleInternal/(?:Library/BuildRoots/[^/]+|Toolchains)/Applications/Xcode\.app/Contents/Developer/Platforms/MacOSX\.platform/Developer/SDKs/MacOSX[0-9.]+\.Internal\.sdk/System/Library/PrivateFrameworks'
    compiler = r'/Library/Caches/com\.apple\.xbs/Binaries/D3DRendererMetal/install/TempContent/Objects/EmbeddedProjects/GPUCompiler/Applications/Xcode\.app/Contents/Developer/Toolchains/XcodeDefault\.xctoolchain/usr/metal/[0-9]+/local/lib(?:/metalfe)?'
    if not re.fullmatch(sdk, value) and not re.fullmatch(compiler, value):
        return False
    if Path(value).exists():
        return False
    expected = pinned or lock['metalsharp_blockintosh']['graphicsSHA256'][relative]
    if hashlib.sha256(Path(binary).read_bytes()).hexdigest() != expected:
        return False
    loads = run(['/usr/bin/otool', '-L', binary]).stdout.splitlines()[1:]
    dependencies = [line.strip().split(' (compatibility version', 1)[0]
                    for line in loads if ' (compatibility version' in line]
    dependencies = [path for path in dependencies if path != '@rpath/libmetalirconverter.dylib']
    return bool(dependencies) and all(path.startswith(('/usr/lib/', '/System/Library/')) for path in dependencies)


def pinned_unused_runtime_rpath(binary, backend, value):
    """Accept a redundant path only when a pinned core resolves every load locally.

    Some signed Wine builds retain their build machine's dependency directory
    after @loader_path. Preserve their signatures when that directory is absent
    and every non-system load already resolves inside this runtime before it.
    """
    binary, backend = Path(binary).resolve(), Path(backend)
    runtime = backend / 'runtime' / launcher_metalsharp.RUNTIME_NAME
    lock = json.loads((backend / 'sources.lock.json').read_text())['metalsharp_blockintosh']
    for name, key in (('ntdll.so', 'coreSHA256'), ('winemac.so', 'driverSHA256')):
        if binary == (runtime / 'lib/wine/aarch64-unix' / name).resolve():
            expected = lock[key]
            break
    else:
        return False
    if (not value.startswith('/') or Path(value).exists()
            or hashlib.sha256(binary.read_bytes()).hexdigest() != expected):
        return False
    lines = run(['/usr/bin/otool', '-l', binary]).stdout.splitlines()
    rpaths = [lines[index + 2].strip().removeprefix('path ').split(' (offset', 1)[0]
              for index, line in enumerate(lines) if line.strip() == 'cmd LC_RPATH']
    if value not in rpaths:
        return False
    earlier = rpaths[:rpaths.index(value)]
    if not earlier or any(not path.startswith('@loader_path/') for path in earlier):
        return False
    for dependency in dylib_dependencies(binary):
        if dependency.startswith(('/usr/lib/', '/System/Library/')):
            continue
        if not dependency.startswith('@rpath/'):
            return False
        candidates = [(binary.parent / path.removeprefix('@loader_path/') /
                       dependency.removeprefix('@rpath/')).resolve() for path in earlier]
        if not any(path.is_file() and path.is_relative_to(runtime.resolve()) for path in candidates):
            return False
    return True


def run(command, env=None, timeout=180):
    result = subprocess.run(list(map(str, command)), env=env, timeout=timeout,
                            capture_output=True, text=True)
    if result.returncode:
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        result.check_returncode()
    return result


def verify(app, game=None):
    with tempfile.TemporaryDirectory(prefix='blockintosh-beta-', dir='/private/tmp') as temporary:
        scratch = Path(temporary)
        # Match the deep paths produced by App Translocation. A short relocated
        # path missed Wine's optional-installer crash during the original beta QA.
        moved = scratch / 'AppTranslocation' / ('long-path-' + 'a' * 64) / 'd/Moved app with spaces.app'
        moved.parent.mkdir(parents=True)
        shutil.copytree(app, moved, symlinks=True)
        print('Verifying relocated app:', moved, flush=True)
        run(['/usr/bin/codesign', '--verify', '--deep', '--strict', moved])
        backend = moved / 'Contents/Resources/backend'
        minimum = plistlib.loads((moved / 'Contents/Info.plist').read_bytes())['LSMinimumSystemVersion']
        release = json.loads((backend / 'release.json').read_text())
        manifest = json.loads((backend / 'bundle.json').read_text())
        info = plistlib.loads((moved / 'Contents/Info.plist').read_bytes())
        assert manifest['engine'] == ENGINE_VERSION
        assert minimum == release['minimumMacOS']
        # 0.7.0+: one Microsoft sign-in for Store and Xbox, in the normal data folder,
        # with no old Xodus CLI left behind as a fallback credential owner.
        assert manifest.get('unifiedAuth') is True and manifest.get('unifiedAuthProtocol') == 1
        assert 'unifiedAuthTest' not in manifest
        assert info.get('BlockintoshUnifiedAuth') is True and info.get('NSBluetoothAlwaysUsageDescription')
        unified = backend / 'artifacts/unified-auth'
        for name in ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core'):
            if not os.access(unified / name, os.X_OK):
                raise RuntimeError('Unified sign-in binary missing: ' + name)
        run(['/usr/bin/codesign', '--verify', '--strict', unified / 'BlockintoshAuth'])
        if 'Identifier=dev.blockintosh.auth' not in run(['/usr/bin/codesign', '-dv', unified / 'BlockintoshAuth']).stderr:
            raise RuntimeError('The account vault lost its dev.blockintosh.auth signing identifier.')
        if (backend / 'upstream/xodus/target/release/xodus-cli').exists():
            raise RuntimeError('The old Xodus CLI is still bundled beside unified sign-in.')
        if not (backend / 'sources/blockintosh-core/blockintosh-source.json').is_file():
            raise RuntimeError('The Store engine corresponding source is missing.')
        python = backend / 'python/Python.framework/Versions/Current/bin/python3'
        env = dict(os.environ, PATH=str(python.parent) + ':/usr/bin:/bin:/usr/sbin:/sbin',
                   BOM_DATA_DIR=str(scratch / 'player-data'),
                   BOM_CREDENTIAL_HELPER=str(moved / 'Contents/MacOS/BedrockCredentials'),
                   PYTHONHOME=str(python.parent.parent), PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
                   SSL_CERT_FILE=str(backend / 'python/cert.pem'), WINEMSYNC='0')
        for key in ('PYTHONPATH', 'VIRTUAL_ENV', 'BOM_ROOT', 'WINEDLLPATH', 'DYLD_LIBRARY_PATH'):
            env.pop(key, None)
        inventory = json.loads((backend / 'payload-sha256.json').read_text())
        for name, expected in inventory.items():
            if hashlib.sha256((backend / name).read_bytes()).hexdigest() != expected:
                raise RuntimeError('Bundled payload hash mismatch: ' + name)
        for path in (moved / 'Contents').rglob('*'):
            if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(backend)):
                if not path.exists() or not path.resolve().is_relative_to(moved / 'Contents'):
                    raise RuntimeError('External or broken bundle link: ' + str(path))
            if packaging.is_macho(path):
                for dependency in dylib_dependencies(path):
                    # /System/iOSSupport: macOS's own Mac Catalyst frameworks, which PearRuntime (the iOS edition) links
                    if dependency.startswith('/') and not dependency.startswith(('/usr/lib/', '/System/Library/', '/System/iOSSupport/')):
                        raise RuntimeError('External native dependency: ' + str(path) + ': ' + dependency)
                commands = run(['/usr/bin/otool', '-l', path]).stdout.splitlines()
                required_minimum = packaging.minimum_os_for(path, backend, minimum, release['minimumGameMacOS'])
                # Wine 2.0's base runtime and GPTK 3 target macOS 15. Only
                # the separately selected GPTK 4 renderer has the newer gate.
                if (backend / 'runtime/wine/.blockintosh-runtime.json').is_file() and path.is_relative_to(backend / 'runtime'):
                    if 'd3dmetal-gptk4-beta4' in path.parts:
                        required_minimum = release['minimumGameMacOS']
                    elif 'd3dmetal-gptk3' in path.parts:
                        required_minimum = release['minimumGameMacOSByBackend']['d3dmetal-gptk3']
                    else:
                        required_minimum = minimum
                for required in re.findall(r'^\s*minos (\d+(?:\.\d+)*)', '\n'.join(commands), re.M):
                    if tuple(map(int, required.split('.'))) > tuple(map(int, required_minimum.split('.'))):
                        raise RuntimeError('App minimum macOS is lower than a bundled dependency: ' + str(path))
                for index, line in enumerate(commands):
                    if line.strip() == 'cmd LC_RPATH':
                        value = commands[index + 2].strip().removeprefix('path ').split(' (offset', 1)[0]
                        if value.startswith('/') and not value.startswith(('/usr/lib/', '/System/Library/')):
                            if not (pinned_vendor_sdk_rpath(path, backend, value)
                                    or pinned_unused_runtime_rpath(path, backend, value)):
                                raise RuntimeError('External native library search path: ' + str(path) + ': ' + value)
        print('Signature, payload hashes and internal links verified', flush=True)
        probe = '''import json,sys,ssl,ctypes,sqlite3,decimal,lzma,cryptography,cffi,websocket,olefile
assert sqlite3.connect(":memory:").execute("select 1").fetchone() == (1,)
assert decimal.Decimal("0.1") + decimal.Decimal("0.2") == decimal.Decimal("0.3")
sys.path.insert(0, sys.argv[1])
import launcher_paths as paths, launcher_graphics as graphics, launcher_service as service, launcher_discord as discord
import launcher_game_host as game_host
import launcher_dll_injection as injection
import launcher_metalsharp as metalsharp
from build_runtime import verify_signed_fex_hosts
import launcher_requirements as requirements
from threading_runtime import verify_delegate
assert paths.PACKAGED
assert injection.HELPER.is_file(), 'The bundled DLL-injection helper is missing'
assert (injection.HELPER.parent / 'gptk_dlss_quality.dll').is_file(), 'The bundled GPTK DLSS quality DLL is missing'
assert (injection.HELPER.parent / 'dungeons_version.dll').is_file(), 'The bundled Minecraft Dungeons compatibility DLL is missing'
assert graphics.runtime_plan('d3dmetal')['available']
assert not service.installed_games()
assert discord.activity({'enabled': True, 'showLauncher': True, 'launcherStartedAt': 100})['details'] == 'In the launcher'
assert paths.default_prefix(paths.ENGINE).is_relative_to(paths.DATA)
verify_delegate()
for format in (lzma.FORMAT_XZ, lzma.FORMAT_ALONE):
    payload = b'Blockintosh compression dependency round trip' * 100
    assert lzma.decompress(lzma.compress(payload, format=format)) == payload
original_version = requirements.platform.mac_ver
try:
    requirements.platform.mac_ver = lambda: ('14.7.8', (), '')
    try:
        requirements.require_game_macos()
    except RuntimeError as error:
        assert 'requires macOS' in str(error)
    else:
        raise AssertionError('Old macOS gameplay was not blocked')
finally:
    requirements.platform.mac_ver = original_version
# Use the same Python preflight as Play, in addition to the native --verify probe.
for bundle in (game_host.BUNDLE, game_host.PREVIEW_BUNDLE, game_host.UWP_BUNDLE):
    game_host.executable(paths.engine_root(paths.ENGINE) / 'bin/wine', bundle)
metalsharp.require_integration(paths.engine_root(paths.ENGINE), 'x86_64')
metalsharp.require_integration(paths.engine_root('metalsharp-fex'), 'arm64')
for bundle in (game_host.FEX_BUNDLE, game_host.FEX_PREVIEW_BUNDLE):
    game_host.executable(paths.engine_root('metalsharp-fex') / 'bin/wine', bundle)
print(json.dumps({'python':sys.executable,'runtime':str(paths.RUNTIME_ROOT),'data':str(paths.DATA),'tlsRoots':ssl.create_default_context().cert_store_stats()}))
'''
        print(run([python, '-B', '-c', probe, backend / 'scripts'], env=env).stdout, end='', flush=True)
        worker = subprocess.run([str(python), '-B', str(backend / 'scripts/launcher_service.py'), 'discord-presence'],
                                input='{"enabled":false}\n', env=env, capture_output=True, text=True, timeout=10, check=True)
        assert any(json.loads(line).get('status') == 'Discord presence off' for line in worker.stdout.splitlines())
        print('Bundled Discord worker startup and EOF shutdown verified without publishing activity', flush=True)
        result = run([python, '-B', backend / 'scripts/launcher_service.py', 'content-status'], env=env)
        content = json.loads(result.stdout)
        assert not content['worlds'] and not content['packs']
        wine = backend / 'runtime/wine/bin/wine'
        print(run([wine, '--version'], env=env).stdout, end='', flush=True)
        probe = scratch / 'runtime-load-probe'
        run(['/usr/bin/xcrun', 'clang', '-arch', 'x86_64', ROOT / 'tests/runtime_load_probe.c', '-o', probe])
        renderer = backend / 'runtime/wine/share/metalsharp/runtime/d3dmetal-gptk4-beta4/external/D3DMetal.framework/Versions/A/D3DMetal'
        print(run([probe, renderer], env=env).stdout, end='', flush=True)
        for host in ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app', 'MinecraftUWPGameHost.app'):
            print(run([backend / 'artifacts' / host / 'Contents/MacOS/MinecraftGameHost', '--verify'], env=env).stdout, end='', flush=True)
        # --verify only loads Wine: also run each host on a Windows program and check Wine keeps it as the process
        # (Blockintosh Wine 9.0's Rosetta AVX re-exec made the game run as "wine" while --verify passed)
        import game_host_identity
        for host in ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app', 'MinecraftUWPGameHost.app'):
            game_host_identity.check(backend / 'artifacts' / host / 'Contents/MacOS/MinecraftGameHost', wine,
                                     prefix=scratch / 'host-identity-prefix', env=env)
            print('Game host identity verified: ' + host, flush=True)
        # Exercise saved pacing through native bootstrap as well as x64 Wine.
        # Direct Wine probes alone missed the ARM Xodus/Python dyld failure.
        handoff_probe = '''import json,os,subprocess,sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import launcher_video as video
from launcher_file_picker import native_file_picker
prefix = Path(sys.argv[2])
backend = Path(sys.argv[1]).parent
options = prefix / 'drive_c/users/crossover/AppData/Roaming/Minecraft Bedrock/Users/Shared/games/com.mojang/minecraftpe/options.txt'
options.parent.mkdir(parents=True)
options.write_text('gfx_vsync:1\\ngfx_max_framerate:60\\n')
env = dict(os.environ, **{video.ENVIRONMENT: json.dumps({'release': {'vsync': True, 'fps': 0}})})
video.prepare(prefix, 'release', 'd3dmetal', env)
capabilities = subprocess.run([str(backend / 'artifacts/unified-auth/blockintosh-core'), 'capabilities'], env=env, capture_output=True, text=True, check=True, timeout=30)
assert json.loads(capabilities.stdout)['credentialTransport'] == 'private-snapshot-v1'
subprocess.run([sys.executable, '-B', '-c', 'pass'], env=env, check=True, timeout=30)
assert str(video.HELPER) not in env.get('DYLD_INSERT_LIBRARIES', '')
with native_file_picker(env) as picker_env:
    child = video.wine_environment(picker_env)
    assert str(video.HELPER) in child['DYLD_INSERT_LIBRARIES']
    subprocess.run([str(backend / 'artifacts/MinecraftGameHost.app/Contents/MacOS/MinecraftGameHost'), '--verify'], env=child, check=True, timeout=30)
    assert str(video.HELPER) not in picker_env.get('DYLD_INSERT_LIBRARIES', '')
print('Saved-pacing ARM unified sign-in engine/Python bootstrap, clean native picker and x64 host loading verified')
'''
        print(run([python, '-B', '-c', handoff_probe, backend / 'scripts', scratch / 'handoff-prefix'],
                  env=env).stdout, end='', flush=True)
        # The launcher exports BOM_UNIFIED_AUTH=1; a production app must still use the normal data folder.
        folder_env = {k: v for k, v in env.items() if k != 'BOM_DATA_DIR'}
        folder_env['BOM_UNIFIED_AUTH'] = '1'
        data = run([python, '-B', '-c', 'import sys;sys.path.insert(0,sys.argv[1]);import launcher_paths as p;print(p.DATA.name)',
                    backend / 'scripts'], env=folder_env).stdout.strip()
        if data != 'BedrockOnMacOS':
            raise RuntimeError('Unified sign-in moved player data to ' + data)
        print('Unified sign-in engine, vault signature and normal data folder verified', flush=True)
        if game:
            installed = json.loads(run([backend / 'artifacts/unified-auth/blockintosh-core',
                                        'verify-install', Path(game).resolve()], env=env, timeout=60).stdout)
            assert installed['checkedFiles'] > 0 and installed['incompleteFiles'] == []
            incomplete = scratch / 'incomplete-game'
            incomplete.mkdir()
            shutil.copy2(Path(game) / '.xodus-streaming.msixvc', incomplete / '.xodus-streaming.msixvc')
            rejected = subprocess.run([str(backend / 'artifacts/unified-auth/blockintosh-core'),
                                       'verify-install', str(incomplete)], env=env,
                                      capture_output=True, text=True, timeout=60)
            assert rejected.returncode != 0
            assert json.loads(rejected.stdout)['incompleteFiles']
            print('Bundled offline install verification accepts complete assets and rejects missing assets', flush=True)
            try:
                result = run([python, '-B', backend / 'scripts/launcher_service.py', 'setup',
                              '--game-dir', Path(game).resolve()], env=env, timeout=300)
                print(result.stdout, end='', flush=True)
                print('Fresh Default profile setup with bundled Wine and licensed GameInput passed', flush=True)
                prefix = scratch / 'player-data/default/prefixes' / ENGINE
                redist = prefix / 'drive_c/Program Files/Microsoft GameInput/x64/GameInputRedist.dll'
                previous = redist.stat()
                result = run([python, '-B', backend / 'scripts/launcher_service.py', 'setup',
                              '--game-dir', Path(game).resolve()], env=env, timeout=300)
                current = redist.stat()
                if (current.st_ino, current.st_mtime_ns) != (previous.st_ino, previous.st_mtime_ns):
                    raise RuntimeError('Repeated setup unexpectedly replaced GameInput.')
                print('Repeated setup reused the completed prefix and GameInput installation', flush=True)
                paths_probe = scratch / 'profile-paths-probe.exe'
                run(['x86_64-w64-mingw32-gcc', ROOT / 'tests/profile_paths_probe.c', '-o', paths_probe, '-lshell32'])
                paths_log = scratch / 'profile-paths.log'
                run([wine, paths_probe, r'C:\users\crossover', 'Z:' + str(paths_log).replace('/', '\\')],
                    env=dict(env, WINEPREFIX=str(prefix), WINEDEBUG='-all'), timeout=60)
                if 'RESULT failures=0' not in paths_log.read_text():
                    raise RuntimeError('Windows profile paths or write access differ: ' + paths_log.read_text())
                print('Windows USERPROFILE, Known Folders and temp write access verified after Wine restart', flush=True)
                # Exercise the relocated renderer and native loader, beyond hash-only checks.
                compiler = shutil.which('x86_64-w64-mingw32-gcc')
                if not compiler:
                    raise RuntimeError('Install the diagnostic MinGW compiler to verify the runtime ABI.')
                graphics_probe = scratch / 'graphics-probe.exe'
                gdk_probe = scratch / 'gdk-probe.exe'
                run([compiler, ROOT / 'tests/graphics_probe.c', '-o', graphics_probe, '-luuid'])
                run([compiler, ROOT / 'tests/gdk_load_probe.c', '-o', gdk_probe])
                gptk = backend / 'runtime/wine/share/metalsharp/runtime/d3dmetal-gptk4-beta4'
                probe_env = dict(env, WINEPREFIX=str(prefix), WINEDEBUG='-all',
                    CX_ACTIVE_GRAPHICS_BACKEND='d3dmetal',
                    WINE_GPTK_LIBD3DSHARED_PATH=str(gptk / 'external/libd3dshared.dylib'),
                    WINEDLLPATH_PREPEND=str(gptk / 'wine'), WINEDLLPATH=str(gptk / 'wine'),
                    WINEDLLOVERRIDES='winemenubuilder.exe=d;mscoree,mshtml=d;d3d11,d3d12,d3d12core,dxgi=b;xgameruntime=n,b',
                    GST_PLUGIN_SYSTEM_PATH_1_0=str(wine.parent.parent / 'lib/gstreamer-1.0'),
                    GST_PLUGIN_SCANNER=str(wine.parent.parent / 'libexec/gstreamer-1.0/gst-plugin-scanner'))
                for api in ('d3d11', 'd3d12'):
                    log = scratch / (api + '.log')
                    run([wine, graphics_probe, api, 'Z:' + str(log).replace('/', '\\')], env=probe_env, timeout=90)
                    report = log.read_text()
                    if 'RESULT device-created' not in report or (api == 'd3d12' and 'BEDROCK_D3D12_12_1 supported' not in report):
                        raise RuntimeError('Relocated renderer device probe failed: ' + report)
                    print('Relocated ' + api.upper() + ' device and feature-level probe passed', flush=True)
                for name in ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app'):
                    host = backend / 'artifacts' / name / 'Contents/MacOS/MinecraftGameHost'
                    log = scratch / (name + '.log')
                    run([host, gdk_probe, 'xgameruntime.dll', 'Z:' + str(log).replace('/', '\\')], env=probe_env, timeout=90)
                    if 'version range verified' not in log.read_text():
                        raise RuntimeError('Native game host failed the GDK ABI probe.')
                    print('Relocated ' + name + ' GDK ABI and Wine loader probe passed', flush=True)
                payload = prefix / 'drive_c/Program Files/Microsoft GameInput'
                targets = list(payload.rglob('*')) + [prefix / 'drive_c/windows/system32' / name
                    for name in ('GameInput.dll', 'GameInputRedist.dll', 'xgameruntime.dll')]
                expected = {path: hashlib.sha256(path.read_bytes()).hexdigest()
                            for path in targets if path.is_file()}
                world = prefix / 'drive_c/users/crossover/AppData/Roaming/Minecraft Bedrock/Users/Shared/games/com.mojang/minecraftWorlds/RuntimeRepairFixture'
                world.mkdir(parents=True)
                fixture = b'isolated runtime repair world fixture'
                (world / 'level.dat').write_bytes(fixture)
                (world / 'levelname.txt').write_text('Runtime repair fixture')
                for relative in ('x64/GameInputRedist.dll', 'x64/GameInputRedistService.exe'):
                    (payload / relative).write_bytes(b'damaged runtime fixture')
                (payload / 'x86/GameInputRedist.dll').unlink()
                for name in ('GameInput.dll', 'GameInputRedist.dll', 'xgameruntime.dll'):
                    (prefix / 'drive_c/windows/system32' / name).write_bytes(b'damaged import fixture')
                result = run([python, '-B', backend / 'scripts/launcher_service.py', 'repair',
                              '--game-dir', Path(game).resolve()], env=env, timeout=300)
                print(result.stdout, end='', flush=True)
                if any(not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest
                       for path, digest in expected.items()):
                    raise RuntimeError('Repair did not restore every damaged GameInput/GDK file.')
                if (world / 'level.dat').read_bytes() != fixture:
                    raise RuntimeError('Repair changed the fixture world.')
                backups = list((scratch / 'player-data/backups/default').glob('*.bomprofile'))
                if len(backups) != 1:
                    raise RuntimeError('Repair did not create exactly one Minecraft-data backup.')
                with zipfile.ZipFile(backups[0]) as archive:
                    world_files = [name for name in archive.namelist() if name.endswith('/RuntimeRepairFixture/level.dat')]
                    if archive.testzip() or len(world_files) != 1 or archive.read(world_files[0]) != fixture:
                        raise RuntimeError('Repair backup did not preserve the fixture world.')
                print('Real GameInput/GDK repair, world preservation and repair backup verified', flush=True)
                # Verify both registry views through the Windows API, not just disk text.
                for view in ('32', '64'):
                    result = run([wine, 'reg', 'query', r'HKLM\Software\Microsoft\GameInput',
                                  '/v', 'RedistDir', '/reg:' + view], env=probe_env)
                    if r'C:\Program Files\Microsoft GameInput\x64' not in result.stdout:
                        raise RuntimeError('Native GameInput registration is missing in registry view ' + view)
                print('Native GameInput loader registration verified in 32-bit and 64-bit views', flush=True)
                display_probe = scratch / 'display-probe.exe'
                run([compiler, ROOT / 'tests/display_resolution_probe.c', '-o', display_probe])
                resize_probe = scratch / 'resize-probe.exe'
                run([compiler, ROOT / 'tests/window_resize_probe.c', '-o', resize_probe,
                     '-ld3d11', '-ldxgi', '-luuid'])
                dimensions = []
                for high_dpi in ('off', 'on', 'off'):
                    run([python, '-B', backend / 'scripts/launcher_service.py', 'display-setting', '--hidpi', high_dpi], env=env)
                    run([python, '-B', backend / 'scripts/launcher_service.py', 'setup', '--game-dir', Path(game).resolve()], env=env, timeout=300)
                    log = scratch / ('display-' + high_dpi + '.log')
                    run([wine, display_probe, 'Z:' + str(log).replace('/', '\\')], env=probe_env)
                    dimensions.append(tuple(map(int, log.read_text().split())))
                    if len(dimensions) < 3:
                        resize_log = scratch / ('resize-' + high_dpi + '.log')
                        result = run([wine, resize_probe, 'Z:' + str(resize_log).replace('/', '\\'),
                                      '12', 'metal', 'auto'],
                                     env=dict(probe_env, WINEDEBUG='-all,+macdrv',
                                                  DYLD_INSERT_LIBRARIES=str(backend / 'artifacts/libBlockintoshMetal.dylib'),
                                                  BOM_METAL_OPAQUE='1', BOM_METAL_SURFACE_TRACE='1',
                                                  BOM_METAL_GEOMETRY_TRACE='1'), timeout=90)
                        if 'BOM_METAL_SURFACE opaque=1 transaction=0' not in result.stdout + result.stderr:
                            raise RuntimeError('D3DMetal surface did not use opaque asynchronous presentation.')
                        if not re.search(r'BOM_METAL_WINDOW nativeFullscreen=[01] coversScreen=[01] windowOpaque=1 layerOpaque=1',
                                         result.stdout + result.stderr):
                            raise RuntimeError('Native Metal window-state diagnostics did not report an opaque window and layer.')
                        buffers = re.findall(r'BACKBUFFER size=(\d+),(\d+)', resize_log.read_text())
                        frames = re.findall(r'BOM_METAL_VIEW size=(\d+),(\d+)',
                                            result.stdout + result.stderr)
                        if len(set(buffers)) != 4 or any(pair not in frames for pair in buffers):
                            raise RuntimeError('D3DMetal native view did not follow backbuffer resizing: ' + str(buffers))
                        print('Relocated D3DMetal backbuffer and native view resizing verified, HiDPI ' + high_dpi,
                              flush=True)
                if dimensions[0] != dimensions[2] or any(v <= 0 for pair in dimensions for v in pair):
                    raise RuntimeError('HiDPI toggle did not restore the original display dimensions: ' + str(dimensions))
                if any(high != low * 2 for low, high in zip(dimensions[0], dimensions[1])):
                    raise RuntimeError('HiDPI did not expose twice the display dimensions: ' + str(dimensions))
                print('HiDPI off/on/off display dimensions verified: ' + str(dimensions), flush=True)
            finally:
                prefix = scratch / 'player-data/default/prefixes' / ENGINE
                server_env = dict(env, WINEPREFIX=str(prefix), WINEDEBUG='-all')
                server = wine.parent / 'wineserver'
                for flag in ('-k', '-w'):
                    subprocess.run([str(server), flag], env=server_env, timeout=30, capture_output=True)
        print('Relocated beta checks passed. No sign-in or game launch was performed.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    parser.add_argument('--setup-game', type=Path, help='Also prepare an isolated prefix using an existing licensed game’s GameInput installer')
    args = parser.parse_args()
    verify(args.app, args.setup_game)
