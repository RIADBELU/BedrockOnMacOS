"""Profile graphics selection, separate from runtime and saved game options."""
import ctypes
import json
from pathlib import Path
import platform
import subprocess

import launcher_profiles as profiles
import launcher_gptk as gptk3
from launcher_paths import RUNTIME_ROOT, PACKAGED, BUNDLE_ARCHITECTURE, ENGINE_VERSION

# Retired IDs are accepted only when reading preferences/old shortcuts.
RETIRED_BACKENDS = ('dxvk', 'd3dmetal-gptk4b3')
INTEL_BACKENDS = ('intel-dxvk', 'intel-vkd3d')
BACKENDS = ('d3dmetal', 'd3dmetal-gptk3', 'dxmt', 'fex-vkd3d', 'fex-mullion', *INTEL_BACKENDS)
# The Metal language version Mullion converts shaders for on every Mullion launch, Rosetta's and FEX's: 3.2 (macOS 15's).
# Unset, Mullion takes the newest the Mac has (Metal 4.0 from macOS 26 on); it lowers it further where the system or
# GPU lacks 3.2. Each launch's mullion.conf (launcher_fex_metalfx) and MULLION_CONFIG carry it.
MULLION_SHADER_METAL_VERSION = 320
MULLION_SHADER_CONFIG = f'mullion.shaderMetalVersion={MULLION_SHADER_METAL_VERSION}'
MULLION_BACKENDS = ('dxmt', 'fex-mullion')
# Mullion's Direct3D 12 renderer on Metal 3's command queues and encoders, not Metal 4's (its default where the GPU has
# Metal 4), on every Mullion launch, with the Metal 3.2 shaders above
MULLION_RENDERER_ENVIRONMENT = {'MULLION_D3D12_METAL4': '0'}
# VKD3D-Proton's lane likewise: MoltenVK as on macOS 14 and 15 (MSL 3.2 shaders, none of the Metal 4 family's features,
# its sparse binding on Metal 3's queue), on every VKD3D launch
VKD3D_BACKENDS = ('fex-vkd3d',)
VKD3D_RENDERER_ENVIRONMENT = {'METALSHARP_METAL_VERSION': '3'}
SELECTABLE_BACKENDS = BACKENDS
DEFAULT = 'd3dmetal'


def is_intel_mac():
    if platform.system() != 'Darwin':
        return False
    try:
        sysctlbyname = ctypes.CDLL(None).sysctlbyname
        sysctlbyname.argtypes = (ctypes.c_char_p, ctypes.c_void_p,
                                 ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t)
        sysctlbyname.restype = ctypes.c_int
        arm64 = ctypes.c_int()
        size = ctypes.c_size_t(ctypes.sizeof(arm64))
        if sysctlbyname(b'hw.optional.arm64', ctypes.byref(arm64), ctypes.byref(size), None, 0) == 0:
            return arm64.value == 0
    except AttributeError:
        pass
    return platform.machine().lower() in ('x86_64', 'i386')


def is_intel_build():
    if PACKAGED:
        return BUNDLE_ARCHITECTURE == 'x86_64'
    return is_intel_mac()


def bundled_gptk(stable=False):
    from launcher_paths import engine_root, ENGINE, DIAGNOSTIC
    if DIAGNOSTIC and not stable:
        return RUNTIME_ROOT / 'downloads/gptk-4.0-3'
    name = 'd3dmetal-gptk3' if stable else 'd3dmetal-gptk4-beta3'
    return engine_root(ENGINE) / 'share/metalsharp/runtime' / name


def default_backend():
    if is_intel_build():
        return 'intel-vkd3d'
    if platform.system() != 'Darwin':
        return DEFAULT
    major = platform.mac_ver()[0].split('.')[0]
    return 'd3dmetal' if major.isdigit() and int(major) >= 27 else 'd3dmetal-gptk3'


