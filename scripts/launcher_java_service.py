"""Java Edition commands for the native launcher: launcher_service.py hands every java-* command here.

Java Edition runs natively (no Wine), so these never touch a Bedrock profile's prefix or runtime and keep their own
operation lock (DATA/java/operation.lock): a Bedrock operation and a Java one can run side by side, two Java ones
cannot. Commands that only read print one JSON object; install, sign-in and play stream JSON events (progress,
device codes) and plain lines (the game's log) as they go.
"""
import argparse
import fcntl
import json
import os
import sys

from launcher_paths import INTEL, PACKAGED
import launcher_java_activity as activity
import launcher_java_addons as addons
import launcher_java_auth as auth
import launcher_java_content as content
import launcher_java_glue as glue
import launcher_java_install as install
import launcher_java_instances as instances
import launcher_java_launch as launch
import launcher_java_meta as meta
import launcher_java_modpacks as modpacks
import launcher_java_runtime as runtime
import launcher_java_settings as settings

LOCK = meta.JAVA / 'operation.lock'


def emit(event):
    print(json.dumps(event), flush=True)


def output(value):
    print(json.dumps(value), flush=True)


def status():
    ok, reason = glue.available()
    vulkan, vulkan_reason = glue.vulkan_available()
    current = launch.running()
    return {
        'intel': INTEL, 'winemetalgl': ok, 'winemetalglReason': reason, 'renderers': list(glue.RENDERERS),
        'vulkan': vulkan, 'vulkanReason': vulkan_reason,
        'instances': instances.listing(), 'accounts': auth.listing(), 'runtimes': runtime.installed(),
        'running': {'instance': current['instance'], 'started': current.get('started')} if current else None,
        'unsupported': instances.unsupported(),
    }


def versions(include):
    listed = meta.versions(('release', *include))
    latest = listed.get('latest') or {}
    return {'latest': {'release': latest.get('release'), 'snapshot': latest.get('snapshot')},
            'versions': [dict(entry, winemetalgl=not INTEL and not _lwjgl2(entry), vulkan=not INTEL and _vulkan(entry))
                         for entry in listed['versions']]}


def _lwjgl2(entry):
    """Versions before 1.13 (17w43a) run on LWJGL 2, which WineMetalGL's glue doesn't cover."""
    return (entry.get('releaseTime') or '') < '2017-10-25'


def _vulkan(entry):
    """Versions Minecraft can draw with Vulkan itself, from 26.2-snapshot-2 on."""
    return (entry.get('releaseTime') or '') >= '2026-04-09T12'


def instance_info(identifier):
    record = instances.read(identifier)
    info = instances.version_info(record)
    summary = instances.summary(record)
    vulkan, vulkan_reason = glue.vulkan_available(info)
    summary.update(installed=install.installed(info), java=meta.java_major(info),
                   renderer=record.get('renderer') or glue.DEFAULT,
                   effectiveRenderer=glue.effective(info, record.get('renderer') or glue.DEFAULT),
                   winemetalgl=glue.available(info)[0], winemetalglReason=glue.available(info)[1],
                   vulkan=vulkan, vulkanReason=vulkan_reason)
    return summary


def credentials(record, account):
    """The launch's identity: the instance's (or selected) account — a Microsoft sign-in minted now, or a local
    profile with no sign-in at all. Development builds may play offline with BOM_JAVA_OFFLINE_NAME (never packaged)."""
    offline = os.environ.get('BOM_JAVA_OFFLINE_NAME')
    if offline and not PACKAGED:
        import uuid
        return {'name': offline, 'uuid': str(uuid.uuid3(uuid.NAMESPACE_DNS, 'OfflinePlayer:' + offline)),
                'accessToken': '0'}
    return auth.credentials(account or record.get('account'))


