#!/usr/bin/env python3
"""Build the x86-64 helper that loads DLLs into Minecraft (Add-ons → Enhancements → DLL injection), and beside it
the GPTK DLSS quality DLL it loads for GPTK's DLSS (native/gptk_dlss_quality, launcher_gptk_dlss.py), and Minecraft
Dungeons' compatibility DLL (native/dungeons_compat, launcher_dungeons.py), Minecraft Legends' d3d12.dll for GPTK
(native/legends_compat), the d3d12.dll of a DirectX 11 launch (native/directx11_compat, launcher_graphics.py),
D3D11On12 for GPTK and Windows.Web.Http for client DLLs (native/d3d11on12_compat, native/winrt_http_compat,
launcher_dll_injection.py) and the GameInput.dll that forwards to GameInputRedist.dll (native/gameinput_forward,
launch-experiment.py)."""
import argparse
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'native/dll_injector/blockintosh_injector.c'
GPTK_DLSS_SOURCE = ROOT / 'native/gptk_dlss_quality/gptk_dlss_quality.c'
GPTK_DLSS_NAME = 'gptk_dlss_quality.dll'
# Minecraft Dungeons' version.dll stand-in (native/dungeons_compat, launcher_dungeons.py)
DUNGEONS_SOURCE = ROOT / 'native/dungeons_compat/dungeons_version.c'
DUNGEONS_NAME = 'dungeons_version.dll'
# Minecraft Legends' d3d12.dll stand-in on GPTK (native/legends_compat, launcher_dungeons.py)
LEGENDS_SOURCE = ROOT / 'native/legends_compat/legends_d3d12.c'
LEGENDS_NAME = 'legends_d3d12.dll'
# the d3d12.dll that makes no DirectX 12 device, for a DirectX 11 launch (native/directx11_compat, launcher_graphics.py)
DIRECTX11_SOURCE = ROOT / 'native/directx11_compat/directx11_d3d12.c'
DIRECTX11_NAME = 'directx11_d3d12.dll'
# D3D11On12 on D3DMetal, loaded ahead of a player's client DLLs (native/d3d11on12_compat, launcher_dll_injection.py)
D3D11ON12_SOURCE = ROOT / 'native/d3d11on12_compat/d3d11on12.c'
D3D11ON12_NAME = 'd3d11on12.dll'
# the WinRT HTTP classes a client DLL makes before a web request (native/winrt_http_compat). The file's name is how
# C++/WinRT finds it: it must stay Windows.Web.Http.dll
WEB_HTTP_SOURCE = ROOT / 'native/winrt_http_compat/windows_web_http.c'
WEB_HTTP_NAME = 'Windows.Web.Http.dll'
# System32's GameInput.dll, every export forwarded to GameInputRedist.dll (native/gameinput_forward)
GAMEINPUT_SOURCE = ROOT / 'native/gameinput_forward/gameinput_forward.c'
GAMEINPUT_NAME = 'gameinput_forward.dll'
OUTPUT = ROOT / 'artifacts/dll-injector/blockintosh-injector.exe'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default=shutil.which('x86_64-w64-mingw32-gcc'))
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    if not args.compiler:
        raise SystemExit('The x86_64 MinGW compiler is required (brew install mingw-w64).')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-municode', '-static',
                    str(SOURCE), '-o', str(args.output), '-s'], check=True)
    print('Built DLL injector:', args.output)
    hook = args.output.parent / GPTK_DLSS_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-static',
                    str(GPTK_DLSS_SOURCE), '-o', str(hook), '-s'], check=True)
    print('Built GPTK DLSS quality DLL:', hook)
    dungeons = args.output.parent / DUNGEONS_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-shared', '-static',
                    str(DUNGEONS_SOURCE), str(DUNGEONS_SOURCE.with_suffix('.def')), '-o', str(dungeons), '-s'], check=True)
    print('Built Minecraft Dungeons compatibility DLL:', dungeons)
    legends = args.output.parent / LEGENDS_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-shared', '-static',
                    str(LEGENDS_SOURCE), str(LEGENDS_SOURCE.with_suffix('.def')), '-o', str(legends), '-s'], check=True)
    print('Built Minecraft Legends compatibility DLL:', legends)
    directx11 = args.output.parent / DIRECTX11_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-shared', '-static',
                    str(DIRECTX11_SOURCE), str(DIRECTX11_SOURCE.with_suffix('.def')), '-o', str(directx11), '-s'], check=True)
    print('Built the d3d12.dll of a DirectX 11 launch:', directx11)
    d3d11on12 = args.output.parent / D3D11ON12_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-static',
                    str(D3D11ON12_SOURCE), '-o', str(d3d11on12), '-s'], check=True)
    print('Built D3D11On12 for GPTK:', d3d11on12)
    web_http = args.output.parent / WEB_HTTP_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-static', str(WEB_HTTP_SOURCE),
                    str(WEB_HTTP_SOURCE.with_suffix('.def')), '-o', str(web_http), '-lruntimeobject', '-s'], check=True)
    print('Built Windows.Web.Http for client DLLs:', web_http)
    gameinput = args.output.parent / GAMEINPUT_NAME
    subprocess.run([args.compiler, '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-nostdlib', '-e', 'DllMain',
                    str(GAMEINPUT_SOURCE), str(GAMEINPUT_SOURCE.with_suffix('.def')), '-o', str(gameinput),
                    '-lkernel32', '-s'], check=True)
    print('Built the forwarding GameInput.dll:', gameinput)


if __name__ == '__main__':
    main()
