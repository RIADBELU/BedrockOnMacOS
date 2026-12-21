"""iOS edition (Blockintosh Native): get the player's own copy of Minecraft for iOS with ipsw.

Blockintosh does not ship ipsw, an IPA or any Apple Account credential. The player installs ipsw from blacktop/tap (the
only build with its FairPlay engine) and signs in to their own Apple Account in Terminal, once. ipsw keeps that sign-in
in its own Keychain item; Blockintosh never sees, passes or logs a password, token or code, and runs ipsw with no
terminal so it can never be left waiting at a prompt.

Minecraft is a paid app. ipsw's default (FairPlay) downloader is documented as free apps only, but in ipsw 3.1.758 it
downloads a paid app the account already owns: Minecraft 1.26.62 was downloaded and decrypted this way on 2026-12-01.
Neither of ipsw's downloaders buys a paid app (internal/download/appstore.go refuses). The download is then decrypted
with `ipsw macho decrypt-ipa`, using the authorization the player exports once with `ipsw macho export-auth`.

The result is checked before it is kept: a well-formed archive with no unsafe paths, Minecraft's bundle identifier, and
64-bit ARM iOS binaries (the executable and every framework and library) with encryption off. It is published
atomically to DATA/ios/ipas/<version>/. See docs/ios-backend-phase1.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

from launcher_paths import DATA

BUNDLE_ID = 'com.mojang.minecraftpe'
STATE = DATA / 'ios'
IPAS = STATE / 'ipas'
STAGING = STATE / 'staging'
RECEIPT = 'receipt.json'
IPA_NAME = 'Minecraft.ipa'
# 3.1.744 added offline decryption; 3.1.752 is the first release whose download and decrypt commands match this module.
MINIMUM_IPSW = (3, 1, 752)
IPSW_TAP = 'blacktop/tap'
AUTHORIZATION = Path.home() / '.config/ipsw/fairplay/authorization.fpauth'
DEFAULT_STORE_FRONT = 'US'
STORE_FRONT = re.compile(r'[A-Z]{2}')
# Zip bombs and oversized archives: Minecraft for iOS is about 2 GB unpacked.
MAXIMUM_UNPACKED = 16 * 1024 ** 3
MAXIMUM_ENTRIES = 200_000

# Mach-O
FAT_MAGIC, FAT_MAGIC_64 = 0xCAFEBABE, 0xCAFEBABF
MH_MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
CPU_SUBTYPE_MASK = 0x00FFFFFF
CPU_SUBTYPE_ARM64E = 2
LC_ENCRYPTION_INFO_64 = 0x2C
LC_BUILD_VERSION = 0x32
LC_VERSION_MIN_IPHONEOS = 0x25
PLATFORM_IOS = 2
MACH_O_MAGICS = {struct.pack('<I', MH_MAGIC_64), struct.pack('>I', FAT_MAGIC), struct.pack('>I', FAT_MAGIC_64)}

# Apple Account identifiers and named secrets are removed from ipsw's output before it is shown or logged. ipsw already
# keeps HTTP bodies out of its logs (internal/download/log_redaction.go); this is a second line.
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
SECRET_FIELD = re.compile(r'(?i)\b(password|passwd|token|x-token|dsid|dsPersonId|passwordToken|kbsync|cookie|'
                          r'authorization|username)\b(["\']?\s*[:=]\s*)("[^"]*"|\'[^\']*\'|\S+)')


class AcquireError(Exception):
    """A problem the player can act on; the message says what to do."""


def redact(line):
    line = EMAIL.sub('<apple-account>', line)
    return SECRET_FIELD.sub(lambda match: match.group(1) + match.group(2) + '<redacted>', line)


# ipsw


def ipsw_candidates():
    if os.environ.get('BOM_IPSW'):
        yield Path(os.environ['BOM_IPSW'])
    yield Path('/opt/homebrew/bin/ipsw')
    yield Path('/usr/local/bin/ipsw')
    found = shutil.which('ipsw')
    if found:
        yield Path(found)


def find_ipsw():
    for candidate in ipsw_candidates():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def ipsw_version(ipsw):
    try:
        output = subprocess.run([str(ipsw), 'version'], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r'Version:\s*v?(\d+)\.(\d+)\.(\d+)', output) or re.search(r'\bv?(\d+)\.(\d+)\.(\d+)\b', output)
    return tuple(int(part) for part in match.groups()) if match else None


def ipsw_tap(ipsw):
    """The Homebrew tap ipsw was installed from, or None when that can't be told (not from Homebrew)."""
    try:
        real = Path(ipsw).resolve()
    except OSError:
        return None
    for parent in real.parents:
        receipt = parent / 'INSTALL_RECEIPT.json'
        if receipt.is_file():
            try:
                return (json.loads(receipt.read_text()).get('source') or {}).get('tap')
            except (OSError, ValueError):
                return None
        if parent.name == 'Cellar':
            break
    return None


