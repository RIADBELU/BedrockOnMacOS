#!/usr/bin/env python3
"""Build a self-contained beta candidate, or an explicit development launcher."""
import argparse
import json
import hashlib
import os
from pathlib import Path
import plistlib
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from build_icons import compile_icon
from build_provenance import inputs as build_inputs, require_current
from build_updater import configure_updater
from build_runtime import prune_optional_game_shims, stage_fex_runtime
from build_signing import sign_keychain_client


def remove_external_rpaths(binary):
    commands = subprocess.run(['/usr/bin/otool', '-l', str(binary)], check=True,
                             capture_output=True, text=True).stdout.splitlines()
    rpaths = []
    for index, line in enumerate(commands):
        if line.strip() == 'cmd LC_RPATH':
            value = commands[index + 2].strip().removeprefix('path ').split(' (offset ', 1)[0]
            if value.startswith('/') and not value.startswith(('/usr/lib/', '/System/Library/')):
                rpaths.append(value)
    for value in dict.fromkeys(rpaths):
        subprocess.run(['/usr/bin/install_name_tool', '-delete_rpath', value, str(binary)], check=True)


ROOT = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--diagnostic', action='store_true', help='Build the separate opt-in freeze diagnostic beta')
parser.add_argument('--development', action='store_true', help='Skip backend packaging and retain the source-folder workflow')
parser.add_argument('--metalfx-nvidia-test', action='store_true', help='Dedicated development app: enable GPTK 3, MetalFX and NVIDIA identity on every Play')
parser.add_argument('--metadata-only', action='store_true', help='Refresh release metadata/news and re-sign an existing candidate; does not rebuild code')
parser.add_argument('--output', type=Path, help='Write the app to a separate candidate path')
parser.add_argument('--test-base-app', type=Path, help='Build a private test candidate using a previously packaged backend and the current integrated MetalSharp runtime')
parser.add_argument('--share-existing-data', action='store_true',
                    help='For a test-base candidate, use ~/Library/Application Support/BedrockOnMacOS instead of isolated test data')
parser.add_argument('--runtime-source', type=Path, default=ROOT / 'artifacts/runtime')
parser.add_argument('--python-source', type=Path, help='Architecture-matched Python.framework virtual-environment interpreter')
parser.add_argument('--architecture', choices=('arm64', 'x86_64'),
                    default='arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x86_64',
                    help='Launcher architecture (x86_64 builds run natively on Intel Macs)')
parser.add_argument('--sdk', default='macosx', help='Selected Xcode SDK name, or an installed SDK path')
parser.add_argument('--compiled-icon-cache', type=Path, help='Reuse source-matched, checksum-pinned compiled artwork')
parser.add_argument('--build-scratch', type=Path, help='Use a separate Swift build cache for this candidate')
parser.add_argument('--legacy-auth', action='store_true',
                    help='Development app with the pre-0.7.0 separate Store and Xbox sign-in instead of unified sign-in')
parser.add_argument('--fex-only', action='store_true',
                    help='Development app with only the FEX (MetalSharp Wine) runtime: no Rosetta engine or GPTK')
args = parser.parse_args()
if args.fex_only and (not args.development or args.metadata_only):
    parser.error('--fex-only requires --development and a full build')
if args.metalfx_nvidia_test and (not args.development or args.metadata_only):
    parser.error('--metalfx-nvidia-test requires --development and a full build')
if args.share_existing_data and not args.test_base_app:
    parser.error('--share-existing-data requires --test-base-app')
if args.diagnostic:
    os.environ['BOM_BUILD_FLAVOR'] = 'diagnostic'
from launcher_paths import ENGINE_VERSION

release = json.loads((ROOT / 'release.json').read_text())
# Shown in the standard About panel. The full terms ship as backend/LICENSE.
COPYRIGHT = 'Copyright © 2026 the Blockintosh contributors. Free software under the GNU AGPL v3.0 only.'
if args.diagnostic:
    release.update(build=release['build'] + '.3', diagnosticBuild=True, diagnosticID='freeze3')
