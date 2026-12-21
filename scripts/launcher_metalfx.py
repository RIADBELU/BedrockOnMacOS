"""Opt-in GPTK DLSS-to-MetalFX aliases, scoped to one launch, and the per-profile GPTK DLSS, MetalFX spatial upscaling
and ray tracing preferences."""
from contextlib import contextmanager
from pathlib import Path
import re
import tempfile
import time

SETTING = 'gptkDLSS'
BACKENDS = ('d3dmetal', 'd3dmetal-gptk3', 'fex-d3dmetal')
# Each GPTK keeps its own ray tracing preference. GPTK 3 renders ray-traced worlds, so it offers DXR unless turned off;
# GPTK 4 aborts building acceleration structures (docs/gptk3-raytracing.md), so it refuses DXR unless turned on.
# GPTK 4 keeps one preference on both runtimes.
RAY_TRACING = {'d3dmetal': ('gptk4RayTracing', False), 'fex-d3dmetal': ('gptk4RayTracing', False), 'd3dmetal-gptk3': ('gptk3RayTracing', True)}


def enabled(identifier):
    """Whether Play runs GPTK with Apple's DLSS-to-MetalFX bridge and an NVIDIA identity (Minecraft offers DLSS only then)."""
    import launcher_graphics as graphics
    import launcher_defaults
    value = launcher_defaults.value(identifier, SETTING, False)
    if type(value) is not bool:
        raise ValueError('Invalid GPTK DLSS preference.')
    return value


def save(identifier, value):
    import launcher_graphics as graphics
    if type(value) is not bool:
        raise ValueError('Invalid GPTK DLSS preference.')
    changes = {SETTING: value}
    if value:
        changes[SCALE_SETTING] = 'off'
    graphics.save_settings(identifier, changes)


# MetalFX spatial upscaling for both GPTKs, the factors Mullion offers. D3DMetal has no scaler: Blockintosh Wine shows
# the game the display divided by the factor (D3DMETAL_METALFX_CONFIG), and Blockintosh's Metal helper upscales each
# frame to the window with MetalFX (BOM_METALFX_SPATIAL_FACTOR, native/metal_spatial_upscale.m).
SCALE_SETTING = 'gptkMetalFXScale'
SCALES = ('off', '1.5', '1.75', '2')
SCALE_ENVIRONMENT = ('BOM_GPTK_METALFX_SCALE', 'BOM_METALFX_SPATIAL_FACTOR', 'BOM_METALFX_SHARPNESS', 'D3DMETAL_METALFX_CONFIG')
# Sharpening after MetalFX's spatial scaler (contrast-adaptive, in the Metal helper), in percent, or automatic: more
# for a larger factor, whose upscaled image is softer
SHARPNESS_SETTING = 'gptkMetalFXSharpness'
SHARPNESS = ('auto', '0', '10', '15', '25')
DEFAULT_SHARPNESS = 'auto'
AUTOMATIC_SHARPNESS = {'1.5': '0', '1.75': '10', '2': '15'}


def scale(identifier):
    import launcher_graphics as graphics
    import launcher_defaults
    value = launcher_defaults.value(identifier, SCALE_SETTING, 'off')
    if value not in SCALES:
        raise ValueError('GPTK MetalFX scale must be off, 1.5, 1.75 or 2.')
    return value


def sharpness(identifier):
    import launcher_graphics as graphics
    value = graphics.read_settings(identifier).get(SHARPNESS_SETTING, DEFAULT_SHARPNESS)
    # amounts no longer offered (50 to 100 percent) read as automatic
    return value if value in SHARPNESS else DEFAULT_SHARPNESS


def save_sharpness(identifier, value):
    import launcher_graphics as graphics
    if value not in SHARPNESS:
        raise ValueError('GPTK MetalFX sharpening must be one of ' + ', '.join(SHARPNESS) + ' percent.')
    graphics.save_settings(identifier, {SHARPNESS_SETTING: value})


def save_scale(identifier, value):
    """A spatial factor turns DLSS off, as DLSS turns the factor off: the game renders smaller for one or the other."""
    import launcher_graphics as graphics
    if value not in SCALES:
        raise ValueError('GPTK MetalFX scale must be off, 1.5, 1.75 or 2.')
    changes = {SCALE_SETTING: value}
    if value != 'off':
        changes[SETTING] = False
    graphics.save_settings(identifier, changes)