def experimental_d3d12_plan(directory):
    """Explicit diagnostic bundle; never added to player backend selection."""
    directory = Path(directory).resolve()
    native = {name: str(directory / name) for name in ('dxgi.dll', 'd3d12.dll', 'd3d12core.dll')}
    library = directory / 'libMoltenVK.dylib'
    for source in (*native.values(), str(library)):
        if not Path(source).is_file():
            raise RuntimeError('Missing experimental D3D12 component: ' + source)
    return {'native': native, 'environment': {'WINE_SONAME_LIBVULKAN': str(library)},
            'overrides': ['d3d12,d3d12core,dxgi=n,b'], 'components': [],
            'description': 'External VKD3D + MoltenVK diagnostic'}


def canonical_backend(backend):
    return (default_backend() if is_intel_build() else DEFAULT) if backend in RETIRED_BACKENDS else backend


def default_metal3_fallback():
    major = platform.mac_ver()[0].split('.')[0]
    return major.isdigit() and int(major) >= 27


def metal3_fallback(identifier):
    value = read_settings(identifier).get('metal3Fallback', default_metal3_fallback())
    if not isinstance(value, bool):
        raise RuntimeError('The profile Metal 3 fallback setting is invalid.')
    return value


def save_metal3_fallback(identifier, enabled):
    if not isinstance(enabled, bool):
        raise ValueError('Metal 3 fallback must be enabled or disabled.')
    save_settings(identifier, {'metal3Fallback': enabled})


def resolve_vulkan_icd_library(icd, runtime_root):
    try:
        library_path = json.loads(Path(icd).read_text())['ICD']['library_path']
        if not isinstance(library_path, str) or not library_path or Path(library_path).is_absolute():
            return None
        library = (Path(icd).parent / library_path).resolve()
        if not library.is_relative_to(Path(runtime_root).resolve()):
            return None
        return library
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _unavailable_plan(backend, reason):
    return {'id': backend, 'available': False,
            'experimental': backend in (*INTEL_BACKENDS, 'dxmt', 'fex-mullion', 'fex-vkd3d'),
            'description': reason, 'components': [], 'environment': {}, 'overrides': [],
            'native': {}, 'missing': [reason]}


