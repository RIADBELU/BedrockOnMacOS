"""Proof of concept: run Minecraft for iOS natively on macOS as a Mac Catalyst app with PearRuntime.

Not wired into the launcher yet. Takes an IPA kept by launcher_ios_acquire.py (decrypted and checked), and:

  build    compiles PearRuntime (pinned revision, without its GL/ANGLE module) as a Mac Catalyst dylib
  prepare  unpacks the IPA, rewrites every binary's platform to Mac Catalyst, patches Info.plist and signs ad hoc
  launch   starts the prepared game with PearRuntime inserted, its own home, Keychain folder and log

No Wine, Rosetta, FEX or graphics translation is involved: Minecraft for iOS is arm64 and renders with Metal.
See docs/ios-backend-phase1.md.
"""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile

import launcher_ios_acquire as acquire
from launcher_paths import DATA, PACKAGED, ROOT as BACKEND_ROOT

RUNTIME_REPOSITORY = 'https://github.com/denizomer10/PearRuntime.git'
# The Objective-C++ runtime that ran Minecraft in PearSilicon's 2026-11-13 test; upstream has since dropped Catalyst.
RUNTIME_COMMIT = 'f25e65e12f839556b0df04884e398695846a276a'
RUNTIME_MODULES = ('core', 'input', 'graphics', 'graphics-metal', 'device', 'storage', 'services', 'performance')
CATALYST_TARGET = 'arm64-apple-ios15.0-macabi'
CATALYST_MINIMUM = '15.0'
IOS_SUPPORT = '/System/iOSSupport'
STATE = DATA / 'ios'
# A packaged app carries PearRuntime, built at packaging and signed with the app (scripts/package-native-backend.py);
# a development copy builds its own into the data folder (`build`).
BUNDLED_RUNTIME = BACKEND_ROOT / 'runtime' / 'pearruntime'
RUNTIME = BUNDLED_RUNTIME if PACKAGED else STATE / 'runtime' / RUNTIME_COMMIT[:12]
APPS = STATE / 'apps'
HOMES = STATE / 'homes'
# The Xcode to build with when it isn't the selected developer directory (DEVELOPER_DIR), e.g. one on another volume.
XCODE = os.environ.get('BOM_XCODE')
# Blockintosh's own runtime sources, compiled into the same dylib: the no-GL stubs, diagnostics and fixes.
BLOCKINTOSH_SOURCES = Path(__file__).resolve().parents[1] / 'native/ios_runtime'
LINK_FRAMEWORKS = ('Foundation', 'UIKit', 'GameController', 'QuartzCore', 'Metal', 'CoreGraphics', 'Security',
                   'AppKit', 'AudioToolbox')


def tool_env():
    env = dict(os.environ)
    if XCODE and Path(XCODE).is_dir():
        env['DEVELOPER_DIR'] = XCODE
    return env


def run(command, **options):
    return subprocess.run([str(part) for part in command], check=True, env=tool_env(), **options)


def xcrun(*arguments):
    return subprocess.run(['xcrun', *arguments], check=True, env=tool_env(), capture_output=True,
                          text=True).stdout.strip()


# PearRuntime