def parser():
    result = argparse.ArgumentParser(prog='launcher_service.py java-*')
    commands = result.add_subparsers(dest='command', required=True)
    commands.add_parser('java-status')
    commands.add_parser('java-dashboard')
    commands.add_parser('java-settings')
    commands.add_parser('java-settings-set').add_argument('--json', required=True, help='a JSON object of settings to change')
    listed = commands.add_parser('java-versions')
    listed.add_argument('--include', action='append', default=[], choices=('snapshot', 'old_beta', 'old_alpha'))
    loaders = commands.add_parser('java-loader-versions')
    loaders.add_argument('--loader', required=True, choices=tuple(meta.LOADERS))
    loaders.add_argument('--game', required=True)
    addon_list = commands.add_parser('java-addon-versions')
    addon_list.add_argument('--addon', required=True, choices=tuple(addons.ADDONS))
    addon_list.add_argument('--game', required=True)
    addon_list.add_argument('--loader', required=True)
    addon_check = commands.add_parser('java-addons')
    addon_check.add_argument('--game', required=True)
    addon_check.add_argument('--loader', required=True)
    commands.add_parser('java-accounts')
    detail = commands.add_parser('java-project-detail')
    detail.add_argument('--project', required=True)
    detail.add_argument('--instance')
    detail.add_argument('--kind', choices=tuple(content.KINDS))
    found = commands.add_parser('java-content-search')
    found.add_argument('--instance', required=True)
    found.add_argument('--kind', required=True, choices=tuple(content.KINDS))
    found.add_argument('--query', default='')
    found.add_argument('--offset', type=int, default=0)
    found.add_argument('--sort', default='relevance', choices=content.SORTS)
    found.add_argument('--source', default='modrinth', choices=content.SOURCES)
    for name in ('java-content-installed', 'java-content-identify', 'java-content-install', 'java-content-remove', 'java-content-toggle',
                 'java-shader-use'):
        parsed = commands.add_parser(name)
        parsed.add_argument('--instance', required=True)
        parsed.add_argument('--kind', default='shader', choices=tuple(content.KINDS))
        if name == 'java-content-install':
            parsed.add_argument('--project', required=True)
        if name in ('java-content-remove', 'java-content-toggle', 'java-shader-use'):
            parsed.add_argument('--file', required=name != 'java-shader-use', default='')
        if name == 'java-content-toggle':
            parsed.add_argument('--enabled', required=True, choices=('on', 'off'))
    for name in ('java-instance', 'java-install', 'java-instance-delete', 'java-repair'):
        commands.add_parser(name).add_argument('--instance', required=True)
    create = commands.add_parser('java-instance-create')
    create.add_argument('--name', required=True)
    create.add_argument('--game', required=True)
    create.add_argument('--loader', default='vanilla', choices=instances.LOADERS)
    create.add_argument('--loader-version')
    create.add_argument('--addons', default='', help='comma-separated: sodium, iris')
    create.add_argument('--addon-versions', help='a JSON object: {addon: Modrinth version ID}')
    edit = commands.add_parser('java-instance-edit')
    edit.add_argument('--instance', required=True)
    edit.add_argument('--name')
    edit.add_argument('--game')
    edit.add_argument('--loader', choices=instances.LOADERS)
    edit.add_argument('--loader-version')
    edit.add_argument('--addons', help='comma-separated: sodium, iris; empty for none')
    edit.add_argument('--addon-versions', help='a JSON object: {addon: Modrinth version ID}; {} for the newest')
    edit.add_argument('--memory', type=int)
    edit.add_argument('--renderer', choices=glue.RENDERERS)
    edit.add_argument('--jvm-arguments', help='a JSON list of strings')
    edit.add_argument('--width', type=int)
    edit.add_argument('--height', type=int)
    edit.add_argument('--default-size', action='store_true', help='forget the window size')
    edit.add_argument('--default-memory', action='store_true', help='use the memory in Java settings')
    edit.add_argument('--account')
    commands.add_parser('java-instance-link').add_argument('--path', required=True)
    packs = commands.add_parser('java-modpack-search')
    packs.add_argument('--source', default='modrinth', choices=modpacks.SOURCES)
    packs.add_argument('--query', default='')
    packs.add_argument('--game')
    packs.add_argument('--loader')
    packs.add_argument('--offset', type=int, default=0)
    packs.add_argument('--sort', default='relevance', choices=modpacks.SORTS)
    commands.add_parser('java-modpack-versions').add_argument('--project', required=True)
    pack_install = commands.add_parser('java-modpack-install')
    pack_install.add_argument('--project', required=True)
    pack_install.add_argument('--version', help='the pack version; the newest release when left out')
    pack_install.add_argument('--name')
    pack_import = commands.add_parser('java-modpack-import')
    pack_import.add_argument('--path', required=True, help='a .mrpack or CurseForge modpack .zip')
    pack_import.add_argument('--name')
    duplicate = commands.add_parser('java-instance-duplicate')
    duplicate.add_argument('--instance', required=True)
    duplicate.add_argument('--name')
    play = commands.add_parser('java-play')
    play.add_argument('--instance', required=True)
    play.add_argument('--account')
    play.add_argument('--server', help='host or host:port to join once the game starts')
    play.add_argument('--world', help='a singleplayer world (its folder in saves/) to open once the game starts')
    commands.add_parser('java-stop')
    commands.add_parser('java-sign-in')
    commands.add_parser('java-offline').add_argument('--enabled', required=True, choices=('on', 'off'))
    for name in ('java-account-select', 'java-sign-out'):
        commands.add_parser(name).add_argument('--account', required=True)
    # local profiles: a username and a skin, with no Microsoft sign-in (launcher_java_auth)
    profile = commands.add_parser('java-profile-create')
    profile.add_argument('--name', required=True)
    profile.add_argument('--skin', default='')
    edited = commands.add_parser('java-profile-edit')
    edited.add_argument('--profile', required=True)
    edited.add_argument('--name')
    edited.add_argument('--skin')
    edited.add_argument('--no-skin', action='store_true')
    commands.add_parser('java-profile-delete').add_argument('--profile', required=True)
    return result


