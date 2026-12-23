#!/usr/bin/env python3
"""macOS launcher operations used by the native SwiftUI front end."""
import argparse
from datetime import datetime
import os
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from launcher_profiles import DATA, SUPPORTED_ENGINES, create_profile, find_profile, profile_inventory, profiles, rename_profile
from launcher_content import active_content, export_world, import_content, installed_packs, latest_options, remove_pack, safe_name, world_activity, worlds
from launcher_paths import ARTIFACTS, ENGINE, INTEL, LEGACY_ENGINE, canonical_engine, default_prefix
import launcher_mods
from launcher_versions import game_version
import launcher_enhancements as enhancements
import launcher_levilamina as levilamina
import launcher_levimc_mods as levimc_mods
import launcher_dll_injection as dll_injection
import launcher_dll_clients as dll_clients
import launcher_metalsharp as metalsharp
import launcher_fex_metalfx as fex_metalfx
import launcher_fex_features as fex_features
import launcher_gptk_dlss as gptk_dlss
import launcher_metalfx as gptk_metalfx
import launcher_arke_settings as arke_settings
import launcher_hang
import launcher_installation
import launcher_news
from launcher_shortcuts import create_shortcut
import launcher_xbox as xbox
import launcher_dungeons as dungeons
import launcher_steam as steam
import launcher_dungeons_store as dungeons_store
import launcher_dungeons_mods as dungeon_mods
import launcher_nexus as nexus
import launcher_accounts as accounts
import launcher_game_events as game_events
import launcher_profile_lifecycle as lifecycle
import launcher_pictures as pictures
import launcher_graphics as graphics_backend
import launcher_gptk
import launcher_display as display
import launcher_video as video
import launcher_uwp as uwp
import launcher_ios as ios
import launcher_transition as transition
import launcher_treatment_cache as treatment_cache
import launcher_caches as caches
import launcher_friends
import launcher_notifications
import launcher_runtime_compat as runtime_compat
import launcher_presence as presence
import launcher_game_session as game_session
import launcher_onboarding as onboarding
import launcher_diagnostics as diagnostics
import launcher_auth
from launcher_requirements import require_game_macos, require_rosetta
from launcher_process import run_streamed
import launcher_engine
import launcher_failure as failure
from launcher_requirements import require_installed_location

ROOT = Path(__file__).resolve().parent.parent
XODUS = launcher_auth.core_path() if launcher_auth.enabled() else ROOT / 'upstream/xodus/target/release/xodus-cli'
DEFAULT_PREFIX = default_prefix(ENGINE)
INDEX = 'https://raw.githubusercontent.com/MinecraftBedrockArchiver/GdkLinks/master/urls.json'
PRODUCTS = {'release': ('9NBLGGH2JHXJ', '7792d9ce-355a-493c-afbd-768f4a77c3b0'),
            'preview': ('9P5X4QVLC2XR', '98bd2335-9b01-4e4c-bd05-ccc01614078b')}
BUNDLE_PRODUCT = '9NXP44L49SHJ'


def download_options(env, edition, product_id=None, connections=8):
    if type(connections) is not int or not 1 <= connections <= 16:
        raise RuntimeError('Choose between 1 and 16 download connections.')
    product_id = (PRODUCTS[edition][0] if product_id is None else product_id).strip().upper()
    if not re.fullmatch(r'[A-Z0-9]{12}', product_id):
        raise RuntimeError('Enter a 12-character Microsoft Store product ID.')
    if edition == 'preview' and product_id == BUNDLE_PRODUCT:
        raise RuntimeError('The Java & Bedrock bundle contains Release. Choose the Preview product for Preview.')
    return {**env, 'BOM_XODUS_PRODUCT': product_id,
            'BOM_XODUS_PACKAGE_PRODUCT': PRODUCTS[edition][0],
            'BOM_XODUS_PARALLEL': str(connections)}


def game_running():
    # Matches our RAM-disk handoff executable, without querying account data.
    result = subprocess.run(['/usr/bin/pgrep', '-f', r'/BedrockOnMacOS/Minecraft\.Windows\.exe'],
                            capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError('Could not check whether Minecraft is running.')
    return result.returncode == 0


def game_record(path):
    path = Path(path)
    if uwp.enabled() and (record := uwp.record(path)):
        return record
    # The iOS edition's kept copies (scripts/launcher_ios.py): a build like any other in the library.
    if ios.enabled() and (record := ios.record(path)):
        return record
    try:
        manifest = next(p for p in (path / 'appxmanifest.xml', path / 'AppxManifest.xml') if p.is_file())
        identity = ET.parse(manifest).getroot().find('{*}Identity')
        if identity is None or not (path / 'Minecraft.Windows.exe').is_file():
            return None
        if not (path / '.xodus-streaming.msixvc').is_file():
            return None
        package_version = identity.attrib['Version']
        return {'path': str(path), 'version': game_version(package_version), 'packageVersion': package_version,
                'edition': 'preview' if 'beta' in identity.attrib.get('Name', '').lower() else 'release'}
    except (OSError, StopIteration, ET.ParseError, KeyError):
        return None


def installed_games():
    locations = [ARTIFACTS / 'Minecraft']
    locations += list((ARTIFACTS / 'games').glob('*/*'))
    games = [record for path in locations if (record := game_record(path))]
    # Prototype: Windows 10 Edition (UWP) builds, a third edition (scripts/launcher_uwp.py). game_record already
    # recognizes those under games/uwp, so each build is listed once.
    listed = {record['path'] for record in games}
    games += [record for record in (uwp.installed() if uwp.enabled() else []) if record['path'] not in listed]
    return games + (ios.builds() if ios.enabled() else [])


def install_progress(phase):
    print(json.dumps({'type': 'download-progress', 'phase': phase,
                      'completedBytes': 0, 'totalBytes': 0}), flush=True)


def xodus_authentication_failed(line):
    """Xodus's own words for a Microsoft Store session Microsoft no longer accepts (expired or revoked).

    Xodus keeps the Store session it gets at sign-in and does not renew it. Once Microsoft refuses it, every launch
    and download fails the same way (Xbox user authentication 400) until the player signs in again.
    """
    return ('not logged in:' in line or 'Failed to get exchange MS token' in line or
            'Failed to authenticate Xbox user' in line and
            any(status in line for status in ('Status(400', 'Status(401', 'Status(403')))


def store_session_rejected(env, action):
    """Forget the refused Store session Xodus used (its BOM_XODUS_PROFILE scope), so the next Play asks for Store
    sign-in instead of failing the same way again."""
    forgotten = accounts.store_forget(env.get('BOM_AUTH_SCOPE') or env.get('BOM_XODUS_PROFILE') or 'default')
    return RuntimeError('Microsoft no longer accepts this profile\'s saved Microsoft Store sign-in, so ' + action +
                        ' could not get a license. ' + ('The expired sign-in was removed: choose Play again and sign in '
                        'with the account that owns Minecraft when Blockintosh asks. ' if forgotten else
                        'Open Microsoft Store sign-in in Accounts or Profiles and sign in again. ') +
                        'You do not need to reinstall Blockintosh. Worlds, settings and installed builds were kept.')


def acquire_build(source, destination, env):
    # Check the actual destination before network/license work. Do not silently
    # redirect an inaccessible library and make installed builds disappear.
    try:
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=destination):
            pass
    except OSError as error:
        raise RuntimeError('Minecraft cannot write to its installation folder: ' + str(destination)
                           + '. ' + str(error)) from error
    authentication_failed = False
    space_failed = False
    devices_full = False
    not_entitled = False
    def observe(line):
        nonlocal authentication_failed, space_failed, devices_full, not_entitled
        # Microsoft's device limit reads as a refused license; it is neither a sign-in nor an ownership problem
        if launcher_auth.DEVICE_GROUP_MARKER in line:
            devices_full = True
        # The account doesn't own the game. Xodus exits zero after this too, leaving an empty folder
        elif launcher_auth.NOT_ENTITLED_MARKER in line:
            not_entitled = True
        # Older Xodus builds can print a license error and still exit zero.
        # Keep recovery specific without copying service response bodies here.
        if xodus_authentication_failed(line):
            authentication_failed = True
        if line.startswith('not enough free disk space on '):
            space_failed = True
    connections = int(env.get('BOM_XODUS_PARALLEL', '8'))
    if not 1 <= connections <= 16:
        raise RuntimeError('Choose between 1 and 16 download connections.')
    print('Downloading with up to ' + str(connections) + ' concurrent transfers.', flush=True)
    code = run_streamed([str(XODUS), 'streaming', source, str(destination), '--parallel', str(connections)],
                        env={**env, 'BOM_XODUS_PROGRESS': '1'}, on_line=observe)
    diagnostics.record_exit('minecraft-download', code, env)
    if space_failed:
        raise RuntimeError('Minecraft download stopped because there is not enough free space in '
                           + str(destination) + '. Free space on that volume and retry. See the download output for the required size.')
    if devices_full:
        raise RuntimeError(launcher_auth.DEVICE_GROUP_FULL)
    if not_entitled:
        raise RuntimeError(launcher_auth.NOT_ENTITLED_DOWNLOAD)
    if authentication_failed:
        if code:
            raise store_session_rejected(env, 'the download')
        lookup = ('Microsoft rejected the Xbox package lookup for Latest from Microsoft Store. '
                  'Numbered versions in Builds come from a community index that can be hours behind a new release, '
                  'so sign in again first. '
                  if source in {product[0] for product in PRODUCTS.values()} else '')
        raise RuntimeError(lookup + 'Microsoft Store sign-in could not be authenticated. Open Microsoft Store sign-in '
                           'in Accounts or Profiles, sign in again with the account that owns Minecraft, '
                           'then retry the download. Existing worlds and installed builds were kept.')
    if code:
        raise RuntimeError('Minecraft download failed (exit status ' + str(diagnostics.exit_status(code))
                           + '). See the download output above'
                           + (' or ' + env['BOM_LAUNCH_LOG'] if env.get('BOM_LAUNCH_LOG') else '') + '.')


