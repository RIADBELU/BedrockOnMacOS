#!/usr/bin/env python3
"""Development check for GPTK DLSS quality: what render size GPTK's DLSS bridge picks for each DLSS mode, with and
without native/gptk_dlss_quality's DLL, outside Minecraft.

Builds native/gptk_dlss_quality/ngx_probe.c and the DLL, then runs the probe in a scratch prefix under each GPTK
renderer's launch environment (the one Play uses with GPTK DLSS on)."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_graphics as graphics  # noqa: E402
import launcher_dll_injection as injection  # noqa: E402
import launcher_metalfx as metalfx  # noqa: E402
import launcher_metalsharp as metalsharp  # noqa: E402
from launcher_paths import ENGINE_VERSION, RUNTIME_ROOT  # noqa: E402

SOURCE = ROOT / 'native/gptk_dlss_quality'


def build(compiler, work):
    probe, dll = work / 'ngx_probe.exe', work / 'gptk_dlss_quality.dll'
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-static', str(SOURCE / 'ngx_probe.c'),
                    '-ld3d12', '-o', str(probe)], check=True)
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-static', '-s',
                    str(SOURCE / 'gptk_dlss_quality.c'), '-o', str(dll)], check=True)
    return probe, dll


def windows(path):
    return 'Z:' + str(path).replace('/', '\\')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default=shutil.which('x86_64-w64-mingw32-gcc'))
    parser.add_argument('--backend', choices=metalfx.BACKENDS, action='append')
    parser.add_argument('--injected', action='store_true',
                        help='Load the DLL with the injector into a running probe named Minecraft.Windows.exe, as Play does')
    parser.add_argument('--quality', action='append',
                        choices=('ultra_performance', 'performance', 'balanced', 'quality'))
    args = parser.parse_args()
    fex = args.backend == ['fex-d3dmetal']   # FEX's runtime, in a prefix of its own
    engine = metalsharp.installed_root() if fex else RUNTIME_ROOT / 'engines' / ENGINE_VERSION
    wine = engine / 'bin/wine'
    with tempfile.TemporaryDirectory(prefix='gptk-dlss-quality-') as folder:
        work = Path(folder)
        probe, dll = build(args.compiler, work)
        metalfx.stage_feature_module(work)   # as Play's temporary game folder has
        base = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'D3DM', 'DYLD'))}
        base.update(WINEPREFIX=str(work / 'prefix'), WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml=d;winedbg.exe=d')
        subprocess.run([str(wine), 'wineboot', '-i'], env=base, check=True, capture_output=True, timeout=300)
        for backend in args.backend or ('d3dmetal', 'd3dmetal-gptk3'):
            env = dict(base)
            plan = graphics.apply_environment(backend, env)
            env['WINEDLLOVERRIDES'] = ';'.join([base['WINEDLLOVERRIDES'], *plan['overrides']])
            with metalfx.launch_environment(plan, env, nvidia=True, trace=False) as launch:
                for quality in [None, *(args.quality or ('ultra_performance', 'performance', 'balanced', 'quality'))]:
                    run = dict(launch)
                    command = [str(wine), str(probe)]
                    log = work / ('hook-' + backend + '-' + str(quality) + '.log')
                    if quality:
                        run['BOM_GPTK_DLSS_QUALITY'] = quality
                        run['BOM_GPTK_DLSS_QUALITY_LOG'] = windows(log)
                        command.append(windows(dll))
                    print('==', backend, 'forced ' + quality if quality else 'without the DLL',
                          '(injected)' if args.injected and quality else '', flush=True)
                    helper = None
                    if args.injected and quality:
                        game = work / 'Minecraft.Windows.exe'
                        shutil.copy2(probe, game)
                        command = [str(wine), str(game)]
                        run['NGX_PROBE_WAIT_MS'] = '4000'
                        helper = subprocess.Popen([str(wine), str(injection.HELPER), 'inject', '60', '0', windows(dll)],
                                                  env={**run, 'WINEDEBUG': '-all'}, stdout=subprocess.PIPE, text=True)
                    result = subprocess.run(command, env=run, capture_output=True, text=True, timeout=30)
                    if helper:
                        print('   injector: ' + ' '.join(helper.communicate(timeout=30)[0].split()), flush=True)
                    print(result.stdout.strip() or '(no output) exit ' + str(result.returncode), flush=True)
                    if log.is_file():
                        print('   log: ' + ' | '.join(log.read_text().splitlines()), flush=True)
            subprocess.run([str(engine / 'bin/wineserver'), '-k'], env=base, capture_output=True)


if __name__ == '__main__':
    main()