def configure_launch(identifier, env, backend):
    """The profile's spatial factor for a GPTK launch; no other renderer gets it, nor inherits one."""
    for name in SCALE_ENVIRONMENT:
        env.pop(name, None)
    if backend not in BACKENDS:
        return
    value = scale(identifier)
    env['BOM_GPTK_METALFX_SCALE'] = value
    if value == 'off':
        return
    env['BOM_METALFX_SPATIAL_FACTOR'] = value
    amount = sharpness(identifier)
    if amount == 'auto':
        amount = AUTOMATIC_SHARPNESS[value]
    env['BOM_METALFX_SHARPNESS'] = '%g' % (int(amount) / 100)
    env['D3DMETAL_METALFX_CONFIG'] = ';'.join(f'd3d{api}.metalSpatialUpscale=True;d3d{api}.metalSpatialUpscaleFactor={value}'
                                              for api in (11, 12))
    if backend == 'fex-d3dmetal':
        import launcher_graphics as graphics
        graphics.fex_gptk_display(env)


UPSCALING_MARKER = '.blockintosh-game-upscaling-off'


def _set_game_upscaling(path, value):
    """Write gfx_upscaling in one options file, keeping the original beside it; whether it changed."""
    original = path.read_bytes()
    text = original.decode('utf-8')
    updated = re.sub(r'^gfx_upscaling:[^\r\n]*', 'gfx_upscaling:' + value, text, flags=re.M)
    if updated == text:
        return False
    path.with_name(f'options.before-launcher-{time.time_ns()}.txt').write_bytes(original)
    temporary = path.with_name('.options-launcher.tmp')
    try:
        temporary.write_bytes(updated.encode('utf-8'))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def prepare_options(prefix, edition, backend, env):
    """With MetalFX spatial upscaling on GPTK, turn Minecraft's own upscaling off (gfx_upscaling:0); on any other launch,
    turn it back on where this did, so DLSS (the game's upscaler) works again on the next renderer.

    Ray-traced worlds otherwise render below the size the game is shown and upscale it with the game's temporal
    upscaler, which MetalFX then scales again: two upscalers on one frame. A marker beside options.txt records that the
    launcher turned it off, so a choice the player made in the game is left alone. The original file is kept beside it.
    """
    import launcher_content as content
    spatial = backend in BACKENDS and bool(env.get('BOM_METALFX_SPATIAL_FACTOR'))
    changed = 0
    for path in content.options_files(prefix, edition):
        marker = path.with_name(UPSCALING_MARKER)
        if spatial:
            if _set_game_upscaling(path, '0'):
                marker.write_text('Blockintosh turned gfx_upscaling off for GPTK\'s MetalFX spatial upscaling.\n')
                changed += 1
        elif marker.exists():
            changed += _set_game_upscaling(path, '1')
            marker.unlink()
    if spatial:
        print('MetalFX spatial upscaling replaces Minecraft\'s own upscaling' +
              (' (turned off in ' + str(changed) + ' options file(s)).' if changed else '.'), flush=True)
    elif changed:
        print('Minecraft\'s own upscaling (and DLSS) turned back on in ' + str(changed) + ' options file(s).', flush=True)
    return changed


def ray_tracing(identifier, backend):
    """Whether this GPTK offers DirectX Raytracing to the game (D3DM_SUPPORT_DXR)."""
    import launcher_graphics as graphics
    if backend not in RAY_TRACING:
        raise ValueError('Ray tracing preferences are per GPTK renderer.')
    name, default = RAY_TRACING[backend]
    import launcher_defaults
    value = launcher_defaults.value(identifier, name, default)
    if type(value) is not bool:
        raise ValueError('Invalid GPTK ray tracing preference.')
    return value


def save_ray_tracing(identifier, backend, value):
    import launcher_graphics as graphics
    if backend not in RAY_TRACING or type(value) is not bool:
        raise ValueError('Invalid GPTK ray tracing preference.')
    graphics.save_settings(identifier, {RAY_TRACING[backend][0]: value})


# NVIDIA's DLSS module, which a game ships and NGX turns the feature on for. GPTK 4 beta 4 looks for it beside the
# program, as NVIDIA's NGX does, and without it answers "feature not found" (0xBAD00004, SuperSampling.Available 0);
# the betas before it and GPTK 3 never looked. Minecraft ships none. Only the name counts: Apple's bridge runs MetalFX
# and an empty file is enough.
FEATURE_MODULE = 'nvngx_dlss.dll'