def build_runtime(source=None, destination=None):
    """Compile PearRuntime at RUNTIME_COMMIT into `destination` (RUNTIME by default). `source` is an existing checkout
    of that commit."""
    destination = Path(destination) if destination else RUNTIME
    work = Path(tempfile.mkdtemp(prefix='pearruntime-'))
    try:
        if source is None:
            source = work / 'source'
            run(['git', 'init', '-q', source])
            run(['git', '-C', source, 'fetch', '-q', '--depth', '1', RUNTIME_REPOSITORY, RUNTIME_COMMIT])
            run(['git', '-C', source, 'checkout', '-q', 'FETCH_HEAD'])
        source = Path(source)
        head = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout
        if head.strip() != RUNTIME_COMMIT:
            raise SystemExit('PearRuntime checkout is %s, not the pinned %s' % (head.strip(), RUNTIME_COMMIT))
        sdk = xcrun('--sdk', 'macosx', '--show-sdk-path')
        frameworks = sdk + IOS_SUPPORT + '/System/Library/Frameworks'
        compiler = xcrun('--find', 'clang++')
        version = (source / 'VERSION').read_text().strip() + '+blockintosh'
        common = ['-target', CATALYST_TARGET, '-isysroot', sdk, '-iframework', frameworks, '-I', source / 'include',
                  '-std=c++17', '-fobjc-arc', '-O2', '-mcpu=apple-m1', '-fno-omit-frame-pointer',
                  '-DPEAR_RUNTIME_VERSION="%s"' % version]
        objects = work / 'objects'
        objects.mkdir()
        run([compiler, '-x', 'c++', '-target', CATALYST_TARGET, '-isysroot', sdk, '-O2', '-I', source / 'include',
             '-std=c++17', '-c', source / 'modules/device/DeviceProfile.mm', '-o', objects / 'DeviceProfile.o'])
        jobs = []
        units = [(module, path) for module in RUNTIME_MODULES for path in sorted((source / 'modules' / module).glob('*.mm'))
                 if path.name != 'DeviceProfile.mm'] + \
                [('blockintosh', path) for path in sorted(BLOCKINTOSH_SOURCES.glob('*.mm'))]
        for module, path in units:
            jobs.append(subprocess.Popen([str(part) for part in [
                compiler, *common, '-DPEAR_RUNTIME_MODULE="%s"' % module, '-include', 'PearRuntime.h', '-c', path,
                '-o', objects / ('%s-%s.o' % (module, path.stem))]], env=tool_env()))
            if len(jobs) >= os.cpu_count():
                if jobs.pop(0).wait():
                    raise SystemExit('PearRuntime failed to compile')
        if any(job.wait() for job in jobs):
            raise SystemExit('PearRuntime failed to compile')
        output = work / 'out'
        output.mkdir()
        links = [item for name in LINK_FRAMEWORKS for item in ('-framework', name)]
        run([compiler, '-target', CATALYST_TARGET, '-isysroot', sdk, '-iframework', frameworks, '-dynamiclib',
             '-Wl,-undefined,dynamic_lookup', '-Wl,-dead_strip', '-fobjc-arc', *links,
             '-install_name', '@rpath/libPearRuntime.dylib', '-o', output / 'libPearRuntime.dylib',
             *sorted(objects.glob('*.o'))])
        run([compiler, '-target', CATALYST_TARGET, '-isysroot', sdk, '-dynamiclib',
             '-Wl,-reexport_library,%s/usr/lib/libc++.1.tbd' % sdk, '-install_name', '@rpath/libcxxcompat.dylib',
             '-o', output / 'libcxxcompat.dylib', source / 'compat/cxxcompat.cpp'])
        undefined = subprocess.run(['nm', '-u', str(output / 'libPearRuntime.dylib')], capture_output=True,
                                   text=True).stdout.split()
        missing = [name for name in undefined if re.search(r'Pear', name)]
        if missing:
            raise SystemExit('PearRuntime still needs symbols from a module that was left out: %s' % missing)
        for library in output.glob('*.dylib'):
            run(['codesign', '--force', '--sign', '-', library], capture_output=True)
        shutil.copyfile(source / 'LICENSE', output / 'LICENSE.PearRuntime')
        (output / 'build.json').write_text(json.dumps(
            {'repository': RUNTIME_REPOSITORY, 'commit': RUNTIME_COMMIT, 'modules': RUNTIME_MODULES,
             'version': version, 'sdk': sdk, 'target': CATALYST_TARGET}, indent=2) + '\n')
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            shutil.rmtree(destination)
        shutil.move(str(output), destination)
        return destination
    finally:
        shutil.rmtree(work, ignore_errors=True)


# Preparing the app


def mach_o_files(bundle):
    for path in sorted(bundle.rglob('*')):
        if path.is_file() and not path.is_symlink() and path.stat().st_size >= 4096:
            with open(path, 'rb') as file:
                if file.read(4) in acquire.MACH_O_MAGICS:
                    yield path


def to_catalyst(binary):
    """Rewrite a binary's platform to Mac Catalyst, keeping the SDK version it was built with."""
    shown = subprocess.run(['xcrun', 'vtool', '-show-build', str(binary)], capture_output=True, text=True,
                           env=tool_env()).stdout
    sdk = re.search(r'\bsdk\s+(\d+(?:\.\d+)*)', shown)
    sdk = sdk.group(1) if sdk and sdk.group(1) != 'n/a' else '18.0'
    subprocess.run(['codesign', '--remove-signature', str(binary)], capture_output=True)
    rewritten = binary.with_name(binary.name + '.catalyst')
    run(['xcrun', 'vtool', '-set-build-version', 'maccatalyst', CATALYST_MINIMUM, sdk, '-replace',
         '-output', rewritten, binary], capture_output=True)
    # ipsw's repacked IPA and vtool's output both drop execute bits; every binary in an app bundle needs them.
    os.chmod(rewritten, 0o755)
    os.replace(rewritten, binary)
    return sdk


