"""Compare installed graphics stacks in a dedicated prefix, without game/account data."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import tempfile
from contextlib import ExitStack

import launcher_graphics as graphics
import launcher_metalfx
import launcher_game_host
from launcher_paths import ENGINE as ENGINE_ID, engine_root


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=graphics.BACKENDS, action='append')
    parser.add_argument('--gptk4-metal4', action='store_true', help='Diagnostic: opt back into GPTK 4 Metal 4 instead of the macOS 27 compatibility backend')
    parser.add_argument('--experimental-gptk2-runtime', type=Path, help='Probe the pinned complete GPTK 2.0 payload in the new disposable prefix')
    parser.add_argument('--api', choices=('d3d11', 'd3d12'), action='append')
    parser.add_argument('--metalfx', action='store_true', help='Load the selected GPTK renderer’s own DLSS-to-MetalFX bridge in this disposable prefix')
    parser.add_argument('--metalfx-nvidia', action='store_true', help='Verify NVIDIA vendor/device identity through DXGI while using the matched bridge; requires --metalfx')
    parser.add_argument('--metalfx-system32', action='store_true', help='Compare Apple’s documented physical nvngx/nvapi64 copies in the disposable prefix; requires --metalfx')
    parser.add_argument('--metalfx-feature', action='store_true', help='Submit synthetic color/depth/motion through NGX and verify output readback; requires --metalfx --api d3d12')
    parser.add_argument('--metal-trace-library', type=Path, help='Inject the local MetalFX trace helper into Wine children only; requires --metalfx-feature')
    parser.add_argument('--metalfx-private-output', action='store_true', help='Experimental MetalFX private-output copy adapter; requires --metal-trace-library')
    parser.add_argument('--gptk4-dxr', action='store_true', help='Re-advertise DXR on GPTK 4 for diagnostics; launches always disable it')
    parser.add_argument('--raytracing-build', action='store_true', help='Build an actual opaque BLAS and TLAS and wait for GPU completion (D3D12 only)')
    parser.add_argument('--raytracing-placed', action='store_true', help='Use placed default-heap AS/scratch buffers; requires --raytracing-build')
    parser.add_argument('--raytracing-shared', action='store_true', help='Exercise shared placed heaps; requires --raytracing-placed')
    parser.add_argument('--raytracing-cpu-heap', action='store_true', help='Use CPU-visible custom L0 placed heaps; requires --raytracing-placed')
    parser.add_argument('--execute-indirect', action='store_true', help='Verify root-CBV changes with direct and indirect draws and GPU pixel readback (D3D12 only)')
    parser.add_argument('--indirect-feature-level', choices=('12_1','11_1','11_0'), default='12_1', help='Feature level for the diagnostic pixel test; Bedrock still requires 12_1')
    parser.add_argument('--msaa-pixel-shader', type=Path, help='Local diagnostic DXIL sprite shader using cb1, t0, s0; requires --msaa-pixels')
    parser.add_argument('--msaa-pixels', action='store_true', help='Check MSAA sample masks, alpha blending and resolve through pixel readback (requires --execute-indirect)')
    parser.add_argument('--rov-pixels', action='store_true', help='Verify rasterizer-ordered texture writes at one and four samples through D3D12')
    parser.add_argument('--vkd3d-debug', choices=('none', 'err', 'warn', 'fixme', 'info', 'trace'), default='info')
    parser.add_argument('--without-native-staging', action='store_true', help='Reproduce the old WINEDLLPATH-only launch')
    parser.add_argument('--d3d11-only', action='store_true', help='Exclude VKD3D and disable D3D12 for a D3D11-only experiment')
    parser.add_argument('--wine-dxgi', action='store_true', help='Test native VKD3D with the engine DXGI instead of bundled DXVK DXGI')
    parser.add_argument('--moltenvk', choices=('1.4.2', '1.4.1', '1.2.1'), default='1.4.2')
    parser.add_argument('--vulkan-library', type=Path, help='Compare an independently installed macOS Vulkan library')
    parser.add_argument('--vulkan-icd', type=Path, help='Select one Vulkan driver manifest through the external Vulkan loader')
    parser.add_argument('--vkd3d-dir', type=Path, help='Use independently verified native d3d12.dll and d3d12core.dll')
    parser.add_argument('--dxgi-dll', type=Path, help='Stage the DXGI provider matched to an external D3D12 runtime')
    parser.add_argument('--wine', type=Path, help='Compare an independently installed Wine executable')
    parser.add_argument('--game-host', type=Path, help='Run the probe through a validated MinecraftGameHost.app, using the same Wine runtime')
    parser.add_argument('--fex', action='store_true', help='Use the installed ARM64EC Wine/FEX engine in the new diagnostic prefix')
    parser.add_argument('--builtin-dllpath', type=Path, help='Compare a dedicated Wine builtin graphics overlay')
    parser.add_argument('--allow-no-transform-feedback', action='store_true', help='Opt into the local VKD3D experiment; does not implement missing stream-output support')
    parser.add_argument('--output', type=Path, default=root / 'artifacts/graphics-investigation')
    args = parser.parse_args()
    if args.experimental_gptk2_runtime and (args.backend != ['d3dmetal'] or args.fex or args.metalfx or
            args.gptk4_metal4 or args.gptk4_dxr or args.vkd3d_dir or args.dxgi_dll or args.builtin_dllpath):
        parser.error('--experimental-gptk2-runtime requires --backend d3dmetal without other renderer overlays')
    if args.metalfx_nvidia and not args.metalfx:
        parser.error('--metalfx-nvidia requires --metalfx')
    if args.metalfx_system32 and not args.metalfx:
        parser.error('--metalfx-system32 requires --metalfx')
    if args.game_host and args.fex:
        parser.error('--game-host requires x86_64 Wine, not FEX')
    if args.metalfx_feature and (not args.metalfx or args.api != ['d3d12']):
        parser.error('--metalfx-feature requires --metalfx --api d3d12')
    if args.metal_trace_library and (not args.metalfx_feature or not args.metal_trace_library.is_file()):
        parser.error('--metal-trace-library requires --metalfx-feature and an existing helper dylib')
    if args.metalfx_private_output and not args.metal_trace_library:
        parser.error('--metalfx-private-output requires --metal-trace-library')
    if args.raytracing_build and args.api != ['d3d12']:
        parser.error('--raytracing-build requires --api d3d12')
    if args.raytracing_placed and not args.raytracing_build:
        parser.error('--raytracing-placed requires --raytracing-build')
    if args.raytracing_shared and not args.raytracing_placed:
        parser.error('--raytracing-shared requires --raytracing-placed')
    if args.raytracing_cpu_heap and not args.raytracing_placed:
        parser.error('--raytracing-cpu-heap requires --raytracing-placed')
    if args.metalfx and (not args.backend or len(args.backend) != 1 or args.backend[0] not in graphics.GPTK_BACKENDS):
        parser.error('--metalfx requires one explicit GPTK backend')
    if args.metalfx and (args.vkd3d_dir or args.builtin_dllpath or args.dxgi_dll or args.d3d11_only):
        parser.error('--metalfx requires a complete GPTK graphics stack')
    if args.gptk4_metal4 and args.backend != ['d3dmetal']:
        parser.error('--gptk4-metal4 requires --backend d3dmetal')
    if args.execute_indirect and args.api != ['d3d12']:
        parser.error('--execute-indirect requires --api d3d12')
    if args.indirect_feature_level != '12_1' and not args.execute_indirect:
        parser.error('--indirect-feature-level requires --execute-indirect')
    if args.msaa_pixel_shader and (not args.msaa_pixels or not args.msaa_pixel_shader.is_file()):
        parser.error('--msaa-pixel-shader requires --msaa-pixels and an existing local file')
    if args.msaa_pixels and not args.execute_indirect:
        parser.error('--msaa-pixels requires --execute-indirect')
    if args.rov_pixels and not args.execute_indirect:
        parser.error('--rov-pixels requires --execute-indirect')
    if args.dxgi_dll and (args.wine_dxgi or args.builtin_dllpath):
        parser.error('--dxgi-dll cannot be combined with --wine-dxgi or --builtin-dllpath')
    driver_files = []
    if args.vulkan_icd:
        if not args.vulkan_library:
            parser.error('--vulkan-icd requires --vulkan-library pointing to the Vulkan loader')
        manifest = args.vulkan_icd.resolve()
        if not manifest.is_file():
            parser.error('Missing Vulkan driver manifest: ' + str(manifest))
        driver = Path(json.loads(manifest.read_text())['ICD']['library_path'])
        if not driver.is_absolute():
            driver = manifest.parent / driver
        driver = driver.resolve()
        if not driver.is_file():
            parser.error('Missing Vulkan driver library: ' + str(driver))
        driver_files = [manifest, driver]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    engine = engine_root('metalsharp-fex' if args.fex else ENGINE_ID)
    wine, server = engine / 'bin/wine', engine / 'bin/wineserver'
    if args.wine:
        wine = args.wine.resolve()
        server = wine.parent / 'wineserver'
    runner = launcher_game_host.executable(wine, bundle=args.game_host.resolve()) if args.game_host else wine
    compiler = shutil.which('x86_64-w64-mingw32-gcc')
    if not compiler or not wine.is_file() or not server.is_file():
        raise SystemExit('Install the diagnostic compiler and community mcSoda x64 runtime first.')
    binary = output / 'graphics_probe.exe'
    subprocess.run([compiler, str(root / 'tests/graphics_probe.c'), '-o', str(binary),
                    '-DINDIRECT_TEST_FEATURE_LEVEL=D3D_FEATURE_LEVEL_' + args.indirect_feature_level,
                    *(['-DTEST_ROV_PIXELS=1'] if args.rov_pixels else []),
                    *(['-DTEST_MSAA_PIXELS=1'] if args.msaa_pixels else []),
                    '-Wall', '-Wextra', '-Wno-cast-function-type', '-luuid'], check=True)
    prefix = Path(tempfile.mkdtemp(prefix='device-probe-prefix-', dir=output))
    records = []
    env = dict(os.environ)
    env.pop('BOM_PROBE_NGX_FEATURE', None)
    env.pop('BOM_METALFX_PRIVATE_OUTPUT', None)
    if args.metalfx_feature:
        env['BOM_PROBE_NGX_FEATURE'] = '1'
    if args.metal_trace_library:
        env['DYLD_INSERT_LIBRARIES'] = ':'.join(filter(None, (env.get('DYLD_INSERT_LIBRARIES'), str(args.metal_trace_library.resolve()))))
    env['WINEPREFIX'] = str(prefix)
    env.pop('BOM_MSAA_PIXEL_SHADER', None)
    if args.msaa_pixel_shader:
        env['BOM_MSAA_PIXEL_SHADER'] = 'Z:' + str(args.msaa_pixel_shader.resolve()).replace('/', '\\')
    env['WINEDEBUG'] = '+loaddll,+seh,+dxvk,+d3d11'
    env['DXVK_LOG_LEVEL'] = 'info'
    env['DXVK_LOG_PATH'] = str(output)
    env['VKD3D_SHADER_CACHE_PATH'] = str(output)
    env.pop('BOM_VKD3D_ALLOW_NO_TRANSFORM_FEEDBACK', None)
    fex_initialized = False
    bridge_context = ExitStack()
    try:
        for backend in args.backend or graphics.BACKENDS:
            plan = graphics.apply_environment(backend, env, d3d11_only=args.d3d11_only, metal4=args.gptk4_metal4,
                                              dxr=True if args.gptk4_dxr else None, gptk2_runtime=args.experimental_gptk2_runtime)
            if args.allow_no_transform_feedback:
                env['BOM_VKD3D_ALLOW_NO_TRANSFORM_FEEDBACK'] = '1'
            if args.wine_dxgi:
                plan['native'].pop('dxgi.dll', None)
                env['WINEDLLPATH'] = ':'.join(path for path in plan['components'] if 'vkd3d-proton' not in path)
                plan['overrides'] = [*plan['overrides'], 'dxgi=b']
            if args.vkd3d_dir:
                for name in ('d3d12.dll', 'd3d12core.dll'):
                    source = args.vkd3d_dir.resolve() / name
                    if not source.is_file():
                        raise SystemExit('Missing external VKD3D DLL: ' + str(source))
                    plan['native'][name] = str(source)
                plan['overrides'].append('d3d12,d3d12core=n,b')
            if args.dxgi_dll:
                source = args.dxgi_dll.resolve()
                if not source.is_file():
                    raise SystemExit('Missing external DXGI DLL: ' + str(source))
                plan['native']['dxgi.dll'] = str(source)
                plan['overrides'].append('dxgi=n,b')
            if args.builtin_dllpath:
                env['WINEDLLPATH'] = str(args.builtin_dllpath.resolve())
                plan['native'] = {}
                plan['overrides'] = ['dxgi=b', 'd3d12,d3d12core,libvkd3d-1,libvkd3d-utils-1,libvkd3d-shader-1=b']
            if (not backend.startswith('fex-') and not plan['environment'].get('WINE_SONAME_LIBVULKAN') and
                    plan['environment'].get('CX_ACTIVE_GRAPHICS_BACKEND') not in ('d3dmetal', 'dxmt')):
                version = {'1.4.2': 'MoltenVK-1.4.2-USE_METAL_PRIVATE_API',
                           '1.4.1': 'MoltenVK-v1.4.1', '1.2.1': 'MoltenVK-v1.2.1'}[args.moltenvk]
                molten = graphics.RUNTIME_ROOT / 'downloads' / version / 'external/libMoltenVK.dylib'
                if not molten.is_file():
                    raise SystemExit('Missing installed MoltenVK: ' + str(molten))
                env['WINE_SONAME_LIBVULKAN'] = str(molten)
            if args.vulkan_library:
                if not args.vulkan_library.is_file():
                    raise SystemExit('Missing Vulkan library: ' + str(args.vulkan_library))
                env['WINE_SONAME_LIBVULKAN'] = str(args.vulkan_library.resolve())
            if args.vulkan_icd:
                env['VK_DRIVER_FILES'] = str(args.vulkan_icd.resolve())
                env['VK_LOADER_DEBUG'] = 'error,warn,driver'
            env['VKD3D_DEBUG'] = args.vkd3d_debug
            env['WINEDLLOVERRIDES'] = ';'.join(['winemenubuilder.exe=d;winedbg.exe=d', *plan['overrides']])
            if args.metalfx:
                env = bridge_context.enter_context(launcher_metalfx.launch_environment(plan, env,
                    metal4_diagnostic=args.gptk4_metal4, nvidia=args.metalfx_nvidia))
                env['BOM_PROBE_METALFX'] = '1'
                if args.metalfx_nvidia:
                    env['BOM_PROBE_NVIDIA_IDENTITY'] = '1'
                if args.metalfx_private_output:
                    env['BOM_METALFX_PRIVATE_OUTPUT'] = '1'
                if args.metalfx_system32:
                    # This prefix was created above for this probe only. Follow
                    # Apple's recipe exactly, rather than Wine's generated PE
                    # placeholders, which cannot satisfy filesystem/signature
                    # checks made before LoadLibrary.
                    with (output / 'metalfx-prefix-init.log').open('w') as diagnostics:
                        subprocess.run([str(wine), 'wineboot', '-u'], env=env,
                                       stdout=diagnostics, stderr=subprocess.STDOUT,
                                       timeout=90, check=True)
                    system = prefix / 'drive_c/windows/system32'
                    selected = Path(env['WINEDLLPATH_PREPEND']) / 'x86_64-windows'
                    for name in ('nvngx.dll', 'nvapi64.dll'):
                        destination = system / name
                        destination.unlink(missing_ok=True)
                        shutil.copy2(selected / name, destination)
            env.pop('BOM_PROBE_DXR_BUILD', None)
            env.pop('BOM_PROBE_DXR_PLACED', None)
            env.pop('BOM_PROBE_DXR_SHARED', None)
            env.pop('BOM_PROBE_DXR_CPU_HEAP', None)
            if args.raytracing_build:
                env['BOM_PROBE_DXR_BUILD'] = '1'
            if args.raytracing_placed:
                env['BOM_PROBE_DXR_PLACED'] = '1'
            if args.raytracing_shared:
                env['BOM_PROBE_DXR_SHARED'] = '1'
            if args.raytracing_cpu_heap:
                env['BOM_PROBE_DXR_CPU_HEAP'] = '1'
            if args.fex and not backend.startswith('fex-'):
                fex = graphics.RUNTIME_ROOT / 'downloads/FEX-0826/wine'
                if not fex.is_dir():
                    raise SystemExit('Missing installed FEX component: ' + str(fex))
                env['WINEDLLPATH'] = str(fex) + ':' + env['WINEDLLPATH']
                env['WINEDLLOVERRIDES'] += ';libarm64ecfex=n,b;libwow64fex=n,b'
                if not fex_initialized:
                    with (output / 'fex-initialize.log').open('w') as diagnostics:
                        for architecture, dll in (('amd64', 'libarm64ecfex.dll'), ('x86', 'libwow64fex.dll')):
                            subprocess.run([str(wine), 'reg', 'add',
                                'HKLM\\Software\\Microsoft\\Wow64\\' + architecture,
                                '/ve', '/d', dll, '/f'], env=env, check=True,
                                stdout=diagnostics, stderr=subprocess.STDOUT, timeout=60)
                    fex_initialized = True
            component_files = [wine, binary, *map(Path, plan['native'].values()), *driver_files]
            if args.game_host:
                component_files.append(runner)
            if args.metal_trace_library:
                component_files.append(args.metal_trace_library.resolve())
            if args.metalfx:
                selected_wine = Path(plan['environment'].get('WINEDLLPATH_PREPEND') or plan['environment']['D3DMETAL_RUNTIME_DIR'] + '/wine')
                machine = 'aarch64' if backend.startswith('fex-') else 'x86_64'
                component_files.extend(selected_wine / folder / name for folder, name in (
                    (machine + '-windows', 'nvngx-on-metalfx.dll'), (machine + '-unix', 'nvngx-on-metalfx.so'),
                    (machine + '-windows', 'nvapi64.dll'), (machine + '-unix', 'nvapi64.so')))
                component_files.extend((selected_wine.parent / 'external' / name) for name in (
                    'libd3dshared.dylib', 'D3DMetal.framework/Versions/A/D3DMetal'))
            if env.get('WINE_SONAME_LIBVULKAN'):
                component_files.append(Path(env['WINE_SONAME_LIBVULKAN']))
            provenance = []
            for component in component_files:
                with component.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                provenance.append({'path': str(component), 'sha256': digest})
            stage = Path(tempfile.mkdtemp(prefix=backend + '-stage-', dir=output))
            staged_binary = stage / binary.name
            shutil.copy2(binary, staged_binary)
            if not args.without_native_staging:
                graphics.stage_native(plan, stage)
                if args.metalfx:
                    launcher_metalfx.stage_bridge(env, stage)
            for api in args.api or ('d3d11', 'd3d12'):
                label = backend + '-' + api
                log = output / (label + '.log')
                # A failed repeat must never inherit a previous GPU readback.
                log.unlink(missing_ok=True)
                with (output / (label + '-wine.log')).open('w') as diagnostics:
                    try:
                        result = subprocess.run([str(runner), str(staged_binary), api,
                            'Z:' + str(log).replace('/', '\\')] + (['indirect'] if args.execute_indirect else []), env=env,
                            stdout=diagnostics, stderr=subprocess.STDOUT, timeout=60)
                        code = result.returncode
                    except subprocess.TimeoutExpired:
                        code = 'timeout'
                report = log.read_text(errors='replace') if log.exists() else 'Probe did not start.'
                record = {'backend': backend, 'api': api, 'exitCode': code,
                          'overrides': env['WINEDLLOVERRIDES'], 'report': report,
                          'wineDllPath': env['WINEDLLPATH'], 'components': provenance,
                          'vulkanDriverManifest': env.get('VK_DRIVER_FILES'),
                          'fex': args.fex,
                          'macOS': platform.mac_ver()[0],
                          'gameHost': str(args.game_host.resolve()) if args.game_host else None,
                          'probeSourceSha256': {str(source): hashlib.sha256(source.read_bytes()).hexdigest() for source in (root / 'tests/graphics_probe.c', root / 'tests/ngx_feature_probe.h', root / 'tests/d3d12_raytracing_probe.h', root / 'tests/graphics_indirect_probe.h', root / 'tests/graphics_msaa_probe.h', root / 'tests/graphics_rov_probe.h', root / 'tests/graphics_rov_shaders.h', root / 'tests/graphics_rov_shaders.LICENSE')},
                          'runnerSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                          'executeIndirectPixelTest': args.execute_indirect,
                          'rovPixelTest': args.rov_pixels,
                          'msaaPixelTest': args.msaa_pixels,
                          'msaaPixelShader': ({'path':str(args.msaa_pixel_shader.resolve()), 'sha256':hashlib.sha256(args.msaa_pixel_shader.read_bytes()).hexdigest()} if args.msaa_pixel_shader else None),
                          'experimentalKosmicKrisp': env.get('MESA_KK_EXPERIMENTAL'),
                          'metalValidation': env.get('MTL_DEBUG_LAYER'),
                          'gptkMetal4': env.get('D3DM_MTL4'),
                          'experimentalMetalFX': args.metalfx,
                          'metalFXNvidiaIdentity': args.metalfx_nvidia,
                          'adapterIdentityOverrides': {key: env.get(key) for key in ('D3DM_VENDOR_ID', 'D3DM_DEVICE_ID')},
                          'metalFXSystem32Copies': args.metalfx_system32,
                          'metalFXFeatureSubmission': args.metalfx_feature,
                          'metalFXPrivateOutputAdapter': args.metalfx_private_output,
                          'raytracingBuildTest': args.raytracing_build,
                          'raytracingPlacedResources': args.raytracing_placed,
                          'raytracingSharedHeaps': args.raytracing_shared,
                          'raytracingCpuVisibleHeaps': args.raytracing_cpu_heap,
                          'indirectTestFeatureLevel': args.indirect_feature_level,
                          'vkd3dConfig': env.get('VKD3D_CONFIG'),
                          'metalPresentMode': env.get('MVK_PRESENT_MODE'),
                          'experimentalTexelAlignment': env.get('VKMT_ALLOW_NON_SINGLE_TEXEL_ALIGNMENT'),
                          'nativeStaging': not args.without_native_staging,
                          'experimentalNoTransformFeedback': args.allow_no_transform_feedback}
                records.append(record)
                print(label + ': ' + str(code) + '\n' + report, flush=True)
                # Only this newly created diagnostic prefix, never the player's prefix.
                subprocess.run([str(server), '-k'], env=env, timeout=10, check=False)
                if args.raytracing_build and (code != 0 or 'DXR_BUILD passed' not in report):
                    raise RuntimeError('D3D12 acceleration-structure build did not complete; see ' + str(log))
                if args.metalfx_nvidia and (code != 0 or 'NVIDIA_IDENTITY passed' not in report):
                    raise RuntimeError('NVIDIA adapter identity verification did not pass; see ' + str(log))
                if args.metalfx_feature and (code != 0 or 'NGX_FEATURE readback_grid=9/9' not in report or
                    not any(line.startswith('NGX_FEATURE readback=') and line.endswith(' passed') for line in report.splitlines())):
                    raise RuntimeError('NGX feature GPU readback did not pass; see ' + str(log))
    finally:
        subprocess.run([str(server), '-k'], env=env, timeout=10, check=False)
        bridge_context.close()
        (output / 'summary.json').write_text(json.dumps({'prefix': str(prefix), 'results': records}, indent=2) + '\n')


if __name__ == '__main__':
    main()
