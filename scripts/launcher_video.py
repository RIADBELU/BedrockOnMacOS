"""Persist launcher frame pacing and apply it after runtime data recovery."""
import json
from pathlib import Path
import re
import time

import launcher_content as content
import launcher_graphics as graphics

SETTING = 'videoSettings'
ENVIRONMENT = 'BOM_VIDEO_SETTINGS'
HELPER = Path(__file__).resolve().parents[1] / 'artifacts/libBlockintoshMetal.dylib'
HELPER_ENVIRONMENT = 'BOM_METAL_FRAME_PACING_LIBRARY'
# the app's "Start in full screen" setting: '0' starts the game in a window
FULLSCREEN_SETTING = 'BOM_FULLSCREEN_AT_LAUNCH'


def clear_helper_injection(env):
    libraries = [p for p in env.get('DYLD_INSERT_LIBRARIES', '').split(':')
                 if p and Path(p).name != HELPER.name]
    if libraries:
        env['DYLD_INSERT_LIBRARIES'] = ':'.join(libraries)
    else:
        env.pop('DYLD_INSERT_LIBRARIES', None)


def wine_environment(environment):
    """Inject only at the final Wine/host spawn, after native bootstrap."""
    env = dict(environment)
    helper = env.pop(HELPER_ENVIRONMENT, None)
    clear_helper_injection(env)
    if helper is not None:
        if Path(helper).resolve() != HELPER.resolve() or not HELPER.is_file():
            raise RuntimeError('The selected Metal frame-pacing helper is missing or changed.')
        env['DYLD_INSERT_LIBRARIES'] = ':'.join(filter(None, [env.get('DYLD_INSERT_LIBRARIES'), str(HELPER)]))
    return env


def validate(value):
    if (not isinstance(value, dict) or set(value) != {'vsync', 'fps'} or
            type(value['vsync']) is not bool or type(value['fps']) is not int or
            not 0 <= value['fps'] <= 1000):
        raise RuntimeError('The saved frame-pacing setting is invalid.')
    return dict(value)


def validate_preferences(value):
    if not isinstance(value, dict) or any(edition not in ('release', 'preview') for edition in value):
        raise RuntimeError('The saved frame-pacing settings are invalid.')
    return {edition: validate(setting) for edition, setting in value.items()}


def preferences(identifier):
    return validate_preferences(graphics.read_settings(identifier).get(SETTING, {}))


def saved(identifier, edition):
    return preferences(identifier).get(edition) if identifier is not None else None


def save(identifier, edition, setting):
    if edition not in ('release', 'preview'):
        raise RuntimeError('Unknown Minecraft edition.')
    graphics.save_settings(identifier, {SETTING: {**preferences(identifier), edition: validate(setting)}})


def native_limit(setting, backend):
    setting = validate(setting)
    graphics.require_supported(backend)
    # Bedrock's basic slider can normalize custom values above 60. Pace the
    # native Metal layer and leave both game-side limiters Unlimited.
    return 0


def rewrite(original, setting, backend):
    limit = native_limit(setting, backend)
    # A fresh profile can contain an empty options.txt before Minecraft has
    # written its defaults. The native helper can enforce pacing on this run;
    # leave initialization to the game instead of aborting the launch.
    if not original.strip():
        return original
    newline = '\r\n' if b'\r\n' in original else '\n'
    text = original.decode('utf-8')
    changes = {'gfx_vsync': '1' if setting['vsync'] else '0',
               'gfx_max_framerate': str(limit), 'gfx_max_framerate_advanced': str(limit)}
    for key, value in changes.items():
        if not re.search(r'^' + key + ':', text, re.M):
            if key == 'gfx_max_framerate_advanced':
                continue  # Older game versions have only the basic limiter.
            raise RuntimeError('Missing expected video setting: ' + key)
        text = re.sub(r'^' + key + r':[^\r\n]*', key + ':' + value, text, flags=re.M)
    return text.replace('\r\n', '\n').replace('\n', newline).encode('utf-8')


