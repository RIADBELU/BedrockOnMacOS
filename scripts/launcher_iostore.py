"""Read-only checks on Unreal Engine 5 IoStore containers (.utoc/.ucas), for Minecraft Dungeons II's mods.

A cooked Blueprint calls the game's native (C++) and AngelScript functions through script imports: each one is the
hash of an object path such as /Script/InventorySystem.InventoryHelperLibrary:GetTotalEffectValue. The game resolves
them against the script objects it was built with, which its global container (Paks/global.utoc) lists. When a game
update removes a function, a mod compiled before that update still imports it: the import resolves to nothing, and the
first call to it reads a null function. Unreal's Blueprint VM doesn't check (EX_CallMath), so the game crashes.
Minecraft Dungeons II 1.2.2 removed MinimapHelpersLibrary and InventoryHelperLibrary's GetTotalEffectValue and
GetTotalEffectDescription, which NeoRune mods built for 1.2.1 call (Item Stats, Dungeon Metrics), and crashed at its
main menu with them installed (docs/dungeons.md, Mods).

missing_imports compares a mod's script imports with the game's. It answers None, meaning "not known", whenever it
can't read either side: a compressed container, an unexpected layout, a file that isn't there. A mod is only left out
for imports the game is known not to have.

Layouts: FIoStoreTocHeader (container version 8), the global container's script objects (a name batch, then
FScriptObjectEntry records), and FZenPackageSummary, as UE 5.6 cooks them (14 fields, with the Verse cell maps) and
as NeoRune writes them (12 fields, then versioning info). Both begin with the package's name batch, whose hash version
marks where it starts.
"""
import struct

MAGIC = b'-==--==--==--==-'
HEADER = struct.Struct('<16sBBHIIIIIIIII')     # magic .. CompressionBlockSize, DirectoryIndexSize, PartitionCount
CHUNK_EXPORT_BUNDLE_DATA = 1
CHUNK_SCRIPT_OBJECTS = 5
TYPE_SHIFT = 62
SCRIPT_IMPORT = 1
NAME_HASH_VERSION = bytes.fromhex('000064c100000000')   # FNameHash algorithm 0xC1640000, little-endian u64
MAX_CHUNK = 64 * 1024 * 1024

_cache = {}


class Unreadable(Exception):
    pass


class Container:
    """An uncompressed IoStore container: its chunk IDs and where each chunk's bytes are in the .ucas."""

    def __init__(self, utoc):
        self.utoc = utoc
        try:
            data = utoc.read_bytes()
        except OSError as error:
            raise Unreadable(str(error)) from None
        if len(data) < 0x90 or data[:16] != MAGIC:
            raise Unreadable('not an IoStore table of contents')
        (_magic, _version, _r0, _r1, header_size, entries, blocks, block_entry_size, methods, _method_length,
         self.block_size, _directory, _partitions) = HEADER.unpack_from(data, 0)
        if methods:
            raise Unreadable('compressed container')
        if block_entry_size != 12 or not self.block_size or header_size < 0x90:
            raise Unreadable('unexpected table of contents layout')
        seeds, = struct.unpack_from('<I', data, 84)
        without_hash, = struct.unpack_from('<I', data, 96)
        seeds = 0 if seeds == 0xFFFFFFFF else seeds
        without_hash = 0 if without_hash == 0xFFFFFFFF else without_hash
        offset = header_size
        need = offset + entries * 22 + (seeds + without_hash) * 4 + blocks * 12
        if need > len(data):
            raise Unreadable('truncated table of contents')
        self.ids = [data[offset + i * 12: offset + i * 12 + 12] for i in range(entries)]
        offset += entries * 12
        self.ranges = [(int.from_bytes(data[offset + i * 10: offset + i * 10 + 5], 'big'),
                        int.from_bytes(data[offset + i * 10 + 5: offset + i * 10 + 10], 'big')) for i in range(entries)]
        offset += entries * 10 + (seeds + without_hash) * 4
        self.blocks = []
        for i in range(blocks):
            entry = data[offset + i * 12: offset + i * 12 + 12]
            stored, size = int.from_bytes(entry[0:5], 'little'), int.from_bytes(entry[5:8], 'little')
            if size != int.from_bytes(entry[8:11], 'little') or entry[11]:
                raise Unreadable('compressed block')
            self.blocks.append((stored, size))

    def chunks(self, kind):
        """The bytes of each chunk of this type."""
        ucas = self.utoc.with_suffix('.ucas')
        try:
            handle = ucas.open('rb')
        except OSError as error:
            raise Unreadable(str(error)) from None
        with handle:
            for chunk, (offset, length) in zip(self.ids, self.ranges):
                if chunk[11] & 0x3F != kind:
                    continue
                if length > MAX_CHUNK:
                    raise Unreadable('chunk too large')
                output = bytearray()
                first, last = offset // self.block_size, (offset + max(length, 1) - 1) // self.block_size
                if last >= len(self.blocks):
                    raise Unreadable('chunk outside the container')
                for index in range(first, last + 1):
                    stored, size = self.blocks[index]
                    handle.seek(stored)
                    output += handle.read(size)
                start = offset - first * self.block_size
                yield bytes(output[start: start + length])


