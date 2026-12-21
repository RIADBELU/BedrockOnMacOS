#!/usr/bin/env python3
"""Interactively test the WinRT → macOS picker in an empty Wine prefix.

Choose the printed fixture with Cmd-Shift-G, or press Cancel with --cancel.
This never launches Minecraft or reads accounts/player profiles.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from launcher_file_picker import native_file_picker
from launcher_paths import ENGINE as ENGINE_ID, engine_root
from prefix_setup import configure_registry

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--app', type=Path)
parser.add_argument('--dll', type=Path, help='Override picker DLL for regression comparisons')
parser.add_argument('--wine', type=Path, help='Use a specific installed Wine executable')
parser.add_argument('--save', action='store_true', help='Test the world export/save picker ABI')
parser.add_argument('--app-sdk', action='store_true', help='With --save: the Windows App SDK save picker current builds use, not the UWP one')
parser.add_argument('--existing', action='store_true', help='Verify saving over an existing fixture preserves it until the caller writes')
parser.add_argument('--quit', action='store_true', help='Verify queued WM_QUIT aborts the picker and remains queued')
parser.add_argument('--cancel', action='store_true')
parser.add_argument('--sequence', action='store_true', help='Script cancel/select/cancel/select in one process')
parser.add_argument('--multi', action='store_true', help='Exercise the multi-file picker and empty-vector cancellation')
parser.add_argument('--sta', action='store_true', help='Exercise single-threaded caller apartment')
parser.add_argument('--transport-only', action='store_true', help='Exercise the real Wine API/RPC with a scripted host response; no dialog')
args = parser.parse_args()
backend = args.app.resolve() / 'Contents/Resources/backend' if args.app else ROOT
wine = args.wine or (backend / 'runtime/wine/bin/wine' if args.app else engine_root(ENGINE_ID) / 'bin/wine')
helper = backend / 'artifacts/BlockintoshFilePicker.app/Contents/MacOS/BlockintoshFilePicker'
dll = args.dll or backend / 'artifacts/winrt-build/blockintosh.pickers.dll'
probe = ROOT / 'artifacts/winrt-build' / (('app_save_picker_probe.exe' if args.app_sdk else 'save_picker_probe.exe')
                                         if args.save else 'skin_picker_probe.exe')
if args.quit and (args.save or args.cancel or args.sequence or not args.transport_only):
    parser.error('--quit requires --transport-only and a single open picker')
if args.sequence and (args.save or args.cancel or not args.transport_only):
    parser.error('--sequence requires --transport-only and the open picker')
if (args.sta or args.multi) and args.save:
    parser.error('--sta and --multi are currently supported by the open probe')
if args.app_sdk and not args.save:
    parser.error('--app-sdk requires --save')
if args.existing and not args.save:
    parser.error('--existing requires --save')

with tempfile.TemporaryDirectory(prefix='blockintosh-skin-test-', dir='/private/tmp') as temporary:
    folder = Path(temporary)
    prefix = folder / 'prefix'
    skin = folder / 'My skin 日本語.png'
    def chunk(name, data):
        return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))
    skin.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 64, 64, 8, 6, 0, 0, 0)) +
                     chunk(b'IDAT', zlib.compress((b'\0' + b'\x37\xbc\x83\xff' * 64) * 64)) + chunk(b'IEND', b''))
    selected = folder / 'My world 日本語.mcworld' if args.save else skin
    if args.existing:
        selected.write_bytes(b'original')
    if args.transport_only:
        helper = folder / 'scripted-picker'
        header = '#!' + sys.executable + '\nimport json,sys\np=json.load(sys.stdin)\n'
        if args.sequence:
            counter = folder / 'request-count'
            body = ('from pathlib import Path\nimport time\ntime.sleep(0.1)\n'
                    'c=Path(' + repr(str(counter)) + ')\n'
                    'i=int(c.read_text()) if c.exists() else 0\nc.write_text(str(i+1))\n'
                    'print(json.dumps([] if i % 2 == 0 else [' + repr(str(selected)) + ']))\n')
        else:
            body = ('assert p["mode"] == "save" and p["suggestedName"] == "My world 日本語" '
                    'and p["defaultExtension"] == "mcworld" and p["extensions"] == ["mcworld"] '
                    'and p["prompt"] == "Export"\n' if args.save else '')
            body += 'print(' + repr(json.dumps([] if args.cancel else [str(selected)])) + ')\n'
        helper.write_text(header + body)
        helper.chmod(0o700)
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG='-all', WINEDLLOVERRIDES='winemenubuilder.exe=d;blockintosh.pickers=n,b')
    try:
        registry = {
            r'Software\Microsoft\WindowsRuntime\ActivatableClassId' + '\\' + (('Microsoft.' if args.app_sdk else '') + 'Windows.Storage.Pickers.FileSavePicker' if args.save else 'Microsoft.Windows.Storage.Pickers.FileOpenPicker'): {
                'DllPath': r'C:\windows\system32\blockintosh.pickers.dll', 'ThreadingModel': 'Both'}}
        registry[r'Software\Microsoft\WindowsRuntime\ActivatableClassId\Windows.Storage.StorageFile'] = {
            'DllPath': r'C:\windows\system32\blockintosh.pickers.dll', 'ThreadingModel': 'Both'}
        configure_registry(wine, prefix, env, registry)
        shutil.copy2(dll, prefix / 'drive_c/windows/system32/blockintosh.pickers.dll')
        print('Choose Cancel' if args.cancel else ('Save world to: ' if args.save else 'Choose host PNG: ') + str(selected), flush=True)
        expected = '--cancel' if args.cancel else 'Z:' + str(selected).replace('/', '\\')
        expected_results = ['--quit'] if args.quit else (['--cancel', expected, '--cancel', expected] if args.sequence else [expected])
        command = [str(wine), str(probe)] + (['--sta'] if args.sta else []) + (['--multi'] if args.multi else []) + expected_results
        with native_file_picker(env, helper) as picker_env:
            subprocess.run(command, env=picker_env, check=True, timeout=240)
        if args.sequence and counter.read_text() != '4':
            raise RuntimeError('The picker did not issue all four requests')
        if args.save and not args.cancel:
            if selected.read_bytes() != b'exported':
                raise RuntimeError('Wine did not write to the selected host file')
            print('HOST_EXPORT_VERIFIED', flush=True)
    finally:
        if wine.is_file():
            subprocess.run([str(wine.parent / 'wineserver'), '-k'], env=env, check=False, capture_output=True)
