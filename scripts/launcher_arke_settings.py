"""One-time Arke defaults; deliberate profile settings always take precedence."""
from pathlib import Path
import uuid

import launcher_enhancements as enhancements
import launcher_graphics as graphics
import launcher_fex_features as features
import launcher_fex_metalfx as spatial

NOTICE_KEY = 'arkeSettingsNotices'
CUSTOMIZED_KEY = 'arkeSettingsCustomized'
WARNING_KEY = 'arkeSettingsCustomizationWarningAcknowledged'
SETUP_POLICY = 'dlss-v1'
CUSTOMIZATION_COMMANDS = {'metal3-setting', 'fex-metalfx-setting', 'fex-dlss-quality', 'fex-feature-setting',
                          'gptk-metalfx-setting', 'gptk-rtx-setting', 'gptk-dlss-setting'}
RTX = {'title': 'Ray tracing', 'value': 'Enabled', 'symbol': 'sun.max',
       'detail': 'Arke needs Minecraft’s RTX rendering path to render shaders correctly.'}
DLSS = {'title': 'DLSS via MetalFX', 'value': 'Enabled', 'symbol': 'sparkles.tv',
        'detail': 'Enables the renderer’s DLSS-to-MetalFX bridge.'}
SPATIAL = {'title': 'Spatial upscaling', 'value': 'Off', 'symbol': 'arrow.up.left.and.arrow.down.right',
           'detail': 'The separate spatial scaler is turned off so DLSS handles upscaling.'}
METAL3 = {'title': 'Metal 3 fallback', 'value': 'Enabled', 'symbol': 'square.3.layers.3d'}
# each setting Arke needs, by its profile setting's name
ROWS = {key: {'id': key, **row} for key, row in {
    'fexRayTracing': RTX, 'fexDLSS': DLSS, 'fexMetalFXScale': SPATIAL,
    'mullionRayTracing': RTX, 'mullionDLSS': DLSS, 'mullionMetalFXScale': SPATIAL,
    'gptk4RayTracing': RTX, 'gptk3RayTracing': RTX, 'gptkDLSS': DLSS, 'gptkMetalFXScale': SPATIAL,
    'metal3Fallback': {**METAL3, 'detail': 'GPTK 4 runs Arke on Metal 3 instead of its Metal 4 path.'},
}.items()}


def detected(prefix, game):
    # Match the two ways the launch stage receives client mods: the managed
    # loader overlay, or a manual install directly beside the game.
    overlay = enhancements.root_for(prefix, game, 'levilamina')
    # a disabled LeviLamina loads no mods, so Arke's requirements don't apply
    return ((overlay / 'receipt.json').is_file() and not (overlay / enhancements.DISABLED).exists() and
            (overlay / 'payload/mods/arke/arke.dll').is_file()) or \
           (Path(game) / 'mods/arke/arke.dll').is_file()


def family(backend):
    return {'fex-vkd3d': 'fex', 'fex-mullion': 'fex', 'dxmt': 'mullion', 'd3dmetal': 'gptk4', 'fex-d3dmetal': 'gptk4',
            'd3dmetal-gptk3': 'gptk3'}.get(backend)


def renderer_name(backend):
    return {'fex-vkd3d': 'VKD3D', 'fex-mullion': 'Mullion', 'dxmt': 'Mullion', 'd3dmetal': 'GPTK 4', 'fex-d3dmetal': 'GPTK 4',
            'd3dmetal-gptk3': 'GPTK 3'}.get(backend, backend)


def previous_spatial_defaults(identifier, group, backend):
    """Recognize the old automatic preset without resetting other existing choices."""
    if group in ('fex', 'mullion'):
        return (features.enabled(identifier, 'rtx', group) and not features.enabled(identifier, 'dlss', group)
                and spatial.scale(identifier, group) == '1.75' and spatial.sharpness(identifier, group) == '0')
    import launcher_metalfx as gptk
    return (gptk.ray_tracing(identifier, backend) and not gptk.enabled(identifier)
            and gptk.scale(identifier) == '1.75' and gptk.sharpness(identifier) == '0')


