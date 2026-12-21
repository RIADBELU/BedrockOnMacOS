"""Minecraft Dungeons II mods made for an earlier version of the game: their script imports, checked against the game's
script objects (scripts/launcher_iostore.py), with IoStore containers built here."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_iostore as iostore

BLOCK = 0x10000


def script(index):
    return (1 << 62) | index


def package_import(index):
    return (2 << 62) | index


def names(values):
    encoded = [value.encode('latin-1') for value in values]
    return (struct.pack('<II', len(values), sum(map(len, encoded))) + iostore.NAME_HASH_VERSION + b'\0' * 8 * len(values) +
            b''.join(struct.pack('>H', len(value)) for value in encoded) + b''.join(encoded))


def script_objects(indices):
    entries = b''.join(struct.pack('<IIQQQ', 0, 0, index, (3 << 62), (3 << 62)) for index in indices)
    return names(['Object']) + struct.pack('<i', len(indices)) + entries


def package(name, imports, versioned=False):
    """A cooked package header: UE 5.6's (with the Verse cell maps) or NeoRune's (versioning info, no cell maps)."""
    batch = names([name, 'Class', 'Function'])
    words = 13 if versioned else 15
    versioning = struct.pack('<iiiii', 3, 522, 1017, 0, 0) if versioned else b''
    import_map = 4 * words + len(versioning) + len(batch)
    export_map = import_map + 8 * len(imports)
    summary = [1 if versioned else 0, export_map, 0, 0, 0, export_map, import_map, import_map, export_map]
    summary += [export_map] * (words - len(summary))
    return (struct.pack('<' + 'I' * words, *summary) + versioning + batch +
            b''.join(struct.pack('<Q', index) for index in imports) + b'\0' * 16)


def container(utoc, chunks, compressed=False):
    """An IoStore container (.utoc and .ucas): each chunk (type, bytes) starts a block of its own."""
    ids, ranges, blocks, ucas = b'', b'', b'', bytearray()
    for number, (kind, data) in enumerate(chunks):
        offset = len(ucas)
        ids += struct.pack('<QHBB', number + 1, 0, 0, kind)
        ranges += offset.to_bytes(5, 'big') + len(data).to_bytes(5, 'big')
        for start in range(0, max(len(data), 1), BLOCK):
            size = min(BLOCK, len(data) - start)
            blocks += (offset + start).to_bytes(5, 'little') + size.to_bytes(3, 'little') + size.to_bytes(3, 'little') + b'\0'
        ucas += data + b'\0' * (-len(data) % BLOCK)
    header = bytearray(0x90)
    struct.pack_into(iostore.HEADER.format, header, 0, iostore.MAGIC, 8, 0, 0, 0x90, len(chunks), len(blocks) // 12, 12,
                     1 if compressed else 0, 32, BLOCK, 0, 1)
    utoc.parent.mkdir(parents=True, exist_ok=True)
    utoc.write_bytes(bytes(header) + ids + ranges + blocks)
    utoc.with_suffix('.ucas').write_bytes(bytes(ucas))
    return utoc


def game(paks, indices):
    return container(paks / 'global.utoc', [(iostore.CHUNK_SCRIPT_OBJECTS, script_objects(indices))])


class IoStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        iostore._cache.clear()

    def test_imports_the_game_lacks_are_found(self):
        objects = iostore.game_script_objects(game(self.folder / 'Paks', [script(1), script(2), script(3)]).parent)
        self.assertEqual(objects, {script(1), script(2), script(3)})
        mod = container(self.folder / 'Mod/Mod_P.utoc', [
            (iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Mods/Mod/ModActor', [script(1), script(9), package_import(4)], versioned=True)),
            (iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Mods/Mod/Mark', [script(2), script(7), script(8)])),
            (iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Mods/Mod/Fine', [script(3)])),
            (2, b'bulk data'),
        ])
        # another mod's package (package_import) is never a missing script object
        self.assertEqual(iostore.missing_imports(mod, objects), {'/Game/Mods/Mod/ModActor': 1, '/Game/Mods/Mod/Mark': 2})
        fine = container(self.folder / 'Fine/Fine_P.utoc', [(iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Fine', [script(2)]))])
        self.assertEqual(iostore.missing_imports(fine, objects), {})

    def test_what_cannot_be_read_is_not_known(self):
        paks = self.folder / 'Paks'
        self.assertIsNone(iostore.game_script_objects(paks))
        game(paks, [script(1)])
        objects = iostore.game_script_objects(paks)
        mod = [(iostore.CHUNK_EXPORT_BUNDLE_DATA, package('/Game/Mod', [script(5)]))]
        self.assertIsNone(iostore.missing_imports(container(self.folder / 'Packed/Packed.utoc', mod, compressed=True), objects))
        self.assertIsNone(iostore.missing_imports(container(self.folder / 'Mod/Mod.utoc', mod), None))
        broken = self.folder / 'Broken/Broken.utoc'
        broken.parent.mkdir()
        broken.write_bytes(b'not a table of contents')
        self.assertIsNone(iostore.missing_imports(broken, objects))
        (self.folder / 'Mod/Mod.ucas').unlink()
        self.assertIsNone(iostore.missing_imports(self.folder / 'Mod/Mod.utoc', objects))
        iostore._cache.clear()
        container(paks / 'global.utoc', [(iostore.CHUNK_SCRIPT_OBJECTS, script_objects([script(1)]))], compressed=True)
        self.assertIsNone(iostore.game_script_objects(paks))


if __name__ == '__main__':
    unittest.main()