def apply_files(paths, setting, backend):
    """Validate every target before publishing; retain original options backups."""
    edits = []
    for path in dict.fromkeys(map(Path, paths)):
        original = path.read_bytes()
        updated = rewrite(original, setting, backend)
        if updated != original:
            edits.append((path, original, updated))
    published = []
    try:
        for path, original, updated in edits:
            backup = path.with_name(f'options.before-launcher-{time.time_ns()}.txt')
            backup.write_bytes(original)
            temporary = path.with_name('.options-launcher.tmp')
            try:
                temporary.write_bytes(updated)
                temporary.replace(path)
                published.append((path, original))
            finally:
                temporary.unlink(missing_ok=True)
    except BaseException:
        for path, original in reversed(published):
            temporary = path.with_name('.options-launcher-rollback.tmp')
            try:
                temporary.write_bytes(original)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        raise
    return len(edits)


def configure_launch(identifier, env):
    env.pop(ENVIRONMENT, None)
    settings = preferences(identifier)
    if settings:
        env[ENVIRONMENT] = json.dumps(settings, separators=(',', ':'))


def prepare(prefix, edition, backend, env):
    # An inherited renderer cap must never override this profile, including
    # Unlimited and profiles that have never applied launcher frame pacing.
    for name in ('D3DM_MAX_FPS', 'BOM_METAL_VSYNC', 'BOM_METAL_MAX_FPS', 'BOM_METAL_FULLSCREEN'):
        env.pop(name, None)
    env.pop(HELPER_ENVIRONMENT, None)
    clear_helper_injection(env)
    payload = json.loads(env.pop(ENVIRONMENT, '{}'))
    if not isinstance(payload, dict):
        raise RuntimeError('Invalid launch frame-pacing settings.')
    # Presentation setup is needed even when this profile has no saved cap.
    if backend in graphics.BACKENDS:
        if not HELPER.is_file():
            raise RuntimeError('The native Metal helper is missing. Rebuild the launcher.')
        env[HELPER_ENVIRONMENT] = str(HELPER)
        env['BOM_METAL_OPAQUE'] = '1'
        # BOM_METAL_SURFACE_TRACE (window and layer state, from a 1 s timer on the game's main thread) is
        # diagnostic-only now: an explicit environment opt-in passes through.
        if backend in graphics.APPLE_SILICON_BACKENDS and env.get(FULLSCREEN_SETTING) != '0':
            # The game starts in macOS's own full screen, on Rosetta and on FEX: the helper puts the game's window
            # there once, when it first shows, and the player leaves it as with any window. Settings → Display &
            # performance turns it off (the app passes BOM_FULLSCREEN_AT_LAUNCH=0).
            env['BOM_METAL_FULLSCREEN'] = '1'
        # Performance sampling is diagnostic-only. An explicit environment
        # opt-in may pass through; ordinary player launches do not enable it.
    if edition not in payload:
        return
    setting = validate(payload[edition])
    native_limit(setting, backend)
    paths = content.options_files(prefix, edition)
    helper = HELPER
    if not helper.is_file():
        raise RuntimeError('The Metal frame-pacing helper is missing. Rebuild the launcher.')
    # A first run has no options.txt yet. The native layer paces this launch on
    # its own; the next launch rewrites the file the game has written by then.
    changed = apply_files(paths, setting, backend) if paths else 0
    # Carry an inert path through Xodus and Python; wine-handoff adds the
    # universal helper only to the final Wine game process.
    env[HELPER_ENVIRONMENT] = str(helper)
    env['BOM_METAL_VSYNC'] = '1' if setting['vsync'] else '0'
    env['BOM_METAL_MAX_FPS'] = str(setting['fps'])
    print('Frame pacing: VSync ' + ('on' if setting['vsync'] else 'off') + ', ' +
          (str(setting['fps']) + ' FPS limit' if setting['fps'] else 'Unlimited') +
          ('; paced natively, no options file written yet.' if not paths else
           '; checked ' + str(len(paths)) + ' options file(s), ' + str(changed) + ' updated.'), flush=True)
