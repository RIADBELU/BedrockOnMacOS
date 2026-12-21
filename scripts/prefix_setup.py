"""Small, verifiable setup operations for an isolated Wine prefix."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import launcher_setup
from launcher_wine_paths import wine_prefix


def quoted(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def value_line(name, value):
    encoded = f"dword:{value:08x}" if isinstance(value, int) else quoted(value)
    return (quoted(name) if name else "@") + "=" + encoded


def registry_matches(registry, entries):
    """Check persisted HKLM values, without starting a Wine helper.

    Only our single-line REG_SZ/REG_DWORD values are compared. Missing,
    unreadable, or different values require a real Wine registry import.
    This never edits Wine's system.reg directly.
    """
    try:
        contents = Path(registry).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    sections = {}
    current = None
    for line in contents.splitlines():
        match = re.match(r"^\[(.*?)\](?: \d+)?$", line)
        if match:
            current = match[1].casefold()
            sections[current] = set()
        elif current is not None and (line.startswith('"') or line.startswith("@=")):
            sections[current].add(line)
    def values_for(key):
        encoded = key.replace("\\", "\\\\").casefold()
        if encoded in sections:
            return sections[encoded]
        # Wine persists CurrentControlSet under the active numbered set.
        # Resolve its actual Select value; never assume ControlSet001.
        prefix = r'system\\currentcontrolset\\'
        if encoded.startswith(prefix):
            current = next((line for line in sections.get(r'system\\select', ())
                            if line.startswith('"Current"=dword:')), None)
            if current:
                number = int(current.split(':', 1)[1], 16)
                encoded = 'system\\\\controlset%03d\\\\' % number + encoded[len(prefix):]
        return sections.get(encoded, set())
    return all({value_line(name, value) for name, value in values.items()} <= values_for(key)
               for key, values in entries.items())



def registration_text(entries, *, hive="HKEY_LOCAL_MACHINE"):
    if hive not in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"):
        raise ValueError("Unsupported registry hive")
    lines = ["Windows Registry Editor Version 5.00", ""]
    for key, values in entries.items():
        lines.append("[" + hive + "\\" + key + "]")
        lines.extend(value_line(name, value) for name, value in values.items())
        lines.append("")
    return "\r\n".join(lines)


def install_dll(source, destination):
    """Reuse identical regular files; replace symlinks without following them."""
    source, destination = Path(source), Path(destination)
    def digest(path):
        with path.open("rb") as stream:
            result = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                result.update(block)
            return result.digest()
    if not destination.is_symlink() and destination.is_file():
        if source.stat().st_size == destination.stat().st_size and digest(source) == digest(destination):
            return False
    temporary = destination.with_name(".bom-" + str(os.getpid()) + "-" + destination.name)
    try:
        shutil.copy2(source, temporary)
        temporary.replace(destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return True


def install_gameinput(wine, prefix, installer, env, *, repair=False):
    """Copy the licensed MSI payload directly; never run MSI installation actions."""
    from launcher_gameinput import extract_payload
    prefix, installer = Path(prefix), Path(installer)
    destination = prefix / 'drive_c/Program Files/Microsoft GameInput'
    redist = destination / 'x64/GameInputRedist.dll'
    if redist.is_file() and (destination / 'x64/GameInputRedistService.exe').is_file() and not repair:
        return redist
    if not installer.is_file():
        raise SystemExit("The selected licensed game has no bundled GameInput installer.")
    if not destination.resolve().is_relative_to(prefix.resolve()):
        raise SystemExit('The GameInput directory points outside this profile. Restore a local runtime directory first.')
    prefix.mkdir(parents=True, exist_ok=True)
    print(('Restoring' if repair else 'Preparing') + ' Microsoft GameInput from the licensed game payload...', flush=True)
    with tempfile.TemporaryDirectory(prefix='.gameinput-', dir=prefix) as temporary:
        staging = Path(temporary)
        files = extract_payload(installer, staging)
        for relative in files:
            target = destination / relative
            if not target.parent.resolve().is_relative_to(prefix.resolve()):
                raise SystemExit('A GameInput directory points outside this profile.')
            target.parent.mkdir(parents=True, exist_ok=True)
            if install_dll(staging / relative, target):
                print('Installed GameInput payload:', relative, flush=True)
    # The MSI normally invokes this same helper. Register from the canonical C:
    # location so service paths cannot retain a literal %SystemDrive% directory.
    print('Registering the Microsoft GameInput runtime (timeout: 60 seconds)...', flush=True)
    try:
        launcher_setup.run([str(wine), 'regsvr32', '/s',
                            r'C:\Program Files\Microsoft GameInput\x64\GameInputRedist.dll'],
                           env=env, cwd=prefix, timeout=60, stage='GameInput runtime registration')
    except subprocess.TimeoutExpired as error:
        raise SystemExit('GameInput runtime registration timed out. Close Blockintosh and retry Repair.') from error
    except subprocess.CalledProcessError as error:
        raise SystemExit(f'GameInput files were restored, but runtime registration failed (Wine exit {error.returncode}). Try Repair again.') from error
    service = destination / 'x64/GameInputRedistService.exe'
    if service.is_file():
        print('Registering the Microsoft GameInput service (timeout: 60 seconds)...', flush=True)
        try:
            launcher_setup.run([str(wine), r'C:\Program Files\Microsoft GameInput\x64\GameInputRedistService.exe',
                                '/serviceconfig'], env=env, cwd=prefix, timeout=60,
                               stage='GameInput service registration')
        except subprocess.TimeoutExpired as error:
            raise SystemExit('GameInput service registration timed out. Close Blockintosh and retry Repair.') from error
        except subprocess.CalledProcessError as error:
            raise SystemExit(f'GameInput files were restored, but service registration failed (Wine exit {error.returncode}). Try Repair again.') from error
    if not redist.is_file():
        raise SystemExit('The licensed GameInput payload did not provide the required x64 runtime.')
    return redist


def ensure_gameinput_registration(wine, prefix, env):
    """Register the native redist in both views, including reused installations.

    A successful regsvr32/serviceconfig exit does not establish these values on
    every Wine runner. Minecraft's GameInput loader consults RedistDir directly.
    """
    root = r'C:\Program Files\Microsoft GameInput\x64'
    entries = {r'Software\Microsoft\GameInput': {'RedistDir': root},
               r'Software\Wow6432Node\Microsoft\GameInput': {'RedistDir': root},
               r'System\CurrentControlSet\Services\GameInputRedistService': {
                   'DisplayName': 'GameInput Redist Service',
                   'Description': 'GameInput Redist Service',
                   'ImagePath': root + r'\GameInputRedistService.exe',
                   'ObjectName': 'LocalSystem', 'ErrorControl': 0, 'Start': 3, 'Type': 0x10}}
    for name in ('GameInputRedist.dll', 'GameInputRedistService.exe'):
        if not (Path(prefix) / 'drive_c/Program Files/Microsoft GameInput/x64' / name).is_file():
            raise RuntimeError('The native GameInput runtime is incomplete. Use Repair runtime before playing.')
    changed = configure_registry(wine, prefix, env, entries)
    print('Native GameInput registration ' + ('repaired in both registry views.' if changed else 'verified in both registry views.'), flush=True)
    return changed


def configure_registry(wine, prefix, env, entries, *, hive="HKEY_LOCAL_MACHINE"):
    if hive not in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"):
        raise ValueError("Unsupported registry hive")
    prefix = wine_prefix(prefix)
    if registry_matches(prefix / ("user.reg" if hive == "HKEY_CURRENT_USER" else "system.reg"), entries):
        print("Registry setup already present; skipping Wine registry helpers.", flush=True)
        return False
    prefix.mkdir(parents=True, exist_ok=True)
    registration = prefix / ".bedrock-setup.reg"
    registration.write_text(registration_text(entries, hive=hive), encoding="utf-16")
    print("Applying prefix registry setup (timeout: 60 seconds)...", flush=True)
    try:
        launcher_setup.run([str(wine), "reg", "import", "Z:" + str(registration).replace("/", "\\")],
                           env=env, timeout=60, stage='Registry import (' + hive + ')')
    except subprocess.TimeoutExpired as error:
        raise SystemExit("Wine registry setup timed out before the game launched. "
                         "Close any game using this experimental prefix and retry.") from error
    return True