if release['channel'] not in ('release', 'beta', 'development'):
    raise RuntimeError('Unknown release channel.')
default_app = 'Blockintosh Debug.app' if args.diagnostic else ('BedrockOnMacOS.app' if args.development else 'Blockintosh.app')
if args.architecture == 'x86_64' and not args.development and not args.diagnostic:
    default_app = 'Blockintosh Intel.app'
if args.metalfx_nvidia_test:
    default_app = 'Blockintosh-MetalFX-NVIDIA.app'
output = (args.output or ROOT / 'artifacts' / default_app).resolve()
output.parent.mkdir(parents=True, exist_ok=True)
if args.diagnostic and output.exists():
    old_info = plistlib.loads((output / 'Contents/Info.plist').read_bytes())
    if not old_info.get('BlockintoshDiagnosticBuild'):
        raise RuntimeError('Refusing to overwrite a production application with a diagnostic build.')

if args.metadata_only:
    require_current(output, ROOT)
    contents = output / 'Contents'
    info = plistlib.loads((contents / 'Info.plist').read_bytes())
    info.update(CFBundleShortVersionString=release['version'], CFBundleVersion=release['build'],
                BlockintoshReleaseChannel='development' if args.development else release['channel'],
                LSMinimumSystemVersion=release['minimumMacOS'], NSHumanReadableCopyright=COPYRIGHT)
    if not args.development and not args.diagnostic: info['BlockintoshCanonicalAppName'] = 'Blockintosh.app'
    configure_updater(info, ROOT / 'artifacts/sparkle/public-key.txt', os.environ.get('BOM_SPARKLE_FEED_URL'))
    (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
    shutil.copy2(ROOT / 'news/launcher.json', contents / 'Resources/launcher-news.json')
    backend = contents / 'Resources/backend'
    if backend.is_dir():
        manifest = json.loads((backend / 'bundle.json').read_text())
        (backend / 'bundle.json').write_text(json.dumps({**manifest, **release}, indent=2) + '\n')
        for name in ('release.json', 'levilamina-index.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
            shutil.copy2(ROOT / name, backend / name)
        if args.diagnostic:
            (backend / 'release.json').write_text(json.dumps(release, indent=2) + '\n')
        shutil.copy2(ROOT / 'news/launcher.json', backend / 'news/launcher.json')
        (backend / 'docs').mkdir(exist_ok=True)
        for name in ('beta-release.md', 'gptk3-fallback.md', 'gptk4-macos27-ui.md',
                     'frame-pacing.md', 'mcsoda.md', 'mcsoda-compatibility.md', 'discord-presence.md',
                     'treatment-cache-workaround.md'):
            shutil.copy2(ROOT / 'docs' / name, backend / 'docs' / name)
        if args.diagnostic:
            shutil.copy2(ROOT / 'docs/freeze-diagnostics.md', backend / 'docs/freeze-diagnostics.md')
        inventory = {path.relative_to(backend).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in sorted(backend.rglob('*'))
                     if path.is_file() and not path.is_symlink() and path.name != 'payload-sha256.json'}
        (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(output)], check=True)
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(output)], check=True)
    print(output)
    raise SystemExit(0)
env = dict(os.environ)
if args.compiled_icon_cache:
    env['BOM_COMPILED_ICON_CACHE'] = str(args.compiled_icon_cache.resolve())
env.pop('SDKROOT', None)
# Honor the selected Xcode; override an inherited stale CLT SDK path.
SDK = subprocess.run(['/usr/bin/xcrun', '--sdk', args.sdk, '--show-sdk-path'],
                     env=env, check=True, capture_output=True, text=True).stdout.strip()