def _names(data, offset):
    """An FName batch (SaveNameBatch): its strings, and the offset after it."""
    count, = struct.unpack_from('<I', data, offset)
    offset += 4
    if not count:
        return [], offset
    offset += 4 + 8 + 8 * count                      # string bytes, hash version, hashes
    headers = struct.unpack_from('>' + 'H' * count, data, offset)
    offset += 2 * count
    names = []
    for header in headers:
        length = header & 0x7FFF
        if header & 0x8000:
            offset += offset % 2
            names.append(data[offset: offset + 2 * length].decode('utf-16-le', 'replace'))
            offset += 2 * length
        else:
            names.append(data[offset: offset + length].decode('latin-1'))
            offset += length
    if offset > len(data):
        raise Unreadable('truncated name batch')
    return names, offset


def game_script_objects(paks):
    """The global indices of the game's script objects (Paks/global.utoc), or None when they can't be read."""
    utoc = paks / 'global.utoc'
    try:
        stamp = (str(utoc.resolve()), utoc.stat().st_size, utoc.stat().st_mtime_ns,
                 utoc.with_suffix('.ucas').stat().st_mtime_ns)
    except OSError:
        return None
    if stamp in _cache:
        return _cache[stamp]
    found = None
    try:
        for data in Container(utoc).chunks(CHUNK_SCRIPT_OBJECTS):
            _names_found, offset = _names(data, 0)
            count, = struct.unpack_from('<i', data, offset)
            offset += 4
            if count <= 0 or offset + count * 32 > len(data):
                raise Unreadable('unexpected script objects layout')
            # FScriptObjectEntry: FMappedName (8), GlobalIndex, OuterIndex, CDOClassIndex
            found = frozenset(struct.unpack_from('<Q', data, offset + i * 32 + 8)[0] for i in range(count))
            break
    except (Unreadable, struct.error, UnicodeDecodeError):
        found = None
    _cache[stamp] = found
    return found


def package_imports(data):
    """A cooked package's (FZenPackageSummary) name and import map."""
    _has_versioning, _header_size, name_index, _name_number, _flags, _cooked_size, _hashes, imports, exports = \
        struct.unpack_from('<IIIIIIiii', data, 0)
    marker = data.find(NAME_HASH_VERSION, 48, 4096)
    if marker < 0 or not 0 < imports <= exports <= len(data) or (exports - imports) % 8:
        raise Unreadable('unexpected package layout')
    names, _offset = _names(data, marker - 8)
    return (names[name_index] if name_index < len(names) else '?',
            [struct.unpack_from('<Q', data, imports + i * 8)[0] for i in range((exports - imports) // 8)])


def missing_imports(utoc, script_objects):
    """{package: number of script imports the game doesn't have} for one mod container, or None when it can't be
    read (or the game's script objects weren't)."""
    if script_objects is None:
        return None
    output = {}
    try:
        for data in Container(utoc).chunks(CHUNK_EXPORT_BUNDLE_DATA):
            name, imports = package_imports(data)
            missing = sum(1 for index in imports if index >> TYPE_SHIFT == SCRIPT_IMPORT and index not in script_objects)
            if missing:
                output[name] = missing
    except (Unreadable, struct.error, UnicodeDecodeError, IndexError):
        return None
    return output
