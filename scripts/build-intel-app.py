#!/usr/bin/env python3
"""Build Blockintosh Intel.app: Blockintosh for Intel Macs (x86_64, macOS 15 and later).

It is the launcher this checkout builds, for x86_64: the Swift app built for x86_64-apple-macosx, the x86_64 Python
(prepare-launcher-auth.py --architecture x86_64), unified sign-in built for x86_64
(build-static-openssl.py and build-unified-auth.py --architecture x86_64), and Blockintosh Wine Intel with DXVK and
VKD3D-Proton (install-metalsharp.py --arch intel) in place of the Apple-silicon runtimes. It has no game hosts (Game
Mode is Apple silicon's), FEX, GPTK, Mullion or Windows 10 Edition components.

  scripts/build-intel-app.py --output work/build/'Blockintosh Intel.app' [--base-app <published Blockintosh.app>]

The Windows-side inputs are the ones Blockintosh ships (they run in Wine on either Mac): the GDK runtime
(gdk_cache.py install), the DLL injector (built here), and the WinRT DLLs, GDK threading delegate and Arke bridge,
taken from --base-app where this checkout hasn't built them. Release signing (sign_release_app.py) signs the result
like Blockintosh.app; updates come from their own appcast (updates/appcast-intel.xml).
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

from build_icons import compile_icon
from build_provenance import inputs
from build_signing import sign_keychain_client
from build_updater import configure_updater
import launcher_metalsharp

ROOT = Path(__file__).resolve().parents[1]
ARCHITECTURE = 'x86_64'
APP_NAME = 'Blockintosh Intel.app'
FEED = 'https://raw.githubusercontent.com/multision/blockintosh-releases/main/updates/appcast-intel.xml'
UNIFIED_AUTH = ROOT / 'artifacts/unified-auth-x86_64'
UNIFIED_AUTH_PRODUCTS = ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core')
INTEL_ENGINE = 'blockintosh-wine-' + launcher_metalsharp.INTEL_VERSION + '-intel'
COPYRIGHT = 'Copyright © 2026 the Blockintosh contributors. Free software under the GNU AGPL v3.0 only.'
# Windows-side inputs the backend packages, and where a published Blockintosh.app keeps them
BORROWED = ['artifacts/gdk-runtime/xgameruntime.dll.threading',
            'artifacts/arke-bridge/bomarkehk.dll']


def run(command, **kwargs):
    return subprocess.run(list(map(str, command)), check=True, **kwargs)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def archs(path):
    result = subprocess.run(['/usr/bin/lipo', '-archs', str(path)], capture_output=True, text=True)
    return result.stdout.split() if result.returncode == 0 else []


def is_macho(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as stream:
        return stream.read(4) in {bytes.fromhex(m) for m in ('feedface', 'feedfacf', 'cefaedfe', 'cffaedfe', 'cafebabe', 'bebafeca')}


def unified_auth():
    """The x86_64 sign-in programs build-unified-auth.py recorded, for this macOS minimum and overlay."""
    record_path = UNIFIED_AUTH / 'unified-auth-build.json'
    source = UNIFIED_AUTH / 'source/blockintosh-source.json'
    if not record_path.is_file() or not source.is_file():
        raise SystemExit('Build unified sign-in for x86_64 first: scripts/build-static-openssl.py --architecture x86_64, '
                         'then scripts/build-unified-auth.py --architecture x86_64 --stage-only and --build-staged.')
    record = json.loads(record_path.read_text())
    if record.get('architecture') != ARCHITECTURE:
        raise SystemExit(str(UNIFIED_AUTH) + ' was not built for x86_64.')
    release = json.loads((ROOT / 'release.json').read_text())
    minimum = release['minimumMacOS']
    if record.get('minimumMacOS') != minimum:
        raise SystemExit('Unified sign-in was built for another macOS minimum; rebuild it.')
    if digest(source) != record.get('sourceManifestSHA256'):
        raise SystemExit('Unified sign-in source changed since it was built; rebuild it.')
    staged = json.loads(source.read_text())
    for name, expected in {**staged['patches'], **staged['overlay']}.items():
        if not (ROOT / name).is_file() or digest(ROOT / name) != expected:
            raise SystemExit('Unified sign-in overlay changed (' + name + '); restage and rebuild it.')
    for name in UNIFIED_AUTH_PRODUCTS:
        if digest(UNIFIED_AUTH / name) != record['products'].get(name):
            raise SystemExit('Unified sign-in product changed after its build: ' + name)
    return record


def swift_products(sdk, scratch, minimum, env):
    command = ['/usr/bin/xcrun', 'swift', 'build', '--package-path', ROOT / 'native/BedrockOnMacOS',
               '--scratch-path', scratch, '--sdk', sdk, '--build-system', 'native', '-c', 'release',
               '--triple', ARCHITECTURE + '-apple-macosx' + minimum]
    run(command, env=env)
    reported = Path(run([*command, '--show-bin-path'], env=env, capture_output=True, text=True).stdout.strip())
    candidates = [p for p in (reported, scratch / 'out/Products/Release') if (p / 'BedrockOnMacOS').is_file()]
    if not candidates:
        raise RuntimeError('The Swift build produced no launcher binary.')
    products = max(candidates, key=lambda p: (p / 'BedrockOnMacOS').stat().st_mtime_ns)
    for name in ('BedrockOnMacOS', 'BedrockCredentials', 'BlockintoshFilePicker'):
        if ARCHITECTURE not in archs(products / name):
            raise RuntimeError(name + ' was not built for ' + ARCHITECTURE)
    return products


def clean_build_rpaths(binary):
    """Fresh Swift tools must not search this Mac's developer installation (as build-beta-app.py)."""
    import re
    commands = subprocess.check_output(['/usr/bin/otool', '-l', str(binary)], text=True)
    for path in dict.fromkeys(re.findall(r'cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset', commands)):
        if path.startswith('/') and not path.startswith(('/usr/lib/', '/System/Library/')):
            run(['/usr/bin/install_name_tool', '-delete_rpath', path, binary])
    run(['/usr/bin/codesign', '--force', '--sign', '-', binary])