env['SDKROOT'] = SDK
package = ROOT / 'native/BedrockOnMacOS'
scratch = (args.build_scratch or ROOT / ('artifacts/native-build-' + args.architecture)).resolve()
swift_build = ['/usr/bin/xcrun', 'swift', 'build', '--package-path', str(package),
               '--scratch-path', str(scratch), '--sdk', SDK, '--build-system', 'native', '-c', 'release',
               '--triple', args.architecture + '-apple-macosx' + release['minimumMacOS']]
subprocess.run(swift_build, env=env, check=True)
products = Path(subprocess.run([*swift_build, '--show-bin-path'], env=env, check=True,
                              capture_output=True, text=True).stdout.strip())
# swiftbuild writes to out/Products/Release while --show-bin-path keeps reporting the
# legacy directory, so either can hold a stale binary. Package whichever this build
# just wrote.
candidates = [path for path in (products, scratch / 'out/Products/Release')
              if (path / 'BedrockOnMacOS').is_file()]
if not candidates:
    raise RuntimeError('The Swift build produced no launcher binary.')
products = max(candidates, key=lambda path: (path / 'BedrockOnMacOS').stat().st_mtime)
picker = ROOT / 'artifacts/BlockintoshFilePicker.app/Contents'
(picker / 'MacOS').mkdir(parents=True, exist_ok=True)
shutil.copy2(products / 'BlockintoshFilePicker', picker / 'MacOS/BlockintoshFilePicker')
(picker / 'Info.plist').write_bytes(plistlib.dumps({
    'CFBundleIdentifier': 'dev.bedrockonmacos.filepicker', 'CFBundleName': 'Blockintosh File Picker',
    'CFBundleExecutable': 'BlockintoshFilePicker', 'CFBundlePackageType': 'APPL',
    'LSUIElement': True, 'LSMinimumSystemVersion': release['minimumMacOS']}))
subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(picker.parent)], check=True)
# Keep failed/interrupted Python build runs from leaving full backend copies.
staging_workspace = tempfile.TemporaryDirectory(prefix='.native-app-', dir=ROOT / 'artifacts')
staging = Path(staging_workspace.name)
bundle = staging / output.name / 'Contents'
(bundle / 'MacOS').mkdir(parents=True, exist_ok=True)
(bundle / 'Resources').mkdir(exist_ok=True)
(bundle / 'Resources/build-input-sha256.json').write_text(json.dumps(build_inputs(ROOT), indent=2) + '\n')
shutil.copy2(products / 'BedrockOnMacOS', bundle / 'MacOS/BedrockOnMacOS')
remove_external_rpaths(bundle / 'MacOS/BedrockOnMacOS')
shutil.copy2(products / 'BedrockCredentials', bundle / 'MacOS/BedrockCredentials')
remove_external_rpaths(bundle / 'MacOS/BedrockCredentials')
# Sparkle links against @rpath; embed it and keep its upstream signature intact.
(bundle / 'Frameworks').mkdir(exist_ok=True)
shutil.copytree(products / 'Sparkle.framework', bundle / 'Frameworks/Sparkle.framework', symlinks=True, dirs_exist_ok=True)
resources = package / 'Sources/BedrockOnMacOS/Resources'
for asset in resources.iterdir():
    if asset.is_file():
        shutil.copy2(asset, bundle / 'Resources' / asset.name)
shutil.copy2(ROOT / 'news/launcher.json', bundle / 'Resources/launcher-news.json')
# Compile the Composer design, including appearance variants and a legacy ICNS.
icon_info = scratch / 'app-icon-info.plist'
compile_icon(resources / 'blockintosh.icon', bundle / 'Resources', 'blockintosh', icon_info, env=env)
compiled_icon = bundle / 'Resources/blockintosh.icns'
if not compiled_icon.is_file() or not (bundle / 'Resources/Assets.car').is_file() or not icon_info.is_file():
    raise RuntimeError('Icon Composer compilation did not produce the required app icon assets.')