def status():
    """What is in place, and the Terminal steps still needed. Never runs anything that signs in."""
    ipsw = find_ipsw()
    version = ipsw_version(ipsw) if ipsw else None
    tap = ipsw_tap(ipsw) if ipsw else None
    steps = []
    if not ipsw:
        steps.append({'id': 'install', 'title': 'Install ipsw from blacktop/tap',
                      'commands': ['brew trust --formula blacktop/tap/ipsw', 'brew install blacktop/tap/ipsw']})
    elif version is None or version < MINIMUM_IPSW:
        steps.append({'id': 'update', 'title': 'Update ipsw to %s or later' % '.'.join(map(str, MINIMUM_IPSW)),
                      'commands': ['brew upgrade blacktop/tap/ipsw']})
    elif tap not in (None, IPSW_TAP):
        # homebrew-core's ipsw is built from source without the FairPlay engine, so it can't decrypt.
        steps.append({'id': 'tap', 'title': "Replace Homebrew's ipsw with blacktop/tap's, which can decrypt",
                      'commands': ['brew uninstall ipsw', 'brew trust --formula blacktop/tap/ipsw',
                                   'brew install blacktop/tap/ipsw']})
    if not AUTHORIZATION.is_file():
        steps.append({'id': 'authorize',
                      'title': "Export this Mac's App Store authorization (the Mac must be signed in to the App Store "
                               'with the Apple Account that owns Minecraft)',
                      'commands': ['ipsw macho export-auth']})
    steps.append({'id': 'signin', 'optional': True,
                  'title': 'Sign in to your Apple Account for downloads, if you have not yet',
                  'commands': [' '.join(download_command(Path('ipsw'), Path('~/Downloads'), DEFAULT_STORE_FRONT))]})
    return {'ipsw': str(ipsw) if ipsw else None, 'ipswVersion': '.'.join(map(str, version)) if version else None,
            'ipswTap': tap, 'authorization': AUTHORIZATION.is_file(),
            'ready': bool(ipsw) and version is not None and version >= MINIMUM_IPSW and tap in (None, IPSW_TAP)
            and AUTHORIZATION.is_file(),
            'steps': steps, 'installed': installed()}


def download_command(ipsw, output, store_front):
    # The App Store country of the player's account. In ipsw 3.1.758 the default downloader runs either way.
    return [str(ipsw), 'download', 'ipa', '--store-front', store_front, '--output', str(output), BUNDLE_ID]