def patch_info_plist(bundle):
    path = bundle / 'Info.plist'
    info = plistlib.loads(path.read_bytes())
    info['CFBundleSupportedPlatforms'] = ['MacOSX']
    info['DTPlatformName'] = 'macosx'
    info['LSMinimumSystemVersion'] = '15.0'
    info.pop('UIRequiredDeviceCapabilities', None)
    info.setdefault('GCSupportsControllerUserInteraction', True)
    info.setdefault('GCSupportedGameControllers', [{'ProfileName': 'ExtendedGamepad'},
                                                   {'ProfileName': 'MicroGamepad'}])
    info['LSApplicationCategoryType'] = 'public.app-category.games'
    info['GCSupportsGameMode'] = True
    path.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))


def prepare(ipa=None):
    """Unpack a kept, decrypted IPA into DATA/ios/apps/<version>/ as a signed Mac Catalyst app."""
    if ipa is None:
        kept = acquire.installed()
        if not kept:
            raise SystemExit('No Minecraft IPA is kept yet. Run launcher_ios_acquire.py acquire first.')
        ipa = max(kept, key=lambda entry: [int(part) for part in entry['version'].split('.')])['path']
    details = acquire.require_decrypted(ipa)
    APPS.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.prepare-', dir=APPS))
    try:
        with zipfile.ZipFile(ipa) as archive:
            acquire.safe_members(archive)
        run(['ditto', '-x', '-k', '--noacl', ipa, staging], capture_output=True)
        bundle = staging / details['bundle']
        for leftover in ('SC_Info', '_CodeSignature', 'embedded.mobileprovision'):
            target = bundle / leftover
            shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink(missing_ok=True)
        binaries = {}
        for binary in mach_o_files(bundle):
            binaries[str(binary.relative_to(bundle))] = to_catalyst(binary)
        patch_info_plist(bundle)
        # Inside out: libraries and frameworks first, the app last. Ad hoc and without the hardened runtime, as
        # PearSilicon does, so PearRuntime can be inserted at launch.
        nested = sorted({path for path in bundle.glob('Frameworks/*') if path.suffix in ('.framework', '.dylib')})
        for item in nested:
            run(['codesign', '--force', '--sign', '-', '--timestamp=none', item], capture_output=True)
        run(['codesign', '--force', '--sign', '-', '--timestamp=none', bundle], capture_output=True)
        run(['codesign', '--verify', '--deep', '--strict', bundle], capture_output=True)
        (staging / 'prepared.json').write_text(json.dumps(
            dict(details, ipaSHA256=acquire.sha256(ipa), binaries=binaries, prepared=int(time.time())), indent=2)
            + '\n')
        target = APPS / details['version']
        if target.exists():
            shutil.rmtree(target)
        os.rename(staging, target)
        return target / details['bundle']
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


# Launching