# Retain the filename consumed by game-host and direct-launch bundles.
shutil.copy2(compiled_icon, bundle / 'Resources/BedrockOnMacOS.icns')
sign_keychain_client(bundle / 'MacOS/BedrockCredentials')
info = {'CFBundleIdentifier': 'dev.bedrockonmacos.launcher', 'CFBundleName': 'Blockintosh',
        'CFBundleDisplayName': 'Blockintosh', 'CFBundleExecutable': 'BedrockOnMacOS',
        'CFBundlePackageType': 'APPL', 'CFBundleIconFile': 'BedrockOnMacOS.icns', 'CFBundleShortVersionString': release['version'],
        'CFBundleVersion': release['build'], 'BlockintoshReleaseChannel': 'development' if args.development else release['channel'],
        'LSMinimumSystemVersion': release['minimumMacOS'], 'LSArchitecturePriority': [args.architecture],
        'BlockintoshHostArchitecture': args.architecture, 'NSHighResolutionCapable': True,
        'NSHumanReadableCopyright': COPYRIGHT}
if not args.development and not args.diagnostic:
    info['BlockintoshCanonicalAppName'] = 'Blockintosh.app'
if not args.development:
    info.update(BlockintoshUnifiedAuth=True,
                NSBluetoothAlwaysUsageDescription='Blockintosh uses Bluetooth to find your phone when you sign in to Microsoft with a passkey saved on it.')
# Updates stay dormant until a feed URL is explicitly supplied at build time.
configure_updater(info, ROOT / 'artifacts/sparkle/public-key.txt', os.environ.get('BOM_SPARKLE_FEED_URL'))
if args.test_base_app:
    info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher.unified-auth-test',
                CFBundleName='Blockintosh Unified Auth Test',
                CFBundleDisplayName='Blockintosh Unified Auth Test',
                BlockintoshLocalTestCandidate=True, BlockintoshUnifiedAuth=True,
                NSBluetoothAlwaysUsageDescription='Blockintosh uses Bluetooth to find your phone when you sign in to Microsoft with a passkey saved on it.')
    if args.share_existing_data:
        info['BlockintoshUnifiedAuthSharedData'] = True
    info.pop('BlockintoshCanonicalAppName', None)
    configure_updater(info, ROOT / 'artifacts/sparkle/public-key.txt', None)
info.update(plistlib.loads(icon_info.read_bytes()))
info['CFBundleIconFile'] = 'BedrockOnMacOS.icns'
extensions = ('mcworld', 'mcpack', 'mcaddon', 'mctemplate', 'mcskin', 'bomprofile')
identifiers = ['dev.bedrockonmacos.' + extension for extension in extensions]
info['CFBundleDocumentTypes'] = [{'CFBundleTypeName': 'Minecraft content',
                                'CFBundleTypeRole': 'Viewer', 'LSHandlerRank': 'Alternate',
                                'LSItemContentTypes': identifiers}]
info['UTImportedTypeDeclarations'] = [
    {'UTTypeIdentifier': identifier, 'UTTypeDescription': 'Minecraft ' + extension,
     'UTTypeConformsTo': ['public.zip-archive'],
     'UTTypeTagSpecification': {'public.filename-extension': [extension]}}
    for extension, identifier in zip(extensions, identifiers)]
# nxm:// links: Nexus Mods' Mod Manager Download for Minecraft Dungeons II mods (scripts/launcher_nexus.py)
info['CFBundleURLTypes'] = [{'CFBundleURLName': 'Nexus Mods download', 'CFBundleURLSchemes': ['nxm'],
                             'CFBundleTypeRole': 'Viewer'}]
if args.diagnostic:
    info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher.debug', CFBundleName='Blockintosh Debug', CFBundleDisplayName='Blockintosh Debug', BlockintoshDiagnosticBuild=True)
