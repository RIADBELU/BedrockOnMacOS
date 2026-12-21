"""Build a native app that owns Minecraft's Wine process and Game Mode opt-in."""
import hashlib
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
from build_icons import compile_icon
from launcher_paths import ENGINE as ENGINE_ID, engine_root

ROOT = Path(__file__).resolve().parents[1]
ENGINE = engine_root(ENGINE_ID)
RUNTIME = ENGINE / 'lib/wine/x86_64-unix/ntdll.so'
BUNDLE = ROOT / 'artifacts/MinecraftGameHost.app'
RESOURCES = ROOT / 'native/MinecraftGameHost/Resources'
UWP_BUNDLE_NAME = 'MinecraftUWPGameHost.app'
UWP_FEX_BUNDLE_NAME = 'MinecraftUWPFEXGameHost.app'
# Hosts this run built, checked together once built (check_identities)
BUILT = []


# A FEX host for a MetalSharp Wine signed with the cross-architecture entitlement (Blockintosh Wine): that
# Wine's loader execs the host with 4K pages, which the kernel allows only for an entitled binary. Set
# BOM_FEX_HOST_SIGN_IDENTITY, BOM_FEX_HOST_PROFILE (the Wine's provisioning profile) and
# BOM_FEX_HOST_BUNDLE_ID (its App ID's bundle ID) to sign arm64 hosts like the Wine's loaders.
FEX_SIGNING = {key: os.environ.get('BOM_FEX_HOST_' + key) for key in ('SIGN_IDENTITY', 'PROFILE', 'BUNDLE_ID')}
# Set when this Mac's Developer ID identity isn't one the runtime's profile lists (see derive_fex_signing).
UNCOVERED_IDENTITY = []


def profile_app_id(profile):
    decoded = plistlib.loads(subprocess.run(['security', 'cms', '-D', '-i', str(profile)],
                                            check=True, capture_output=True).stdout)
    return decoded['Entitlements']['com.apple.application-identifier']


def derive_fex_signing(engine):
    """Without BOM_FEX_HOST_*: sign like the runtime's own loaders when this Mac can, with its Developer ID identity
    (build_signing.identity) and the provisioning profile inside the runtime's Blockintosh Wine.app, whose App ID's
    bundle ID the host takes. Unsigned, an arm64 host can't run under that Wine (it execs hosts with 4K pages)."""
    if all(FEX_SIGNING.values()):
        return
    profile = Path(engine).resolve() / 'Blockintosh Wine.app/Contents/embedded.provisionprofile'
    if not profile.is_file():
        return
    from build_signing import covering_identity, identity
    signer = covering_identity(profile) or identity()
    if signer == '-':
        return
    if covering_identity(profile) is None:
        print('warning: this Mac\'s Developer ID certificate is not one ' + profile.parent.parent.name + '\'s provisioning '
              'profile lists, so it cannot sign a FEX host that runs (macOS kills it).', flush=True)
        UNCOVERED_IDENTITY.append(signer)
        return
    FEX_SIGNING.update(SIGN_IDENTITY=signer, PROFILE=str(profile), BUNDLE_ID=profile_app_id(profile).split('.', 1)[1])


def sign_fex_host(bundle):
    import tempfile
    profile = Path(FEX_SIGNING['PROFILE'])
    appid = profile_app_id(profile)
    if not appid.endswith('.' + FEX_SIGNING['BUNDLE_ID']):
        raise SystemExit(f'Profile App ID {appid} does not match {FEX_SIGNING["BUNDLE_ID"]}.')
    team = appid.split('.', 1)[0]
    shutil.copy2(profile, bundle / 'Contents/embedded.provisionprofile')
    entitlements = {key: True for key in (
        'com.apple.security.cs.allow-jit', 'com.apple.security.cs.allow-unsigned-executable-memory',
        'com.apple.security.cs.disable-executable-page-protection', 'com.apple.security.cs.disable-library-validation',
        'com.apple.security.cs.allow-dyld-environment-variables', 'com.apple.developer.cross-architecture-support')}
    entitlements.update({'com.apple.application-identifier': appid, 'com.apple.developer.team-identifier': team})
    with tempfile.NamedTemporaryFile(suffix='.entitlements', delete=False) as handle:
        handle.write(plistlib.dumps(entitlements))
    try:
        subprocess.run(['codesign', '--force', '--sign', FEX_SIGNING['SIGN_IDENTITY'], '--timestamp', '-o', 'runtime',
                        '--entitlements', handle.name, str(bundle)], check=True)
    finally:
        os.unlink(handle.name)


