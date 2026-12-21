#!/usr/bin/env python3
"""Build the launcher-owned native Metal pacing helper without changing Wine."""
import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build(output):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['xcrun', 'clang', '-arch', 'x86_64', '-arch', 'arm64', '-dynamiclib', '-fobjc-arc',
                    '-mmacosx-version-min=14.0', '-Wall', '-Wextra', '-Werror',
                    '-framework', 'Foundation', '-framework', 'QuartzCore', '-framework', 'AppKit',
                    '-framework', 'Metal', '-framework', 'MetalFX', '-framework', 'GameController', '-framework', 'IOKit', '-lc++',
                    '-Wl,-headerpad_max_install_names',
                    ROOT / 'native/metal_frame_pacing.m', ROOT / 'native/clipboard_shortcuts.m',
                    ROOT / 'native/metal_hang_trace.m', ROOT / 'native/metal_fx_trace.mm',
                    ROOT / 'native/metal_fx_private_output.mm', ROOT / 'native/metal_spatial_upscale.m', ROOT / 'native/metal_shadow_heaps.m', ROOT / 'native/game_overlay.m', '-o', output], check=True)
    subprocess.run(['codesign', '--force', '--sign', '-', output], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/libBlockintoshMetal.dylib')
    build(parser.parse_args().output)