(bundle / 'Info.plist').write_bytes(plistlib.dumps(info))
subprocess.run([sys.executable, str(ROOT / 'scripts/build-metal-frame-pacing.py')], env=env, check=True)
subprocess.run([sys.executable, str(ROOT / 'scripts/build-dll-injector.py')], env=env, check=True)
if args.development:
    info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher.development',
                CFBundleName='Blockintosh Development', CFBundleDisplayName='Blockintosh Development')
    # Unified sign-in on the player's normal data folder, as production apps (0.7.0+) use it, when this checkout has
    # built its programs (scripts/build-unified-auth.py). Without them, or with --legacy-auth, the separate
    # Store and Xbox sign-in. Xbox achievements need it: they're sent with Minecraft for Windows tokens.
    auth_output = ROOT / ('artifacts/unified-auth' if args.architecture == 'arm64'
                          else 'artifacts/unified-auth-x86_64')
    unified_products = all((auth_output / name).is_file()
                           for name in ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core'))
    if unified_products and not args.legacy_auth:
        # its sign-in helper (blockintosh-engine) can look for a phone holding a passkey over Bluetooth; macOS ends any
        # process that touches Bluetooth for an app without this description, as production apps carry it
        info.update(BlockintoshUnifiedAuth=True, BlockintoshUnifiedAuthSharedData=True,
                    NSBluetoothAlwaysUsageDescription='Blockintosh uses Bluetooth to find your phone when you sign in to '
                                                      'Microsoft with a passkey saved on it.')
        # build-unified-auth.py leaves the engine ad-hoc for release signing to sign; here, its fixed identifier with
        # this Mac's identity, as release signing gives it (sign_release_app.KEYCHAIN_CLIENTS), so its sign-in data
        # and Keychain trust don't change with every build
        from build_signing import identity as signing_identity
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', signing_identity(), '--identifier', 'blockintosh-engine',
                        str(auth_output / 'blockintosh-engine')], check=True, capture_output=True)
    if args.metalfx_nvidia_test:
        info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher.metalfx-test',
                    CFBundleName='Blockintosh MetalFX Test', CFBundleDisplayName='Blockintosh MetalFX Test',
                    BlockintoshMetalFXNvidiaTest=True)
    (bundle / 'Info.plist').write_bytes(plistlib.dumps(info))
    (bundle / 'Resources/Workspace.plist').write_bytes(plistlib.dumps({'Path': str(ROOT)}))
    # The GDK runtime this checkout pins (assets/compiled-gdk). Release CI installs it with gdk_cache.py install; a
    # development app runs from artifacts/gdk-build, so a pull that brings newer GDK patches installs them here too.
    # A local build that already matches the pinned patches is kept.
    import gdk_cache
    if gdk_cache.problems(gdk_cache.BUILD) and not gdk_cache.problems(gdk_cache.CACHE):
        gdk_cache.copy(gdk_cache.CACHE, gdk_cache.BUILD)
        print('Installed the committed GDK runtime (assets/compiled-gdk) into artifacts/gdk-build.', flush=True)
    if args.fex_only and args.architecture != 'arm64':
        raise RuntimeError('FEX builds require an arm64 launcher.')
    if args.fex_only:
        # Only the FEX lanes (VKD3D-Proton, Mullion): the MetalSharp runtime, checked like Play does, and its
        # arm64 game hosts. The Rosetta engine and GPTK are not installed or needed.
        import launcher_metalsharp
        launcher_metalsharp.require_supported()
        from build_runtime import verify_signed_fex_hosts
        verify_signed_fex_hosts(ROOT / 'artifacts', launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME)
    else:
        # Development uses the same pinned runtime as the beta.
        for relative in ('engines/' + ENGINE_VERSION,):
            target = ROOT / 'artifacts/runtime' / relative
            if not target.exists():
                shutil.copytree(args.runtime_source / relative, target, symlinks=True,
                                ignore=shutil.ignore_patterns('prefix', '.DS_Store'))
        subprocess.run([sys.executable, str(ROOT / 'scripts/build-game-host.py')], env=env, check=True)
        subprocess.run([sys.executable, str(ROOT / 'scripts/build-game-host.py'), '--dungeons'], env=env, check=True)
    # Windows 10 Edition on FEX: its own host, against the installed FEX runtime (signed like Wine's FEX hosts when
    # this Mac has a Developer ID identity; launcher_uwp runs plain Wine without it).
    if args.architecture == 'arm64':
        import launcher_metalsharp
        fex_engine = launcher_metalsharp.installed_root()
        if (fex_engine / 'lib/wine/aarch64-unix/ntdll.so').is_file():
            subprocess.run([sys.executable, str(ROOT / 'scripts/build-game-host.py'), '--architecture', 'arm64', '--uwp-only',
                            '--engine-root', str(fex_engine)], env=env, check=True)
            subprocess.run([sys.executable, str(ROOT / 'scripts/build-game-host.py'), '--architecture', 'arm64', '--dungeons',
                            '--engine-root', str(fex_engine)], env=env, check=True)