def runtime_plan(backend, root=None, *, d3d11_only=False, metal4=False, metal3_fallback=None, dxr=None):
    """Select a matched graphics stack without changing player prefixes."""
    require_supported(backend)
    if is_intel_build() != (backend in INTEL_BACKENDS):
        reason = ('Intel x86_64 build required' if backend in INTEL_BACKENDS
                  else 'This renderer is unavailable in the Intel x86_64 build')
        return _unavailable_plan(backend, reason)
    if backend in INTEL_BACKENDS and not is_intel_mac():
        reason = ('DXVK is unavailable: MoltenVK on Apple GPUs does not expose Vulkan geometryShader.'
                  if backend == 'intel-dxvk' else
                  'VKD3D-Proton is unavailable: MoltenVK on Apple GPUs does not provide the D3D12 feature level 12_1 and tiled resources Bedrock requires.')
        return _unavailable_plan(backend, reason)
    if backend == 'fex-mullion':
        import launcher_metalsharp as metalsharp
        engine = metalsharp.installed_root()
        required = [engine / 'lib/mullion/aarch64-windows' / name
                    for name in ('d3d12.dll', 'dxgi.dll', 'winemetal.dll')]
        required.append(engine / 'lib/mullion/aarch64-unix/winemetal.so')
        missing = [str(path) for path in required if not path.is_file()]
        return {'id': backend, 'available': not missing, 'experimental': True,
                'description': 'FEX · Mullion · DirectX 12 · Experimental',
                'components': [], 'environment': {'GRAPHICS_BACKEND': 'dxmt', 'WINEDEBUG': '-all'},
                'overrides': ['d3d11,d3d10core=d'], 'native': {}, 'missing': missing}
    if backend == 'fex-vkd3d':
        import launcher_metalsharp as metalsharp
        if metal4 or dxr or d3d11_only:
            raise ValueError('FEX/VKD3D requires its matched D3D12 stack.')
        engine = metalsharp.installed_root()
        pe = engine / 'lib/vkd3d-proton/x86_64-windows'
        dxvk = engine / 'lib/dxvk/x86_64-windows'
        # MetalVulkan 7.0 (Blockintosh Wine 5.0) is one lane: VKD3D-Proton for D3D12, DXVK for DXGI. Older runtimes
        # shipped VKD3D-Proton's own DXGI beside its D3D12.
        dxgi = pe / 'dxgi.dll' if (pe / 'dxgi.dll').is_file() else dxvk / 'dxgi.dll'
        native = {'d3d12.dll': pe / 'd3d12.dll', 'd3d12core.dll': pe / 'd3d12core.dll', 'dxgi.dll': dxgi}
        required = list(native.values())
        # MetalSharp's loader checks both installed payloads before selecting
        # VKD3D. Check them here so it cannot silently fall back to Mullion.
        required += [dxvk / name for name in ('dxgi.dll', 'd3d11.dll')]
        required += [engine / 'lib/libvulkan.1.dylib', engine / 'lib/libMoltenVK.dylib',
                     engine / 'share/vulkan/icd.d/MoltenVK_icd.json']
        missing = [str(path) for path in required if not path.is_file()]
        return {'id': backend, 'available': not missing, 'experimental': True,
                'description': 'FEX · VKD3D-Proton · MoltenVK · DirectX 12',
                'components': [],
                'environment': {'GRAPHICS_BACKEND': 'vkd3d',
                                'WINE_SONAME_LIBVULKAN': str(engine / 'lib/libvulkan.1.dylib'),
                                'VK_DRIVER_FILES': str(engine / 'share/vulkan/icd.d/MoltenVK_icd.json'),
                                'VK_ICD_FILENAMES': str(engine / 'share/vulkan/icd.d/MoltenVK_icd.json'),
                                'MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING': '0',
                                # Match upstream's post-5.0 deadlock workaround:
                                # GCD compile workers can starve Metal completion
                                # handlers when the game creates PSOs concurrently.
                                'MVK_CONFIG_DEFERRED_PIPELINES': '0',
                                'MVK_CONFIG_PARALLEL_STAGE_COMPILE': '0',
                                'VKD3D_CONFIG': 'force_raw_va_cbv',
                                'VKD3D_DEBUG': 'warn', 'DXVK_LOG_LEVEL': 'warn',
                                'WINEDEBUG': '-all'},
                'overrides': ['d3d12,d3d12core,dxgi=b', 'd3d11,d3d10core=d'],
                # The matched Wine 5.0 archive stamps these as Wine builtins;
                # its loader routes them to this lane ahead of Mullion.
                'native': {name: str(path) for name, path in native.items()},
                'missing': missing}
    if backend in INTEL_BACKENDS:
        engine = Path(root or RUNTIME_ROOT) / ('wine' if PACKAGED else 'engines/' + ENGINE_VERSION)
        dxvk = engine / 'share/metalsharp/vkd3d/dxvk/x86_64-windows'
        vkd3d = engine / 'share/metalsharp/vkd3d/vkd3d-proton/x86_64-windows'
        vulkan = engine / 'lib/wine/x86_64-unix/libvulkan.1.dylib'
        icd = engine / 'lib/moltenvk-vkmt/MoltenVK_icd.json'
        moltenvk = resolve_vulkan_icd_library(icd, engine)
        if backend == 'intel-vkd3d':
            if d3d11_only:
                raise ValueError('Intel VKD3D-Proton is a Direct3D 12 renderer.')
            native = {name: vkd3d / name for name in ('d3d12.dll', 'd3d12core.dll', 'dxgi.dll')}
            overrides = ['d3d12,d3d12core,dxgi=n,b', 'd3d11,d3d10core=d']
            description = 'Intel · VKD3D-Proton · MoltenVK · DirectX 12'
        else:
            native = {name: dxvk / name for name in ('d3d11.dll', 'd3d10core.dll', 'dxgi.dll')}
            overrides = ['d3d11,d3d10core,dxgi=n,b']
            description = 'Intel · DXVK · MoltenVK · DirectX 11'
        missing = []
        required = (*native.values(), vulkan, icd)
        if moltenvk is None:
            missing.append(str(icd) + ' (invalid bundled MoltenVK library path)')
        else:
            required += (moltenvk,)
        missing += [str(path) for path in required if not path.is_file()]
        return {'id': backend, 'available': not missing, 'experimental': True,
                'description': description, 'components': [str(engine / 'lib/wine')],
                'environment': {'WINE_SONAME_LIBVULKAN': str(vulkan),
                                'VK_DRIVER_FILES': str(icd), 'VK_ICD_FILENAMES': str(icd),
                                'MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING': '0',
                                'DXVK_LOG_LEVEL': 'warn', 'WINEDEBUG': '-all',
                                **({'VKD3D_DEBUG': 'warn'} if backend == 'intel-vkd3d' else {})},
                'overrides': overrides, 'native': {name: str(path) for name, path in native.items()},
                'missing': missing}
    if backend == 'dxmt':
        if metal4:
            raise ValueError('The Metal 4 diagnostic requires GPTK 4.')
        # Rosetta's Mullion: the x86_64 runtime's matched Mullion (lib/dxmt, the backend's former DXMT name), Wine
        # builtins for DirectX 12 and 11 selected ahead of GPTK, without installing DLLs into the prefix. DirectX 11
        # only (d3d11_only) keeps Minecraft on its D3D11 renderer.
        engine = Path(root or RUNTIME_ROOT) / ('wine' if PACKAGED else 'engines/' + ENGINE_VERSION)
        wine = engine / 'lib/wine'
        lane = engine / 'lib/dxmt'
        if lane.is_dir():
            wine = lane
        names = ('d3d11.dll', 'dxgi.dll', 'd3d10core.dll', 'winemetal.dll') + (() if d3d11_only else ('d3d12.dll', 'd3d12core.dll'))
        required = [wine / 'x86_64-windows' / name for name in names]
        required.append(wine / 'x86_64-unix/winemetal.so')
        missing = ([] if not is_intel_build() else ['Apple-silicon build required'])
        missing += [str(path) for path in required if not path.is_file()]
        return {'id': backend, 'available': not missing, 'experimental': True,
                'description': 'Rosetta · Mullion · ' + ('DirectX 11' if d3d11_only else 'DirectX 12') + ' · AMD AGS off · Experimental',
                'components': [str(wine)],
                'environment': {'CX_ACTIVE_GRAPHICS_BACKEND': 'dxmt',
                                'DXMT_RUNTIME_DIR': str(lane if lane.is_dir() else wine),
                                'WINEDLLPATH_PREPEND': str(wine)},
                'overrides': (['d3d11,dxgi,d3d10core,winemetal=b', 'd3d12,d3d12core=d', 'amd_ags_x64=d'] if d3d11_only else
                              ['d3d12,d3d12core,d3d11,dxgi,d3d10core,winemetal=b', 'amd_ags_x64=d']),
                'native': {}, 'missing': missing}
    stable = backend == 'd3dmetal-gptk3'
    if stable and metal4:
        raise ValueError('The Metal 4 diagnostic requires GPTK 4.')
    # GPTK 4 beta 3 defaults to Metal 4 on macOS 27. Its Simple/Fancy UI
    # output is corrupt there. Apple's documented switch retains the complete
    # GPTK 4 pair but selects its working Metal 3 backend for every game launch.
    # A game can change graphics modes without restarting, so do not decide
    # this from options.txt. A saved per-profile choice can override the default.
    metal3_compatibility = not stable and not metal4 and (default_metal3_fallback() if metal3_fallback is None else metal3_fallback)
    # Play passes the launcher's own RUNTIME_ROOT; that is the bundled D3DMetal too. Only a caller naming
    # another runtime folder (a probe, a test) gets that folder's separately installed GPTK 4.
    own_root = root is None or Path(root).resolve() == Path(RUNTIME_ROOT).resolve()
    gptk = gptk3.installed_root() if stable else (bundled_gptk() if own_root else Path(root) / 'downloads/gptk-4.0-3')
    required = [gptk / 'wine/x86_64-windows' / name
                for name in ('d3d11.dll', 'd3d12.dll', 'd3d12core.dll', 'dxgi.dll')]
    required += [gptk / 'external/libd3dshared.dylib',
                 gptk / 'external/D3DMetal.framework/Versions/A/D3DMetal']
    missing = gptk3.missing_components(gptk) if stable else [str(path) for path in required if not path.is_file()]
    if is_intel_build():
        missing.append('Apple-silicon build required')
    overrides = ['d3d11,dxgi=b', 'd3d12,d3d12core=d'] if d3d11_only else ['d3d11,d3d12,d3d12core,dxgi=b']
    if stable and not d3d11_only and not (gptk / 'wine/x86_64-windows/d3d12core.dll').is_file():
        # GPTK 3 can expose D3D12 directly, without a split core module. Do not
        # let Wine's unrelated VKD3D core join that renderer.
        overrides = ['d3d11,d3d12,dxgi=b', 'd3d12core=d']
    environment = {'CX_ACTIVE_GRAPHICS_BACKEND': 'd3dmetal',
                   'D3DMETAL_RUNTIME_DIR': str(gptk),
                   'WINEDLLPATH_PREPEND': str(gptk / 'wine'),
                   'WINE_GPTK_LIBD3DSHARED_PATH': str(gptk / 'external/libd3dshared.dylib')}
    # dxr is the profile's ray tracing preference for this GPTK (None: the renderer's default). GPTK 4 advertises
    # DXR tier 1.1 but aborts in D3D12GraphicsCommandListMTL::BuildRaytracingAccelerationStructure, SIGKILLing the
    # game with a black window on both its Metal backends, so by default it refuses the capability and the game never
    # offers the setting; turned on, it is offered as an experiment. GPTK 3 renders ray-traced worlds and offers it
    # unless turned off. See docs/gptk3-raytracing.md.
    if dxr is False or (dxr is None and not stable):
        environment['D3DM_SUPPORT_DXR'] = '0'
    if metal3_compatibility:
        environment['D3DM_MTL4'] = '0'
    elif metal4 or (not stable and metal3_fallback is False and default_metal3_fallback()):
        environment['D3DM_MTL4'] = '1'
    return {'id': backend, 'available': not missing,
            'experimental': False, 'description': 'D3DMetal · GPTK ' + ('3.0 stable' if stable else '4 beta 3') + ' · D3D11/12' + (' · Metal 3 compatibility' if metal3_compatibility else ''),
            'components': [str(gptk / 'wine')],
            'environment': environment,
            'overrides': overrides, 'native': {},
            'missing': missing}


