"""Persistent beta launch evidence, with an explicit environment allowlist."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import signal
import sys
import uuid

from launcher_paths import DATA, ROOT, ARTIFACTS, RUNTIME_ROOT
from launcher_log_capture import prune_logs, append_bounded, MAX_EVENT_BYTES

FORCE_LOCALE = 'BOM_FORCE_EN_US'
LOCALE_ENVIRONMENT = ('LANG', 'LANGUAGE', 'LC_ALL', 'LC_COLLATE', 'LC_CTYPE',
                      'LC_MESSAGES', 'LC_MONETARY', 'LC_NUMERIC', 'LC_TIME')


DEFAULT_DEBUG_CHANNELS = '-all,err+all,warn+seh'
# Opt-in detail for a player reporting a launch problem: the default errors and
# warnings plus module loading, which is what identifies a missing or rejected
# DLL. Not '+seh': Bedrock throws C++ exceptions routinely, and a measured
# minute of real gameplay produced 49272 __processing_throw lines, 97% of a
# 1.8 MB log. The default warn+seh still records the exceptions that matter.
VERBOSE_DEBUG_CHANNELS = DEFAULT_DEBUG_CHANNELS + ',+loaddll'
WINRT_DEBUG_CHANNELS = DEFAULT_DEBUG_CHANNELS + ',+combase,+wintypes,+twinapi,+textinput,+coreinputview'
GRAPHICS_ENVIRONMENT = (
    'BOM_HANG_TRACE', 'BOM_SYNC_TRACE', 'BOM_METAL_FENCE_TRACE', 'BOM_GDK_ASYNC_TRACE', 'BOM_SYNC_THRESHOLD_MS',
    'BOM_CPU_RUNTIME', 'FEX_TSOENABLED', 'GRAPHICS_BACKEND',
    'BOM_ARKE_EC_BRIDGE', 'BOM_ARKE_BRIDGE_LOG',
    'WINE_SONAME_LIBVULKAN', 'VK_DRIVER_FILES', 'VK_ICD_FILENAMES', 'VKD3D_DEBUG', 'DXVK_LOG_LEVEL',
    'MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING',
    'MVK_CONFIG_DEFERRED_PIPELINES', 'MVK_CONFIG_PARALLEL_STAGE_COMPILE', 'METALSHARP_MSC',
    'VKD3D_CONFIG', 'BOM_FEX_METALFX_SCALE', 'MULLION_CONFIG_FILE',
    'VKD3D_CONFIG_FILE', 'VKD3D_METALFX_SPATIAL',
    'BOM_FEX_DLSS_QUALITY', 'BOM_GPTK_DLSS_QUALITY',
    'VKD3D_SWAPCHAIN_PRESENT_WAIT', 'VKD3D_SWAPCHAIN_MIN_FRAME_LATENCY',
    'BOM_FEX_RTX', 'BOM_FEX_DLSS', 'MULLION_D3D12_RAYTRACING', 'MULLION_ENABLE_NVEXT',
    'MULLION_CONFIG', 'DXVK_CONFIG', 'WINEMAC_CONFIG_FILE',
    'BOM_GRAPHICS_BACKEND', 'BOM_EXPERIMENTAL_GPTK2_RUNTIME', 'BOM_METAL3_FALLBACK', 'BOM_HIDPI',
    'D3DM_MTL4', 'D3DM_ENABLE_METALFX', 'D3DM_SUPPORT_DXR', 'MTL_HUD_ENABLED', 'D3DM_MAX_FPS',
    'D3DM_VENDOR_ID', 'D3DM_DEVICE_ID',
    'BOM_METALFX_TRACE',
    'BOM_METALFX_PRIVATE_OUTPUT',
    'BOM_METAL_VSYNC', 'BOM_METAL_MAX_FPS', 'BOM_METAL_OPAQUE', 'BOM_METAL_FULLSCREEN', 'BOM_METAL_FULLSCREEN_CAMERA_HOUSING', 'BOM_METAL_SURFACE_TRACE', 'BOM_METAL_PERFORMANCE_TRACE',
    'BOM_INPUT_LATENCY_TRACE', 'BOM_METAL_PRESENT_TRACE', 'BOM_METAL_DRAWABLE_COUNT', 'DYLD_INSERT_LIBRARIES', 'DYLD_FALLBACK_LIBRARY_PATH',
    'WINEDLLPATH', 'WINEDLLPATH_PREPEND', 'WINEDLLOVERRIDES',
    'WINE_GPTK_LIBD3DSHARED_PATH', 'CX_APPLEGPTK_LIBD3DSHARED_PATH',
    'CX_ACTIVE_GRAPHICS_BACKEND', 'BOM_GAME_HOST_EXEC', 'BOM_GAME_HOST_TARGET', 'BOM_GAME_HOST_CHAIN', 'WINEDEBUG', 'WINEMSYNC',
    'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP',
    'LANG', 'LANGUAGE', 'LC_ALL', 'LC_CTYPE', 'LC_MESSAGES', 'LC_NUMERIC', 'LC_TIME', 'TZ',
    FORCE_LOCALE,
)


def force_locale(env):
    """Debug-only: run the Wine child under en-US, leaving macOS untouched.

    A diagnostic for the reported intermittent freeze, not a shipped
    preference. Only this child is affected; the launcher, the native host
    and the user's macOS settings keep their own locale. The timezone is
    deliberately left alone so a German tester still reports Berlin times.
    """
    if env.get(FORCE_LOCALE) != '1':
        return dict(env)
    forced = {key: value for key, value in env.items() if key not in LOCALE_ENVIRONMENT}
    forced['LC_ALL'] = forced['LANG'] = 'en_US.UTF-8'
    return forced


def logs_directory(data=None):
    return Path(data if data is not None else DATA) / 'logs/launches'


def new_launch(env, *, profile, engine, backend, data=None, operation='launch'):
    if operation not in ('launch', 'setup', 'repair', 'install'):
        raise ValueError('Unsupported runtime log operation')
    directory = logs_directory(data)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    prune_logs(directory)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    path = directory / (operation + '-' + stamp + '-' + uuid.uuid4().hex[:8] + '.log')
    for target in (path, path.with_suffix('.events.jsonl')):
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w'):
            pass
    result = dict(env, BOM_LAUNCH_LOG=str(path), BOM_LAUNCH_EVENTS=str(path.with_suffix('.events.jsonl')))
    message = 'Persistent ' + ('launch' if operation == 'launch' else 'runtime ' + operation) + ' log: ' + str(path)
    print(message, flush=True)
    with path.open('a') as output:
        output.write(message + '\n')
        output.write(json.dumps({'type': operation, 'time': stamp, 'profile': profile,
                                'engine': engine, 'selectedGraphics': backend}) + '\n')
        try:
            release = json.loads((ROOT / 'release.json').read_text())
        except (OSError, ValueError):
            release = {}
        output.write(json.dumps({'type': 'runtime-context', 'version': release.get('version'),
                                'build': release.get('build'), 'macOS': platform.mac_ver()[0],
                                'architecture': platform.machine()}) + '\n')
        output.write(json.dumps({'type': 'storage-context', 'backendDirectory': str(ROOT),
                                'dataDirectory': str(data if data is not None else DATA),
                                'gameDirectory': str(ARTIFACTS / 'games'),
                                'runtimeDirectory': str(RUNTIME_ROOT)}) + '\n')
    return result


def exit_status(returncode):
    """POSIX shell status; retain negative signal return codes separately."""
    return 128 - returncode if returncode < 0 else returncode


def record(event, env):
    event = {'time': datetime.now(timezone.utc).isoformat(), **event}
    payload = json.dumps(event, ensure_ascii=True)
    if env.get('BOM_LAUNCH_EVENTS'):
        try:
            descriptor = os.open(env['BOM_LAUNCH_EVENTS'], os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
            with os.fdopen(descriptor, 'ab', buffering=0) as output:
                append_bounded(output, (payload + '\n').encode('utf-8'),
                               limit=MAX_EVENT_BYTES, notice=b'', whole=True)
        except OSError as error:
            print('Could not save launch event: ' + str(error), file=sys.stderr, flush=True)
    print('BOM_DIAGNOSTIC ' + payload, flush=True)


def record_graphics(command, cwd, env):
    record({'type': 'child-graphics', 'attempt': env.get('BOM_LAUNCH_ATTEMPT'),
            'executable': str(command[0]), 'cwd': str(cwd),
            'environment': {key: env.get(key) for key in GRAPHICS_ENVIRONMENT}}, env)


def record_exit(stage, returncode, env):
    event = {'type': 'process-exit', 'stage': stage, 'returncode': returncode,
             'shellStatus': exit_status(returncode), 'attempt': env.get('BOM_LAUNCH_ATTEMPT')}
    if returncode < 0:
        try:
            event['signal'] = signal.Signals(-returncode).name
        except ValueError:
            event['signal'] = str(-returncode)
    record(event, env)


def wine_returncode(env, *, effective=False):
    """Read only this attempt's final Wine status, never a previous retry's."""
    path = env.get('BOM_LAUNCH_EVENTS')
    if not path:
        return None
    result = None
    raw = None
    try:
        with open(path) as source:
            for line in source:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue  # An interrupted diagnostic write must not hide Xodus's status.
                if (isinstance(event, dict) and event.get('type') == 'process-exit' and event.get('stage') == 'wine' and
                        event.get('attempt') == env.get('BOM_LAUNCH_ATTEMPT') and type(event.get('returncode')) is int):
                    raw = result = event['returncode']
                elif (effective and isinstance(event, dict) and event.get('type') == 'quit-shortcut' and
                        env.get('BOM_LAUNCH_ATTEMPT') and event.get('attempt') == env['BOM_LAUNCH_ATTEMPT']):
                    result = 0  # Cmd+Opt+Q or the controller shortcut: a quit the player asked for
                elif (effective and isinstance(event, dict) and event.get('type') == 'arke-shutdown' and
                        env.get('BOM_LAUNCH_ATTEMPT') and event.get('attempt') == env['BOM_LAUNCH_ATTEMPT']):
                    from launcher_arke_shutdown import suppressed_event
                    if suppressed_event(event, raw):
                        result = 0
    except OSError:
        pass
    return result


def finish_xodus(result, env):
    record_exit('xodus', result.returncode, env)
    wine_code = wine_returncode(env, effective=True)
    code = wine_code if wine_code is not None and wine_code != 0 else result.returncode
    if code:
        import subprocess
        raise subprocess.CalledProcessError(code, result.args)