def stage_feature_module(directory):
    """Put an empty nvngx_dlss.dll in the launch's temporary folder, unless the game brought its own."""
    directory = Path(directory)
    if not any(path.name.casefold() == FEATURE_MODULE for path in directory.iterdir()):
        (directory / FEATURE_MODULE).touch()


def stage_bridge(environment, directory):
    """Expose the core beside the temporary EXE for NGX SDK filesystem lookup.

    WINEDLLPATH alone serves LoadLibrary, but the SDK also checks for a real
    core file next to the application before loading it.
    """
    if environment.get('D3DM_ENABLE_METALFX') != '1':
        return
    overlay = Path(environment['WINEDLLPATH_PREPEND'])
    folder = 'aarch64-windows' if (overlay / 'aarch64-windows').is_dir() else 'x86_64-windows'   # FEX's GPTK 4
    source = overlay / folder / 'nvngx.dll'
    if not source.is_file():
        raise RuntimeError('Missing selected MetalFX core: ' + str(source))
    aliases = ('nvngx.dll', '_nvngx.dll')
    for path in Path(directory).iterdir():
        if path.name.casefold() in aliases:
            raise RuntimeError('The staged game already contains ' + path.name + '; it was not replaced.')
    for name in aliases:
        (Path(directory) / name).symlink_to(source)
    stage_feature_module(directory)


@contextmanager
def launch_environment(plan, environment, *, metal4_diagnostic=False, nvidia=False, trace=True):
    """Keep the pinned renderer immutable and use its own PE/Unix bridge pair."""
    if plan['id'] not in BACKENDS:
        raise RuntimeError('Experimental MetalFX requires a complete GPTK renderer.')
    if metal4_diagnostic and plan['id'] not in ('d3dmetal', 'fex-d3dmetal'):
        raise RuntimeError('Metal 4 diagnostics require GPTK 4.')
    fex = plan['id'] == 'fex-d3dmetal'
    wine = Path(plan['environment']['D3DMETAL_RUNTIME_DIR']) / 'wine' if fex else Path(plan['environment']['WINEDLLPATH_PREPEND'])
    windows, unix = ('aarch64-windows', 'aarch64-unix') if fex else ('x86_64-windows', 'x86_64-unix')
    sources = [wine / folder / name for folder, name in (
        (windows, 'nvngx-on-metalfx.dll'),
        (unix, 'nvngx-on-metalfx.so'),
        (windows, 'nvapi64.dll'),
        (unix, 'nvapi64.so'))]
    for source in sources:
        if not source.is_file():
            raise RuntimeError('Missing matched GPTK MetalFX component: ' + str(source))
    with tempfile.TemporaryDirectory(prefix='blockintosh-metalfx-') as temporary:
        overlay = Path(temporary)
        for folder in (windows, unix):
            destination = overlay / folder
            destination.mkdir()
            for source in (wine / folder).iterdir():
                (destination / source.name).symlink_to(source.resolve())
            suffix = '.dll' if folder.endswith('windows') else '.so'
            for name in ('nvngx', '_nvngx'):
                alias = destination / (name + suffix)
                alias.unlink(missing_ok=True)
                alias.symlink_to((wine / folder / ('nvngx-on-metalfx' + suffix)).resolve())
        env = dict(environment)
        # Identity is a separate experiment from selecting the NGX bridge.
        # Never inherit a partial/mismatched vendor and device pair.
        env.pop('D3DM_VENDOR_ID', None)
        env.pop('D3DM_DEVICE_ID', None)
        if nvidia:
            env['D3DM_VENDOR_ID'] = '0x10de'
            env['D3DM_DEVICE_ID'] = '0x2684'
        env['WINEDLLPATH_PREPEND'] = str(overlay)
        env['WINEDLLPATH'] = ':'.join(filter(None, (str(overlay), env.get('WINEDLLPATH'))))
        env['WINEDLLOVERRIDES'] = ';'.join(filter(None, (env.get('WINEDLLOVERRIDES'), 'nvngx,_nvngx,nvapi64=b')))
        env['D3DM_ENABLE_METALFX'] = '1'
        if trace:
            env['BOM_METALFX_TRACE'] = '1'
        else:
            env.pop('BOM_METALFX_TRACE', None)
        # Retain the existing UI-compatible Metal 3 default. This does not fix
        # GPTK 4's AS heap regression, which also occurs on its Metal 3 backend.
        # Explicit Metal 4 diagnostics remain available for comparisons.
        env['D3DM_MTL4'] = '1' if metal4_diagnostic else '0'
        yield env