def download_build(edition, version, env, *, side_by_side=False):
    install_progress('preparing')
    source = env.get('BOM_XODUS_PRODUCT', PRODUCTS[edition][0])
    alternate_product = source != PRODUCTS[edition][0]
    # This published PC bundle contains Minecraft for Windows. Resolve its
    # Bedrock component directly, including with older native Xodus builds.
    # Microsoft's content-license request still verifies the account's rights.
    if source == BUNDLE_PRODUCT:
        if edition != 'release':
            raise RuntimeError('The Java & Bedrock bundle contains Release, not Preview.')
        source = PRODUCTS['release'][0]
        print('Selected Minecraft for Windows from the Java & Bedrock bundle.', flush=True)
    if version != 'latest':
        entry = next((e for e in catalogue(edition) if e['version'] == version), None)
        if not entry:
            raise RuntimeError('The selected build is no longer in the catalogue.')
        source = entry['urls'][0]
    if side_by_side or alternate_product:
        # Updating a profile must never overwrite a shared build (especially
        # games/<edition>/latest) still selected by another profile or shortcut.
        parent = ARTIFACTS / 'games' / edition
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.download-', dir=parent) as temporary:
            staged = Path(temporary) / 'game'
            staged.mkdir()
            acquire_build(source, staged, env)
            install_progress('verifying')
            record = game_record(staged)
            if record is None or record['edition'] != edition:
                detail = launcher_installation.download_problem(staged) if record is None else 'The downloaded edition does not match the selected edition.'
                raise RuntimeError('The download did not produce a complete build of the selected edition. ' + detail)
            launcher_installation.verify(staged)
            for existing in installed_games():
                if existing['edition'] == edition and existing.get('packageVersion', existing['version']) == record.get('packageVersion', record['version']):
                    try:
                        launcher_installation.verify(Path(existing['path']))
                    except RuntimeError:
                        continue
                    if version == 'latest':
                        # Microsoft rolls a release out over hours: until it reaches this account, Latest is the
                        # build already installed. Say so instead of looking like a fresh install.
                        print(json.dumps({'type': 'already-latest', 'version': existing['version']}), flush=True)
                    return Path(existing['path'])
            # The staging suffix makes publication collision-free. The manifest
            # version, rather than the catalogue label, identifies the build.
            destination = parent / ('build-' + Path(temporary).name.removeprefix('.download-'))
            staged.rename(destination)
            print('Downloaded:', destination, flush=True)
            return destination
    destination = ARTIFACTS / 'games' / edition / version
    acquire_build(source, destination, env)
    install_progress('verifying')
    record = game_record(destination)
    if record is None or record['edition'] != edition:
        raise RuntimeError('The download did not produce a complete licensed game. '
                           + launcher_installation.download_problem(destination) + ' Folder: ' + str(destination))
    launcher_installation.verify(destination)
    print('Downloaded:', destination, flush=True)
    return destination


def game_command(game, prefix, engine, backend, debug_channels=diagnostics.DEFAULT_DEBUG_CHANNELS):
    backend = effective_backend(engine, backend)
    return [sys.executable, '-u', str(ROOT / 'scripts/launch-experiment.py'),
            '--game-dir', str(Path(game).resolve()), '--prefix', str(prefix),
            '--engine', engine, '--graphics', backend, '--winrt', '--native-gameinput',
            '--debug-channels=' + debug_channels + ',+bomruntime', '--install-gameinput']