def prepare(identifier, prefix, game, backend):
    group = family(backend)
    present = detected(prefix, game)
    reply = {'detected': present, 'backend': backend, 'changes': [], 'notice': None}
    if not present or group is None:
        return reply
    settings = graphics.read_settings(identifier)
    notices = settings.get(NOTICE_KEY, {})
    if not isinstance(notices, dict):
        raise RuntimeError('The Arke settings notice record is invalid.')
    state = notices.get(group, {})
    if not isinstance(state, dict):
        raise RuntimeError('The Arke settings notice record is invalid.')
    if settings.get(CUSTOMIZED_KEY) is True:
        return reply
    if state.get('id'):
        if state.get('policy') == SETUP_POLICY:
            if not state.get('acknowledged') and state.get('changes'):
                reply['notice'] = {'id': state['id'], 'backend': backend, 'renderer': renderer_name(backend),
                                   'updated': True, 'changes': state['changes']}
            return reply
        # Correct the previous automatic spatial preset once. Explicit customizations opt out above;
        # legacy preferences that differ from that preset are also left alone.
        if not previous_spatial_defaults(identifier, group, backend):
            return reply
    updates = {}
    if group in ('fex', 'mullion'):
        # VKD3D-Proton and Mullion: enable the actual DLSS toggle, not the spatial scaler.
        if not features.enabled(identifier, 'rtx', group):
            updates[features.setting(group, 'rtx')] = True
        if not features.enabled(identifier, 'dlss', group):
            updates[features.setting(group, 'dlss')] = True
        if spatial.scale(identifier, group) != 'off':
            updates[features.setting(group, 'scale')] = 'off'
    else:
        # GPTK: ray tracing, Apple's DLSS-to-MetalFX bridge, and GPTK 4 on Metal 3.
        import launcher_metalfx as gptk
        if not gptk.ray_tracing(identifier, backend):
            updates[gptk.RAY_TRACING[backend][0]] = True
        if not gptk.enabled(identifier):
            updates[gptk.SETTING] = True
        if gptk.scale(identifier) != 'off':
            updates[gptk.SCALE_SETTING] = 'off'
        if group == 'gptk4' and not graphics.metal3_fallback(identifier):
            updates['metal3Fallback'] = True
    notices = dict(notices)
    notice_id = uuid.uuid4().hex
    reply['changes'] = [ROWS[key] for key in updates]
    notices[group] = {'id': notice_id, 'initialized': True, 'policy': SETUP_POLICY, 'changes': reply['changes'],
                      'acknowledged': not bool(updates)}
    graphics.save_settings(identifier, {**updates, NOTICE_KEY: notices})
    if updates:
        reply['notice'] = {'id': notice_id, 'backend': backend, 'renderer': renderer_name(backend),
                           'updated': True, 'changes': reply['changes']}
    return reply


def customization_warning(identifier, prefix, games, acknowledge=False):
    settings = graphics.read_settings(identifier)
    if acknowledge:
        graphics.save_settings(identifier, {WARNING_KEY: True})
        return {'required': False}
    known_arke = bool(settings.get(NOTICE_KEY)) or any(detected(prefix, game) for game in games)
    return {'required': known_arke and settings.get(WARNING_KEY) is not True}


def customize(identifier):
    # Applies to explicit settings commands, including CLI changes before the first Arke launch.
    # GPTK 3/4 share scaling settings, so a deliberate choice opts the entire profile out of defaults.
    graphics.save_settings(identifier, {CUSTOMIZED_KEY: True})


def acknowledge(identifier, backend, notice_id):
    settings = graphics.read_settings(identifier)
    notices = dict(settings.get(NOTICE_KEY, {}))
    group = family(backend)
    state = notices.get(group, {})
    if not group or not notice_id or state.get('id') != notice_id:
        raise RuntimeError('The Arke settings notice changed. Check the selected profile and try again.')
    notices[group] = {**state, 'acknowledged': True}
    graphics.save_settings(identifier, {NOTICE_KEY: notices})
    return {'acknowledged': True}