# The x86_64 loader's reservations the host can reproduce (native/MinecraftGameHost/main.c)
LOW_RESERVE = (0x1000, 0x1fffff000)
TOP_DOWN_RESERVE = (0x7ff000000000, 0x1ff0000)


def loader_segments(loader):
    """{segment name: (vmaddr, vmsize)} of a Mach-O, from otool."""
    output = subprocess.run(['/usr/bin/otool', '-l', str(loader)], check=True, capture_output=True, text=True).stdout
    segments, name, address = {}, None, None
    for line in output.splitlines():
        fields = line.split()
        if fields[:1] == ['segname']:
            name = fields[1]
        elif fields[:1] == ['vmaddr'] and name:
            address = int(fields[1], 16)
        elif fields[:1] == ['vmsize'] and name and address is not None:
            segments[name] = (address, int(fields[1], 16))
            name = address = None
    return segments


def loader_reserves_top_down(engine):
    """Whether the runtime's x86_64 loader (the one ntdll execs, lib/wine/x86_64-unix/wine) reserves the top-down
    range as well as the low one. A loader with other reservations fails the build: the host would not match it."""
    loader = Path(engine) / 'lib/wine/x86_64-unix/wine'
    if not loader.is_file():
        raise SystemExit('The Wine runtime has no x86_64 loader to match: ' + str(loader))
    reserved = {name: span for name, span in loader_segments(loader).items() if name.startswith('WINE_')}
    if reserved.get('WINE_RESERVE') != LOW_RESERVE or set(reserved) - {'WINE_RESERVE', 'WINE_TOP_DOWN'} or \
            reserved.get('WINE_TOP_DOWN', TOP_DOWN_RESERVE) != TOP_DOWN_RESERVE:
        raise SystemExit('The Wine loader reserves ' + ', '.join(f'{name} {start:#x}+{size:#x}' for name, (start, size)
                                                                in sorted(reserved.items())) +
                         '; update native/MinecraftGameHost/main.c to match it.')
    return 'WINE_TOP_DOWN' in reserved


