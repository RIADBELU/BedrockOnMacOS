"""GPTK DLSS quality: the DLSS mode Apple's DLSS-to-MetalFX bridge renders at, per profile.

Apple's bridge (nvngx-on-metalfx) sizes each DLSS mode itself and has no setting for it, and Minecraft's ray tracing
always asks for Quality. For any other choice, Play injects native/gptk_dlss_quality's DLL into the game as soon as it
starts, with the same helper as player DLL injection (launcher_dll_injection). The DLL replaces the PerfQualityValue
the game gives the bridge with BOM_GPTK_DLSS_QUALITY's mode; Apple's signed DLL is not changed.
scripts/probe-gptk-dlss-quality.py checks it against both GPTKs without Minecraft.
"""
from pathlib import Path
import subprocess
import threading

import launcher_dll_injection as injection
from launcher_paths import DATA

SETTING = 'gptkDLSSQuality'
QUALITIES = ('ultra_performance', 'performance', 'balanced', 'quality')
# what Minecraft's ray tracing asks for anyway: the bridge is left alone
DEFAULT_QUALITY = 'quality'
ENVIRONMENT = 'BOM_GPTK_DLSS_QUALITY'
LOG_ENVIRONMENT = 'BOM_GPTK_DLSS_QUALITY_LOG'
HOOK = injection.HELPER.parent / 'gptk_dlss_quality.dll'
LABELS = {'ultra_performance': 'Ultra Performance', 'performance': 'Performance', 'balanced': 'Balanced',
          'quality': 'Quality'}


def quality(identifier):
    import launcher_defaults
    value = launcher_defaults.value(identifier, SETTING, DEFAULT_QUALITY)
    return value if value in QUALITIES else DEFAULT_QUALITY


def save_quality(identifier, value):
    import launcher_graphics as graphics
    if value not in QUALITIES:
        raise ValueError('DLSS quality must be ultra_performance, performance, balanced or quality.')
    graphics.save_settings(identifier, {SETTING: value})


def log_path():
    return DATA / 'logs' / 'gptk-dlss-quality.log'


def configure_launch(identifier, env, dlss):
    """The profile's mode for a GPTK launch with DLSS on; nothing for Quality, another renderer, or DLSS off."""
    env.pop(ENVIRONMENT, None)
    env.pop(LOG_ENVIRONMENT, None)
    if not dlss:
        return
    value = quality(identifier)
    if value == DEFAULT_QUALITY:
        return
    env[ENVIRONMENT] = value
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    log.unlink(missing_ok=True)
    env[LOG_ENVIRONMENT] = injection.windows_path(log)
    print('GPTK DLSS quality: ' + LABELS[value] + ' (Apple\'s bridge is asked for this mode whatever the game picks).',
          flush=True)


def start(wine, env, emit=print):
    """Load the DLL into the game as soon as it starts; returns the helper process (or None). Never blocks Play."""
    if not env.get(ENVIRONMENT) or env.get('D3DM_ENABLE_METALFX') != '1':
        return None
    if not injection.HELPER.is_file() or not HOOK.is_file():
        emit('GPTK DLSS quality skipped: its DLL is missing from this Blockintosh build; DLSS uses the game\'s mode.')
        return None
    helper_env = {key: value for key, value in env.items() if key not in injection.HOST_KEYS}
    helper_env['WINEDEBUG'] = '-all'
    command = [str(wine), str(injection.HELPER), 'inject', str(injection.GAME_TIMEOUT), '0', injection.windows_path(HOOK)]
    try:
        process = subprocess.Popen(command, env=helper_env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, text=True, errors='replace')
    except OSError as error:
        emit('GPTK DLSS quality could not start: ' + str(error))
        return None

    def report():
        for line in process.stdout:
            line = line.strip()
            if line.startswith('fail '):
                emit('GPTK DLSS quality: ' + line.removeprefix('fail ').replace(injection.windows_path(HOOK),
                                                                               HOOK.name) + '.')
    threading.Thread(target=report, daemon=True).start()
    return process


def stop(process, emit=print):
    """The game ended: stop the helper and report what the DLL did."""
    if process is None:
        return
    injection.stop(process)
    try:
        lines = log_path().read_text(errors='replace').splitlines()
    except OSError:
        lines = []
    changed = sum(1 for line in lines if line.startswith('PerfQualityValue'))
    for line in lines:
        if not line.startswith('PerfQualityValue'):
            emit('GPTK DLSS quality: ' + line + '.')
    if changed:
        emit('GPTK DLSS quality: replaced the game\'s DLSS mode ' + str(changed) + ' time' + ('s' if changed != 1 else '') + '.')