PROGRESS = re.compile(r'(\d+(?:\.\d+)?)\s*([KMG]i?B)\s*/\s*(\d+(?:\.\d+)?)\s*([KMG]i?B)')
UNITS = {'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3}


def progress_of(line):
    """(done, total) bytes from a progress line such as '42% 367.1 MiB / 874.1 MiB [...]', or None."""
    match = PROGRESS.search(line)
    if not match:
        return None
    done, total = (float(match.group(index)) * UNITS[match.group(index + 1)[0]] for index in (1, 3))
    return (int(done), int(total)) if total > 0 else None


def run_ipsw(command, *, what, on_progress=None):
    """Run ipsw with no terminal, forwarding its output redacted; returns the redacted lines. Progress bars redraw
    with carriage returns: they go to on_progress(done, total) instead of the output."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(('IPSW_', 'BOM_'))}
    env['NO_COLOR'] = '1'
    lines = []
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 env=env, start_new_session=True)
    except OSError as error:
        raise AcquireError('Could not run ipsw: %s' % error)
    pending = b''
    last_reported = -1

    def handle(raw):
        nonlocal last_reported
        line = redact(raw.decode('utf-8', errors='replace').strip())
        if not line:
            return
        progress = progress_of(line)
        if progress:
            percent = progress[0] * 100 // progress[1]
            if on_progress and percent != last_reported:
                last_reported = percent
                on_progress(*progress)
            return
        lines.append(line)
        print(line, flush=True)

    with child:
        while True:
            chunk = child.stdout.read1(65536) if hasattr(child.stdout, 'read1') else child.stdout.read(65536)
            if not chunk:
                break
            pending += chunk
            parts = re.split(rb'[\r\n]', pending)
            pending = parts.pop()
            for part in parts:
                handle(part)
        handle(pending)
    if child.returncode:
        raise AcquireError(explain_failure(what, lines))
    return lines


def explain_failure(what, lines):
    text = '\n'.join(lines).lower()
    if what == 'download':
        if any(word in text for word in ('type your username', 'type your password', 'credentials vault',
                                         'two-factor', '2fa', 'verification code', 'eof', 'not a terminal')):
            return ('ipsw needs you to sign in to your Apple Account. Run this in Terminal, then try again:\n  '
                    + ' '.join(download_command(Path('ipsw'), Path('~/Downloads'), DEFAULT_STORE_FRONT)))
        if 'paid apps cannot be purchased' in text or 'license' in text and 'not found' in text:
            return ('The Apple Account signed in to ipsw does not own Minecraft. Blockintosh only downloads a copy '
                    'the signed-in account bought. If Minecraft is shared with you through Family Sharing, the family '
                    "member who bought it can sign in to ipsw and to this Mac's App Store for the download, and "
                    'sign out afterwards: the copy stays in your library.')
        return 'ipsw could not download Minecraft. The output above says why.'
    if 'platform or input format is not supported' in text:
        return ("This ipsw can't decrypt apps. Install the build from blacktop/tap:\n  "
                'brew trust --formula blacktop/tap/ipsw && brew install blacktop/tap/ipsw')
    if 'authorization' in text or 'license record' in text:
        return ("The App Store authorization doesn't unlock this copy of Minecraft. Sign in to the App Store on this "
                "Mac with the Apple Account that bought Minecraft (yours, or the family member's who shares it "
                'with you), run `ipsw macho export-auth` in Terminal, and try again.')
    return 'ipsw could not decrypt Minecraft. The output above says why.'


# Checking an IPA


def safe_members(archive):
    """Every member of an IPA, refusing anything that could land outside the folder it's unpacked into."""
    infos = archive.infolist()
    if len(infos) > MAXIMUM_ENTRIES:
        raise AcquireError('The IPA has too many files to be Minecraft.')
    seen, total = set(), 0
    for info in infos:
        name = info.filename
        if '\\' in name or '\0' in name or name.startswith('/') or re.match(r'[A-Za-z]:', name):
            raise AcquireError('The IPA has an unsafe file name: %r' % name)
        # Split the raw name: PurePosixPath would quietly drop '.' and empty components.
        if any(part in ('..', '.', '') for part in name.rstrip('/').split('/')):
            raise AcquireError('The IPA has an unsafe file name: %r' % name)
        folded = name.rstrip('/').casefold()
        if folded in seen:
            raise AcquireError('The IPA names a file twice: %r' % name)
        seen.add(folded)
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            target = archive.read(info).decode('utf-8', errors='replace')
            resolved = PurePosixPath(name).parent.joinpath(target).parts
            depth = 0
            for part in resolved:
                depth += -1 if part == '..' else 0 if part == '.' else 1
                if depth < 0 or target.startswith('/'):
                    raise AcquireError('The IPA has a link that points outside it: %r' % name)
        total += info.file_size
        if total > MAXIMUM_UNPACKED:
            raise AcquireError('The IPA unpacks to more than %d GB.' % (MAXIMUM_UNPACKED // 1024 ** 3))
    return infos


def app_bundle(infos):
    bundles = {PurePosixPath(info.filename).parts[1] for info in infos
               if PurePosixPath(info.filename).parts[:1] == ('Payload',) and len(PurePosixPath(info.filename).parts) > 2}
    bundles = {bundle for bundle in bundles if bundle.endswith('.app')}
    if len(bundles) != 1:
        raise AcquireError('The IPA must hold exactly one app; it holds %d.' % len(bundles))
    return 'Payload/' + bundles.pop()


def read_header(stream, size):
    data = stream.read(size)
    if len(data) < size:
        raise AcquireError("Minecraft's executable is truncated.")
    return data


def arm64_slice_offset(stream):
    """Offset of the arm64 Mach-O in the executable (0 for a thin file); the stream is left just past what was read."""
    head = read_header(stream, 8)
    magic = struct.unpack('>I', head[:4])[0]
    if magic not in (FAT_MAGIC, FAT_MAGIC_64):
        return 0, head
    count = struct.unpack('>I', head[4:8])[0]
    if count > 32:
        raise AcquireError("Minecraft's executable has a malformed architecture table.")
    entry = 32 if magic == FAT_MAGIC_64 else 20
    table = read_header(stream, entry * count)
    consumed = 8 + len(table)
    for index in range(count):
        record = table[index * entry:(index + 1) * entry]
        if magic == FAT_MAGIC_64:
            cputype, subtype, offset = struct.unpack('>iiQ', record[:16])
        else:
            cputype, subtype, offset = struct.unpack('>iiI', record[:12])
        if cputype & 0xFFFFFFFF == CPU_TYPE_ARM64:
            if subtype & CPU_SUBTYPE_MASK == CPU_SUBTYPE_ARM64E:
                continue
            if offset < consumed:
                raise AcquireError("Minecraft's executable has a malformed architecture table.")
            skip = offset - consumed
            while skip:
                chunk = stream.read(min(skip, 1 << 20))
                if not chunk:
                    raise AcquireError("Minecraft's executable is truncated.")
                skip -= len(chunk)
            return offset, b''
    raise AcquireError("Minecraft's executable has no 64-bit ARM (arm64) code.")


def inspect_executable(stream):
    """The executable's architecture, encryption and platform, from its load commands only."""
    _, already = arm64_slice_offset(stream)
    header = already + read_header(stream, 32 - len(already))
    magic, cputype, subtype, filetype, ncmds, sizeofcmds = struct.unpack('<IiiIII', header[:24])
    if magic != MH_MAGIC_64:
        raise AcquireError("Minecraft's executable isn't a 64-bit Mach-O file.")
    if cputype & 0xFFFFFFFF != CPU_TYPE_ARM64:
        raise AcquireError("Minecraft's executable isn't built for 64-bit ARM.")
    if subtype & CPU_SUBTYPE_MASK == CPU_SUBTYPE_ARM64E:
        raise AcquireError("Minecraft's executable is arm64e, which can't be prepared.")
    if ncmds > 4096 or sizeofcmds > 16 * 1024 * 1024:
        raise AcquireError("Minecraft's executable has malformed load commands.")
    commands = read_header(stream, sizeofcmds)
    result = {'architecture': 'arm64', 'encrypted': None, 'platform': None, 'minimumOS': None}
    offset = 0
    for _ in range(ncmds):
        if offset + 8 > len(commands):
            raise AcquireError("Minecraft's executable has malformed load commands.")
        command, size = struct.unpack('<II', commands[offset:offset + 8])
        if size < 8 or offset + size > len(commands):
            raise AcquireError("Minecraft's executable has malformed load commands.")
        body = commands[offset:offset + size]
        if command == LC_ENCRYPTION_INFO_64 and size >= 20:
            cryptid = struct.unpack('<I', body[16:20])[0]
            result['encrypted'] = bool(result['encrypted']) or cryptid != 0
        elif command == LC_BUILD_VERSION and size >= 16:
            platform, minos = struct.unpack('<II', body[8:16])
            result['platform'] = platform
            result['minimumOS'] = '%d.%d' % (minos >> 16, (minos >> 8) & 0xFF)
        elif command == LC_VERSION_MIN_IPHONEOS and size >= 16:
            minos = struct.unpack('<I', body[8:12])[0]
            result['platform'] = PLATFORM_IOS
            result['minimumOS'] = '%d.%d' % (minos >> 16, (minos >> 8) & 0xFF)
        offset += size
    result['encrypted'] = bool(result['encrypted'])
    return result


def inspect_ipa(path):
    """Check an IPA is a safe, unencrypted Minecraft for iOS, and describe it. Raises AcquireError otherwise."""
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as error:
        raise AcquireError("This isn't a readable IPA: %s" % error)
    with archive:
        infos = safe_members(archive)
        bundle = app_bundle(infos)
        try:
            info = plistlib.loads(archive.read(bundle + '/Info.plist'))
        except (KeyError, plistlib.InvalidFileException, ValueError):
            raise AcquireError("The app's Info.plist is missing or unreadable.")
        if info.get('CFBundleIdentifier') != BUNDLE_ID:
            raise AcquireError("This IPA isn't Minecraft (its bundle identifier is %r)."
                               % info.get('CFBundleIdentifier'))
        executable = info.get('CFBundleExecutable')
        if not isinstance(executable, str) or '/' in executable or executable in ('', '.', '..'):
            raise AcquireError("The app's executable name is invalid.")
        try:
            with archive.open(bundle + '/' + executable) as stream:
                machine = inspect_executable(stream)
        except KeyError:
            raise AcquireError("Minecraft's executable is missing from the IPA.")
        if machine['platform'] not in (None, PLATFORM_IOS):
            raise AcquireError("Minecraft's executable isn't built for iOS (platform %s)." % machine['platform'])
        # Every framework and library must be decrypted too, or the game fails when it loads them.
        encrypted = [executable] if machine['encrypted'] else []
        binaries = 1
        for entry in infos:
            name = entry.filename
            if (not name.startswith(bundle + '/') or name == bundle + '/' + executable or entry.is_dir()
                    or stat.S_ISLNK(entry.external_attr >> 16) or entry.file_size < 4096):
                continue
            with archive.open(entry) as stream:
                if stream.read(4) not in MACH_O_MAGICS:
                    continue
            with archive.open(entry) as stream:
                try:
                    library = inspect_executable(stream)
                except AcquireError:
                    # A non-arm64 or unusual Mach-O (a resource, a 32-bit leftover) is prepared or refused later.
                    continue
            binaries += 1
            if library['encrypted']:
                encrypted.append(name[len(bundle) + 1:])
        version = str(info.get('CFBundleShortVersionString') or '')
        if not re.fullmatch(r'\d+(\.\d+){1,3}', version):
            raise AcquireError("Minecraft's version %r isn't valid." % version)
        return {'bundle': bundle, 'bundleID': BUNDLE_ID, 'version': version,
                'build': str(info.get('CFBundleVersion') or ''), 'executable': executable,
                'minimumOS': machine['minimumOS'] or str(info.get('MinimumOSVersion') or ''),
                'architecture': machine['architecture'], 'encrypted': bool(encrypted),
                'binaries': binaries, 'encryptedBinaries': encrypted,
                'licensed': any(PurePosixPath(i.filename).parts[2:3] == ('SC_Info',) for i in infos
                                if i.filename.startswith(bundle + '/'))}


def require_decrypted(path):
    details = inspect_ipa(path)
    if details['encrypted']:
        raise AcquireError("Part of Minecraft in this IPA is still encrypted (%s), so it can't run on macOS. "
                           'Decrypt your copy first.' % ', '.join(details['encryptedBinaries']))
    return details


# Keeping IPAs


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def publish(ipa, details, source):
    """Move a checked IPA into DATA/ios/ipas/<version>/ atomically, replacing an earlier copy of that version."""
    IPAS.mkdir(parents=True, exist_ok=True)
    target = IPAS / details['version']
    fresh = Path(tempfile.mkdtemp(prefix='.%s-' % details['version'], dir=IPAS))
    try:
        shutil.move(str(ipa), fresh / IPA_NAME)
        receipt = dict(details, sha256=sha256(fresh / IPA_NAME), source=source, added=int(time.time()))
        (fresh / RECEIPT).write_text(json.dumps(receipt, indent=2) + '\n')
        if target.exists():
            old = IPAS / ('.old-%s-%d' % (details['version'], time.time_ns()))
            os.rename(target, old)
            os.rename(fresh, target)
            shutil.rmtree(old, ignore_errors=True)
        else:
            os.rename(fresh, target)
    except BaseException:
        shutil.rmtree(fresh, ignore_errors=True)
        raise
    return dict(receipt, path=str(target / IPA_NAME))


def installed():
    found = []
    if IPAS.is_dir():
        for folder in sorted(IPAS.iterdir()):
            receipt = folder / RECEIPT
            if folder.name.startswith('.') or not receipt.is_file() or not (folder / IPA_NAME).is_file():
                continue
            try:
                found.append(dict(json.loads(receipt.read_text()), path=str(folder / IPA_NAME)))
            except (OSError, ValueError):
                continue
    return found


def import_ipa(path):
    """Keep a decrypted Minecraft IPA the player already has."""
    details = require_decrypted(path)
    staging = Path(tempfile.mkdtemp(prefix='import-', dir=ensure(STAGING)))
    try:
        copy = staging / IPA_NAME
        shutil.copyfile(path, copy)
        if inspect_ipa(copy) != details:
            raise AcquireError('The IPA changed while it was being copied.')
        return publish(copy, details, {'kind': 'import'})
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def ensure(folder):
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def acquire(store_front=DEFAULT_STORE_FRONT, on_stage=None, on_progress=None):
    """Download the player's own Minecraft for iOS with ipsw, decrypt it, check it and keep it. on_stage(name) is
    told 'download', 'decrypt', 'check' and 'keep'; on_progress(done, total) follows the download."""
    stage = on_stage or (lambda name: None)
    if not STORE_FRONT.fullmatch(store_front or ''):
        raise AcquireError('The App Store country must be a two-letter code, such as US or GB.')
    state = status()
    if not state['ready']:
        raise AcquireError('ipsw is not set up yet:\n' + '\n'.join(
            '  %s:\n%s' % (step['title'], '\n'.join('    ' + command for command in step['commands']))
            for step in state['steps'] if not step.get('optional')))
    ipsw = Path(state['ipsw'])
    staging = Path(tempfile.mkdtemp(prefix='acquire-', dir=ensure(STAGING)))
    try:
        downloads, decrypted = staging / 'download', staging / 'decrypted'
        downloads.mkdir()
        stage('download')
        run_ipsw(download_command(ipsw, downloads, store_front), what='download', on_progress=on_progress)
        ipas = sorted(downloads.glob(BUNDLE_ID + '_*.ipa'))
        if len(ipas) != 1:
            raise AcquireError('ipsw finished but did not leave exactly one Minecraft IPA (found %d).' % len(ipas))
        downloaded = inspect_ipa(ipas[0])
        stage('decrypt')
        run_ipsw([str(ipsw), 'macho', 'decrypt-ipa', str(ipas[0]), '--output', str(decrypted)], what='decrypt')
        result = decrypted / 'repacked.ipa'
        if not result.is_file():
            raise AcquireError('ipsw finished but did not write a decrypted IPA.')
        stage('check')
        details = require_decrypted(result)
        if details['version'] != downloaded['version']:
            raise AcquireError('The decrypted IPA is version %s, not the %s that was downloaded.'
                               % (details['version'], downloaded['version']))
        stage('keep')
        return publish(result, details, {'kind': 'ipsw', 'ipswVersion': state['ipswVersion'],
                                         'ipswTap': state['ipswTap'], 'storeFront': store_front})
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status', help='Show what is set up and what is left to do in Terminal')
    get = commands.add_parser('acquire', help='Download, decrypt, check and keep your own Minecraft for iOS')
    get.add_argument('--store-front', default=DEFAULT_STORE_FRONT, type=str.upper,
                     help='Two-letter App Store country of your Apple Account (default US)')
    check = commands.add_parser('inspect', help='Check an IPA without keeping it')
    check.add_argument('ipa', type=Path)
    keep = commands.add_parser('import', help='Check and keep a decrypted Minecraft IPA you already have')
    keep.add_argument('ipa', type=Path)
    commands.add_parser('list', help='List kept IPAs')
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == 'status':
            result = status()
        elif arguments.command == 'acquire':
            result = acquire(arguments.store_front)
        elif arguments.command == 'inspect':
            result = inspect_ipa(arguments.ipa)
        elif arguments.command == 'import':
            result = import_ipa(arguments.ipa)
        else:
            result = installed()
    except AcquireError as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