def install_build(edition, version, prefix, engine, backend, env, *, profile='default', side_by_side=False):
    env = diagnostics.new_launch(env, profile=profile, engine=engine, backend=backend,
                                 data=DATA, operation='install')
    try:
        destination = (download_build(edition, version, env, side_by_side=True) if side_by_side
                       else download_build(edition, version, env))
    except (RuntimeError, OSError) as error:
        diagnostics.record({'type': 'install-failure', 'stage': 'download', 'message': str(error)}, env)
        raise
    install_progress('runtime')
    env = {key: value for key, value in env.items()
           if key not in ('BOM_XODUS_PRODUCT', 'BOM_XODUS_PACKAGE_PRODUCT', 'BOM_XODUS_PARALLEL')}
    print('Preparing runtime for the selected profile…', flush=True)
    command = game_command(destination, prefix, engine, backend) + ['--setup-only']
    try:
        run_streamed(command, env=env, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError('Minecraft was downloaded, but runtime preparation failed. '
                           'Retry installation or use Prepare runtime in Settings. '
                           'See the setup output above for details.') from error
    install_progress('complete')
    if side_by_side:
        print(json.dumps({'type': 'installed-build', 'build': game_record(destination)}), flush=True)
    print('Installed and runtime ready:', destination, flush=True)


def effective_backend(engine, backend, profile=None):
    if engine == metalsharp.ENGINE and profile is not None and not backend.startswith('fex-'):
        backend = graphics_backend.read_fex_backend(profile)
    return metalsharp.graphics_for(engine, backend)


def steam_status(args, engine):
    """Blockintosh's own Steam for the Manage installation tab, with the Steam folder the player located (if any)."""
    try:
        wine = dungeons.wine_for(dungeons.resolve_backend(
            args.game, engine, args.graphics_backend or graphics_backend.read_backend(args.profile)))
    except (KeyError, OSError, RuntimeError):
        wine = None
    located = dungeons._locations().get(dungeons.STEAM_KEY)
    return {**steam.status(wine), 'located': located if located and Path(located).is_file() and not steam.owns(located) else None}


def steam_guard(game, action):
    """Refuse what would stop Blockintosh's Steam while a game is playing with it."""
    for other, record in dungeons.status().items():
        if record and record.get('ownSteam') and dungeons.game_running(other):
            raise RuntimeError('Close ' + dungeons.GAMES[other]['name'] + ' before ' + action +
                               ': it is running with Blockintosh\'s Steam.')


def require_runtime(engine, backend):
    require_installed_location()
    if INTEL and engine != ENGINE:
        raise RuntimeError('Blockintosh Intel runs Minecraft on Blockintosh Wine Intel. Select it in Settings → Runtime.')
    require_game_macos(effective_backend(engine, backend))
    if engine == metalsharp.ENGINE:
        metalsharp.require_supported()
    else:
        require_rosetta()


def launch_check(profile, game, backend=None, engine=ENGINE):
    require_runtime(engine, backend or graphics_backend.read_backend(profile))
    if game_record(Path(game).resolve()) is None:
        raise RuntimeError('Select a complete installed Minecraft build.')
    identifier = accounts.resolve(profile)
    store = accounts.store_status(accounts.store_scope(profile))
    return {'ready': store['available'] and store['saved'], 'store': store,
            'effectiveAccount': identifier, 'storeScope': accounts.store_scope(profile),
            'accountName': accounts.metadata(identifier).get('gamertag') if identifier else None}


def options_path(prefix, edition='release'):
    return latest_options(prefix, edition)


def read_graphics(prefix, edition='release', identifier=None):
    path = options_path(prefix, edition)
    requested = video.saved(identifier, edition)
    if path is None:
        # The game writes options.txt on its first run. Frame pacing lives in
        # the native Metal layer, so the setting is usable before that: report
        # the saved choice, or the game's own defaults, instead of nothing.
        return {'available': True, 'path': None,
                'vsync': requested['vsync'] if requested else True,
                'fps': requested['fps'] if requested else 0, 'advancedFPS': 0}
    values = dict(line.split(':', 1) for line in path.read_text().splitlines() if ':' in line)
    return {'available': True, 'path': str(path), 'vsync': requested['vsync'] if requested else values.get('gfx_vsync') == '1',
            'fps': requested['fps'] if requested else int(values.get('gfx_max_framerate', '0')),
            'advancedFPS': int(values.get('gfx_max_framerate_advanced', '0'))}


def apply_graphics(prefix, vsync, fps, edition='release', identifier=None):
    if game_running():
        raise RuntimeError('Close Minecraft before changing its saved video settings.')
    path = options_path(prefix, edition)
    setting = video.validate({'vsync': vsync, 'fps': fps})
    backend = graphics_backend.read_backend(identifier) if identifier is not None else graphics_backend.DEFAULT
    paths = list(dict.fromkeys([*([path] if path else []), *video.content.options_files(prefix, edition)]))
    if paths:
        video.apply_files(paths, setting, backend)
    if identifier is not None:
        video.save(identifier, edition, setting)
    print('Frame pacing saved for ' + edition + ' and will be reapplied before launch. Original options backups retained.', flush=True)


def indexed_versions(payload, edition):
    # Ported from BedrockOnLinux bol.xodus (MIT): validate indexed CDN URLs.
    channel = payload.get(edition, {})
    output = []
    if not isinstance(channel, dict):
        raise RuntimeError('The version catalogue has no ' + edition + ' section.')
    for version, urls in channel.items():
        if not re.fullmatch(r'\d+(?:\.\d+){1,3}', str(version)) or not isinstance(urls, list):
            continue
        accepted = []
        for url in urls:
            try:
                parsed = urllib.parse.urlparse(str(url))
                host = parsed.hostname or ''
                if (parsed.scheme in ('http', 'https') and
                    (host == 'xboxlive.com' or host.endswith('.xboxlive.com')) and
                    parsed.path.lower().endswith('.msixvc') and
                    PRODUCTS[edition][1] in parsed.path.lower()):
                    accepted.append(str(url))
            except ValueError:
                pass
        if accepted:
            output.append({'version': str(version), 'urls': accepted})
    return sorted(output, key=lambda v: tuple(map(int, v['version'].split('.'))), reverse=True)


def catalogue(edition):
    return catalogue_status(edition)['builds']


def catalogue_status(edition):
    """The community index's builds, with when it was fetched; stale when the saved copy stands in for it."""
    cache = ARTIFACTS / 'launcher/catalogue.json'
    stale = False
    try:
        request = urllib.request.Request(INDEX, headers={'User-Agent': 'BedrockOnMacOS-dev'})
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.load(response)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(payload))
    except (OSError, ValueError):
        if not cache.is_file():
            raise RuntimeError('Could not load the build catalogue; check your network connection.')
        payload = json.loads(cache.read_text())
        stale = True
    try:
        fetched = cache.stat().st_mtime
    except OSError:
        fetched = time.time()
    return {'builds': indexed_versions(payload, edition), 'fetchedAt': fetched, 'stale': stale}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, help='Override the Default experimental prefix')
    parser.add_argument('--profile', default='default')
    # LEGACY_ENGINE stays accepted so shortcuts and direct-launch apps saved
    # under the former engine name keep launching.
    parser.add_argument('--runtime', choices=(*SUPPORTED_ENGINES, LEGACY_ENGINE), default=ENGINE)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('profile-list')
    commands.add_parser('transition-list', help='Snapshots taken when a different Blockintosh build first opened this data')
    transition_restore = commands.add_parser('transition-restore', help='Put a transition snapshot back')
    transition_restore.add_argument('--snapshot', required=True)
    metalsharp_install = commands.add_parser('install-metalsharp')
    metalsharp_install.add_argument('--archive', type=Path)
    for command in ('status', 'login', 'worlds', 'xbox-add', 'friends', 'bedrock-servers'):
        parsed = commands.add_parser(command)
        if command == 'login':
            parsed.add_argument('--expected-store-scope')
    commands.add_parser('content-status')
    for name in ('enhancements-status', 'enhancement-install', 'enhancement-remove', 'enhancement-tune', 'enhancement-folder',
                 'enhancement-enable', 'enhancement-mod-install', 'enhancement-mod-remove', 'enhancement-mod-candidates',
                 'enhancement-dll-add', 'enhancement-dll-remove', 'enhancement-dll-setting', 'enhancement-levilamina-versions',
                 'enhancement-mod-library', 'enhancement-mod-library-install',
                 'enhancement-dll-client-catalogue', 'enhancement-dll-client-check-update', 'enhancement-dll-client-install'):
        enhancement = commands.add_parser(name)
        enhancement.add_argument('--game-dir', type=Path, required=True)
        if name in ('enhancement-install', 'enhancement-remove', 'enhancement-enable'):
            enhancement.add_argument('--id', choices=enhancements.IDS, required=True)
        if name == 'enhancement-enable':
            enhancement.add_argument('--enabled', choices=('on', 'off'), required=True)
        if name == 'enhancement-mod-install':
            enhancement.add_argument('--source', type=Path, required=True, help='A LeviLamina mod: its .zip or folder')
        if name == 'enhancement-mod-remove':
            enhancement.add_argument('--folder', required=True)
        if name == 'enhancement-install':
            enhancement.add_argument('--source', type=Path)
            enhancement.add_argument('--replace', action='store_true',
                                     help='BetterRTX: another preset in place of the installed one; LeviLamina: another release in place of the installed one')
            enhancement.add_argument('--loader-version', help='LeviLamina: the release to install (one that supports this build)')
        if name == 'enhancement-mod-library':
            enhancement.add_argument('--refresh', choices=('auto', 'force', 'never'), default='auto',
                                     help='read the LeviMC catalogue again: when the copy on disk is over an hour old (auto)')
        if name == 'enhancement-mod-library-install':
            enhancement.add_argument('--mod', required=True, help='A catalogue id, such as github.com/LiteLDev/Arke')
            enhancement.add_argument('--version', dest='mod_version', help='The version to install; the newest that fits otherwise')
        if name == 'enhancement-levilamina-versions':
            enhancement.add_argument('--refresh', choices=('auto', 'force', 'never'), default='auto',
                                     help="check GitHub for new releases: when the index is older than six hours (auto)")
        if name == 'enhancement-dll-add':
            enhancement.add_argument('--source', type=Path, required=True, help='A 64-bit Windows .dll')
        if name == 'enhancement-dll-client-install':
            enhancement.add_argument('--client', choices=tuple(dll_clients.CLIENTS), required=True,
                                     help="Download a client DLL from its own release page into DLL injection")
        if name == 'enhancement-dll-client-check-update':
            enhancement.add_argument('--refresh', choices=('auto', 'force'), default='auto',
                                     help='check the clients\' release pages again: when the last check is over an hour old (auto)')
        if name in ('enhancement-dll-remove', 'enhancement-dll-setting'):
            enhancement.add_argument('--dll', required=name == 'enhancement-dll-remove')
        if name == 'enhancement-dll-setting':
            enhancement.add_argument('--enabled', choices=('on', 'off'))
            enhancement.add_argument('--delay', type=int, choices=dll_injection.DELAYS)
            enhancement.add_argument('--dll-enabled', choices=('on', 'off'))
            enhancement.add_argument('--directx11', choices=('on', 'off'),
                                     help='Start Minecraft with DirectX 11 while DLLs load (client DLLs such as Vesper)')
        if name == 'enhancement-tune':
            enhancement.add_argument('--pack', required=True)
            for option in ('fog', 'emissivity', 'roughness'):
                enhancement.add_argument('--' + option, type=float, default=1.0)
    runtime_check = commands.add_parser('runtime-check')
    runtime_check.add_argument('--graphics-backend', choices=graphics_backend.BACKENDS)
    arke_prepare = commands.add_parser('arke-prepare')
    arke_prepare.add_argument('--game-dir', type=Path, required=True)
    arke_prepare.add_argument('--graphics-backend', choices=graphics_backend.BACKENDS, required=True)
    # whether this build launches Arke (LeviLamina on, Arke installed), asked before Play on GPTK
    arke_detected = commands.add_parser('arke-detected')
    arke_detected.add_argument('--game-dir', type=Path, required=True)
    arke_ack = commands.add_parser('arke-settings-ack')
    arke_ack.add_argument('--graphics-backend', choices=graphics_backend.BACKENDS, required=True)
    arke_ack.add_argument('--notice', required=True)
    arke_warning = commands.add_parser('arke-settings-warning')
    arke_warning.add_argument('--acknowledge', action='store_true')
    commands.add_parser('onboarding-status')
    export_diagnostic = commands.add_parser('diagnostic-export')
    export_diagnostic.add_argument('--destination', type=Path, required=True)
    diagnostic_control = commands.add_parser('diagnostic-control')
    diagnostic_control.add_argument('--action', choices=('observe', 'recovered', 'capture', 'frozen'), required=True)
    diagnostic_control.add_argument('--test-id', default='Luki-A')
    diagnostic_control.add_argument('--render-distance', type=int)

    setup_login = commands.add_parser('onboarding-login')
    setup_login.add_argument('--expected-store-scope', required=True)
    rosetta_install = commands.add_parser('install-rosetta')
    rosetta_install.add_argument('--agree-to-license', action='store_true')
    watch = commands.add_parser('social-watch')
    watch.add_argument('--account', required=True)
    watch.add_argument('--edition', choices=('release', 'preview'), default='release')
    news = commands.add_parser('news')
    news.add_argument('--edition', choices=('release', 'preview', 'uwp', 'java'), default='release')
    news.add_argument('--version', help='for --edition uwp: the build whose changelog to show')
    news.add_argument('--force', action='store_true')
    mods = commands.add_parser('mods-search')
    mods.add_argument('--query', default='')
    mods.add_argument('--type', choices=launcher_mods.TYPES, default='addons')
    mods.add_argument('--sort', type=int, choices=launcher_mods.SORTS, default=2)
    mods.add_argument('--page', type=int, default=0)
    files = commands.add_parser('mods-files')
    files.add_argument('--project', type=int, required=True)
    files.add_argument('--page', type=int, default=0)
    detail = commands.add_parser('mods-detail')
    detail.add_argument('--project', type=int, required=True)
    install = commands.add_parser('mods-install')
    install.add_argument('--project', type=int, required=True)
    install.add_argument('--file', type=int, required=True)
    install.add_argument('--page', type=int, default=0)
    install.add_argument('--edition', choices=PRODUCTS, default='release')
    remove = commands.add_parser('remove-pack')
    remove.add_argument('--pack', required=True)
    remove.add_argument('--edition', choices=PRODUCTS, required=True)
    check = commands.add_parser('launch-check')
    check.add_argument('--game-dir', type=Path, required=True)
    check.add_argument('--graphics-backend', choices=graphics_backend.BACKENDS)
    for name in ('account-select', 'profile-account', 'xbox-login', 'xbox-logout'):
        command = commands.add_parser(name)
        command.add_argument('--account', required=True)
    store_login = commands.add_parser('account-store-login')
    store_target = store_login.add_mutually_exclusive_group(required=True)
    store_target.add_argument('--profile', dest='store_profile')
    store_target.add_argument('--account')
    commands.add_parser('stop-game')
    picture = commands.add_parser('account-picture')
    picture.add_argument('--account', required=True)
    picture.add_argument('--force', action='store_true')
    create = commands.add_parser('profile-create')
    create.add_argument('--name', required=True)
    rename = commands.add_parser('profile-rename')
    rename.add_argument('--name', required=True)
    archive = commands.add_parser('profile-archive')
    archive.add_argument('--destination', type=Path, required=True)
    restore = commands.add_parser('profile-restore')
    restore.add_argument('--source', type=Path, required=True)
    restore.add_argument('--name')
    commands.add_parser('profile-remove')
    delete = commands.add_parser('profile-delete')
    delete.add_argument('--removed', action='store_true', help='Delete a locally archived profile')
    commands.add_parser('reset-launcher')
    recover = commands.add_parser('profile-recover')
    recover.add_argument('--id', required=True)
    delete_game = commands.add_parser('delete-build')
    delete_game.add_argument('--game-dir', type=Path, required=True)
    versions = commands.add_parser('catalogue')
    versions.add_argument('--edition', choices=(*PRODUCTS, uwp.EDITION) if uwp.enabled() else PRODUCTS, default='release')
    versions.add_argument('--details', action='store_true', help='Also say when the index was fetched and whether it is a saved copy')
    download = commands.add_parser('download')
    download.add_argument('--edition', choices=(*PRODUCTS, uwp.EDITION) if uwp.enabled() else PRODUCTS, default='release')
    download.add_argument('--version', default='latest')
    download.add_argument('--side-by-side', action='store_true', help='Keep existing shared builds when updating a profile')
    download.add_argument('--product-id', help='Microsoft Store product ID, including a Minecraft bundle')
    download.add_argument('--connections', type=int, choices=range(1, 17), default=8)
    download.add_argument('--graphics-backend', type=graphics_backend.canonical_backend, choices=graphics_backend.BACKENDS)
    for name in ('play', 'setup', 'repair', 'shortcut'):
        command = commands.add_parser(name)
        command.add_argument('--game-dir', type=Path, default=ARTIFACTS / 'Minecraft')
        command.add_argument('--engine', choices=SUPPORTED_ENGINES)
        command.add_argument('--graphics-backend', type=graphics_backend.canonical_backend, choices=graphics_backend.BACKENDS)
        command.add_argument('--metal-hud', action='store_true')
        if name == 'play':
            command.add_argument('--advanced-freeze-diagnostics', action='store_true')
            command.add_argument('--latency-trace', action='store_true', help='Record aggregate input age and frame presentation timing in the launch log')
            command.add_argument('--triple-buffering', action='store_true', help='Restore three native drawables instead of two')
            command.add_argument('--metalfx', action='store_true', help='Experimental matched GPTK DLSS-to-MetalFX bridge for this launch')
            command.add_argument('--metalfx-nvidia', action='store_true', help='Experimental NVIDIA identity; requires --metalfx')
            command.add_argument('--editor', action='store_true', help='Launch Minecraft in Editor mode')
            command.add_argument('--server', help='host or host:port (19132 when left out) to join once Minecraft starts')
            command.add_argument('--no-game-mode', action='store_true', help='Use the original Wine loader instead of the native Game Mode host')
            command.add_argument('--debug-channels', default=diagnostics.DEFAULT_DEBUG_CHANNELS,
                                 choices=(diagnostics.DEFAULT_DEBUG_CHANNELS, diagnostics.VERBOSE_DEBUG_CHANNELS,
                                          diagnostics.WINRT_DEBUG_CHANNELS,
                                          '-all,err+seh,warn+seh', '-all', '-all,+seh', '-all,+seh,+loaddll',
                                          '-all,+gdkc', '-all,+gdkc,+seh', '-all,+xgameruntime,+seh'))
        if name == 'shortcut':
            command.add_argument('--destination', type=Path, required=True)
            command.add_argument('--template-app', type=Path, default=ROOT / 'artifacts/BedrockOnMacOS.app')
    # Repair Windows environment (Settings): the profile's Windows files set up again around its worlds and sign-ins
    commands.choices['repair'].add_argument('--rebuild-windows', action='store_true')
    backend = commands.add_parser('graphics-backend')
    backend.add_argument('--backend', choices=graphics_backend.SELECTABLE_BACKENDS, required=True)
    gptk_install = commands.add_parser('install-gptk3')
    gptk_install.add_argument('--source', type=Path, help='Developer import of an existing official image')
    gptk_install.add_argument('--agree-to-license', action='store_true')
    display_setting = commands.add_parser('display-setting')
    display_setting.add_argument('--hidpi', choices=('on', 'off'), required=True)
    metal3_setting = commands.add_parser('metal3-setting')
    metal3_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    # --lane: fex (VKD3D-Proton and Mullion on FEX) or mullion (Rosetta's Mullion), which keep separate preferences
    fex_metalfx_setting = commands.add_parser('fex-metalfx-setting')
    fex_metalfx_setting.add_argument('--scale', choices=fex_metalfx.SCALES)
    fex_metalfx_setting.add_argument('--sharpness', choices=gptk_metalfx.SHARPNESS)
    fex_metalfx_setting.add_argument('--lane', choices=tuple(fex_features.LANES), default='fex')
    fex_dlss_quality = commands.add_parser('fex-dlss-quality')
    fex_dlss_quality.add_argument('--quality', choices=fex_features.QUALITIES, required=True)
    # gptk: Apple's DLSS bridge on GPTK 4 and 3 (launcher_gptk_dlss)
    fex_dlss_quality.add_argument('--lane', choices=(*fex_features.LANES, 'gptk'), default='fex')
    uwp_setting = commands.add_parser('uwp-setting', help='Windows 10 Edition (UWP) builds, an experiment')
    uwp_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    fex_feature = commands.add_parser('fex-feature-setting')
    fex_feature.add_argument('--feature', choices=tuple(fex_features.SETTINGS), required=True)
    fex_feature.add_argument('--enabled', choices=('on', 'off'), required=True)
    fex_feature.add_argument('--lane', choices=tuple(fex_features.LANES), default='fex')
    gptk_dlss_setting = commands.add_parser('gptk-dlss-setting')
    gptk_dlss_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    gptk_scale_setting = commands.add_parser('gptk-metalfx-setting')
    gptk_scale_setting.add_argument('--scale', choices=gptk_metalfx.SCALES)
    gptk_scale_setting.add_argument('--sharpness', choices=gptk_metalfx.SHARPNESS)
    gptk_rtx_setting = commands.add_parser('gptk-rtx-setting')
    gptk_rtx_setting.add_argument('--backend', choices=tuple(gptk_metalfx.RAY_TRACING), required=True)
    gptk_rtx_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    cache_setting = commands.add_parser('treatment-cache-setting')
    cache_setting.add_argument('--edition', choices=PRODUCTS, required=True)
    cache_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    cache_clear = commands.add_parser('clear-treatment-cache')
    cache_clear.add_argument('--edition', choices=PRODUCTS, required=True)
    # Settings → App & storage: what each cache takes, and clearing one (launcher_caches)
    commands.add_parser('cache-status')
    clear_caches = commands.add_parser('cache-clear')
    clear_caches.add_argument('--kind', choices=caches.KINDS, required=True)
    compatibility = commands.add_parser('runtime-compatibility', aliases=['preview-compatibility'])
    compatibility.add_argument('--enabled', choices=('on', 'off'), required=True)
    commands.add_parser('discord-presence', help='Launcher-owned local Discord IPC worker')
    presence_setting = commands.add_parser('presence-setting')
    presence_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    achievements_setting = commands.add_parser('achievements-setting')
    achievements_setting.add_argument('--enabled', choices=('on', 'off'), required=True)
    graphics = commands.add_parser('graphics')
    graphics.add_argument('--edition', choices=PRODUCTS, default='release')
    graphics.add_argument('--vsync', choices=('on', 'off'), required=True)
    graphics.add_argument('--fps', type=int, choices=range(0, 1001), metavar='0..1000', required=True)
    # Minecraft Dungeons and Dungeons II from the player's own installation (scripts/launcher_dungeons.py)
    commands.add_parser('dungeons-status')
    dungeons_locate = commands.add_parser('dungeons-locate')
    dungeons_locate.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_locate.add_argument('--folder', type=Path, required=True)
    dungeons_steam = commands.add_parser('dungeons-steam', help='The Steam folder for Steam editions')
    dungeons_steam.add_argument('--folder', type=Path, required=True)
    # Blockintosh's own Steam, for the games' Steam editions (scripts/launcher_steam.py)
    for name, text in (('steam-status', 'Blockintosh\'s own Steam: whether it is set up, running, and its games'),
                       ('steam-setup', 'Download Valve\'s installer and install Steam for Windows'),
                       ('steam-open', 'Open Steam, to sign in and install games'),
                       ('steam-close', 'Close Steam'),
                       ('steam-uninstall', 'Delete Blockintosh\'s Steam, with the games installed in it')):
        steam_command = commands.add_parser(name, help=text)
        steam_command.add_argument('--game', choices=tuple(dungeons.GAMES), default='dungeons')
        steam_command.add_argument('--engine', choices=SUPPORTED_ENGINES)
        steam_command.add_argument('--graphics-backend', choices=graphics_backend.SELECTABLE_BACKENDS)
    dungeons_forget = commands.add_parser('dungeons-forget')
    dungeons_forget.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_stop = commands.add_parser('dungeons-stop', help="Stop a running Dungeons or Legends game (the launcher's Stop button)")
    dungeons_stop.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_stats = commands.add_parser('dungeons-stats', help='Xbox achievements and playtime, and Steam playtime, for a game')
    dungeons_stats.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_access = commands.add_parser('dungeons-access', help='Whether the profile\'s account owns the game or has Game Pass')
    dungeons_access.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_download = commands.add_parser('dungeons-download', help='Download the game from the Microsoft Store')
    dungeons_download.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_download.add_argument('--method', choices=dungeons_store.METHODS, required=True)
    dungeons_download.add_argument('--folder', type=Path, help='The folder to install it in (default: Blockintosh\'s own)')
    dungeons_uninstall = commands.add_parser('dungeons-uninstall', help='Delete a download, or forget a located installation')
    dungeons_uninstall.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    # Mods for both games: CurseForge for Dungeons, Nexus Mods for Dungeons II (scripts/launcher_dungeons_mods.py)
    mod_games = dungeon_mods.GAMES
    for name in ('dungeons-mods-search', 'dungeons-mods-detail', 'dungeons-mods-files', 'dungeons-mods-installed',
                 'dungeons-mods-install', 'dungeons-mods-remove', 'dungeons-mods-import'):
        command = commands.add_parser(name)
        command.add_argument('--game', choices=mod_games, required=True)
        if name == 'dungeons-mods-search':
            command.add_argument('--query', default='')
            command.add_argument('--sort', choices=('popular', 'updated', 'downloads', 'newest'), default='popular')
            command.add_argument('--page', type=int, default=0)
        if name in ('dungeons-mods-detail', 'dungeons-mods-files', 'dungeons-mods-install'):
            command.add_argument('--project', type=int, required=True)
        if name in ('dungeons-mods-files', 'dungeons-mods-install'):
            command.add_argument('--page', type=int, default=0)
        if name == 'dungeons-mods-install':
            command.add_argument('--file', type=int, required=True)
        if name == 'dungeons-mods-remove':
            command.add_argument('--mod', required=True)
        if name == 'dungeons-mods-import':
            command.add_argument('--files', type=Path, nargs='+', required=True)
    # an nxm:// link from Nexus' Mod Manager Download, in BOM_NXM_URL (its download key stays out of the arguments)
    commands.add_parser('dungeons-mods-nxm')
    for name in ('nexus-account', 'nexus-validate', 'nexus-forget'):
        commands.add_parser(name)
    dungeons_play = commands.add_parser('dungeons-play')
    dungeons_play.add_argument('--game', choices=tuple(dungeons.GAMES), required=True)
    dungeons_play.add_argument('--engine', choices=SUPPORTED_ENGINES)
    dungeons_play.add_argument('--graphics-backend', choices=graphics_backend.SELECTABLE_BACKENDS)
    dungeons_play.add_argument('--metal-hud', action='store_true')
    content = commands.add_parser('import-content')
    content.add_argument('--files', type=Path, nargs='+', required=True)
    content.add_argument('--edition', choices=PRODUCTS, default='release')
    for name in ('export-world', 'backup-world'):
        command = commands.add_parser(name)
        command.add_argument('--world', required=True)
        if name == 'export-world':
            command.add_argument('--destination', type=Path, required=True)
    # Skin packs the launcher copies into every profile's premium_cache at launch (scripts/launcher_global_skins.py)
    commands.add_parser('global-skins-list')
    skins_add = commands.add_parser('global-skins-add')
    skins_add.add_argument('--source', type=Path, required=True, help='A skin pack: its .mcpack, .zip or folder')
    skins_add.add_argument('--replace', action='store_true', help='Use this version of a pack already in the library')
    skins_remove = commands.add_parser('global-skins-remove')
    skins_remove.add_argument('--pack', required=True, help='The pack UUID')
    skins_setting = commands.add_parser('global-skins-setting')
    skins_setting.add_argument('--pack', help='The pack UUID')
    for option in ('enabled', 'release', 'preview'):
        skins_setting.add_argument('--' + option, choices=('on', 'off'))
    skins_setting.add_argument('--touch-lru', choices=('on', 'off'),
                               help="Also mark the packs as just used in the game's premium_cache .lru.json (off by default)")
    args = parser.parse_args()
    # Before anything writes: a restorable snapshot if a different Blockintosh build last used this data.
    try:
        made = transition.check()
        if made is not None:
            print('Saved launcher state and prefix registries from the previous Blockintosh build in ' + str(made) +
                  '. Restore them in Settings if this build misbehaves.', file=sys.stderr, flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('Could not save the previous build\'s launcher state: ' + str(error), file=sys.stderr, flush=True)
    # Before anything reads a profile's settings: profiles played before automatic defaults keep the ones they had
    try:
        import launcher_defaults
        launcher_defaults.settle_on_start(DATA)
    except OSError as error:
        print('Could not keep existing profiles\' graphics settings: ' + str(error), file=sys.stderr, flush=True)
    if getattr(args, 'metalfx_nvidia', False) and not getattr(args, 'metalfx', False):
        parser.error('--metalfx-nvidia requires --metalfx')
    if args.command == 'discord-presence':
        import launcher_discord
        launcher_discord.main()
        return
    if args.command == 'transition-list':
        print(json.dumps(transition.snapshots()))
        return
    if args.command == 'profile-list':
        print(json.dumps({**profile_inventory(), 'removedProfiles': lifecycle.removed_profiles()}))
        return
    if args.command.startswith('global-skins-'):
        # Not tied to a profile or the operation lock: the library has its own lock, and a
        # change reaches the game at the next launch.
        import launcher_global_skins as global_skins
        on = lambda value: None if value is None else value == 'on'
        if args.command == 'global-skins-add':
            print(json.dumps(global_skins.add(args.source, replace=args.replace)))
        elif args.command == 'global-skins-remove':
            print(json.dumps(global_skins.remove(args.pack)))
        elif args.command == 'global-skins-setting':
            if args.pack is None and (args.enabled, args.release, args.preview) != (None, None, None):
                raise ValueError('Name the skin pack to change.')
            print(json.dumps(global_skins.configure(args.pack, enabled=on(args.enabled), release=on(args.release),
                                                    preview=on(args.preview), touch_lru=on(args.touch_lru))))
        else:
            print(json.dumps({'packs': global_skins.packs(), **global_skins.settings(), 'path': str(global_skins.store())}))
        return
    engine = canonical_engine(getattr(args, 'engine', None) or args.runtime)
    # Identity operations do not consume a runtime prefix. Archived identities
    # can be deleted without appearing in active discovery. All keep the
    # operation lock and running-game gate below.
    prefix = None
    if args.command not in ('profile-create', 'profile-restore', 'profile-recover', 'profile-delete'):
        record = find_profile(args.profile)
        if args.prefix and args.profile != 'default':
            raise RuntimeError('Managed profiles must use their own prefix.')
        prefix = (args.prefix or Path(record['prefixes'][engine])).expanduser().resolve()
    if args.command.startswith('enhancement'):
        game = args.game_dir.resolve()
        selected_game = next((g for g in installed_games() if Path(g['path']).resolve() == game), None)
        if selected_game is None:
            raise RuntimeError('Select an installed Minecraft build first.')
        if args.command == 'enhancement-install' and args.id == 'levilamina' and selected_game['edition'] != 'release':
            raise RuntimeError('LeviLamina currently supports Release builds only.')
    if args.command == 'enhancements-status':
        snapshot = enhancements.status(prefix, game, selected_game['version'])
        snapshot['arkeDetected'] = arke_settings.detected(prefix, game)
        snapshot['dllInjection'] = dll_injection.status(prefix, game)
        if selected_game['edition'] != 'release':
            snapshot['items'][0].update(canInstall=False, detail='LeviLamina requires a supported Release build.')
        print(json.dumps(snapshot))
    elif args.command == 'enhancement-mod-candidates':
        # recent mod zips in Downloads, where a browser saves them from levimc.org/mods
        print(json.dumps(enhancements.mod_candidates(Path.home() / 'Downloads')))
    elif args.command == 'enhancement-mod-library':
        # the LeviMC catalogue's client mods for this build (no operation lock: it only reads)
        levi = enhancements.root_for(prefix, game, 'levilamina')
        receipt = levi / 'receipt.json'
        loader = enhancements.read_json(receipt).get('version') if receipt.is_file() and not receipt.is_symlink() else None
        mod_catalogue, error = levimc_mods.load_catalogue(args.refresh)
        loaders = [e['version'] for e in levilamina.compatible(levilamina.load_index()[0], selected_game['version'])]
        records = levimc_mods.read_records(levi)
        latest = levimc_mods.latest_versions(records, loader) if loader and args.refresh != 'never' else {}
        print(json.dumps(levimc_mods.library(mod_catalogue, loader, selected_game['version'], records, error, loaders, latest)))
    elif args.command == 'enhancement-levilamina-versions':
        # the LeviLamina releases this build can use, for the version picker (no operation lock: it only reads)
        index, error = levilamina.load_index(args.refresh)
        receipt = enhancements.root_for(prefix, game, 'levilamina') / 'receipt.json'
        installed = enhancements.read_json(receipt).get('version') if receipt.is_file() and not receipt.is_symlink() else None
        print(json.dumps(levilamina.versions(index, selected_game['version'], installed, error)))
    elif args.command in ('enhancement-dll-client-catalogue', 'enhancement-dll-client-check-update'):
        # Latite and Flarial for DLL injection: the catalogue reads the last check, check-update asks their release
        # pages (no operation lock: nothing in the profile changes)
        refresh = args.refresh if args.command == 'enhancement-dll-client-check-update' else 'never'
        print(json.dumps(dll_clients.catalogue(prefix, game, selected_game.get('packageVersion'), refresh)))
    elif args.command == 'enhancement-folder':
        folder = enhancements.root_for(prefix, game, 'levilamina') / 'payload/mods'
        if not (folder / 'LeviLamina/manifest.json').is_file():
            raise RuntimeError('Install LeviLamina for this build first.')
        print(json.dumps({'path': str(folder)}))
    elif args.command == 'runtime-check':
        require_runtime(engine, args.graphics_backend or graphics_backend.read_backend(args.profile))
        print(json.dumps({'ready': True}))
    elif args.command == 'onboarding-status':
        print(json.dumps(onboarding.snapshot(args.profile, XODUS)))
    elif args.command == 'status':
        try:
            content_path = str(active_content(prefix))
        except RuntimeError:
            content_path = None
        account_state = accounts.status(args.profile)
        games = installed_games()
        saves = worlds(prefix)
        game_state = game_session.snapshot(prefix, saves)
        skin = pictures.selected_skin(prefix, account_state['xbox'].get('xuid'), [game['path'] for game in games])
        # The iOS edition's game counts as running too: the launcher's Play button and quit key follow it.
        ios_running = ios.enabled() and ios.game_pid() is not None
        print(json.dumps({'installed': games, 'running': game_state['running'] or ios_running, 'iosRunning': ios_running,
                          'dungeonsRunning': dungeons.running_games(launched_only=True),
                          'gameSession': game_state,
                          'graphics': read_graphics(prefix, identifier=args.profile),
                          'graphicsByEdition': {edition: read_graphics(prefix, edition, args.profile) for edition in PRODUCTS},
                          'graphicsBackend': effective_backend(engine, graphics_backend.read_backend(args.profile), args.profile),
                          # Blockintosh Intel (x86_64, Intel Macs): Blockintosh Wine Intel's DXVK and VKD3D-Proton only
                          'intelBuild': INTEL,
                          'launchLogsPath': str(diagnostics.logs_directory(DATA)) if diagnostics.logs_directory(DATA).is_dir() else None,
                          'highDPI': display.enabled(args.profile),
                          'metal3Fallback': graphics_backend.metal3_fallback(args.profile),
                          'fexMetalFXScale': fex_metalfx.scale(args.profile),
                          'fexRayTracing': fex_features.enabled(args.profile, 'rtx'),
                          'uwpAvailable': uwp.available(), 'uwpExperimental': uwp.enabled(), 'uwpFEXAvailable': uwp.fex_available(),
                          'fexDLSS': fex_features.enabled(args.profile, 'dlss'),
                          'fexDLSSQuality': fex_features.quality(args.profile),
                          'fexMetalFXSharpness': fex_metalfx.sharpness(args.profile),
                          'mullionMetalFXScale': fex_metalfx.scale(args.profile, 'mullion'),
                          'mullionRayTracing': fex_features.enabled(args.profile, 'rtx', 'mullion'),
                          'mullionDLSS': fex_features.enabled(args.profile, 'dlss', 'mullion'),
                          'mullionDLSSQuality': fex_features.quality(args.profile, 'mullion'),
                          'mullionMetalFXSharpness': fex_metalfx.sharpness(args.profile, 'mullion'),
                          'gptkDLSS': gptk_metalfx.enabled(args.profile),
                          'gptkDLSSQuality': gptk_dlss.quality(args.profile),
                          'gptkMetalFXScale': gptk_metalfx.scale(args.profile),
                          'gptkMetalFXSharpness': gptk_metalfx.sharpness(args.profile),
                          'gptk4RayTracing': gptk_metalfx.ray_tracing(args.profile, 'd3dmetal'),
                          'gptk3RayTracing': gptk_metalfx.ray_tracing(args.profile, 'd3dmetal-gptk3'),
                          'treatmentCacheWorkaround': treatment_cache.preferences(args.profile),
                          'treatmentCacheBackupsPath': (str(treatment_cache.backup_root(args.profile))
                                                       if treatment_cache.backup_root(args.profile).is_dir() else None),
                          'graphicsBackends': graphics_backend.available_backends(),
                          'runtimeCompatibilityRetry': runtime_compat.enabled(),
                          'xboxPresence': presence.enabled(args.profile),
                          'xboxAchievements': game_events.achievements_enabled(args.profile), 'prefix': str(prefix),
                          'xodusAvailable': XODUS.is_file(), 'profiles': profiles(),
                          'removedProfiles': lifecycle.removed_profiles(),
                          'selectedProfile': args.profile, 'contentPath': content_path,
                          'worlds': saves, 'worldActivity': world_activity(prefix, saves),
                          'packs': installed_packs(prefix), 'skinPath': skin, **account_state}))
    elif args.command == 'content-status':
        # polled through a whole game: worlds and packs are scanned again when they change, or after a minute
        import launcher_content
        saves, packs = launcher_content.while_playing(prefix)
        print(json.dumps({'worlds': saves, 'worldActivity': world_activity(prefix, saves),
                          'packs': packs, 'gameSession': game_session.snapshot(prefix, saves),
                          # polled while the launcher is busy, as it is for the whole of a Dungeons or Legends game
                          'dungeonsRunning': dungeons.running_games(launched_only=True)}))
    elif args.command == 'news':
        print(json.dumps(launcher_news.latest(args.edition, force=args.force, version=args.version)))
    elif args.command == 'mods-search':
        print(json.dumps(launcher_mods.search(args.query, args.type, args.sort, args.page)))
    elif args.command == 'mods-files':
        print(json.dumps(launcher_mods.files(args.project, args.page)))
    elif args.command == 'mods-detail':
        print(json.dumps(launcher_mods.details(args.project)))
    elif args.command == 'diagnostic-export':
        print(json.dumps({'path': str(launcher_hang.export(args.destination))}))
    elif args.command == 'diagnostic-control':
        print(json.dumps(launcher_hang.control(args.action, test_id=args.test_id, distance=args.render_distance)))
    elif args.command == 'launch-check':
        print(json.dumps(launch_check(args.profile, args.game_dir, args.graphics_backend, engine)))
    elif args.command == 'friends':
        print(json.dumps(launcher_friends.friends(args.profile)))
    elif args.command == 'social-watch':
        accounts.find_account(args.account)
        if accounts.resolve(args.profile) == args.account:
            launcher_notifications.watch(args.profile, args.account, args.edition,
                                         lambda event: print(json.dumps(event), flush=True))
    elif args.command == 'stop-game':
        # Cmd+Opt+Q from the launcher: every Wine process of this profile's prefixes, whichever runtime ran the game
        import launcher_quit
        from launcher_paths import engine_root
        stopped = []
        for runtime, folder in find_profile(args.profile)['prefixes'].items():
            folder = Path(folder).expanduser()
            try:
                server = engine_root(runtime) / 'bin/wineserver'
            except (KeyError, OSError, RuntimeError):
                continue
            if not (folder / 'system.reg').is_file() or not server.is_file():
                continue
            launcher_quit.request(folder)
            if launcher_quit.stop_prefix(folder, server):
                stopped.append(runtime)
            else:
                launcher_quit.consume(folder)
        print(json.dumps({'stopped': stopped}))
    elif args.command == 'account-picture':
        accounts.find_account(args.account)
        folder = xbox.account_folder(args.account)
        payload = xbox.preauth._load_online_preauth(folder / 'winegdk-preauth/device.json')
        print(json.dumps({'available': pictures.fetch_gamerpic(folder, payload or {}, force=args.force)}))
    elif args.command == 'catalogue':
        if args.details:
            print(json.dumps({'builds': [{'version': build['version']} for build in uwp.catalogue()],
                              'fetchedAt': None, 'stale': False} if args.edition == uwp.EDITION
                             else catalogue_status(args.edition)))
        else:
            print(json.dumps([{'version': build['version']} for build in uwp.catalogue()] if args.edition == uwp.EDITION
                             else catalogue(args.edition)))
    elif args.command == 'worlds':
        print(json.dumps(worlds(prefix)))
    elif args.command == 'bedrock-servers':
        import launcher_bedrock_servers
        print(json.dumps(launcher_bedrock_servers.listing(prefix)))
    elif args.command == 'dungeons-status':
        dungeons.adopt_steam_games()
        print(json.dumps(dungeons.status()))
    elif args.command == 'steam-status':
        print(json.dumps(steam_status(args, engine)))
    elif args.command == 'steam-close':
        steam_guard(args.game, 'closing Steam')
        steam.close_steam()
        print(json.dumps(steam_status(args, engine)))
    elif args.command == 'dungeons-locate':
        print(json.dumps(dungeons.locate(args.game, args.folder)))
    elif args.command == 'dungeons-steam':
        print(json.dumps(dungeons.locate_steam(args.folder)))
    elif args.command == 'dungeons-uninstall':
        action = dungeons_store.uninstall(args.game)
        print(json.dumps({'action': action, 'installs': dungeons.status()}))
    elif args.command == 'dungeons-stats':
        import launcher_game_stats
        record = dungeons.status().get(args.game)
        print(json.dumps(launcher_game_stats.stats(args.profile, args.game, record if record and not record.get('missing') else None)))
    elif args.command == 'dungeons-access':
        print(json.dumps(dungeons_store.access(args.game, args.profile)))
    elif args.command == 'dungeons-stop':
        print(json.dumps({'stopped': dungeons.stop(args.game)}))
    elif args.command == 'dungeons-forget':
        dungeons.forget(args.game)
        print(json.dumps(dungeons.status()))
    elif args.command == 'dungeons-mods-search':
        print(json.dumps(dungeon_mods.search(args.game, args.query, args.sort, args.page)))
    elif args.command == 'dungeons-mods-detail':
        print(json.dumps(dungeon_mods.details(args.game, args.project)))
    elif args.command == 'dungeons-mods-files':
        print(json.dumps(dungeon_mods.files(args.game, args.project, args.page)))
    elif args.command == 'dungeons-mods-installed':
        mods, game_folder = dungeon_mods.installed(args.game), dungeon_mods.game_folder_mods(args.game)
        dungeon_mods.check(args.game, mods, game_folder)   # problem: made for an earlier version of the game
        print(json.dumps({'mods': mods, 'gameFolder': game_folder, 'running': dungeon_mods.game_running(args.game)}))
    elif args.command == 'nexus-account':
        print(json.dumps(nexus.status()))
    elif args.command == 'nexus-validate':
        print(json.dumps(nexus.validate()))
    elif args.command == 'nexus-forget':
        print(json.dumps(nexus.forget()))
    elif args.command == 'cache-status':
        # only reads; clearing takes the lock and the running-game gate below
        print(json.dumps(caches.status()))
    else:
        DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (DATA / 'operation.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Another launcher operation is already running.')
            if game_running():
                raise RuntimeError('Close the current Minecraft session first.')
            if args.command in ('play', 'setup', 'repair', 'download'):
                require_runtime(engine, args.graphics_backend or graphics_backend.read_backend(args.profile))
            if args.command == 'dungeons-play':
                backend = dungeons.resolve_backend(args.game, engine, args.graphics_backend or graphics_backend.read_backend(args.profile))
                require_runtime(engine, backend)
                code = dungeons.play(args.game, args.profile, engine, backend, metal_hud=args.metal_hud)
                if code:
                    raise SystemExit(code)
            elif args.command == 'steam-uninstall':
                steam_guard(args.game, 'uninstalling Steam')
                steam.uninstall()
            elif args.command in ('steam-setup', 'steam-open'):
                backend = dungeons.resolve_backend(args.game, engine, args.graphics_backend or graphics_backend.read_backend(args.profile))
                require_runtime(engine, backend)
                wine = dungeons.wine_for(backend)
                if steam.needs_update(wine):
                    steam_guard(args.game, 'switching Steam to another runtime')
                environment, _ = dungeons.environment(args.game, backend, steam.PREFIX)
                if args.command == 'steam-setup':
                    steam.setup(wine, environment, dungeons.lane_of(backend))
                else:
                    # its progress goes to the log; the answer is the status alone
                    steam.open_steam(wine, environment, dungeons.lane_of(backend),
                                     emit=lambda message: print(message, file=sys.stderr, flush=True))
                    print(json.dumps(steam_status(args, engine)))
            elif args.command == 'dungeons-download':
                try:
                    dungeons_store.download(args.game, args.profile, args.method, args.folder)
                except RuntimeError as error:
                    # the reason, for the launcher's alert (GameSlots.swift)
                    print(json.dumps({'type': 'download-error', 'message': str(error)}), flush=True)
                    raise
            elif args.command == 'arke-prepare':
                game = args.game_dir.resolve()
                if game_record(game) is None:
                    raise RuntimeError('Select an installed Minecraft build first.')
                backend = effective_backend(engine, args.graphics_backend, args.profile)
                print(json.dumps(arke_settings.prepare(args.profile, prefix, game, backend)))
            elif args.command == 'arke-detected':
                game = args.game_dir.resolve()
                print(json.dumps({'detected': game_record(game) is not None and arke_settings.detected(prefix, game)}))
            elif args.command == 'arke-settings-ack':
                print(json.dumps(arke_settings.acknowledge(args.profile, args.graphics_backend, args.notice)))
            elif args.command == 'arke-settings-warning':
                print(json.dumps(arke_settings.customization_warning(
                    args.profile, prefix, [g['path'] for g in installed_games()], args.acknowledge)))
            elif args.command == 'onboarding-login':
                print(json.dumps(onboarding.sign_in(args.profile, args.expected_store_scope, XODUS)))
            elif args.command == 'install-metalsharp':
                command = [sys.executable, str(ROOT / 'scripts/install-metalsharp.py')]
                if args.archive:
                    command += ['--archive', str(args.archive.resolve())]
                run_streamed(command, check=True)
            elif args.command == 'install-rosetta':
                onboarding.install_rosetta(args.agree_to_license)
                print(json.dumps(onboarding.snapshot(args.profile, XODUS)))
            elif args.command in ('xbox-login', 'xbox-add'):
                try:
                    emit = lambda event: print(json.dumps(event), flush=True)
                    if args.command == 'xbox-add':
                        xbox.add_account(emit)
                    else:
                        accounts.find_account(args.account)
                        if launcher_auth.enabled() and launcher_auth.unified_sign_in_enabled():
                            launcher_auth.add_account(emit, replace=args.account)
                        else:
                            xbox.sign_in(args.account, emit)
                except Exception as error:
                    # OAuth/service bodies and arbitrary exception text must never enter Activity.
                    message = str(error) if isinstance(error, RuntimeError) else 'Xbox sign-in could not complete. Try again.'
                    print(json.dumps({'type': 'error', 'message': message}), flush=True)
                    raise SystemExit(1)
            elif args.command == 'xbox-logout':
                xbox.sign_out(args.account)
            elif args.command == 'account-select':
                accounts.select(args.account)
                print('Global Xbox account selection saved.', flush=True)
            elif args.command == 'profile-account':
                accounts.assign(args.profile, args.account)
                print('Profile account selection saved.', flush=True)
            elif args.command == 'profile-create':
                print(json.dumps(create_profile(args.name)))
            elif args.command == 'profile-rename':
                print(json.dumps(rename_profile(args.profile, args.name)))
            elif args.command == 'profile-archive':
                print('Profile archive:', lifecycle.archive_profile(args.profile, args.destination, prefix_override=args.prefix, engine=engine), flush=True)
            elif args.command == 'profile-restore':
                print(json.dumps(lifecycle.restore_profile(args.source, args.name)))
            elif args.command == 'profile-remove':
                print(json.dumps(lifecycle.remove_profile(args.profile)))
            elif args.command == 'profile-delete':
                print(json.dumps(lifecycle.delete_profile(args.profile, removed=args.removed)))
            elif args.command == 'delete-build' and (ios_build := ios.record(args.game_dir)):
                # an iOS edition copy: the kept IPA and its prepared app; the game's own data is kept
                print(json.dumps(ios.delete(ios_build['version'])))
            elif args.command == 'delete-build':
                # shared by every profile; profile data (worlds, packs, enhancements) is kept
                print(json.dumps(launcher_installation.delete_build(
                    args.game_dir, installed_games(), [ARTIFACTS / 'games', ARTIFACTS / 'Minecraft'])))
            elif args.command == 'reset-launcher':
                summary = lifecycle.reset_launcher()
                print('Launcher settings reset to defaults. Xbox accounts removed: '
                      + (', '.join(summary['accounts']) or 'none')
                      + '. Microsoft Store credentials cleared for '
                      + str(len(summary['storeScopes'])) + ' account namespaces.', flush=True)
                print('Microsoft sign-in window signed out (Blockintosh\'s own web data; your browsers are untouched).'
                      if not summary['signInWebDataKept'] else
                      'Some of the Microsoft sign-in window\'s web data could not be removed: delete '
                      '~/Library/WebKit/blockintosh-engine and ~/Library/HTTPStorages/blockintosh-engine.binarycookies.',
                      flush=True)
                if summary['legacySignInsKept']:
                    print(str(summary['legacySignInsKept']) + ' sign-ins saved by Blockintosh before 0.7.0 could not be '
                          'removed from the Keychain. Delete "BedrockOnMacOS Xbox" and "Xodus Service" items in '
                          'Keychain Access to remove them.', flush=True)
                print('Runtime state cleared from ' + str(summary['prefixes'])
                      + ' Wine prefixes. Worlds, add-ons and archived backups kept for: '
                      + ', '.join(summary['profiles']), flush=True)
            elif args.command == 'profile-recover':
                print(json.dumps(lifecycle.recover_profile(args.id)))
            elif args.command == 'graphics':
                apply_graphics(prefix, args.vsync == 'on', args.fps, args.edition, args.profile)
            elif args.command == 'display-setting':
                display.save(args.profile, args.hidpi == 'on')
                print('HiDPI ' + ('enabled' if args.hidpi == 'on' else 'disabled') + ' for this profile’s next launch.', flush=True)
            elif args.command == 'metal3-setting':
                graphics_backend.save_metal3_fallback(args.profile, args.enabled == 'on')
                print('Metal 3 fallback ' + ('enabled' if args.enabled == 'on' else 'disabled') + ' for this profile’s next launch.', flush=True)
            elif args.command == 'fex-metalfx-setting':
                lane_name = 'FEX' if args.lane == 'fex' else 'Rosetta Mullion'
                if args.scale is None and args.sharpness is None:
                    raise ValueError('Choose a MetalFX scale or sharpening.')
                if args.scale is not None:
                    fex_metalfx.save(args.profile, args.scale, args.lane)
                    print('MetalFX scale saved for this profile: ' + args.scale + '. Applies on the next ' +
                          lane_name + ' launch.', flush=True)
                if args.sharpness is not None:
                    fex_metalfx.save_sharpness(args.profile, args.sharpness, args.lane)
                    print('MetalFX sharpening saved for this profile: ' +
                          ('automatic' if args.sharpness == 'auto' else args.sharpness + '%') +
                          '. Applies on the next ' + lane_name + ' launch.', flush=True)
            elif args.command == 'fex-dlss-quality':
                if args.lane == 'gptk':
                    gptk_dlss.save_quality(args.profile, args.quality)
                else:
                    fex_features.save_quality(args.profile, args.quality, args.lane)
                print('DLSS quality saved for this profile: ' + args.quality + '. Applies on the next ' +
                      {'fex': 'FEX', 'mullion': 'Rosetta Mullion', 'gptk': 'GPTK'}[args.lane] + ' launch.', flush=True)
            elif args.command == 'transition-restore':
                safety = transition.restore(args.snapshot)
                print('Restored launcher state and prefix registries from ' + args.snapshot + '. The state just before '
                      'this restore is kept as ' + safety.name + '.', flush=True)
            elif args.command == 'uwp-setting':
                uwp.set_enabled(args.enabled == 'on')
                print('Windows 10 Edition (UWP) builds ' + ('are on: choose WIN 10 under Install a build.' if args.enabled == 'on'
                      else 'are off. Installed Windows 10 Edition builds and their saves are kept.'), flush=True)
            elif args.command == 'fex-feature-setting':
                fex_features.save(args.profile, args.feature, args.enabled == 'on', args.lane)
                print(('FEX ' if args.lane == 'fex' else 'Mullion ') + args.feature.upper() +
                      ' saved for this profile. Applies on the next launch.', flush=True)
            elif args.command == 'gptk-metalfx-setting':
                if args.scale is None and args.sharpness is None:
                    raise ValueError('Choose a GPTK MetalFX scale or sharpening.')
                if args.scale is not None:
                    gptk_metalfx.save_scale(args.profile, args.scale)
                    print('GPTK MetalFX scale saved for this profile: ' + args.scale + '. Applies on the next launch.', flush=True)
                if args.sharpness is not None:
                    gptk_metalfx.save_sharpness(args.profile, args.sharpness)
                    print('GPTK MetalFX sharpening saved for this profile: ' + ('automatic' if args.sharpness == 'auto' else args.sharpness + '%') + '. Applies on the next launch.', flush=True)
            elif args.command == 'gptk-rtx-setting':
                gptk_metalfx.save_ray_tracing(args.profile, args.backend, args.enabled == 'on')
                print(('GPTK 3' if args.backend == 'd3dmetal-gptk3' else 'GPTK 4') + ' ray tracing ' +
                      ('enabled' if args.enabled == 'on' else 'disabled') + ' for this profile’s next launch.', flush=True)
            elif args.command == 'gptk-dlss-setting':
                gptk_metalfx.save(args.profile, args.enabled == 'on')
                print('GPTK DLSS via MetalFX ' + ('enabled' if args.enabled == 'on' else 'disabled') + ' for this profile’s next launch.', flush=True)
            elif args.command == 'treatment-cache-setting':
                treatment_cache.save(args.profile, args.edition, args.enabled == 'on')
                print('Treatment cache workaround ' + ('enabled' if args.enabled == 'on' else 'disabled')
                      + ' for this profile’s ' + args.edition + ' launches.', flush=True)
            elif args.command == 'clear-treatment-cache':
                treatment_cache.clear(prefix, args.edition, args.profile,
                                      emit=lambda message: print(message, flush=True))
            elif args.command == 'cache-clear':
                if dungeons.running_games():
                    raise RuntimeError('Close Minecraft Dungeons, Dungeons II and Legends first.')
                caches.clear(args.kind, emit=lambda message: print(message, flush=True))
            elif args.command == 'graphics-backend':
                if args.backend.startswith('fex-') != (engine == metalsharp.ENGINE):
                    raise RuntimeError('Select graphics for the active CPU runtime.')
                require_game_macos(args.backend)
                plan = graphics_backend.runtime_plan(args.backend)
                if not plan['available']:
                    raise RuntimeError('Install the selected graphics runtime in Settings first.')
                graphics_backend.save_backend(args.profile, args.backend)
                print('Graphics backend saved for this profile: ' + args.backend, flush=True)
            elif args.command == 'install-gptk3':
                if args.source:
                    destination = launcher_gptk.install(args.source)
                else:
                    destination = launcher_gptk.download_and_install(args.agree_to_license,
                        emit=lambda event: print(json.dumps(event), flush=True))
                graphics_backend.save_backend(args.profile, 'd3dmetal-gptk3')
                print('GPTK 3.0 installed and selected for this profile: ' + str(destination), flush=True)
            elif args.command in ('runtime-compatibility', 'preview-compatibility'):
                runtime_compat.save(args.enabled == 'on')
                print('Gaming Services compatibility retry ' + ('enabled' if args.enabled == 'on' else 'disabled') + ' for all profiles and both editions.', flush=True)
            elif args.command == 'achievements-setting':
                game_events.save_achievements(args.profile, args.enabled == 'on')
                print('Xbox achievements ' + ('turned on' if args.enabled == 'on' else 'turned off') + ' for this profile.', flush=True)
            elif args.command == 'presence-setting':
                presence.save(args.profile, args.enabled == 'on')
                print('Xbox presence ' + ('enabled' if args.enabled == 'on' else 'disabled') + ' for this profile.', flush=True)
            elif args.command == 'import-content':
                for path in args.files:
                    for destination in import_content(prefix, path, args.edition):
                        print('Imported:', destination, flush=True)
            elif args.command == 'mods-install':
                launcher_mods.install(prefix, args.project, args.file, args.page, args.edition)
            elif args.command == 'dungeons-mods-install':
                dungeon_mods.install(args.game, args.project, args.file, args.page)
            elif args.command == 'dungeons-mods-remove':
                dungeon_mods.remove(args.game, args.mod)
            elif args.command == 'dungeons-mods-import':
                dungeon_mods.import_local(args.game, args.files)
            elif args.command == 'dungeons-mods-nxm':
                link = os.environ.get('BOM_NXM_URL', '')
                if not link:
                    raise RuntimeError('No Nexus Mods link was given.')
                nexus.install_link(link)
            elif args.command == 'enhancement-install':
                enhancements.install(prefix, game, selected_game['version'], args.id, args.source, replace=args.replace,
                                     loader_version=args.loader_version)
            elif args.command == 'enhancement-remove':
                enhancements.remove(prefix, game, args.id)
            elif args.command == 'enhancement-mod-install':
                enhancements.install_mod(prefix, game, args.source)
            elif args.command == 'enhancement-mod-library-install':
                levi = enhancements.root_for(prefix, game, 'levilamina')
                enhancements.mods_folder(prefix, game)  # LeviLamina must be installed
                loader = enhancements.read_json(levi / 'receipt.json').get('version')
                levimc_mods.install(levi, loader, args.mod, args.mod_version)
            elif args.command == 'enhancement-mod-remove':
                enhancements.remove_mod(prefix, game, args.folder)
            elif args.command == 'enhancement-dll-add':
                dll_injection.add(prefix, game, args.source)
            elif args.command == 'enhancement-dll-remove':
                dll_injection.remove(prefix, game, args.dll)
            elif args.command == 'enhancement-dll-client-install':
                dll_clients.install(prefix, game, args.client, selected_game.get('packageVersion'))
            elif args.command == 'enhancement-dll-setting':
                if args.enabled is None and args.delay is None and args.dll_enabled is None and args.directx11 is None:
                    raise ValueError('Choose a DLL injection setting.')
                if args.dll_enabled is not None and args.dll is None:
                    raise ValueError('Name the DLL to enable or disable.')
                dll_injection.configure(prefix, game,
                                        enabled=None if args.enabled is None else args.enabled == 'on',
                                        delay=args.delay, dll=args.dll,
                                        dll_enabled=None if args.dll_enabled is None else args.dll_enabled == 'on',
                                        directx11=None if args.directx11 is None else args.directx11 == 'on')
                print('DLL injection settings saved. Apply on the next launch.', flush=True)
            elif args.command == 'enhancement-enable':
                enhancements.set_enabled(prefix, game, args.id, args.enabled == 'on')
            elif args.command == 'enhancement-tune':
                enhancements.tune(prefix, game, args.pack, args.fog, args.emissivity, args.roughness)
            elif args.command == 'remove-pack':
                print('Pack removed. Recovery files:', remove_pack(prefix, args.pack, args.edition), flush=True)
            elif args.command in ('export-world', 'backup-world'):
                if args.command == 'backup-world':
                    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                    world_name = next((world['name'] for world in worlds(prefix) if world['id'] == args.world), args.world)
                    destination = DATA / 'backups' / args.profile / (safe_name(world_name) + '-' + stamp + '.mcworld')
                else:
                    destination = args.destination
                print('World archive:', export_world(prefix, args.world, destination), flush=True)
            elif args.command == 'shortcut':
                selected_backend = graphics_backend.require_supported(effective_backend(engine, args.graphics_backend or graphics_backend.read_backend(args.profile), args.profile))
                if game_record(args.game_dir.resolve()) is None:
                    raise RuntimeError('Select an installed build for the shortcut.')
                destination = create_shortcut(args.template_app, args.destination, ROOT, args.profile,
                                              engine, args.game_dir.resolve(), args.metal_hud, selected_backend)
                print('Direct-launch app:', destination, flush=True)
            else:
                store_profile = getattr(args, 'store_profile', None)
                if args.command == 'account-store-login' and store_profile:
                    accounts.assign_store_scope(store_profile, store_profile)
                    scope = accounts.store_scope(store_profile)
                elif args.command == 'account-store-login':
                    scope = accounts.find_account(args.account)['storeScope']
                else:
                    scope = accounts.store_scope(args.profile)
                if args.command == 'login' and args.expected_store_scope and args.expected_store_scope != scope:
                    raise RuntimeError('The selected account changed. Press Play again to sign in for the current account.')
                if args.command == 'login' and launcher_auth.enabled():
                    accounts.assign_store_scope(args.profile, args.profile)
                    scope = accounts.store_scope(args.profile)
                env = accounts.scope_environment(scope)
                env['BOM_HIDPI'] = '1' if display.enabled(args.profile) else '0'
                env['BOM_METAL3_FALLBACK'] = '1' if graphics_backend.metal3_fallback(args.profile) else '0'
                if not launcher_auth.enabled() and scope != 'default' and (not XODUS.is_file() or b'BOM_XODUS_PROFILE' not in XODUS.read_bytes()):
                    raise RuntimeError('Rebuild native Xodus before using saved-account Store sign-in.')
                if args.command in ('login', 'account-store-login'):
                    if launcher_auth.enabled():
                        launcher_auth.sign_in_store_only(scope, lambda event: print(json.dumps(event), flush=True))
                        return
                    subprocess.run([str(XODUS), 'login'], env=env, check=True)
                    store = accounts.store_status(scope)
                    if not store['available'] or not store['saved']:
                        raise RuntimeError('Store credentials were not saved. Complete Microsoft Store sign-in and try again.')
                    print('Microsoft Store credentials saved for the selected account. Acquisition will verify its license.', flush=True)
                elif args.command == 'download' and args.edition == uwp.EDITION:
                    # Ownership is verified with the profile's Store account before anything is downloaded.
                    uwp.download(args.version, XODUS, env)
                elif args.command == 'download':
                    env = download_options(env, args.edition, args.product_id, args.connections)
                    selected_backend = graphics_backend.require_supported(effective_backend(engine, args.graphics_backend or graphics_backend.read_backend(args.profile), args.profile))
                    install_build(args.edition, args.version, prefix, engine, selected_backend, env,
                                  profile=args.profile, side_by_side=args.side_by_side)
                else:
                    selected_backend = graphics_backend.require_supported(effective_backend(engine, args.graphics_backend or graphics_backend.read_backend(args.profile), args.profile))
                    if args.command == 'play' and not launch_check(args.profile, args.game_dir, selected_backend, engine)['ready']:
                        raise RuntimeError('Microsoft Store sign-in is still required for this profile. Sign in with the account that owns Minecraft, then press Play again.')
                    if args.command in ('play', 'setup', 'repair'):
                        env = diagnostics.new_launch(env, profile=args.profile, engine=engine,
                                                     backend=selected_backend, data=DATA,
                                                     operation='launch' if args.command == 'play' else args.command)
                    if game_record(args.game_dir.resolve()) is None:
                        raise RuntimeError('Select a complete installed build before launching.')
                    if args.command == 'play':
                        # The Xbox title tokens take a few seconds on the network: mint them while the launch gets ready.
                        xbox.prefetch_title(args.profile)
                    if game_record(args.game_dir.resolve()).get('edition') == uwp.EDITION:
                        if args.command != 'play':
                            print('Windows 10 Edition builds set up their own prefix when they start.', flush=True)
                            return
                        # The profile's Xbox account, as GDK launches sign in: the Windows-title session in a
                        # pre-auth file, renewed while the game runs, scrubbed from the prefix afterwards.
                        uwp_prefix = uwp.prepare_prefix(args.profile, selected_backend)
                        # the lane's own wineserver stops its prefix: Rosetta's, or FEX's for a FEX launch
                        uwp_engine = uwp.engine_for(uwp.resolve_backend(selected_backend))
                        env, online = xbox.prepare_launch(args.profile, uwp_prefix, uwp_engine, env)
                        # A Store licence only when Microsoft issues one to the profile's Store account now.
                        licensed = uwp.launch_licence(XODUS, env)
                        renewal = xbox.title_renewal(args.profile, env) if online else None
                        try:
                            code = uwp.play(args.game_dir, args.profile, selected_backend,
                                            preauth=env.get('WINEGDK_PREAUTH_DEVICE') if online else None,
                                            licensed=licensed, metal_hud=args.metal_hud, launch_env=env)
                        finally:
                            if renewal is not None:
                                renewal.stop()
                            if online:
                                xbox.clear_registry(uwp_prefix, uwp_engine)
                        print('Minecraft for Windows 10 exited (status ' + str(code) + ').', flush=True)
                        return
                    launcher_installation.verify(args.game_dir)
                    # launch-experiment.py doesn't verify the same build again
                    env['BOM_INSTALL_VERIFIED'] = str(args.game_dir.resolve())
                    if args.command == 'play':
                        # Configure a new Arke profile before deriving DLSS/DXR launch flags.
                        # Subsequent launches preserve the player's settings.
                        arke = arke_settings.prepare(args.profile, prefix, args.game_dir, selected_backend)
                    command = game_command(args.game_dir, prefix, engine, selected_backend,
                                           getattr(args, 'debug_channels', diagnostics.DEFAULT_DEBUG_CHANNELS))
                    # DLL injection's DirectX 11 setting: client DLLs hook DirectX 11 where DirectX 12 stalls them
                    directx11 = (args.command == 'play' and not getattr(args, 'metalfx', False) and
                                 dll_injection.directx11(prefix, args.game_dir.resolve()))
                    if directx11 and selected_backend not in dll_injection.DIRECTX11_BACKENDS:
                        print('DLL injection: this renderer has no DirectX 11 mode, so Minecraft starts with DirectX 12. '
                              'Choose Rosetta with GPTK in Settings → Runtime for DirectX 11.', flush=True)
                        directx11 = False
                    if directx11:
                        command.append('--disable-d3d12')
                        print('DLL injection: Minecraft starts with DirectX 11 for its client DLLs '
                              '(DLSS, MetalFX, ray tracing and shader packs are DirectX 12\'s and stay off).', flush=True)
                    if getattr(args, 'advanced_freeze_diagnostics', False):
                        command.append('--advanced-freeze-diagnostics')
                    if getattr(args, 'metalfx', False):
                        command.append('--metalfx')
                    if getattr(args, 'metalfx_nvidia', False):
                        command.append('--metalfx-nvidia')
                    elif (args.command == 'play' and not getattr(args, 'metalfx', False) and not directx11 and
                          selected_backend in gptk_metalfx.BACKENDS and gptk_metalfx.enabled(args.profile)):
                        # The profile's DLSS via MetalFX for GPTK: Apple's bridge with an NVIDIA identity
                        command.append('--gptk-dlss')
                    if args.command == 'play' and selected_backend in gptk_metalfx.RAY_TRACING and not directx11:
                        command += ['--gptk-dxr', 'on' if gptk_metalfx.ray_tracing(args.profile, selected_backend) else 'off']
                    if args.command == 'repair':
                        print('Minecraft data backup:', lifecycle.repair_backup(args.profile, prefix_override=args.prefix, engine=engine), flush=True)
                        command.append('--repair-gameinput')
                    if getattr(args, 'rebuild_windows', False):
                        # after the backup above; --setup-only below sets Windows up again
                        if not launcher_engine.clear(launcher_engine.runtime_wine(engine), prefix, env, backup=False):
                            raise RuntimeError('This profile\'s Windows environment is outside Blockintosh\'s data '
                                               'folder, so it was left as it is.')
                        print('Removed this profile\'s Windows files; setting them up again. Worlds, add-ons, skins '
                              'and sign-ins were kept.', flush=True)
                    if args.metal_hud:
                        command.append('--metal-hud')
                    if args.command in ('setup', 'repair'):
                        command.append('--setup-only')
                    online = False
                    events = game_events.Session()
                    renewal = None
                    uploader = None
                    if args.command == 'play':
                        env['BOM_METAL3_FALLBACK'] = '1' if graphics_backend.metal3_fallback(args.profile) else '0'
                        if arke['changes']:
                            print('Arke settings applied: ' + ', '.join(row['title'] + ' ' + row['value'].lower() for row in arke['changes']) + '.', flush=True)
                        if args.latency_trace:
                            env.update(BOM_INPUT_LATENCY_TRACE='1', BOM_METAL_PRESENT_TRACE='1')
                        if args.triple_buffering:
                            env['BOM_METAL_DRAWABLE_COUNT'] = '3'
                        video.configure_launch(args.profile, env)
                        if not INTEL:  # MetalFX, RTX and DLSS are the Apple-silicon renderers' (Blockintosh Intel has none)
                            fex_metalfx.configure_launch(args.profile, env, selected_backend)
                        gptk_metalfx.configure_launch(args.profile, env, selected_backend)
                        gptk_dlss.configure_launch(args.profile, env, not getattr(args, 'metalfx', False) and
                                                   not directx11 and selected_backend in gptk_metalfx.BACKENDS and
                                                   gptk_metalfx.enabled(args.profile))
                        treatment_cache.configure_launch(args.profile, env)
                        # A runtime update or a repair runs before Xbox credentials go into the prefix: a rebuild
                        # (launcher_engine.prepare) would remove them.
                        if (prefix / 'system.reg').is_file() and launcher_engine.needs_setup(launcher_engine.runtime_wine(engine), prefix):
                            print('Updating this profile\'s Windows environment before launch…', flush=True)
                            run_streamed(game_command(args.game_dir, prefix, engine, selected_backend) + ['--setup-only'],
                                         env=env, check=True)
                        if not (prefix / 'system.reg').is_file():
                            print('Preparing the selected profile runtime before launch…', flush=True)
                            run_streamed(game_command(args.game_dir, prefix, engine, selected_backend) + ['--setup-only'],
                                         env=env, check=True)
                            if not (prefix / 'system.reg').is_file():
                                raise RuntimeError('Runtime preparation did not create the selected profile. See Activity for details.')
                        if args.editor:
                            command.append('--editor')
                        elif args.server:
                            import launcher_bedrock_connect
                            launcher_bedrock_connect.address(args.server)
                            command += ['--server', args.server]
                            print('Minecraft joins ' + args.server + ' once it starts.', flush=True)
                        # Game Mode, and the game hosts that carry it, are Apple silicon's: Intel Macs run Wine's own loader
                        if not args.no_game_mode and not INTEL and engine in (ENGINE, metalsharp.ENGINE):
                            command.append('--game-mode')
                        achievements_opted_in = (
                            accounts.resolve(args.profile) is not None
                            and game_events.achievements_enabled(args.profile))
                        if achievements_opted_in:
                            env, online = xbox.prepare_launch(
                                args.profile, prefix, engine, env,
                                achievements=True)
                        else:
                            env, online = xbox.prepare_launch(
                                args.profile, prefix, engine, env)
                        # Opt-in (BOM_GAME_EVENTS=record): keep what the game reports to Xbox Live.
                        # Xbox achievements: record what the game reports and send exactly that
                        # to the selected Xbox account, independent of Microsoft Store sign-in.
                        achievements = online and achievements_opted_in
                        events = game_events.prepare(env, accounts.resolve(args.profile) if online else None,
                                                     enabled=achievements)
                        renewal = xbox.title_renewal(args.profile, env) if online else None
                        uploader = xbox.event_uploader(args.profile, env, events) if achievements else None
                        if online and not achievements:
                            print('Xbox achievements: off for this profile (Settings > Experimental).', flush=True)
                        import launcher_overlay
                        launcher_overlay.configure_launch(args.profile, env)
                        if online:
                            command.append('--native-threading')
                    online_presence = presence.session(args.profile, emit=lambda message: print(message, flush=True)) if online else presence.Session()
                    try:
                        if args.command == 'play':
                            rejected = []
                            try:
                                runtime_compat.launch(command, env,
                                    allow_retry=runtime_compat.enabled(), on_staged=online_presence.start,
                                    on_line=lambda line: rejected.append(True) if xodus_authentication_failed(line) else None)
                            except subprocess.CalledProcessError:
                                if rejected:
                                    raise store_session_rejected(env, 'Minecraft') from None
                                raise
                        else:
                            run_streamed(command, env=env, check=True)
                    finally:
                        online_presence.stop()
                        if renewal is not None:
                            renewal.stop()
                        if uploader is not None:
                            uploader.stop()
                        game_events.finish(events, emit=lambda line: print(line, flush=True))
                        if online:
                            xbox.clear_registry(prefix, engine)
            if args.command in arke_settings.CUSTOMIZATION_COMMANDS:
                arke_settings.customize(args.profile)


def cli():
    failure.watch_output()
    try:
        import launcher_java_service as java_service
        if java_service.handles(sys.argv[1:]):
            # Java Edition runs natively: no Bedrock profile, prefix or runtime (launcher_java_service.py)
            java_service.main(java_service.strip_globals(sys.argv[1:]))
            return 0
        main()
        return 0
    except subprocess.CalledProcessError as error:
        print('Launch child process returned exit status ' + str(error.returncode) + '.', file=sys.stderr)
        failure.report(error)
        return diagnostics.exit_status(error.returncode)
    except (RuntimeError, ValueError, OSError, zipfile.BadZipFile) as error:
        print(str(error), file=sys.stderr)
        failure.report(error)
        return 1
    except KeyboardInterrupt:
        print('Operation interrupted.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    raise SystemExit(cli())