def stage_native(plan, directory):
    """Expose native graphics DLLs for this launch, without changing the prefix."""
    directory = Path(directory)
    # Check every destination before creating links so collisions never partially
    # replace the game's own DLLs. The handoff owns this temporary RAM directory.
    existing = {path.name.casefold() for path in directory.iterdir()}
    for name, source in plan['native'].items():
        if name.casefold() in existing:
            raise RuntimeError('The staged game already contains ' + name + '; graphics DLL was not replaced.')
        if not Path(source).is_file():
            raise RuntimeError('Missing native graphics DLL: ' + source)
    for name, source in plan['native'].items():
        (directory / name).symlink_to(source)


def available_backends():
    return [{**{key: plan[key] for key in ('id', 'experimental', 'description')},
             'available': plan['available']}
            for backend in SELECTABLE_BACKENDS
            for plan in [runtime_plan(backend)]]


def apply_environment(backend, env, root=None, *, d3d11_only=False, metal4=False, metal3_fallback=None, dxr=None, gptk2_runtime=None):
    if gptk2_runtime is not None:
        if backend != DEFAULT or metal4 or dxr is not None:
            raise ValueError('GPTK 2 diagnostics require Rosetta D3DMetal without Metal 4 or DXR overrides.')
        import launcher_gptk2
        plan = launcher_gptk2.plan(gptk2_runtime, d3d11_only=d3d11_only)
    else:
        plan = runtime_plan(backend, root, d3d11_only=d3d11_only, metal4=metal4, metal3_fallback=metal3_fallback, dxr=dxr)
    if plan['missing']:
        raise RuntimeError('Missing ' + backend.upper() + ' component: ' + plan['missing'][0])
    # Clear inherited overrides before selecting the pinned renderer.
    for key in ('GRAPHICS_BACKEND', 'ACTIVE_GRAPHICS_BACKEND', 'VKD3D_DEBUG', 'VKD3D_CONFIG', 'DXVK_LOG_LEVEL', 'CX_ACTIVE_GRAPHICS_BACKEND', 'CX_APPLEGPTK_LIBD3DSHARED_PATH', 'WINEDLLPATH_PREPEND', 'WINE_GPTK_LIBD3DSHARED_PATH', 'WINE_SONAME_LIBVULKAN', 'WINEDLLPATH', 'D3DMETAL_RUNTIME_DIR', 'DXMT_RUNTIME_DIR',
                'DXVK_CONFIG_FILE', 'DXMT_CONFIG_FILE', 'VKD3D_CONFIG_FILE', 'VKD3D_METALFX_SPATIAL', 'VK_ICD_FILENAMES', 'VK_DRIVER_FILES',
                'MVK_ENABLE_EXPERIMENTAL_RAY_TRACING', 'MVK_CONFIG_ENABLE_EXPERIMENTAL_RAY_TRACING',
                'MVK_CONFIG_DEFERRED_PIPELINES', 'MVK_CONFIG_PARALLEL_STAGE_COMPILE',
                'BOM_VKD3D_ALLOW_NO_TRANSFORM_FEEDBACK', 'BOM_EXPERIMENTAL_VKD3D_RUNTIME',
                'BOM_METAL_COMPATIBILITY_LIBRARY', 'BOM_EXPERIMENTAL_GPTK2_RUNTIME', 'BOM_METALFX_TRACE', 'BOM_METALFX_PRIVATE_OUTPUT',
                'D3DM_MTL4', 'D3DM_ENABLE_METALFX', 'D3DM_SUPPORT_DXR', 'D3DM_VENDOR_ID', 'D3DM_DEVICE_ID',
                'BOM_PROBE_METALFX', 'BOM_PROBE_NVIDIA_IDENTITY'):
        env.pop(key, None)
    env.update(plan['environment'])
    env['WINEDLLPATH'] = ':'.join(plan['components'])
    env.pop('MULLION_D3D12_METAL4', None)
    env.pop('METALSHARP_METAL_VERSION', None)
    if backend in MULLION_BACKENDS:
        env['MULLION_CONFIG'] = with_mullion_shader_version(env.get('MULLION_CONFIG'))
        env.update(MULLION_RENDERER_ENVIRONMENT)
    if backend in VKD3D_BACKENDS:
        env.update(VKD3D_RENDERER_ENVIRONMENT)
    return plan


