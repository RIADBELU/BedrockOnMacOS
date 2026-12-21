#!/usr/bin/env python3
"""Assemble a local feature-debug app from freshly compiled products and pinned Wine archives.

This stages the release bundles byte for byte; it does not install runtimes in
an existing checkout or app. The ordinary installer and runtime launch checks
retain their signature validation. Developer-ID trust results are recorded for
review because restricted build sessions may not have access to macOS trust services.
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
from build_runtime import install_runtime_app
from build_signing import sign_keychain_client
import launcher_metalsharp

ROOT = Path(__file__).resolve().parents[1]
UNIFIED_AUTH_PRODUCTS = ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def run(command, **kwargs):
    return subprocess.run(list(map(str, command)), check=True, **kwargs)


def winemetalgl_problems(folder, commit):
    """Why Java Edition's WineMetalGL build isn't the pinned one, whole; empty when it is."""
    path = Path(folder) / 'winemetalgl-java.json'
    if not path.is_file():
        return ['missing ' + str(path)]
    record = json.loads(path.read_text())
    found = [] if record.get('commit') == commit else ['built from WineMetalGL ' + str(record.get('commit')) + ', the lock pins ' + commit]
    sums = record.get('sha256', {})
    needed = ('libwinemetalgl.dylib', 'libwmglhost.dylib', 'glfw/libglfw.dylib', 'sdl/libSDL3.dylib', 'wmgl-shader-os.jar')
    return found + [name + ' is missing or does not match its record' for name in needed
                    if not (path.parent / name).is_file() or digest(path.parent / name) != sums.get(name)]


def assemble(base, products, archive_directory, output, icon_cache, *, production=False):
    if production:
        record = products / 'production-build.json'
        if not record.is_file():
            raise RuntimeError('Production packaging requires fresh release products from build-beta-app.py.')
        compiled = json.loads(record.read_text())
        if compiled.get('configuration') != 'release' or compiled.get('inputs') != inputs(ROOT):
            raise RuntimeError('Production native-code provenance is stale or uses a debug configuration.')
        for name in ('BedrockOnMacOS', 'BedrockCredentials', 'BlockintoshFilePicker', 'libBlockintoshMetal.dylib', 'blockintosh-injector.exe',
                     'gptk_dlss_quality.dll', *UNIFIED_AUTH_PRODUCTS):
            if compiled['products'].get(name) != digest(products / name):
                raise RuntimeError('Production native product changed: ' + name)
    output = output.resolve()
    if output.exists():
        raise RuntimeError('Choose a new output; existing apps are never replaced.')
    release = json.loads((ROOT / 'release.json').read_text())
    lock = json.loads((ROOT / 'sources.lock.json').read_text())
    with tempfile.TemporaryDirectory(prefix='.feature-debug-', dir=output.parent) as directory:
        work = Path(directory)
        app = work / output.name
        contents = app / 'Contents'
        backend = contents / 'Resources/backend'
        contents.mkdir(parents=True)
        # Reuse only the packaged Python/dependency infrastructure. No player
        # data, downloaded games, credentials or prefixes belong in this tree.
        def ignore(folder, names):
            skipped = {'.DS_Store', '__pycache__', 'payload-sha256.json'}
            if Path(folder) == base / 'Contents/Resources/backend':
                skipped.add('runtime')
            if Path(folder) == base / 'Contents/Resources/backend/artifacts':
                skipped.update(('runtime', 'MinecraftGameHost.app', 'MinecraftPreviewGameHost.app',
                                'MinecraftFEXGameHost.app', 'MinecraftPreviewFEXGameHost.app', 'MinecraftUWPGameHost.app'))
            return skipped.intersection(names)
        shutil.copytree(base / 'Contents/Resources/backend', backend, symlinks=True, ignore=ignore)
        for name in ('MacOS', 'Frameworks'):
            (contents / name).mkdir()
        framework = ROOT / 'native/BedrockOnMacOS/.build/artifacts/sparkle/Sparkle/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework'
        shutil.copytree(framework, contents / 'Frameworks/Sparkle.framework', symlinks=True)
        for name in ('BedrockOnMacOS', 'BedrockCredentials'):
            shutil.copy2(products / name, contents / 'MacOS' / name)
        run(['/usr/bin/codesign', '--force', '--sign', '-', contents / 'MacOS/BedrockOnMacOS'])
        # Keychain clients keep one identity across updates; see build_signing.py.
        sign_keychain_client(contents / 'MacOS/BedrockCredentials', require_stable=production)
        picker = backend / 'artifacts/BlockintoshFilePicker.app'
        shutil.copy2(products / 'BlockintoshFilePicker', picker / 'Contents/MacOS/BlockintoshFilePicker')
        run(['/usr/bin/codesign', '--force', '--sign', '-', picker])
        shutil.copy2(products / 'libBlockintoshMetal.dylib', backend / 'artifacts/libBlockintoshMetal.dylib')
        if production:
            # The GDK runtime (XGameEvent recording, Windows-title sessions) is
            # built from this checkout's pinned patches, not reused from the base.
            gdk = ROOT / 'artifacts/gdk-build'
            record = json.loads((gdk / 'gdk-build.json').read_text()) if (gdk / 'gdk-build.json').is_file() else {}
            if (record.get('wineGDK') != lock['WineGDK']['commit']
                    or record.get('localPatches') != lock.get('local_gdk_patches', {})
                    or record.get('sha256') != digest(gdk / 'xgameruntime.dll')):
                raise RuntimeError('Rebuild the GDK runtime from the pinned patches: scripts/build-gdk.py.')
            (backend / 'artifacts/gdk-build').mkdir(parents=True, exist_ok=True)
            shutil.copy2(gdk / 'xgameruntime.dll', backend / 'artifacts/gdk-build/xgameruntime.dll')
        # The WinRT DLLs every Minecraft launch installs come from this checkout too: the base app's can be older.
        import winrt_cache
        winrt = winrt_cache.ensure()
        if (backend / 'artifacts/winrt-build').exists():
            shutil.rmtree(backend / 'artifacts/winrt-build')
        (backend / 'artifacts/winrt-build').mkdir(parents=True)
        for name in winrt_cache.DLLS:
            shutil.copy2(winrt / name, backend / 'artifacts/winrt-build' / name)
        # The Windows 10 Edition (UWP) experiment: the DLLs scripts/uwp_cache.py installs (verified against patches/uwp)
        # and the pinned Microsoft root certificate its Windows Update downloads are checked with. Release builds
        # require them; a debug build takes them when they are there.
        import uwp_cache
        uwp_build = ROOT / 'artifacts/uwp-build'
        if production or uwp_build.is_dir():
            found = uwp_cache.build_problems(uwp_build)
            if found:
                raise RuntimeError('The UWP DLLs do not match patches/uwp (' + '; '.join(found) +
                                   '): run scripts/uwp_cache.py install.')
            if (backend / 'artifacts/uwp-build').exists():
                shutil.rmtree(backend / 'artifacts/uwp-build')
            shutil.copytree(uwp_build, backend / 'artifacts/uwp-build')
            (backend / 'assets/uwp').mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / 'assets/uwp/microsoft-root-2011.pem', backend / 'assets/uwp/microsoft-root-2011.pem')
        # Controller mappings for SDL in every Windows game's Wine session (scripts/launcher_controllers.py); new in
        # 0.7.1, so no base app has them
        (backend / 'assets/controllers').mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'assets/controllers/gamecontrollerdb.txt', backend / 'assets/controllers/gamecontrollerdb.txt')
        # Java Edition's WineMetalGL glue (scripts/build-winemetalgl-java.py); without it Java Edition uses Apple's
        # OpenGL, so a release build requires it
        glue = ROOT / 'artifacts/winemetalgl-java'
        if production:
            found = winemetalgl_problems(glue, lock['winemetalgl_java']['commit'])
            if found:
                raise RuntimeError('Build WineMetalGL for Java Edition first, scripts/build-winemetalgl-java.py: ' + '; '.join(found))
        if (glue / 'winemetalgl-java.json').is_file():
            if (backend / 'java/winemetalgl').exists():
                shutil.rmtree(backend / 'java/winemetalgl')
            shutil.copytree(glue, backend / 'java/winemetalgl', symlinks=True)
        (backend / 'artifacts/dll-injector').mkdir(exist_ok=True)
        injector = products / 'blockintosh-injector.exe' if production else ROOT / 'artifacts/dll-injector/blockintosh-injector.exe'
        shutil.copy2(injector, backend / 'artifacts/dll-injector/blockintosh-injector.exe')
        shutil.copy2(injector.parent / 'gptk_dlss_quality.dll', backend / 'artifacts/dll-injector/gptk_dlss_quality.dll')
        shutil.copy2(injector.parent / 'dungeons_version.dll', backend / 'artifacts/dll-injector/dungeons_version.dll')
        shutil.copy2(injector.parent / 'legends_d3d12.dll', backend / 'artifacts/dll-injector/legends_d3d12.dll')
        shutil.copy2(injector.parent / 'directx11_d3d12.dll', backend / 'artifacts/dll-injector/directx11_d3d12.dll')
        shutil.copy2(injector.parent / 'd3d11on12.dll', backend / 'artifacts/dll-injector/d3d11on12.dll')
        for name in ('Windows.Web.Http.dll', 'gameinput_forward.dll'):
            shutil.copy2(injector.parent / name, backend / 'artifacts/dll-injector' / name)
        for file in (ROOT / 'scripts').glob('*.py'):
            # ios_native_poc.py is new in 0.7.1, so no base app has it, and launcher_ios imports it at startup
            if file.name.startswith('launcher_') or (backend / 'scripts' / file.name).exists() or file.name in ('install-metalsharp.py', 'build_runtime.py', 'dungeons-handoff.py', 'ios_native_poc.py'):
                shutil.copy2(file, backend / 'scripts' / file.name)
        # Minecraft for iOS (Blockintosh Native): PearRuntime at its pinned commit with Blockintosh's own modules, built
        # for Mac Catalyst and shipped in the app as package-native-backend.py does, so players need no Xcode. The base
        # app's runtime folder isn't copied, so it is built here.
        run([sys.executable, ROOT / 'scripts/ios_native_poc.py', 'build', '--output', backend / 'runtime/pearruntime'])
        for name in ('sources.lock.json', 'levilamina-index.json', 'release.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
            (backend / name).unlink(missing_ok=True)
            shutil.copy2(ROOT / name, backend / name)
        def replace(source, target):
            # A file the base app shipped read-only (licenses/Sparkle-MIT.txt in build 83) can be replaced, not written.
            Path(target).unlink(missing_ok=True)
            return shutil.copy2(source, target)
        for name in ('docs', 'licenses', 'news', 'patches'):
            shutil.copytree(ROOT / name, backend / name, dirs_exist_ok=True, copy_function=replace,
                            ignore=shutil.ignore_patterns('.DS_Store', '__pycache__'))
        if production:
            # 0.7.0+: one Microsoft sign-in for Store and Xbox. The old Xodus
            # CLI must not stay behind as an unnoticed fallback credential owner.
            unified = backend / 'artifacts/unified-auth'
            unified.mkdir(parents=True, exist_ok=True)
            for name in UNIFIED_AUTH_PRODUCTS:
                shutil.copy2(products / name, unified / name)
            (backend / 'upstream/xodus/target/release/xodus-cli').unlink(missing_ok=True)
            # GPL-3.0: ship the complete corresponding engine source, without build output.
            corresponding = backend / 'sources/blockintosh-core'
            if corresponding.exists():
                shutil.rmtree(corresponding)
            shutil.copytree(ROOT / 'artifacts/unified-auth/source', corresponding,
                            ignore=shutil.ignore_patterns('target', '.git', '.DS_Store'))
        else:
            xodus = ROOT / 'upstream/xodus/target/release/xodus-cli'
            if b'BOM_XODUS_PACKAGE_PRODUCT' not in xodus.read_bytes():
                raise RuntimeError('Rebuild Xodus with Minecraft bundle selection first.')
            shutil.copy2(xodus, backend / 'upstream/xodus/target/release/xodus-cli')
            sign_keychain_client(backend / 'upstream/xodus/target/release/xodus-cli', require_stable=production)
        report = {'version': release['version'], 'build': release['build'],
                  'configuration': 'release (-O)' if production else 'debug (-g -Onone -D DEBUG)', 'runtimes': {}}
        for arch, suffix in (('arm64', ''), ('x86_64', '_x86_64')):
            pin = lock['blockintosh_wine_release' + suffix]
            archive = archive_directory / pin['asset']
            if digest(archive) != pin['sha256']:
                raise RuntimeError('Runtime archive SHA-256 mismatch: ' + pin['asset'])
            unpacked = work / arch
            run(['/usr/bin/ditto', '-x', '-k', archive, unpacked])
            source = unpacked / pin['folder']
            app_name = 'Blockintosh Wine' + (' x86_64' if arch == 'x86_64' else '') + '.app'
            destination = backend / 'runtime' / (launcher_metalsharp.RUNTIME_NAME if arch == 'arm64' else 'wine')
            install_runtime_app(source / app_name, destination)
            (destination / '.blockintosh-install.json').write_text(json.dumps({
                'archiveSHA256': pin['sha256'], 'recordSHA256': digest(destination / '.blockintosh-runtime.json')}))
            launcher_metalsharp.require_integration(destination, arch)
            names = ('MinecraftFEXGameHost.app', 'MinecraftPreviewFEXGameHost.app') if arch == 'arm64' else ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app')
            alias = backend / 'artifacts/runtime/engines' / (launcher_metalsharp.RUNTIME_NAME + '-' + arch)
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.symlink_to(os.path.relpath(destination, alias.parent), target_is_directory=True)
            signatures = []
            for signed in (source / app_name, *(source / name for name in names)):
                result = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(signed)], capture_output=True, text=True)
                signatures.append({'bundle': signed.name, 'exitCode': result.returncode, 'detail': (result.stderr or '').strip()})
                if production and result.returncode:
                    raise RuntimeError('The pinned runtime signature failed: ' + signed.name + ': ' + result.stderr.strip())
            for name in names:
                shutil.copytree(source / name, backend / 'artifacts' / name, symlinks=True)
                configuration = plistlib.loads((backend / 'artifacts' / name / 'Contents/Resources/WineRuntime.plist').read_bytes())
                host = backend / 'artifacts' / name / 'Contents/MacOS/MinecraftGameHost'
                library = (host.parent / configuration['ntdll']).resolve()
                if digest(library) != configuration['sha256']:
                    raise RuntimeError('Host and runtime core do not match: ' + name)
                executable = (host.parent / configuration['wine']).resolve()
                if executable != (destination / 'bin/wine').resolve():
                    raise RuntimeError('Host points at another runtime: ' + name)
            # The Windows 10 Edition hosts aren't in the Wine archive: build each against this staged runtime, pinned
            # to its ntdll like the archive's hosts. Release signing gives them their entitlements (the FEX one also
            # Wine's provisioning profile and cross-architecture entitlement, sign_release_app.py).
            host_env = {key: value for key, value in os.environ.items() if key != 'BOM_COMPILED_ICON_CACHE'}
            if icon_cache:
                host_env['BOM_COMPILED_ICON_CACHE'] = str(icon_cache.resolve())
            run([sys.executable, ROOT / 'scripts/build-game-host.py', '--engine-root', destination,
                 '--output-root', backend / 'artifacts', '--relative-runtime', '--uwp-only', '--architecture', arch],
                env=host_env)
            # Minecraft Dungeons and Dungeons II hosts, each once its icon is in the compiled-icon cache
            run([sys.executable, ROOT / 'scripts/build-game-host.py', '--engine-root', destination,
                 '--output-root', backend / 'artifacts', '--relative-runtime', '--dungeons', '--architecture', arch],
                env=host_env)
            uwp_host = backend / 'artifacts' / ('MinecraftUWPFEXGameHost.app' if arch == 'arm64' else 'MinecraftUWPGameHost.app')
            uwp_host = uwp_host / 'Contents/MacOS/MinecraftGameHost'
            configuration = plistlib.loads((uwp_host.parent.parent / 'Resources/WineRuntime.plist').read_bytes())
            if ((uwp_host.parent / configuration['wine']).resolve() != (destination / 'bin/wine').resolve()
                    or digest((uwp_host.parent / configuration['ntdll']).resolve()) != configuration['sha256']):
                raise RuntimeError('The Windows 10 Edition host does not match the staged runtime.')
            report['runtimes'][arch] = {'archiveSHA256': pin['sha256'], 'recordSHA256': digest(destination / '.blockintosh-runtime.json'), 'payloadVerified': True, 'hostsMatched': True, 'signatureChecks': signatures}
            print('Staged pinned Wine', launcher_metalsharp.VERSION, 'and matched hosts:', arch, flush=True)
        resources = ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS/Resources'
        for asset in resources.iterdir():
            if asset.is_file() and asset.name != '.DS_Store':
                shutil.copy2(asset, contents / 'Resources' / asset.name)
        # No cache (release CI): compile the Icon Composer source with this Xcode's actool.
        icon_env = {key: value for key, value in os.environ.items() if key != 'BOM_COMPILED_ICON_CACHE'}
        if icon_cache:
            icon_env['BOM_COMPILED_ICON_CACHE'] = str(icon_cache.resolve())
        compile_icon(resources / 'blockintosh.icon', contents / 'Resources', 'blockintosh', work / 'icon.plist', env=icon_env)
        shutil.copy2(contents / 'Resources/blockintosh.icns', contents / 'Resources/BedrockOnMacOS.icns')
        shutil.copy2(ROOT / 'news/launcher.json', contents / 'Resources/launcher-news.json')
        info = plistlib.loads((base / 'Contents/Info.plist').read_bytes())
        for key in list(info):
            if key.startswith('SU') or key in ('BlockintoshCanonicalAppName', 'BlockintoshDiagnosticBuild'):
                del info[key]
        info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher.feature-debug', CFBundleName='Blockintosh Debug',
                    CFBundleDisplayName='Blockintosh Debug', CFBundleShortVersionString=release['version'],
                    CFBundleVersion=release['build'], BlockintoshReleaseChannel='development',
                    BlockintoshFeatureDebugBuild=True, BlockintoshLocalTestCandidate=True,
                    LSMinimumSystemVersion=release['minimumMacOS'])
        if production:
            for key in list(info):
                if key.startswith('Blockintosh') and any(word in key for word in ('Debug', 'Diagnostic', 'Test')):
                    del info[key]
            info.update(CFBundleIdentifier='dev.bedrockonmacos.launcher', CFBundleName='Blockintosh',
                        CFBundleDisplayName='Blockintosh', BlockintoshReleaseChannel=release['channel'],
                        BlockintoshCanonicalAppName='Blockintosh.app', BlockintoshUnifiedAuth=True,
                        # The engine finds a phone for passkey sign-in over Bluetooth;
                        # macOS attributes that access to this app and needs a usage string.
                        NSBluetoothAlwaysUsageDescription='Blockintosh uses Bluetooth to find your phone when you sign in to Microsoft with a passkey saved on it.')
            from build_updater import configure_updater
            configure_updater(info, ROOT / 'artifacts/sparkle/public-key.txt',
                              'https://raw.githubusercontent.com/multision/blockintosh-releases/main/updates/appcast.xml')
        info.update(plistlib.loads((work / 'icon.plist').read_bytes()))
        info['CFBundleIconFile'] = 'BedrockOnMacOS.icns'
        # nxm:// links: Nexus Mods' Mod Manager Download for Minecraft Dungeons II mods (scripts/launcher_nexus.py)
        info['CFBundleURLTypes'] = [{'CFBundleURLName': 'Nexus Mods download', 'CFBundleURLSchemes': ['nxm'],
                                     'CFBundleTypeRole': 'Viewer'},
                                    {'CFBundleURLName': 'Blockintosh quick launch', 'CFBundleURLSchemes': ['blockintosh'],
                                     'CFBundleTypeRole': 'Viewer'}]
        (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
        manifest = json.loads((backend / 'bundle.json').read_text())
        manifest.update(release, channel='development', diagnosticBuild=False, featureDebugBuild=True,
                        localTestCandidate=True, engine=launcher_metalsharp.RUNTIME_NAME + '-x86_64', metalsharpVersion=lock['metalsharp_blockintosh']['metalsharpVersion'],
                        graphics='bundled-gptk3-and-gptk4-beta4')
        if production:
            for key in list(manifest):
                if any(word in key.lower() for word in ('debug', 'diagnostic', 'localtest')):
                    del manifest[key]
            manifest.pop('unifiedAuthTest', None)
            manifest.update(channel=release['channel'], arkeAutomaticSettings=True, arkeShutdownCleanup=True,
                            unifiedAuth=True, unifiedAuthProtocol=1)
            proxy = ROOT / 'artifacts/arke-bridge'
            bridge = json.loads((proxy / 'arke-bridge-debug.json').read_text())
            pins = {p.relative_to(ROOT).as_posix(): digest(p) for p in (ROOT / 'native/arke_bridge').glob('*') if p.is_file()}
            if bridge.get('sourceSHA256') != pins or bridge['proxySHA256'] != digest(proxy / 'bomarkehk.dll'):
                raise RuntimeError('Rebuild the Arke bridge from the current source before packaging.')
            (backend / 'artifacts/arke-bridge').mkdir(exist_ok=True)
            shutil.copy2(proxy / 'bomarkehk.dll', backend / 'artifacts/arke-bridge/bomarkehk.dll')
            (backend / 'arke-bridge-debug.json').write_text(json.dumps(bridge, indent=2) + '\n')
        (backend / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
        (contents / 'Resources/build-input-sha256.json').write_text(json.dumps(inputs(ROOT), indent=2) + '\n')
        for path in backend.rglob('*'):
            if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(backend)):
                raise RuntimeError('Broken or external backend link: ' + str(path))
        inventory = {p.relative_to(backend).as_posix(): digest(p) for p in sorted(backend.rglob('*'))
                     if p.is_file() and not p.is_symlink() and p.name != 'payload-sha256.json'}
        (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
        run(['/usr/bin/codesign', '--force', '--sign', '-', app])
        run(['/usr/bin/codesign', '--verify', '--strict', app])
        deep = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(app)], capture_output=True, text=True)
        report['deepSignatureCheck'] = {'exitCode': deep.returncode, 'detail': deep.stderr.strip()}
        if production and deep.returncode:
            raise RuntimeError('Production app signature failed: ' + deep.stderr.strip())
        report['launcherSHA256'] = digest(contents / 'MacOS/BedrockOnMacOS')
        report['published'] = False
        app.rename(output)
    report_path = output.with_suffix('.validation.json')
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(output, flush=True)
    print(report_path, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-app', type=Path, default=Path('/Applications/Blockintosh.app'))
    parser.add_argument('--products', type=Path, default=ROOT / 'artifacts/debug74-products')
    parser.add_argument('--archive-directory', type=Path, default=Path.home() / 'Downloads')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/Blockintosh-0.6.7-Debug.app')
    parser.add_argument('--icon-cache', type=Path, default=ROOT / 'artifacts/release-066/compiled-icon-cache')
    args = parser.parse_args()
    assemble(args.base_app.resolve(), args.products.resolve(), args.archive_directory.resolve(), args.output, args.icon_cache)