def launch_environment(app, home, runtime=RUNTIME, extra=()):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('DYLD_', 'PEAR_', 'BOM_', 'PYTHON'))}
    for folder in ('Documents', 'Library/Preferences', 'Library/Caches', 'tmp', 'keychain'):
        (home / folder).mkdir(parents=True, exist_ok=True)
    frameworks, libraries = IOS_SUPPORT + '/System/Library/Frameworks', IOS_SUPPORT + '/usr/lib'
    env.update({
        'DYLD_INSERT_LIBRARIES': str(runtime / 'libPearRuntime.dylib'),
        'DYLD_FRAMEWORK_PATH': frameworks, 'DYLD_FALLBACK_FRAMEWORK_PATH': frameworks,
        'DYLD_LIBRARY_PATH': libraries, 'DYLD_FALLBACK_LIBRARY_PATH': '%s:%s' % (libraries, runtime),
        'HOME': str(home), 'CFFIXED_USER_HOME': str(home), 'TMPDIR': str(home / 'tmp') + '/',
        'PEAR_HOME_DIR': str(home), 'PEAR_SUPPORT_ROOT': str(home / 'keychain'),
        'PEAR_KEYCHAIN_DIR': str(home / 'keychain'), 'PEAR_LOG_FILE': str(home / 'pearruntime.log'),
        # Minecraft has its own keyboard, mouse and controller support: native pointer lock, no keymapping or
        # virtual gamepad (PearSilicon's working Minecraft profile). No mouse-to-touch fallback either: Catalyst
        # already sends its clicks as pointer touches, and a synthetic finger (when a click's own touch was late)
        # put the game in touch mode, hiding the cursor and asking for the pointer lock on the menus.
        'PEAR_ALLOW_POINTER_LOCK': '1', 'PEAR_NO_BACKGROUND_EXIT': '1',
        'PEAR_CONTROLLER_COMPAT': '1', 'PEAR_CONTROLLER_REPLAY': '1',
        # The game fills the whole window under a transparent title bar. PearRuntime's default moves the game's view
        # below the title bar, but Catalyst keeps sizing the game for the whole window, so the game drew a title bar
        # taller than its view and its bottom edge was cut off.
        'PEAR_KEEP_TITLEBAR_OVERLAP': '1',
    })
    env.update(dict(extra))
    return env


def launch(app=None, profile='poc', wait=None, extra=()):
    if app is None:
        prepared = sorted(APPS.glob('*/Payload/*.app'), key=lambda path: [int(part) for part in
                                                                          path.parents[1].name.split('.')])
        if not prepared:
            raise SystemExit('Nothing is prepared yet. Run `prepare` first.')
        app = prepared[-1]
    app = Path(app)
    if not (RUNTIME / 'libPearRuntime.dylib').is_file():
        raise SystemExit('PearRuntime is not built yet. Run `build` first.')
    executable = app / plistlib.loads((app / 'Info.plist').read_bytes())['CFBundleExecutable']
    home = HOMES / profile
    env = launch_environment(app, home, extra=extra)
    log = home / 'launch.log'
    # Each launch starts fresh logs and keeps the previous launch's beside them, so they never grow without bound.
    for current in (log, Path(env['PEAR_LOG_FILE'])):
        if current.is_file():
            current.replace(current.with_name(current.stem + '.previous' + current.suffix))
    with open(log, 'wb') as output:
        output.write(('\n=== %s launch %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), executable)).encode())
        output.flush()
        child = subprocess.Popen([str(executable)], cwd=str(app), env=env, stdin=subprocess.DEVNULL,
                                 stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    (home / 'game.pid').write_text(str(child.pid))
    if wait:
        try:
            returncode = child.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            returncode = None
        return {'pid': child.pid, 'running': returncode is None, 'returncode': returncode, 'log': str(log),
                'runtimeLog': env['PEAR_LOG_FILE'], 'home': str(home)}
    return {'pid': child.pid, 'log': str(log), 'home': str(home)}


def stop(profile='poc'):
    pid_file = HOMES / profile / 'game.pid'
    if not pid_file.is_file():
        return False
    try:
        os.killpg(int(pid_file.read_text()), signal.SIGTERM)
    except (ProcessLookupError, ValueError):
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build')
    build.add_argument('--source', type=Path, help='An existing PearRuntime checkout of the pinned commit')
    build.add_argument('--output', type=Path, help='Where to put the built runtime (packaging); the data folder by default')
    get = commands.add_parser('prepare')
    get.add_argument('ipa', nargs='?')
    start = commands.add_parser('launch')
    start.add_argument('--app', type=Path)
    start.add_argument('--profile', default='poc')
    start.add_argument('--wait', type=float, help='Seconds to wait and report whether the game is still running')
    start.add_argument('--env', action='append', default=[], help='Extra KEY=VALUE for the game')
    end = commands.add_parser('stop')
    end.add_argument('--profile', default='poc')
    arguments = parser.parse_args(argv)
    if arguments.command == 'build':
        result = str(build_runtime(arguments.source, arguments.output))
    elif arguments.command == 'prepare':
        result = str(prepare(arguments.ipa))
    elif arguments.command == 'launch':
        result = launch(arguments.app, arguments.profile, arguments.wait,
                        [item.split('=', 1) for item in arguments.env])
    else:
        result = stop(arguments.profile)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