def with_mullion_shader_version(config):
    """Mullion's inline configuration with the shader Metal version, unless it already names one."""
    if config and 'shaderMetalVersion' in config:
        return config
    return ';'.join(filter(None, (config, MULLION_SHADER_CONFIG)))


def prepare_session(wine, prefix, env, backend):
    """Restart only the selected prefix when switching renderer generations."""
    require_supported(backend)
    prefix = Path(prefix)
    marker = prefix / '.blockintosh-graphics.json'
    previous = json.loads(marker.read_text()) if marker.is_file() else {'backend': DEFAULT}
    current = {'backend': backend, 'metalMode': env.get('D3DM_MTL4', 'default')}
    # the display's input scale is read when the session starts (Rosetta's Mullion and FEX's renderers)
    if backend in ('d3dmetal', 'd3dmetal-gptk3'):
        # GPTK's spatial factor divides the display the session shows (launcher_metalfx.configure_launch)
        current['inputScale'] = env.get('BOM_GPTK_METALFX_SCALE', 'off')
    if backend in ('fex-mullion', 'fex-vkd3d', 'dxmt'):
        current['inputScale'] = env.get('BOM_FEX_METALFX_SCALE', 'off')
        current['rtx'] = env.get('BOM_FEX_RTX', '0')
        current['dlss'] = env.get('BOM_FEX_DLSS', '0')
        import launcher_metalsharp as metalsharp
        current['runtime'] = metalsharp.RUNTIME_NAME
    if (previous.get('backend', DEFAULT) != backend or previous.get('metalMode', 'default') != current['metalMode'] or
            previous.get('inputScale', 'off') != current.get('inputScale', 'off') or
            any(previous.get(key) != current.get(key) for key in ('runtime', 'rtx', 'dlss'))):
        server = Path(wine).parent / 'wineserver'
        for flag in ('-k', '-w'):
            result = subprocess.run([str(server), flag], env=env, capture_output=True, timeout=25)
            if result.returncode and not (flag == '-k' and result.returncode == 1):
                raise RuntimeError('The selected Wine session could not restart for its graphics backend.')
    prefix.mkdir(parents=True, exist_ok=True)
    profiles.atomic_json(marker, current)