def _addons(text):
    return [part.strip() for part in (text or '').split(',') if part.strip()]


def _pins(text):
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        raise RuntimeError('The Sodium and Iris versions could not be read.') from None
    return value if isinstance(value, dict) else {}


def locked(function):
    meta.JAVA.mkdir(parents=True, exist_ok=True)
    with LOCK.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another Java Edition operation is already running.') from None
        return function()


def main(argv):
    args = parser().parse_args(argv)
    command = args.command
    # read-only
    if command == 'java-status':
        return output(status())
    if command == 'java-settings':
        # Java settings, and the Java versions Blockintosh has downloaded
        return output({'settings': settings.read(), 'runtimes': runtime.installed()})
    if command == 'java-settings-set':
        try:
            changes = json.loads(args.json)
        except ValueError:
            raise RuntimeError('The Java settings could not be read.') from None
        return output({'settings': settings.write(changes, probe=runtime.probe), 'runtimes': runtime.installed()})
    if command == 'java-dashboard':
        # the classic Play page: playtime by day and the servers joined most recently
        listing = instances.listing()
        return output({'activity': activity.week(listing), 'servers': activity.recent_servers(listing),
                       'allServers': activity.all_servers(listing), 'worlds': activity.recent_worlds(listing),
                       'defaultIcon': activity.default_server_icon(meta.VERSIONS.glob('*/*.jar'))})
    if command == 'java-versions':
        return output(versions(args.include))
    if command == 'java-loader-versions':
        return output({'versions': meta.loader_versions(args.loader, meta.checked_version_id(args.game))})
    if command == 'java-addon-versions':
        return output({'versions': addons.versions(args.addon, meta.checked_version_id(args.game), args.loader)})
    if command == 'java-addons':
        return output(addons.available(meta.checked_version_id(args.game), args.loader))
    if command == 'java-accounts':
        return output(auth.listing())
    if command == 'java-project-detail':
        return output(content.project_detail(args.project, args.instance, args.kind))
    if command == 'java-content-search':
        return output(content.search(args.instance, args.kind, args.query, args.offset, args.sort,
                                     source=args.source))
    if command in ('java-content-installed', 'java-content-identify'):
        return output(content.installed(args.instance, args.kind, identify=command == 'java-content-identify'))
    if command == 'java-instance':
        return output(instance_info(args.instance))
    if command == 'java-modpack-search':
        return output(modpacks.search(args.source, args.query, args.game, args.loader, args.offset, args.sort))
    if command == 'java-modpack-versions':
        return output({'versions': modpacks.versions(args.project)})
    if command == 'java-stop':
        return output({'stopped': launch.stop()})

    def run():
        if command == 'java-instance-create':
            return output(instances.create(args.name, args.game, args.loader, args.loader_version, _addons(args.addons),
                                           _pins(args.addon_versions)))
        if command == 'java-instance-edit':
            changes = {key: getattr(args, key.replace('loaderVersion', 'loader_version'))
                       for key in ('name', 'game', 'loader', 'loaderVersion', 'memory', 'renderer', 'width', 'height')}
            if args.game:
                meta.manifest_entry(args.game)
            if args.addons is not None:
                changes['addons'] = _addons(args.addons)
            if args.addon_versions is not None:
                changes['addonVersions'] = _pins(args.addon_versions)
            if args.jvm_arguments is not None:
                try:
                    changes['jvmArguments'] = json.loads(args.jvm_arguments)
                except ValueError:
                    raise RuntimeError('The Java arguments could not be read.') from None
            if args.account is not None:
                changes['account'] = auth.find(args.account)['id'] if args.account else None
            record = instances.edit(args.instance, **changes)
            if args.default_size or args.default_memory or args.account == '':
                current = instances.read(args.instance)
                if args.default_size:
                    current.update(width=None, height=None)
                if args.default_memory:
                    current['memory'] = None
                if args.account == '':
                    current['account'] = None
                record = instances.summary(instances.write(current))
            return output(record)
        # (these stream progress; the last event, "installed", names the new installation)
        if command == 'java-modpack-install':
            modpacks.install(args.project, args.version, args.name, emit)
            return None
        if command == 'java-modpack-import':
            modpacks.import_pack(args.path, args.name, emit)
            return None
        if command == 'java-instance-link':
            return output(instances.link(args.path))
        if command == 'java-instance-duplicate':
            return output(instances.duplicate(args.instance, args.name))
        if command == 'java-instance-delete':
            if (launch.running() or {}).get('instance') == instances.valid_id(args.instance):
                raise RuntimeError('Quit this instance\'s game before deleting it.')
            return output({'instances': instances.delete(args.instance)})
        if command in ('java-install', 'java-repair'):
            record = instances.read(args.instance)
            info = instances.version_info(record, refresh=command == 'java-repair')
            java = launch.java_for(info, emit)
            install.install(info, emit, instances.game_directory(record['id']), java)
            addons.ensure(record.get('addons'), record['game'], record['loader'], instances.game_directory(record['id']), emit,
                          record.get('addonVersions'))
            glue.effective(info, record.get('renderer') or glue.DEFAULT) == 'winemetalgl' and glue.stage(info)
            return emit({'type': 'installed', 'instance': record['id'], 'message': 'Minecraft ' + info['id'] + ' is ready.'})
        if command == 'java-play':
            record = instances.read(args.instance)
            launch_credentials = credentials(record, args.account)
            # a local profile signs in nowhere: it says who it plays as, and that is all
            if not launch_credentials.get('local'):
                emit({'type': 'progress', 'message': 'Signing in to Minecraft: Java Edition…'})
            if args.server:
                emit({'type': 'progress', 'message': 'Minecraft joins ' + launch.server_address(args.server) + ' once it starts.'})
            code = launch.play(record['id'], launch_credentials, emit=emit, server=args.server,
                               world=args.world)
            if code not in (0, 130, 143, -2, -15):
                raise SystemExit(1)
            return None
        if command == 'java-sign-in':
            if auth.sign_in(emit) is None:
                raise SystemExit(130)
            return None
        if command == 'java-profile-create':
            return output(auth.create_local(args.name, args.skin or None))
        if command == 'java-profile-edit':
            return output(auth.edit_local(args.profile, name=args.name, skin=args.skin, clear_skin=args.no_skin))
        if command == 'java-profile-delete':
            return output(auth.sign_out(args.profile))
        if command == 'java-content-install':
            return output(content.install(args.instance, args.kind, args.project,
                                          emit=lambda event: print(event['message'], file=sys.stderr, flush=True)))
        if command == 'java-content-remove':
            return output(content.remove(args.instance, args.kind, args.file))
        if command == 'java-content-toggle':
            return output(content.toggle(args.instance, args.kind, args.file, args.enabled == 'on'))
        if command == 'java-shader-use':
            return output(content.use_shader(args.instance, args.file or None))
        if command == 'java-offline':
            return output(auth.set_offline(args.enabled == 'on'))
        if command == 'java-account-select':
            return output(auth.select(args.account))
        if command == 'java-sign-out':
            return output(auth.sign_out(args.account))
        raise RuntimeError('Unknown Java Edition command.')

    return locked(run)


def handles(argv):
    """The java-* command in a launcher_service.py command line, if there is one."""
    return next((argument for argument in argv if argument.startswith('java-')), None) is not None


def strip_globals(argv):
    """launcher_service.py's --profile/--runtime/--prefix (which Java Edition doesn't use) taken off the front."""
    rest = list(argv)
    while rest and rest[0] in ('--profile', '--runtime', '--prefix'):
        rest = rest[2:]
    return rest


if __name__ == '__main__':
    try:
        main(strip_globals(sys.argv[1:]))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
