#!/usr/bin/env python3
"""Verify native app identity and pacing across direct, child and warm FEX launches."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import shutil
import struct
import re
import math
import tempfile
import sys

import launcher_game_host as host
import launcher_graphics as graphics
import launcher_metalsharp as metalsharp
import launcher_video as video
import launcher_fex_metalfx as metalfx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wine', type=Path, default=metalsharp.installed_root() / 'bin/wine')
    parser.add_argument('--host', type=Path)
    parser.add_argument('--prefix', type=Path, required=True, help='Disposable prepared prefix')
    parser.add_argument('--backend', choices=('fex-vkd3d', 'fex-mullion'), action='append')
    parser.add_argument('--count', type=int, default=3)
    parser.add_argument('--metalfx-scale', choices=metalfx.SCALES)
    parser.add_argument('--mode', choices=('direct', 'child', 'launcher', 'both'), default='both')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/fex-host-relaunch')
    args = parser.parse_args()
    wine, prefix, output = args.wine.resolve(), args.prefix.resolve(), args.output.resolve()
    if not (prefix / 'system.reg').is_file():
        parser.error('--prefix must be an already prepared disposable prefix')
    metalsharp.installed_root = lambda: wine.parent.parent
    executable = args.host.resolve() if args.host else host.executable(wine)
    output.mkdir(parents=True, exist_ok=True)
    child, swapchain = output / 'child.exe', output / 'swapchain.exe'
    subprocess.run(['x86_64-w64-mingw32-gcc', ROOT / 'tests/game_host_child_probe.c', '-Wall', '-Wextra', '-Werror', '-o', child], check=True)
    subprocess.run(['x86_64-w64-mingw32-gcc', ROOT / 'tests/d3d12_frame_pacing_probe.c', '-ldxgi', '-lgdi32', '-luuid', '-o', swapchain], check=True)
    expected_bundle = 'dev.bedrockonmacos.minecraft.fex'
    results = []
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEMSYNC='1', FEX_TSOENABLED='1',
               PYTHONDONTWRITEBYTECODE='1', BOM_PACING_PROBE_WARMUP_SECONDS='3')
    try:
        for backend in args.backend or ('fex-vkd3d', 'fex-mullion'):
            plan = graphics.apply_environment(backend, env)
            env['WINEDLLOVERRIDES'] = 'winemenubuilder.exe=d;mscoree,mshtml=d;' + ';'.join(plan['overrides'])
            stage = Path(tempfile.mkdtemp(prefix=backend + '-', dir=output))
            graphics.stage_native(plan, stage)
            if args.metalfx_scale is not None:
                env[metalfx.ENVIRONMENT] = args.metalfx_scale
                env['MULLION_LOG_LEVEL'] = 'info'
                metalfx.prepare(backend, stage, env)
            staged_child, staged_swapchain = stage / child.name, stage / swapchain.name
            shutil.copy2(child, staged_child)
            shutil.copy2(swapchain, staged_swapchain)
            expected_sizes = {}
            for name in ('d3d12.dll', 'dxgi.dll'):
                source = (Path(plan['native'][name]) if backend == 'fex-vkd3d' else
                          wine.parent.parent / 'lib/mullion/aarch64-windows' / name)
                data = source.read_bytes()
                pe = struct.unpack_from('<I', data, 60)[0]
                expected_sizes[name[:-4] + 'ImageSize'] = struct.unpack_from('<I', data, pe + 24 + 56)[0]
            graphics.prepare_session(wine, prefix, env, backend)
            for mode in (('direct', 'child') if args.mode == 'both' else (args.mode,)):
                for attempt in range(1, args.count + 1):
                    name = f'{backend}-{mode}-{attempt}'
                    report, log = output / (name + '.json'), output / (name + '.log')
                    report.unlink(missing_ok=True)
                    video.prepare(prefix, 'release', backend, env)
                    # BOM_METAL_SURFACE_TRACE: the window identity line this probe reads
                    env.update(BOM_METAL_MAX_FPS='30', BOM_METAL_VSYNC='0', BOM_CPU_RUNTIME=metalsharp.ENGINE, BOM_METAL_SURFACE_TRACE='1',
                               BOM_GAME_HOST_EXEC=str(executable))
                    report_arg = 'Z:' + str(report).replace('/', '\\')
                    if mode == 'launcher':
                        env['BOM_GAME_HOST_CHAIN'] = '1'
                        env['BOM_GAME_HOST_TARGET'] = 'Z:' + str(staged_swapchain).replace('/', '\\')
                        env['WINELOADERNOEXEC'] = '1'
                        command = [wine.parent.parent / 'lib/wine/aarch64-unix/wine', 'start.exe', '/exec', env['BOM_GAME_HOST_TARGET'], report_arg]
                    else:
                        env.pop('BOM_GAME_HOST_CHAIN', None)
                        env.pop('BOM_GAME_HOST_TARGET', None)
                        command = ([executable, staged_child, 'Z:' + str(staged_swapchain).replace('/', '\\'), report_arg]
                                   if mode == 'child' else [executable, staged_swapchain, report_arg])
                    with log.open('w') as stream:
                        result = subprocess.run(command, cwd=stage, env=video.wine_environment(env), stdout=stream,
                                                stderr=subprocess.STDOUT, timeout=90)
                    text = log.read_text(errors='replace')
                    identity = [line for line in text.splitlines() if line.startswith('BOM_GAME_WINDOW_IDENTITY ')]
                    report_text = report.read_text().strip() if report.is_file() else ''
                    record = {'backend': backend, 'mode': mode, 'attempt': attempt, 'returncode': result.returncode,
                              'identity': identity, 'rendering': json.loads(report_text) if report_text else None}
                    record['passed'] = (result.returncode == 0 and bool(identity) and
                                        all('bundle=' + expected_bundle + ' ' in line for line in identity) and
                                        record['rendering'] is not None and 28.5 <= record['rendering']['fps'] <= 30.6)
                    record['rendererVerified'] = (record['rendering'] is not None and all(
                        record['rendering'].get(key) == value for key, value in expected_sizes.items()))
                    record['passed'] = record['passed'] and record['rendererVerified']
                    record['hostProcessCount'] = len(re.findall(r'^BOM_GAME_HOST_STARTED ', text, re.M))
                    if mode == 'launcher':
                        record['passed'] = record['passed'] and record['hostProcessCount'] == 1
                    if args.metalfx_scale is not None:
                        rendered = record['rendering'] or {}
                        record['inputGeometryVerified'] = (rendered.get('capsWidth') == rendered.get('screenWidth') and
                                                           rendered.get('capsHeight') == rendered.get('screenHeight') and
                                                           rendered.get('cursorRoundTrip') is True)
                        record['passed'] = record['passed'] and record['inputGeometryVerified']
                    if backend in ('fex-mullion', 'fex-vkd3d') and args.metalfx_scale not in (None, 'off'):
                        factor = float(args.metalfx_scale)
                        sizes = [list(map(int, match)) for match in re.findall(
                            r'MetalFX: spatial upscaling (\d+)x(\d+) to (\d+)x(\d+)', text)]
                        record['scalerSizes'] = sizes
                        # Wine rounds to whole pixels while preserving the
                        # display's exact aspect ratio (notably at 1.75x).
                        record['inputScaleVerified'] = bool(sizes) and all(
                            abs(width - output_width / factor) <= output_width / math.gcd(output_width, output_height) / 2 + 1 and
                            abs(height - output_height / factor) <= output_height / math.gcd(output_width, output_height) / 2 + 1
                            for width, height, output_width, output_height in sizes)
                        rendered = record['rendering'] or {}
                        record['inputGeometryVerified'] = (rendered.get('capsWidth') == rendered.get('screenWidth') and
                                                           rendered.get('capsHeight') == rendered.get('screenHeight') and
                                                           rendered.get('cursorRoundTrip') is True)
                        record['passed'] = record['passed'] and record['inputScaleVerified'] and record['inputGeometryVerified']
                    results.append(record)
                    print(json.dumps(record), flush=True)
                    (output / 'summary.json').write_text(json.dumps(results, indent=2) + '\n')
    finally:
        for flag in ('-k', '-w'):
            subprocess.run([wine.parent / 'wineserver', flag], env=env, capture_output=True, timeout=25)
    return 0 if all(record['passed'] for record in results) else 1


if __name__ == '__main__':
    sys.exit(main())