elif args.test_base_app:
    if args.development or args.metadata_only or output == args.test_base_app.resolve():
        raise RuntimeError('A test candidate requires a separate output and a full packaged build.')
    backend = bundle / 'Resources/backend'
    subprocess.run(['/bin/cp', '-cR', str(args.test_base_app / 'Contents/Resources/backend'), str(backend)], check=True)
    for path in ROOT.joinpath('scripts').glob('*.py'):
        if path.name.startswith('launcher_') or (backend / 'scripts' / path.name).exists() or path.name in ('install-metalsharp.py', 'dungeons-handoff.py'):
            shutil.copy2(path, backend / 'scripts' / path.name)
    # the Dungeons and Legends compatibility DLLs (launcher_dungeons.py)
    (backend / 'artifacts/dll-injector').mkdir(parents=True, exist_ok=True)
    for name in ('dungeons_version.dll', 'legends_d3d12.dll'):
        shutil.copy2(ROOT / 'artifacts/dll-injector' / name, backend / 'artifacts/dll-injector' / name)
    for name in ('sources.lock.json', 'levilamina-index.json', 'release.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
        shutil.copy2(ROOT / name, backend / name)
    def replace_backend_file(source, target):
        Path(target).unlink(missing_ok=True)
        return shutil.copy2(source, target)
    for name in ('news', 'docs', 'licenses', 'patches'):
        shutil.copytree(ROOT / name, backend / name, dirs_exist_ok=True,
                        copy_function=replace_backend_file,
                        ignore=shutil.ignore_patterns('.DS_Store', '__pycache__'))
    shutil.copy2(ROOT / 'artifacts/libBlockintoshMetal.dylib', backend / 'artifacts/libBlockintoshMetal.dylib')
    # Keep the broker built from the pinned Xodus source; the legacy CLI must
    # not remain as a second Store credential owner.
    if args.architecture != 'arm64':
        raise RuntimeError('The test-base-app workflow currently targets Apple silicon only.')
    unified_source = ROOT / 'artifacts/unified-auth'
    unified_names = ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core')
    if any(not (unified_source / name).is_file() for name in unified_names):
        raise RuntimeError('Build the Blockintosh auth engine before creating a test candidate.')
    if b'BOM_XODUS_PACKAGE_PRODUCT' not in (unified_source / 'blockintosh-engine').read_bytes():
        raise RuntimeError('The Blockintosh engine is missing Minecraft bundle selection.')
    unified = backend / 'artifacts/unified-auth'
    unified.mkdir(parents=True, exist_ok=True)
    for name in unified_names:
        shutil.copy2(unified_source / name, unified / name)
    from build_signing import sign_keychain_client
    sign_keychain_client(unified / 'BlockintoshAuth')
    sign_keychain_client(unified / 'blockintosh-engine')
    (backend / 'upstream/xodus/target/release/xodus-cli').unlink(missing_ok=True)
    corresponding = backend / 'sources/blockintosh-core'
    if corresponding.exists():
        shutil.rmtree(corresponding)
    shutil.copytree(unified_source / 'source', corresponding,
                    ignore=shutil.ignore_patterns('target', '.git', '.DS_Store'))
    import launcher_metalsharp
    metalsharp = launcher_metalsharp.installed_root()
    fex_destination = backend / 'runtime' / launcher_metalsharp.RUNTIME_NAME
    launcher_metalsharp.require_integration(metalsharp)
    # A private base may carry the previous full FEX payload. Retire it from
    # staging so each candidate contains only one matching runtime.
    for old in [*(backend / 'runtime').glob('metalsharp-*'), *(backend / 'runtime').glob('blockintosh-wine-*')]:
        if old.name != fex_destination.name:
            if old.is_symlink():
                old.unlink()
            else:
                shutil.rmtree(old)
    aliases = backend / 'artifacts/runtime/engines'
    for old in aliases.glob('blockintosh-wine-*'):
        if old.is_symlink() and old.name != launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME:
            old.unlink()
    # A recent base app already contains this directory. cp -R would nest a
    # second complete runtime inside it instead of replacing the old copy.
    if fex_destination.is_symlink():
        fex_destination.unlink()
    elif fex_destination.exists():
        shutil.rmtree(fex_destination)
    # Self-contained: the integrated runtime is links into Blockintosh Wine.app on this machine.
    stage_fex_runtime(metalsharp, fex_destination)
    from launcher_paths import engine_root, ENGINE
    rosetta = engine_root(ENGINE)
    launcher_metalsharp.require_integration(rosetta, 'x86_64')
    shutil.rmtree(backend / 'runtime/wine')
    stage_fex_runtime(rosetta, backend / 'runtime/wine')
    for architecture, runtime in (('x86_64', backend / 'runtime/wine'), ('arm64', fex_destination)):
        if architecture == 'arm64':
            from build_runtime import stage_signed_fex_hosts
            stage_signed_fex_hosts(ROOT / 'artifacts', backend / 'artifacts', runtime,
                                   launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME)
            continue
        subprocess.run([sys.executable, str(ROOT / 'scripts/build-game-host.py'), '--engine-root', str(runtime),
                        '--architecture', architecture, '--output-root', str(backend / 'artifacts'), '--relative-runtime'], env=env, check=True)
    manifest = json.loads((backend / 'bundle.json').read_text())
    manifest.update(release, engine=ENGINE_VERSION, localTestCandidate=True,
                    unifiedAuth=True, unifiedAuthProtocol=1, unifiedAuthTest=not args.share_existing_data,
                    metalsharpVersion=launcher_metalsharp.VERSION,
                    metalsharpIntegration=json.loads((metalsharp / '.blockintosh-runtime.json').read_text())['integration'])
    (backend / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
    inventory = {path.relative_to(backend).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in sorted(backend.rglob('*')) if path.is_file() and not path.is_symlink() and path.name != 'payload-sha256.json'}
    (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
else:
    default_python = ROOT / ('artifacts/launcher-python' if args.architecture == 'arm64'
                             else 'artifacts/launcher-python-x86_64') / 'bin/python3'
    args.python_source = args.python_source or default_python
    if not args.python_source.is_file() and args.architecture == 'x86_64':
        args.python_source = ROOT / 'artifacts/launcher-python/bin/python3'
    subprocess.run([sys.executable, str(ROOT / 'scripts/package-native-backend.py'), str(bundle / 'Resources/backend'),
                    '--runtime-source', str(args.runtime_source), '--python-source', str(args.python_source),
                    '--architecture', args.architecture], env=env, check=True)
subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(bundle.parent)], check=True)
subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(bundle.parent)], check=True)
if output.exists():
    output.rename(output.with_name(output.stem + '.previous-' + str(time.time_ns()) + '.app'))
bundle.parent.rename(output)
# Finder can create metadata while the staging folder is visible during a build.
(staging / '.DS_Store').unlink(missing_ok=True)
staging_workspace.cleanup()
print(output)