def settings_path(identifier):
    record = profiles.find_profile(identifier)
    folder = profiles.DATA / 'profiles' / identifier if record['managed'] else profiles.DATA / 'default'
    return folder / 'launch-settings.json'


def read_settings(identifier):
    path = settings_path(identifier)
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError('Profile launch settings must not be symbolic links.')
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > 16_384:
        raise RuntimeError('The profile launch settings are not a valid local file.')
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise RuntimeError('The profile launch settings are invalid.')
    return value


def read_backend(identifier):
    backend = canonical_backend(read_settings(identifier).get('graphicsBackend', default_backend()))
    if is_intel_build() and backend not in INTEL_BACKENDS:
        return default_backend()
    if not is_intel_build() and backend in INTEL_BACKENDS:
        return default_backend()
    if backend in INTEL_BACKENDS and not is_intel_mac():
        return default_backend()
    # Early FEX builds shared this key with Rosetta. Read those profiles
    # without letting the legacy choice override fexGraphicsBackend.
    if backend in ('fex-vkd3d', 'fex-mullion'):
        return DEFAULT
    if backend not in BACKENDS:
        raise RuntimeError('The profile has an unknown graphics backend. Select D3DMetal in Settings.')
    return backend


def require_supported(backend):
    if backend not in BACKENDS:
        raise RuntimeError('Unknown graphics backend. Select a renderer in Settings.')
    return backend


