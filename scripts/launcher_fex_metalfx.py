"""Per-profile spatial upscaling for the Mullion and VKD3D-Proton renderers (FEX, and Rosetta's Mullion)."""
from pathlib import Path
import subprocess

import launcher_graphics as graphics
import launcher_fex_features as features
import launcher_defaults

SCALES = ('off', '1.5', '1.75', '2')
FANLESS_FEX_SCALE = '1.5'
FANLESS_MACBOOK_AIR_MODELS = frozenset({
    'MacBookAir10,1',
    'Mac14,2', 'Mac14,15',
    'Mac15,12', 'Mac15,13',
    'Mac16,12', 'Mac16,13',
    'Mac17,3',
})
ENVIRONMENT = 'BOM_FEX_METALFX_SCALE'
SHARPNESS_ENVIRONMENT = 'BOM_FEX_METALFX_SHARPNESS'


def fanless_macbook_air():
    try:
        result = subprocess.run(['/usr/sbin/sysctl', '-n', 'hw.model'],
                                capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip() in FANLESS_MACBOOK_AIR_MODELS


def sharpness(identifier, lane='fex'):
    """Sharpening after the renderer's own MetalFX scaler, as GPTK's (launcher_metalfx): automatic or a percent."""
    import launcher_metalfx as gptk
    value = graphics.read_settings(identifier).get(features.setting(lane, 'sharpness'), gptk.DEFAULT_SHARPNESS)
    return value if value in gptk.SHARPNESS else gptk.DEFAULT_SHARPNESS


def save_sharpness(identifier, value, lane='fex'):
    import launcher_metalfx as gptk
    if value not in gptk.SHARPNESS:
        raise ValueError('MetalFX sharpening must be one of ' + ', '.join(gptk.SHARPNESS) + '.')
    graphics.save_settings(identifier, {features.setting(lane, 'sharpness'): value})


def validate(scale):
    if scale not in SCALES:
        raise ValueError('MetalFX scale must be off, 1.5, 1.75 or 2.')
    return scale


def scale(identifier, lane='fex'):
    return validate(launcher_defaults.value(identifier, features.setting(lane, 'scale'), 'off'))


def save(identifier, value, lane='fex'):
    changes = {features.setting(lane, 'scale'): validate(value)}
    if value != 'off':
        changes[features.setting(lane, 'dlss')] = False
    graphics.save_settings(identifier, changes)


def configure_launch(identifier, env, backend=None):
    """The selected renderer's lane: FEX's preferences unless Rosetta's Mullion is selected."""
    lane = features.lane_for(backend) or 'fex'
    env[ENVIRONMENT] = scale(identifier, lane)
    env[SHARPNESS_ENVIRONMENT] = sharpness(identifier, lane)
    features.configure_launch(identifier, env, lane)
    spatial = env[ENVIRONMENT] != 'off' and env.get(features.ENVIRONMENT['dlss']) != '1'
    # A fanless MacBook Air keeps its 1.5x safeguard with ray tracing on too, unless the profile asks for DLSS: ray
    # tracing alone renders at native resolution until the game turns DLSS on, which it does only in RTX worlds.
    fanless_safeguard = (backend in features.LANES['fex']['backends'] and env.get(features.ENVIRONMENT['dlss']) != '1'
                         and fanless_macbook_air())
    if backend in features.LANES['fex']['backends'] and env[features.ENVIRONMENT['rtx']] == '1' and spatial:
        # The profile chose a spatial factor, which turns DLSS off in Settings: ray tracing is upscaled spatially,
        # as the profile says, and not by a DLSS it switched off.
        print('FEX Mac with ray tracing: using MetalFX spatial upscaling at ' + env[ENVIRONMENT] + 'x; DLSS is off.',
              flush=True)
    elif backend in features.LANES['fex']['backends'] and env[features.ENVIRONMENT['rtx']] == '1' and not fanless_safeguard:
        # RTX is a separate temporal upscaling workload. Replace spatial
        # scaling with the selected temporal DLSS mode instead of stacking scalers.
        env[ENVIRONMENT] = 'off'
        env[features.ENVIRONMENT['dlss']] = '1'
        quality = features.quality(identifier, lane)
        env[features.QUALITY_ENVIRONMENT] = quality
        # The DLSS mode sets the render scale only: VSync and the frame limit are the profile's Frame Pacing
        # (launcher_video), as on Rosetta. Performance used to force VSync at 60 FPS here, on any display.
        device = 'Fanless MacBook Air' if fanless_macbook_air() else 'FEX Mac'
        label = quality.replace('_', ' ').title()
        print(device + ' with ray tracing: using DLSS via MetalFX at ' + label + '.',
              flush=True)
    elif backend in features.LANES['fex']['backends'] and fanless_macbook_air():
        env[ENVIRONMENT] = FANLESS_FEX_SCALE
        env[features.ENVIRONMENT['dlss']] = '0'
        print('Fanless MacBook Air detected: using FEX MetalFX spatial upscaling at 1.5x.',
              flush=True)


def prepare(backend, directory, env):
    """Write only to this launch's private RAM stage, never game assets/prefixes.

    The paired Wine driver reduces window/monitor/input coordinates by this
    factor; Mullion or VKD3D/MoltenVK restores the native output size.
    """
    if backend not in features.BACKENDS:
        return
    value = validate(env.get(ENVIRONMENT, 'off'))
    # Prevent inherited Mullion switches from enabling scaling when Off was
    # selected, or leaking configuration from a different profile.
    for key in ('MULLION_CONFIG', 'MULLION_CONFIG_FILE', 'MULLION_METALFX_SPATIAL_SWAPCHAIN',
                'VKD3D_CONFIG_FILE', 'VKD3D_METALFX_SPATIAL', 'BOM_METALFX_SHARPNESS', 'BOM_METALFX_SHARPEN_ONLY'):
        env.pop(key, None)
    if value != 'off':
        # Mullion and VKD3D upscale with MetalFX themselves; Blockintosh's Metal helper sharpens the native-size frame
        # as it is presented, by the profile's amount (automatic: by the factor, as GPTK's)
        import launcher_metalfx as gptk
        amount = env.get(SHARPNESS_ENVIRONMENT) or gptk.DEFAULT_SHARPNESS
        amount = gptk.AUTOMATIC_SHARPNESS[value] if amount == 'auto' else amount
        if amount in gptk.SHARPNESS and amount != '0':
            env['BOM_METALFX_SHARPNESS'] = '%g' % (int(amount) / 100)
            env['BOM_METALFX_SHARPEN_ONLY'] = '1'
    folder = Path(directory) / '.blockintosh-graphics'
    folder.mkdir(mode=0o700)
    config = folder / ('vkd3d.conf' if backend == 'fex-vkd3d' else 'mullion.conf')
    enabled = 'False' if value == 'off' else 'True'
    factor = '1.0' if value == 'off' else value
    config.write_text('# Generated by Blockintosh for this launch.\n'
        f'# Automatic input divisor: {factor}\n' + ''.join(
        f'd3d{api}.metalSpatialUpscale = {enabled}\n' +
        f'd3d{api}.metalSpatialUpscaleFactor = {factor}\n' for api in (11, 12)) +
        ('' if backend == 'fex-vkd3d' else f'mullion.shaderMetalVersion = {graphics.MULLION_SHADER_METAL_VERSION}\n'))
    if backend == 'fex-vkd3d':
        env['VKD3D_CONFIG_FILE'] = str(config.resolve())
        env['VKD3D_METALFX_SPATIAL'] = '0' if value == 'off' else '1'
    else:
        env['MULLION_CONFIG_FILE'] = 'Z:' + str(config.resolve()).replace('/', '\\')
        # Wine's Unix-side display virtualization reads the same settings before
        # the PE renderer starts; inline options work on both sides of Wine.
        env['MULLION_CONFIG'] = graphics.with_mullion_shader_version(';'.join(
            f'd3d{api}.metalSpatialUpscale={enabled};d3d{api}.metalSpatialUpscaleFactor={factor}' for api in (11, 12)))
    features.prepare(backend, directory, folder, env)
    print('MetalFX spatial upscaling: ' + ('off' if value == 'off' else value + 'x; automatic input resolution = output / ' + value) + '.', flush=True)
