#!/usr/bin/env python3
"""Launch licensed Minecraft on each renderer for a fixed time and report load time, memory and frame rate.

Each lane runs in its own prefix under --data (BOM_DATA_DIR too), never the player's data, with
BOM_METAL_PERFORMANCE_TRACE=1: the Metal helper prints the game's footprint, Metal allocations, frames and the
worst frame gap every 5 seconds. At the end every Wine process the launch started is measured with footprint(1),
and the lane's Wine session is stopped.

Minecraft stays on its main menu; nothing is clicked. Xodus reads the account's license from the keychain, so the
first run asks macOS for keychain access for xodus-cli. Run the lanes on a quiet Mac: one at a time, nothing else
building or testing.

    scripts/probe-minecraft-performance.py --game-dir <build> --data /Volumes/X/perf --lane fex-mullion --seconds 120
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
LANES = {
    'rosetta-mullion': ('mcsoda-x64', 'dxmt', 'x86_64'),
    'rosetta-d3dmetal': ('mcsoda-x64', 'd3dmetal', 'x86_64'),
    'fex-mullion': ('metalsharp-fex', 'fex-mullion', 'arm64'),
    'fex-vkd3d': ('metalsharp-fex', 'fex-vkd3d', 'arm64'),
}
MEMORY = re.compile(r'BOM_METAL_MEMORY pid=(\d+) monotonic=([\d.]+) reason=(\S+) .*?footprintBytes=(\d+) '
                    r'residentBytes=(\d+) metalAllocatedBytes=(-?\d+) internalBytes=(\d+) compressedBytes=(\d+)'
                    r'(?: externalBytes=\d+ framesSinceSample=(\d+) worstFrameMs=([\d.]+))?')
FOOTPRINT = re.compile(r'phys_footprint:\s+([\d.]+)\s+(KB|MB|GB)')


def pids():
    out = subprocess.run(['ps', '-axo', 'pid=,comm='], capture_output=True, text=True).stdout
    return {int(line.split(None, 1)[0]): line.split(None, 1)[1].strip() for line in out.splitlines() if line.strip()}


def wine_like(name):
    return name.endswith('.exe') or name.endswith('.EXE') or 'wine' in name.lower() or 'GameHost' in name


def footprint_mb(pid):
    out = subprocess.run(['footprint', '-p', str(pid)], capture_output=True, text=True).stdout
    match = FOOTPRINT.search(out)
    if not match:
        return None
    return float(match[1]) * {'KB': 1 / 1024, 'MB': 1, 'GB': 1024}[match[2]]


def launch_text(log_path, data, since):
    """The launch's output and the persistent launch logs it wrote in the data folder, where a launch with diagnostics
    writes the game's own output."""
    text = log_path.read_text(errors='replace')
    for path in sorted((data / 'logs/launches').glob('*.log')):
        if path.stat().st_mtime >= since:
            text += path.read_text(errors='replace')
    return text


