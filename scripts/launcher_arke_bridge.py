"""Pinned Arke import redirect on the verified RAM launch copy."""
import hashlib
import json
from pathlib import Path
import struct

from launcher_paths import ROOT

HOOK = '?hook@memory@ll@@YAHPEAX0PEAPEAXW4HookPriority@12@_N@Z'
HOOK_EX = '?hookEx@memory@ll@@YAHPEAX0PEAPEAXW4HookPriority@12@W4RegisterSaveOptions@12@_N@Z'
UNHOOK = '?unhook@memory@ll@@YA_NPEAX0_N@Z'
PROXY = 'bomarkehk.dll'
ARKE_010_SHA256 = '8b6df43d9cdccfecabb59d77501a77cff4967e461be19568470f2a8d16986f8c'


def imports(data):
    """Return (DLL name, name file offset, symbol names) from an AMD64 PE."""
    try:
        if data[:2] != b'MZ':
            raise ValueError('missing DOS header')
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        if data[pe:pe + 4] != b'PE\0\0':
            raise ValueError('missing PE header')
        machine, count = struct.unpack_from('<HH', data, pe + 4)
        optional_size = struct.unpack_from('<H', data, pe + 20)[0]
        opt = pe + 24
        if machine != 0x8664 or struct.unpack_from('<H', data, opt)[0] != 0x20b or optional_size < 128:
            raise ValueError('expected AMD64 PE32+')
        sections = [struct.unpack_from('<IIII', data, opt + optional_size + i * 40 + 8)
                    for i in range(count)]

        def offset(rva, size=1):
            for virtual_size, address, raw_size, raw in sections:
                if address <= rva and rva + size <= address + raw_size:
                    result = raw + rva - address
                    if result + size <= len(data):
                        return result
            raise ValueError('unmapped PE RVA')

        def string(position):
            end = data.index(b'\0', position, min(position + 4096, len(data)))
            return data[position:end].decode('ascii')

        rva, size = struct.unpack_from('<II', data, opt + 120)
        table = offset(rva, size)
        result = []
        for descriptor in range(table, table + size - 19, 20):
            lookup, stamp, forward, name_rva, iat = struct.unpack_from('<IIIII', data, descriptor)
            if not any((lookup, stamp, forward, name_rva, iat)):
                return result
            names = []
            for index in range(4096):
                thunk = struct.unpack_from('<Q', data, offset((lookup or iat) + index * 8, 8))[0]
                if not thunk:
                    break
                if thunk >> 63:
                    names.append('#' + str(thunk & 0xffff))
                else:
                    names.append(string(offset(thunk) + 2))
            else:
                raise ValueError('unterminated import lookup')
            at = offset(name_rva)
            result.append((string(at), at, names))
        raise ValueError('unterminated import directory')
    except (IndexError, struct.error, UnicodeError, ValueError) as error:
        raise RuntimeError('Unsupported Arke PE import table: ' + str(error)) from error


def redirected(data):
    entries = [(name, at, symbols) for name, at, symbols in imports(data)
               if name.casefold() == 'levilamina.dll']
    if len(entries) != 1 or not {HOOK, HOOK_EX, UNHOOK}.issubset(entries[0][2]):
        raise RuntimeError('Arke does not have the expected LeviLamina hook imports.')
    name, at, _ = entries[0]
    patched = bytearray(data)
    patched[at:at + len(name) + 1] = PROXY.encode().ljust(len(name) + 1, b'\0')
    return bytes(patched)


def prepare(stage, backend, env):
    """Activated only when the app includes the verified bridge payload record."""
    marker = ROOT / 'arke-bridge-debug.json'
    if backend not in ('fex-vkd3d', 'fex-mullion', 'fex-d3dmetal') or not marker.is_file():
        return False
    record = json.loads(marker.read_text())
    if record.get('enabled') is not True or env.get('BOM_ARKE_EC_BRIDGE') == '0':
        return False
    stage = Path(stage)
    source = stage / 'mods/arke/arke.dll'
    if not source.is_file():
        print('Arke bridge: no Arke installed in this FEX profile.', flush=True)
        return False
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != ARKE_010_SHA256:
        raise RuntimeError('The FEX bridge supports Arke 0.1.0. Use Rosetta or install the supported Arke version.')
    proxy = ROOT / 'artifacts/arke-bridge' / PROXY
    if hashlib.sha256(proxy.read_bytes()).hexdigest() != record['proxySHA256']:
        raise RuntimeError('Arke bridge payload changed. Rebuild the debug app.')
    destination = stage / PROXY
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('The game already supplies an Arke bridge DLL.')
    patched = redirected(data)
    # Do not follow the Arke payload symlink or a linked mod directory.
    from launcher_enhancements import overlay_file
    temporary = stage / '.arke-bridge-staged.dll'
    if temporary.exists() or temporary.is_symlink():
        raise RuntimeError('Arke bridge scratch name already exists.')
    temporary.write_bytes(patched)
    try:
        overlay_file(stage, 'mods/arke/arke.dll', temporary)
    finally:
        temporary.unlink()
    destination.write_bytes(proxy.read_bytes())
    # Windows APIs need a DOS path. The sidecar sits alongside the existing
    # persistent launch log and survives disposal of the RAM stage.
    if env.get('BOM_LAUNCH_LOG'):
        log = str(Path(env['BOM_LAUNCH_LOG']).with_suffix('.arke-bridge.log').resolve())
        env['BOM_ARKE_BRIDGE_LOG'] = 'Z:' + log.replace('/', '\\')
        print('Arke bridge log: ' + log, flush=True)
    env['BOM_ARKE_EC_BRIDGE'] = '1'
    print('Arke ARM64EC client bridge enabled. Renderer binaries unchanged.', flush=True)
    return True