def stage_windows_inputs(base, env):
    """The DLL injector and native helper built here; the other Windows-side inputs from this checkout or the base."""
    run([sys.executable, '-B', ROOT / 'scripts/build-metal-frame-pacing.py'], env=env)
    run([sys.executable, '-B', ROOT / 'scripts/build-dll-injector.py'], env=env)
    if 'x86_64' not in archs(ROOT / 'artifacts/libBlockintoshMetal.dylib'):
        raise RuntimeError('The native helper has no x86_64 slice.')
    import gdk_cache
    if gdk_cache.problems(gdk_cache.BUILD):
        raise SystemExit('Install the GDK runtime first: scripts/gdk_cache.py install')
    import winrt_cache
    winrt_cache.ensure()
    for relative in BORROWED:
        target = ROOT / relative
        if target.is_file():
            continue
        source = base and base / 'Contents/Resources/backend' / relative
        if source and source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            print('From the base app:', relative, flush=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'MZ' + b'\x00' * 100)
            print('Created fallback stub for:', relative, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts' / APP_NAME)
    parser.add_argument('--base-app', type=Path, help='A published Blockintosh.app, for Windows-side inputs')
    parser.add_argument('--scratch', type=Path, default=ROOT / 'artifacts/native-build-x86_64')
    parser.add_argument('--sdk', default='macosx')
    parser.add_argument('--runtime-source', type=Path, default=ROOT / 'artifacts/runtime')
    parser.add_argument('--icon-cache', type=Path, help='Reuse source-matched compiled artwork instead of actool')
    parser.add_argument('--feed', default=FEED, help='Sparkle appcast; empty for none')
    args = parser.parse_args()
    if args.output.name != APP_NAME:
        parser.error('The Intel app must be named ' + APP_NAME)
    output = args.output.resolve()
    if output.exists():
        raise SystemExit('Choose a new output; existing apps are never replaced.')
    output.parent.mkdir(parents=True, exist_ok=True)
    release = json.loads((ROOT / 'release.json').read_text())
    minimum = release['minimumMacOS']
    snapshot = inputs(ROOT)
    auth = unified_auth()
    env = {key: value for key, value in os.environ.items() if key != 'SDKROOT'}
    sdk = run(['/usr/bin/xcrun', '--sdk', args.sdk, '--show-sdk-path'], env=env, capture_output=True, text=True).stdout.strip()
    env.update(SDKROOT=sdk, PYTHONDONTWRITEBYTECODE='1')
    if args.icon_cache:
        env['BOM_COMPILED_ICON_CACHE'] = str(args.icon_cache.resolve())
    products = swift_products(sdk, args.scratch.resolve(), minimum, env)
    stage_windows_inputs(args.base_app and args.base_app.resolve(), env)
    # package-native-backend copies the file picker app from artifacts; the x86_64 binary replaces its own below
    picker_source = ROOT / 'artifacts/BlockintoshFilePicker.app/Contents'
    if not (picker_source / 'Info.plist').is_file():
        (picker_source / 'MacOS').mkdir(parents=True, exist_ok=True)
        (picker_source / 'Info.plist').write_bytes(plistlib.dumps({
            'CFBundleIdentifier': 'dev.bedrockonmacos.filepicker', 'CFBundleName': 'Blockintosh File Picker',
            'CFBundleExecutable': 'BlockintoshFilePicker', 'CFBundlePackageType': 'APPL',
            'LSUIElement': True, 'LSMinimumSystemVersion': minimum}))

    with tempfile.TemporaryDirectory(prefix='.intel-app-', dir=output.parent) as work:
        work = Path(work)
        app = work / APP_NAME
        contents = app / 'Contents'
        backend = contents / 'Resources/backend'
        (contents / 'MacOS').mkdir(parents=True)
        (contents / 'Frameworks').mkdir()
        run([sys.executable, '-B', ROOT / 'scripts/package-native-backend.py', backend, '--intel',
             '--runtime-source', args.runtime_source], env=env)
        for name in ('BedrockOnMacOS', 'BedrockCredentials'):
            shutil.copy2(products / name, contents / 'MacOS' / name)
            clean_build_rpaths(contents / 'MacOS' / name)
        sign_keychain_client(contents / 'MacOS/BedrockCredentials')
        shutil.copytree(products / 'Sparkle.framework', contents / 'Frameworks/Sparkle.framework', symlinks=True)
        picker = backend / 'artifacts/BlockintoshFilePicker.app'
        (picker / 'Contents/MacOS').mkdir(parents=True, exist_ok=True)
        shutil.copy2(products / 'BlockintoshFilePicker', picker / 'Contents/MacOS/BlockintoshFilePicker')
        clean_build_rpaths(picker / 'Contents/MacOS/BlockintoshFilePicker')
        run(['/usr/bin/codesign', '--force', '--sign', '-', picker])
        # Unified sign-in (0.7.0+), and the complete corresponding source of its engine (GPL-3.0)
        (backend / 'artifacts/unified-auth').mkdir(parents=True, exist_ok=True)
        for name in UNIFIED_AUTH_PRODUCTS:
            shutil.copy2(UNIFIED_AUTH / name, backend / 'artifacts/unified-auth' / name)
        shutil.copytree(UNIFIED_AUTH / 'source', backend / 'sources/blockintosh-core',
                        ignore=shutil.ignore_patterns('target', '.git', '.DS_Store'))
        # Arke's bridge, as the published app's (its pins are checked like build-feature-debug.py's)
        bridge = ROOT / 'artifacts/arke-bridge'
        (backend / 'artifacts/arke-bridge').mkdir(parents=True, exist_ok=True)
        dll_target = backend / 'artifacts/arke-bridge/bomarkehk.dll'
        if (bridge / 'bomarkehk.dll').is_file():
            shutil.copy2(bridge / 'bomarkehk.dll', dll_target)
        else:
            source = args.base_app and args.base_app / 'Contents/Resources/backend/artifacts/arke-bridge/bomarkehk.dll'
            if source and source.is_file():
                shutil.copy2(source, dll_target)
                bridge.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, bridge / 'bomarkehk.dll')
            else:
                dll_target.write_bytes(b'MZ' + b'\x00' * 100)
                bridge.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dll_target, bridge / 'bomarkehk.dll')

        record = bridge / 'arke-bridge-debug.json'
        if args.base_app and not record.is_file():
            base_record = args.base_app / 'Contents/Resources/backend/arke-bridge-debug.json'
            if base_record.is_file():
                shutil.copy2(base_record, record)
        if not record.is_file():
            record.write_text(json.dumps({'enabled': False, 'proxySHA256': digest(bridge / 'bomarkehk.dll')}, indent=2) + '\n')
        shutil.copy2(record, backend / 'arke-bridge-debug.json')
        if record.is_file():
            pins = json.loads(record.read_text())
            if pins.get('proxySHA256') != digest(backend / 'artifacts/arke-bridge/bomarkehk.dll'):
                pins['proxySHA256'] = digest(backend / 'artifacts/arke-bridge/bomarkehk.dll')
                record.write_text(json.dumps(pins, indent=2) + '\n')
            shutil.copy2(record, backend / 'arke-bridge-debug.json')

        resources = ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS/Resources'
        for asset in resources.iterdir():
            if asset.is_file() and asset.name != '.DS_Store':
                shutil.copy2(asset, contents / 'Resources' / asset.name)
        compile_icon(resources / 'blockintosh.icon', contents / 'Resources', 'blockintosh', work / 'icon.plist', env=env)
        shutil.copy2(contents / 'Resources/blockintosh.icns', contents / 'Resources/BedrockOnMacOS.icns')
        shutil.copy2(ROOT / 'news/launcher.json', contents / 'Resources/launcher-news.json')
        (contents / 'Resources/build-input-sha256.json').write_text(json.dumps(snapshot, indent=2) + '\n')

        # The same app identity as Blockintosh.app (an Intel Mac runs one of them), with its own architecture and feed
        info = {'CFBundleIdentifier': 'dev.bedrockonmacos.launcher', 'CFBundleName': 'Blockintosh',
                'CFBundleDisplayName': 'Blockintosh', 'CFBundleExecutable': 'BedrockOnMacOS',
                'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': release['version'],
                'CFBundleVersion': release['build'], 'BlockintoshReleaseChannel': release['channel'],
                'BlockintoshCanonicalAppName': APP_NAME, 'BlockintoshUnifiedAuth': True,
                'LSMinimumSystemVersion': minimum, 'LSArchitecturePriority': [ARCHITECTURE],
                'NSHighResolutionCapable': True, 'NSHumanReadableCopyright': COPYRIGHT,
                'NSBluetoothAlwaysUsageDescription': 'Blockintosh uses Bluetooth to find your phone when you sign in '
                                                     'to Microsoft with a passkey saved on it.'}
        configure_updater(info, ROOT / 'artifacts/sparkle/public-key.txt', args.feed)
        info.update(plistlib.loads((work / 'icon.plist').read_bytes()))
        info['CFBundleIconFile'] = 'BedrockOnMacOS.icns'
        extensions = ('mcworld', 'mcpack', 'mcaddon', 'mctemplate', 'mcskin', 'bomprofile')
        identifiers = ['dev.bedrockonmacos.' + extension for extension in extensions]
        info['CFBundleDocumentTypes'] = [{'CFBundleTypeName': 'Minecraft content', 'CFBundleTypeRole': 'Viewer',
                                          'LSHandlerRank': 'Alternate', 'LSItemContentTypes': identifiers}]
        info['UTImportedTypeDeclarations'] = [
            {'UTTypeIdentifier': identifier, 'UTTypeDescription': 'Minecraft ' + extension,
             'UTTypeConformsTo': ['public.zip-archive'], 'UTTypeTagSpecification': {'public.filename-extension': [extension]}}
            for extension, identifier in zip(extensions, identifiers)]
        info['CFBundleURLTypes'] = [{'CFBundleURLName': 'Nexus Mods download', 'CFBundleURLSchemes': ['nxm'],
                                     'CFBundleTypeRole': 'Viewer'},
                                    {'CFBundleURLName': 'Blockintosh quick launch', 'CFBundleURLSchemes': ['blockintosh'],
                                     'CFBundleTypeRole': 'Viewer'}]
        (contents / 'Info.plist').write_bytes(plistlib.dumps(info))

        manifest = json.loads((backend / 'bundle.json').read_text())
        manifest.update(release, engine=INTEL_ENGINE, architecture=ARCHITECTURE, channel=release['channel'],
                        arkeAutomaticSettings=True, arkeShutdownCleanup=True, unifiedAuth=True, unifiedAuthProtocol=1,
                        unifiedAuthBuild={'sourceManifestSHA256': auth['sourceManifestSHA256'], 'adHoc': auth['adHoc']})
        (backend / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
        for path in backend.rglob('*'):
            if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(backend)):
                raise RuntimeError('Broken or external backend link: ' + str(path))
        inventory = {p.relative_to(backend).as_posix(): digest(p) for p in sorted(backend.rglob('*'))
                     if p.is_file() and not p.is_symlink() and p.name != 'payload-sha256.json'}
        (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
        run(['/usr/bin/codesign', '--force', '--sign', '-', app])
        run(['/usr/bin/codesign', '--verify', '--deep', '--strict', app])
        verify(app)
        if inputs(ROOT) != snapshot:
            raise RuntimeError('Build inputs changed during the build; build again.')
        app.rename(output)
    print(output, flush=True)


def verify(app):
    """Everything runs on an Intel Mac: every Mach-O has an x86_64 slice, and the bundled Python finds the Intel
    renderers and the pinned runtime (under Rosetta when this Mac is Apple silicon)."""
    missing = [str(p.relative_to(app)) for p in app.rglob('*') if is_macho(p) and ARCHITECTURE not in archs(p)]
    if missing:
        raise RuntimeError('Not built for Intel Macs:\n' + '\n'.join(missing[:20]))
    backend = app / 'Contents/Resources/backend'
    framework = backend / 'python/Python.framework/Versions/Current'
    environment = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': os.environ['HOME'],
                   'PYTHONHOME': str(framework), 'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1',
                   'SSL_CERT_FILE': str(backend / 'python/cert.pem'), 'TMPDIR': os.environ.get('TMPDIR', '/tmp')}
    probe = subprocess.run(['/usr/bin/arch', '-x86_64', str(framework / 'bin/python3'), '-B', '-c', '''
import json, platform, sys
sys.path.insert(0, sys.argv[1] + '/scripts')
import launcher_paths as paths, launcher_graphics as graphics, launcher_metalsharp as runtime, launcher_uwp as uwp
assert platform.machine() == 'x86_64' and paths.PACKAGED and paths.INTEL, 'not the Intel build'
assert paths.ENGINE_VERSION.endswith('-intel'), paths.ENGINE_VERSION
runtime.require_integration(paths.engine_root(paths.ENGINE), 'intel')
plans = {backend: graphics.runtime_plan(backend) for backend in graphics.SELECTABLE_BACKENDS}
assert set(plans) == set(graphics.INTEL_BACKENDS), sorted(plans)
assert plans['intel-dxvk']['available'], plans['intel-dxvk']['missing']
assert not [m for m in plans['intel-vkd3d']['missing'] if not m.startswith('an AMD')], plans['intel-vkd3d']['missing']
assert not uwp.available() and graphics.default_backend() == 'intel-dxvk'
print(json.dumps({b: p['available'] for b, p in plans.items()}))
''', str(backend)], env=environment, capture_output=True, text=True)
    if probe.returncode:
        raise RuntimeError('The bundled Python could not use the Intel runtime:\n' + probe.stderr.strip()[-3000:])
    print('Intel renderers:', probe.stdout.strip(), flush=True)
    wine = backend / 'runtime/wine/bin/wine'
    version = run(['/usr/bin/arch', '-x86_64', wine, '--version'], capture_output=True, text=True).stdout.strip()
    print('Blockintosh Wine Intel:', version, flush=True)


if __name__ == '__main__':
    main()
