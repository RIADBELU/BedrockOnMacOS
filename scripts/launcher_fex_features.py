"""Per-profile DXR and lane-matched NGX setup for Blockintosh Wine's Mullion and VKD3D-Proton renderers.

Two lanes keep independent preferences: FEX (VKD3D-Proton and Mullion on the ARM64 runtime) and Rosetta's
Mullion (the x86_64 runtime's matched Mullion, backend `dxmt`).
"""
from pathlib import Path

import launcher_defaults
import launcher_graphics as graphics
import launcher_metalsharp as metalsharp

LANES = {
    'fex': {'backends': ('fex-mullion', 'fex-vkd3d'),
            'rtx': 'fexRayTracing', 'dlss': 'fexDLSS', 'scale': 'fexMetalFXScale', 'quality': 'fexDLSSQuality',
            'sharpness': 'fexMetalFXSharpness'},
    'mullion': {'backends': ('dxmt',),
                'rtx': 'mullionRayTracing', 'dlss': 'mullionDLSS', 'scale': 'mullionMetalFXScale',
                'quality': 'mullionDLSSQuality', 'sharpness': 'mullionMetalFXSharpness'},
}
# DLSS's render scale for every mode the game asks for, in the lane's NGX core (METALSHARP_DLSS_SCALE): Minecraft's ray
# tracing resets its own upscaling option to Quality. Ultra Performance renders at 1/3,
# Performance at 1/2, Balanced at 0.58, Quality at 2/3.
QUALITIES = ('ultra_performance', 'performance', 'balanced', 'quality')
DEFAULT_QUALITY = 'performance'
QUALITY_ENVIRONMENT = 'BOM_FEX_DLSS_QUALITY'
SETTINGS = {'rtx': 'fexRayTracing', 'dlss': 'fexDLSS'}
ENVIRONMENT = {'rtx': 'BOM_FEX_RTX', 'dlss': 'BOM_FEX_DLSS'}
BACKENDS = tuple(backend for lane in LANES.values() for backend in lane['backends'])


def lane_for(backend):
    """The lane whose preferences a renderer uses, or None for one without them (GPTK)."""
    return next((name for name, lane in LANES.items() if backend in lane['backends']), None)


def setting(lane, feature):
    if lane not in LANES or feature not in LANES[lane]:
        raise ValueError('Invalid graphics preference.')
    return LANES[lane][feature]


def enabled(identifier, feature, lane='fex'):
    value = launcher_defaults.value(identifier, setting(lane, feature), False)
    if type(value) is not bool:
        raise ValueError('Invalid graphics preference: ' + feature)
    return value


def save(identifier, feature, value, lane='fex'):
    if feature not in SETTINGS or type(value) is not bool:
        raise ValueError('Invalid graphics preference.')
    changes = {setting(lane, feature): value}
    if feature == 'dlss' and value:
        changes[setting(lane, 'scale')] = 'off'
    graphics.save_settings(identifier, changes)


def quality(identifier, lane='fex'):
    value = launcher_defaults.value(identifier, setting(lane, 'quality'), DEFAULT_QUALITY)
    return value if value in QUALITIES else DEFAULT_QUALITY


def save_quality(identifier, value, lane='fex'):
    if value not in QUALITIES:
        raise ValueError('DLSS quality must be ultra_performance, performance, balanced or quality.')
    graphics.save_settings(identifier, {setting(lane, 'quality'): value})


def configure_launch(identifier, env, lane='fex'):
    """The selected lane's switches, read by prepare() in the launch's own stage."""
    for feature, name in ENVIRONMENT.items():
        env[name] = '1' if enabled(identifier, feature, lane) else '0'
    env[QUALITY_ENVIRONMENT] = quality(identifier, lane)


def signed_core(lane_core, signed):
    """The core NGX's signature check reads: NVIDIA's NGX library loads only an Authenticode-signed core, and the Mullion
    lanes' own builds are unsigned (only CI holds Mullion's NGX key). The runtime's Wine folder has the core signed with
    Mullion's NGX certificate, which the lane's DXGI trusts; the check reads that file, then Wine loads the lane's own
    core by name (nvngx is a builtin override, found in the lane's WINEDLLPATH), as MetalSharp Wine's System32 does."""
    return signed if signed.is_file() else lane_core


def ngx_sources(backend, env):
    """The renderer's own NGX core and NVAPI, which run DLSS on MetalFX."""
    if backend == 'dxmt':
        # Rosetta's Mullion: the x86_64 runtime's matched lane (launcher_graphics.runtime_plan sets its folder).
        folder = env.get('DXMT_RUNTIME_DIR') or graphics.runtime_plan('dxmt')['environment']['DXMT_RUNTIME_DIR']
        lane = Path(folder) / 'x86_64-windows'
        return signed_core(lane / 'nvngx.dll', Path(folder).parent / 'wine/x86_64-windows/nvngx.dll'), lane / 'nvapi64.dll'
    root = metalsharp.installed_root()
    if backend == 'fex-vkd3d':
        lane = root / 'lib/vkd3d-proton/x86_64-windows'
        core = lane / 'nvngx.dll'
        # The game's NGX loader checks the core's Authenticode signature, which the VKD3D lane's builtin stamp,
        # added after signing, breaks: link the signed copy without it (Wine loads the stamped builtin, the same code).
        signed = root / 'lib/vkd3d-proton/ngx-signed/nvngx.dll'
        return (signed if signed.is_file() else core), lane / 'nvapi64.dll'
    return (signed_core(root / 'lib/mullion/aarch64-windows/nvngx.dll', root / 'lib/wine/aarch64-windows/nvngx.dll'),
            root / 'lib/wine/aarch64-windows/nvapi64.dll')