def save_settings(identifier, changes):
    path = settings_path(identifier)
    value = read_settings(identifier)
    profiles.atomic_json(path, {**value, **changes})


def save_backend(identifier, backend):
    require_supported(backend)
    if (backend in INTEL_BACKENDS) != is_intel_build():
        raise RuntimeError('Choose a graphics renderer supported by this Blockintosh build.')
    if backend in INTEL_BACKENDS and not is_intel_mac():
        reason = ('DXVK is unavailable: MoltenVK on Apple GPUs does not expose Vulkan geometryShader.'
                  if backend == 'intel-dxvk' else
                  'VKD3D-Proton is unavailable: MoltenVK on Apple GPUs does not provide the D3D12 feature level 12_1 and tiled resources Bedrock requires.')
        raise RuntimeError(reason)
    key = 'fexGraphicsBackend' if backend.startswith('fex-') else 'graphicsBackend'
    settings = read_settings(identifier)
    changes = {key: backend}
    legacy = settings.get('graphicsBackend')
    if key == 'graphicsBackend' and 'fexGraphicsBackend' not in settings and legacy in ('fex-vkd3d', 'fex-mullion'):
        changes['fexGraphicsBackend'] = legacy
    save_settings(identifier, changes)


def read_fex_backend(identifier):
    settings = read_settings(identifier)
    legacy = settings.get('graphicsBackend')
    backend = settings.get('fexGraphicsBackend', legacy if legacy in ('fex-vkd3d', 'fex-mullion') else 'fex-vkd3d')
    if backend not in ('fex-vkd3d', 'fex-mullion'):
        raise RuntimeError('Unknown FEX graphics backend.')
    return backend