def build_bundle(bundle, name, identifier, icon_name, digest, *, engine=ENGINE, relative=False, architecture='x86_64',
                 icon_env=None):
    fex_signed = architecture == 'arm64' and all(FEX_SIGNING.values())
    if fex_signed:
        identifier = FEX_SIGNING['BUNDLE_ID']
    contents = bundle / 'Contents'
    binary = contents / 'MacOS/MinecraftGameHost'
    binary.parent.mkdir(parents=True, exist_ok=True)
    resources = contents / 'Resources'
    resources.mkdir(exist_ok=True)
    info = {'CFBundleIdentifier': identifier,
            'CFBundleName': name, 'CFBundleDisplayName': name,
            'CFBundleExecutable': binary.name, 'CFBundlePackageType': 'APPL',
            'CFBundleShortVersionString': '0.1.0', 'CFBundleVersion': '3',
            'LSMinimumSystemVersion': '15.0' if architecture == 'arm64' else '14.0', 'NSHighResolutionCapable': True,
            'LSApplicationCategoryType': 'public.app-category.games',
            'LSSupportsGameMode': True, 'GCSupportsGameMode': True,
            'BlockintoshPreserveApplicationIcon': True}
    unix_arch = 'aarch64' if architecture == 'arm64' else 'x86_64'
    runtime = engine / ('lib/wine/' + unix_arch + '-unix/ntdll.so')
    runtime_path = os.path.relpath(runtime, binary.parent) if relative else str(runtime)
    wine_path = os.path.relpath(engine / 'bin/wine', binary.parent) if relative else str(engine / 'bin/wine')
    (resources / 'WineRuntime.plist').write_bytes(plistlib.dumps({
        'wine': wine_path, 'ntdll': runtime_path, 'sha256': digest, 'architecture': architecture}))
    icon_info = resources / 'app-icon-info.plist'
    compile_icon(RESOURCES / (icon_name + '.icon'), resources, icon_name, icon_info, env=icon_env)
    compiled_icon = resources / (icon_name + '.icns')
    if not compiled_icon.is_file() or not (resources / 'Assets.car').is_file() or not icon_info.is_file():
        raise RuntimeError('Icon Composer compilation did not produce the required game container icon assets.')
    info.update(plistlib.loads(icon_info.read_bytes()))
    # Keep the legacy resource name for older macOS releases.
    shutil.copy2(compiled_icon, resources / 'MinecraftGameHost.icns')
    info['CFBundleIconFile'] = 'MinecraftGameHost.icns'
    (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
    # ARM64 Wine uses x18 for the Windows TEB. Match its loader's SDK 12
    # build version so macOS preserves that register across system calls.
    if architecture == 'arm64':
        layout = ['-Wl,-platform_version,macos,15.0,12.0']
    else:
        top_down = loader_reserves_top_down(engine)
        layout = ['-Wl,-no_pie', '-Wl,-pagezero_size,0x1000', '-Wl,-image_base,0x200000000',
                  '-Wl,-segaddr,WINE_RESERVE,0x1000', '-DBOM_TOP_DOWN_RESERVE=' + ('1' if top_down else '0')]
        if top_down:
            layout.append('-Wl,-segaddr,WINE_TOP_DOWN,0x7ff000000000')
    subprocess.run(['xcrun', 'clang', '-arch', architecture, '-mmacosx-version-min=' + ('15.0' if architecture == 'arm64' else '14.0'),
                    '-Wall', '-Wextra', '-Wno-deprecated-declarations',
                    *layout,
                    '-Wl,-exported_symbol,_wine_main_preload_info',
                    '-Wl,-sectcreate,__TEXT,__info_plist,' + str(contents / 'Info.plist'),
                    '-DBOM_NTDLL_PATH="' + runtime_path + '"',
                    '-DBOM_NTDLL_SHA256="' + digest + '"',
                    str(ROOT / 'native/MinecraftGameHost/main.c'), '-o', str(binary)], check=True)
    if fex_signed:
        sign_fex_host(bundle)
    else:
        subprocess.run(['codesign', '--force', '--sign', '-', str(bundle)], check=True)
    subprocess.run(['codesign', '--verify', '--strict', str(bundle)], check=True)
    subprocess.run([str(binary), '--verify'], check=True)
    BUILT.append((bundle, engine, architecture == 'x86_64' or fex_signed))
    print(bundle)


def check_identities(skip=False):
    """Run each built host on a real Windows program and fail the build if Wine took the process away from it
    (scripts/game_host_identity.py), as Blockintosh Wine 9.0's Rosetta AVX re-exec did. One scratch prefix per runtime."""
    import tempfile
    from game_host_identity import HostIdentityError, check
    if skip or os.environ.get('BOM_SKIP_HOST_IDENTITY_CHECK') == '1':
        print('Skipped the game host identity check.', flush=True)
        return
    prefixes = {}
    with tempfile.TemporaryDirectory(prefix='bom-host-identity-prefixes-') as scratch:
        try:
            for bundle, engine, runnable in BUILT:
                if not runnable:
                    # macOS kills an ad-hoc arm64 host under this Wine; release signing signs it and checks it again
                    print('Identity check skipped for ' + bundle.name + ': not signed with the Wine profile yet.', flush=True)
                    continue
                prefix = prefixes.setdefault(engine, Path(scratch) / str(len(prefixes)))
                check(bundle / 'Contents/MacOS/MinecraftGameHost', engine / 'bin/wine', prefix=prefix)
                print('Game host identity verified: ' + bundle.name + ' stays the game\'s process under Wine.', flush=True)
        except HostIdentityError as error:
            raise SystemExit('Game host identity check failed: ' + str(error)) from None
        finally:
            for engine, prefix in prefixes.items():
                subprocess.run([str(engine / 'bin/wineserver'), '-w'], env=dict(os.environ, WINEPREFIX=str(prefix)),
                               capture_output=True, timeout=60)


# Minecraft Dungeons, Dungeons II and Legends: their own Dock apps per lane, named as launcher_dungeons.HOST_NAMES names them
DUNGEONS_HOSTS = (('dungeons', 'Minecraft Dungeons', 'dev.bedrockonmacos.dungeons', 'dungeonscontainer'),
                  ('dungeons2', 'Minecraft Dungeons II', 'dev.bedrockonmacos.dungeons2', 'dungeons2container'),
                  ('legends', 'Minecraft Legends', 'dev.bedrockonmacos.legends', 'legendscontainer'))


def icon_compilable(name, env):
    """An icon that this build can compile: in the compiled-icon cache for its current source, or with actool."""
    from build_icons import source_hash
    cache = env.get('BOM_COMPILED_ICON_CACHE')
    if cache:
        record = Path(cache) / name / 'manifest.json'
        import json
        return record.is_file() and json.loads(record.read_text()).get('sourceSHA256') == source_hash(RESOURCES / (name + '.icon'))
    return subprocess.run(['xcrun', '--find', 'actool'], capture_output=True).returncode == 0


def build_dungeons_hosts(args, digest):
    import launcher_dungeons
    lane = 'fex' if args.architecture == 'arm64' else 'rosetta'
    if args.architecture == 'arm64':
        derive_fex_signing(args.engine_root)
    for game, name, identifier, icon in DUNGEONS_HOSTS:
        bundle = args.output_root / launcher_dungeons.HOST_NAMES[(game, lane)]
        if not icon_compilable(icon, os.environ):
            # The launcher runs the game under Wine directly without its host.
            print('Skipped ' + bundle.name + ': ' + icon + '.icon needs compiling first (scripts/build-icon-cache.py '
                  '--icon ' + icon + ' on a Mac with Xcode 27, then commit assets/compiled-icon-cache).', flush=True)
            continue
        build_bundle(bundle, name, identifier + ('.fex' if lane == 'fex' else ''), icon, digest, engine=args.engine_root,
                     relative=args.relative_runtime, architecture=args.architecture)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-root', type=Path, default=ENGINE)
    parser.add_argument('--output-root', type=Path, default=ROOT / 'artifacts')
    parser.add_argument('--relative-runtime', action='store_true')
    parser.add_argument('--architecture', choices=('x86_64', 'arm64'), default='x86_64')
    parser.add_argument('--dungeons', action='store_true',
                        help='build only the Minecraft Dungeons and Dungeons II hosts for the architecture '
                             '(scripts/launcher_dungeons.py), each when its icon can be compiled')
    parser.add_argument('--uwp-only', action='store_true',
                        help='build only the Windows 10 Edition host (release assembly, whose Wine archive has the others); '
                             'with --architecture arm64, the FEX one')
    parser.add_argument('--skip-identity-check', action='store_true',
                        help='do not run each host on a Windows program to check Wine keeps it as the game\'s process '
                             '(also BOM_SKIP_HOST_IDENTITY_CHECK=1)')
    args = parser.parse_args()
    build(args)
    check_identities(args.skip_identity_check)


def build(args):
    args.engine_root = args.engine_root.resolve()
    args.output_root = args.output_root.resolve()
    runtime = args.engine_root / ('lib/wine/' + ('aarch64' if args.architecture == 'arm64' else 'x86_64') + '-unix/ntdll.so')
    if not runtime.is_file():
        raise SystemExit('Copy the Wine runtime before building the game host.')
    digest = hashlib.sha256(runtime.read_bytes()).hexdigest()
    suffix = 'FEX' if args.architecture == 'arm64' else ''
    identity = '.fex' if suffix else ''
    if args.dungeons:
        build_dungeons_hosts(args, digest)
        return
    if args.architecture == 'x86_64':
        # Windows 10 Edition has its own app, so the Dock and Game Mode show that edition.
        build_bundle(args.output_root / UWP_BUNDLE_NAME, 'Minecraft for Windows 10', 'dev.bedrockonmacos.minecraft.uwp',
                     'bedrockcontainer', digest, engine=args.engine_root, relative=args.relative_runtime)
    else:
        # FEX: pinned to this runtime's ntdll; a launch points it at the identical ntdll of the linked runtime copy
        # that holds the ARM64X UWP DLLs (BOM_GAME_HOST_NTDLL, launcher_uwp.fex_runtime). Signed like Wine's FEX hosts.
        derive_fex_signing(args.engine_root)
        if UNCOVERED_IDENTITY:
            # Built ad-hoc, as when this Mac has no identity at all: release signing (sign_release_app.py, with a
            # certificate the profile lists) signs it with the profile. Until then launcher_uwp runs Wine directly.
            print('Building ' + UWP_FEX_BUNDLE_NAME + ' ad-hoc; release signing gives it the Wine profile.', flush=True)
        build_bundle(args.output_root / UWP_FEX_BUNDLE_NAME, 'Minecraft for Windows 10', 'dev.bedrockonmacos.minecraft.uwp.fex',
                     'bedrockcontainer', digest, engine=args.engine_root, relative=args.relative_runtime,
                     architecture='arm64')
    if args.uwp_only:
        return
    build_bundle(args.output_root / ('Minecraft' + suffix + 'GameHost.app'), 'Minecraft Bedrock', 'dev.bedrockonmacos.minecraft' + identity,
                 'bedrockcontainer', digest, engine=args.engine_root, relative=args.relative_runtime, architecture=args.architecture)
    build_bundle(args.output_root / ('MinecraftPreview' + suffix + 'GameHost.app'), 'Minecraft Bedrock Preview',
                 'dev.bedrockonmacos.minecraft.preview' + identity, 'bedrockpreviewcontainer', digest,
                 engine=args.engine_root, relative=args.relative_runtime, architecture=args.architecture)


if __name__ == '__main__':
    main()