def run_lane(lane, args):
    engine_name, graphics, arch = LANES[lane]
    out = args.output / lane
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / 'launch.log'
    env = dict(os.environ, BOM_DATA_DIR=str(args.data / 'data'), BOM_METAL_PERFORMANCE_TRACE='1')
    # Xodus starts wine-handoff.py through PATH's python3: this one, as the app's own launches do
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    env.update(item.split('=', 1) for item in args.env)
    # The app's own Play: launcher_service.py sets up the profile (GameInput, WinRT components, pickers...) before
    # launch-experiment.py, and Minecraft reports missing files without it
    command = [sys.executable, '-B', str(ROOT / 'scripts/launcher_service.py'), 'play', '--game-dir', str(args.game_dir),
               '--engine', engine_name, '--graphics-backend', graphics]
    prefix = None
    before = set(pids())
    wall = time.time()
    started = time.monotonic()
    with log_path.open('w') as log:
        launch = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  start_new_session=True)
    first_window = None
    samples = {}
    try:
        while time.monotonic() - started < args.seconds:
            time.sleep(1)
            text = launch_text(log_path, args.data / 'data', wall)
            if first_window is None and ('BOM_METAL_WINDOW' in text or 'BOM_METAL_LAYER' in text):
                first_window = time.monotonic() - started
            for match in MEMORY.finditer(text):
                if (match[1], match[2]) in samples:
                    continue
                samples[(match[1], match[2])] = ({'at': round(time.monotonic() - started, 1), 'reason': match[3],
                                'footprintMB': int(match[4]) / 2**20, 'metalMB': max(int(match[6]), 0) / 2**20,
                                'compressedMB': int(match[8]) / 2**20,
                                'frames': int(match[9]) if match[9] else None,
                                'worstFrameMs': float(match[10]) if match[10] else None})
            if launch.poll() is not None and first_window is None:
                break
        processes = {pid: name for pid, name in pids().items() if pid not in before and wine_like(name)}
        measured = {f'{pid} {name}': footprint_mb(pid) for pid, name in processes.items()}
    finally:
        engine = None
        for line in launch_text(log_path, args.data / 'data', wall).splitlines():
            if line.startswith('Runtime: '):
                engine = Path(line.split('Runtime: ', 1)[1].split(' | ', 1)[0])
                prefix = line.split('Prefix: ', 1)[1].strip() if 'Prefix: ' in line else prefix
        if engine is not None and prefix:
            server = engine.parent / 'wineserver'
            subprocess.run((['arch', '-x86_64'] if arch == 'x86_64' else []) + [str(server), '-k'],
                           env=dict(env, WINEPREFIX=str(prefix)), capture_output=True, timeout=30)
        try:
            os.killpg(launch.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        launch.wait(timeout=30)
    samples = list(samples.values())
    periodic = [s for s in samples if s['reason'] == 'sample' and s['frames'] is not None]
    late = [s for s in periodic if s['at'] >= args.seconds - 60] or periodic
    summary = {
        'lane': lane, 'seconds': args.seconds, 'firstWindowSeconds': first_window,
        'gamePeakFootprintMB': max((s['footprintMB'] for s in samples), default=None),
        'gameFinalFootprintMB': samples[-1]['footprintMB'] if samples else None,
        'metalFinalMB': samples[-1]['metalMB'] if samples else None,
        'compressedFinalMB': samples[-1]['compressedMB'] if samples else None,
        'fpsLastMinute': (sum(s['frames'] for s in late) / (5 * len(late))) if late else None,
        'worstFrameMsLastMinute': max((s['worstFrameMs'] for s in late), default=None),
        'allWineProcessesMB': sum(v for v in measured.values() if v),
        'processes': measured, 'samples': samples,
    }
    (out / 'summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True, help='Data folder and prefixes for these runs only')
    parser.add_argument('--lane', action='append', choices=sorted(LANES), help='Default: every lane')
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--env', action='append', default=[], metavar='KEY=VALUE',
                        help='An environment variable for the launch, such as MULLION_CONFIG=dxgi.maxDeviceMemory=2048')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    args.data = args.data.resolve()
    if args.data == (Path.home() / 'Library/Application Support/BedrockOnMacOS').resolve():
        parser.error('--data must not be the player\'s data folder')
    args.output = (args.output or args.data / 'results' / time.strftime('%Y%m%d-%H%M%S')).resolve()
    rows = []
    for lane in args.lane or LANES:
        summary = run_lane(lane, args)
        rows.append(summary)
        print(json.dumps({k: v for k, v in summary.items() if k not in ('samples', 'processes')}), flush=True)
    fmt = lambda v, f='{:.0f}': '—' if v is None else f.format(v)
    table = ['| Lane | First window (s) | Game peak (MB) | Game final (MB) | Metal (MB) | All Wine (MB) | FPS | Worst frame (ms) |',
             '|---|---|---|---|---|---|---|---|']
    for r in rows:
        table.append(f"| {r['lane']} | {fmt(r['firstWindowSeconds'], '{:.1f}')} | {fmt(r['gamePeakFootprintMB'])} | "
                     f"{fmt(r['gameFinalFootprintMB'])} | {fmt(r['metalFinalMB'])} | {fmt(r['allWineProcessesMB'])} | "
                     f"{fmt(r['fpsLastMinute'])} | {fmt(r['worstFrameMsLastMinute'])} |")
    (args.output / 'summary.md').write_text('\n'.join(table) + '\n')
    print('\n'.join(table))


if __name__ == '__main__':
    main()