def prepare(backend, directory, folder, env):
    """Keep overrides and NGX files in this launch's private stage."""
    if backend not in BACKENDS:
        return
    rtx = env.get(ENVIRONMENT['rtx'], '0') == '1'
    dlss = env.get(ENVIRONMENT['dlss'], '0') == '1'
    for name in ('MULLION_D3D12_RAYTRACING', 'MULLION_ENABLE_NVEXT', 'WINEMAC_CONFIG_FILE', 'DXVK_CONFIG',
                 'MVK_ENABLE_EXPERIMENTAL_RAY_TRACING', 'MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING',
                 'METALSHARP_DLSS_SCALE', 'VKD3D_SWAPCHAIN_PRESENT_WAIT', 'VKD3D_SWAPCHAIN_MIN_FRAME_LATENCY'):
        env.pop(name, None)
    if backend == 'fex-vkd3d':
        # Experimental: VKD3D follows the profile's RTX toggle (MoltenVK's experimental ray tracing).
        env['MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING'] = '1' if rtx else '0'
        if rtx:
            # MoltenVK's present wait is display-bound and can serialize the
            # CPU frame with the GPU frame. Release it at GPU completion and
            # keep one frame in flight for lower latency and better overlap.
            env['VKD3D_SWAPCHAIN_PRESENT_WAIT'] = '0'
            env['VKD3D_SWAPCHAIN_MIN_FRAME_LATENCY'] = '1'
    if dlss:
        # DLSS's render scale for every mode the game asks for, in the lane's NGX core (Mullion's and VKD3D's both
        # read it): the profile's DLSS quality, since Minecraft's ray tracing resets its own upscaling option to
        # Quality. BOM_FEX_DLSS_SCALE overrides it: a mode name (ultra_performance ... dlaa) or a scale from 0.25 to 1.
        env['METALSHARP_DLSS_SCALE'] = (env.get('BOM_FEX_DLSS_SCALE') or env.get(QUALITY_ENVIRONMENT) or
                                        DEFAULT_QUALITY)
    env['MULLION_D3D12_RAYTRACING'] = '1' if rtx else '0'
    env['MULLION_ENABLE_NVEXT'] = '1' if dlss else '0'
    # The off override also blocks upstream's automatic DLSS discovery, so an
    # inherited NVAPI/NGX core cannot re-enable a disabled profile preference.
    overrides = 'nvngx,_nvngx,nvapi64=' + ('b' if dlss else 'd')
    env['WINEDLLOVERRIDES'] = ';'.join(filter(None, (env.get('WINEDLLOVERRIDES'), overrides)))
    if dlss:
        core, nvapi = ngx_sources(backend, env)
        sources = {'nvngx.dll': core, '_nvngx.dll': core, 'nvapi64.dll': nvapi}
        existing = {path.name.casefold() for path in Path(directory).iterdir()}
        for name, source in sources.items():
            if not source.is_file():
                raise RuntimeError('Missing matched DLSS-to-MetalFX component: ' + str(source))
            if name in existing:
                raise RuntimeError('The staged game already contains ' + name + '; DLSS bridge was not replaced.')
        for name, source in sources.items():
            (Path(directory) / name).symlink_to(source)
    if dlss or rtx:
        identity = 'dxgi.customVendorId=10de;dxgi.customDeviceId=2704;dxgi.customDeviceDesc="NVIDIA GeForce RTX 4080"'
        config_name = 'DXVK_CONFIG' if backend == 'fex-vkd3d' else 'MULLION_CONFIG'
        native_present = 'dxgi.presentThroughGDI=false' if backend == 'fex-mullion' else ''
        env[config_name] = ';'.join(filter(None, (env.get(config_name), identity, native_present)))
        config = Path(folder) / 'winemac.conf'
        config.write_text('gpu.vendorId = 10de\ngpu.deviceId = 2704\ngpu.description = "NVIDIA GeForce RTX 4080"\ngpu.driverVersion = 617.14\n')
        env['WINEMAC_CONFIG_FILE'] = str(config.resolve())
    renderer = 'VKD3D' if backend == 'fex-vkd3d' else 'Mullion'
    runtime = 'Rosetta' if backend == 'dxmt' else 'FEX'
    print(runtime + ' ray tracing: ' + ('on (' + renderer + ')' if rtx else 'off') + '; DLSS via MetalFX: ' +
          ('enabled where the game supplies DLSS, ' + env['METALSHARP_DLSS_SCALE'] if dlss else 'off') + '.', flush=True)
