"""Check that a built game host stays the game's own process once Wine is running in it.

A game host is useful only while macOS sees the game as the host app: its name in the Dock, Game Mode, the overlay
and the quit shortcuts. A Wine runtime can take the process away from it without any error: Blockintosh Wine 9.0's
x86_64 ntdll execs itself again through the bare lib/wine/x86_64-unix/wine loader to turn on Rosetta's AVX, and the
game then ran as "wine". `--verify` only loads Wine, so it can't see that. This starts the host on a real Windows
program (Wine's cmd.exe) in a scratch prefix, waits until Windows code runs, and checks which executable the
process is by then."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

# Variables that would change what is checked: the launcher's helpers and anything that hides a re-exec.
DROPPED = ('DYLD_INSERT_LIBRARIES', 'DYLD_LIBRARY_PATH', 'DYLD_FALLBACK_LIBRARY_PATH', 'ROSETTA_ADVERTISE_AVX',
           'WINELOADER', 'WINELOADERNOEXEC', 'WINESERVER', 'WINEDLLPATH', 'WINEDLLOVERRIDES')


class HostIdentityError(RuntimeError):
    pass


def process_executable(pid):
    """The executable a process runs now, as the kernel has it (follows exec), or None once it is gone."""
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    buffer = ctypes.create_string_buffer(4096)   # PROC_PIDPATHINFO_MAXSIZE
    if libproc.proc_pidpath(int(pid), buffer, ctypes.sizeof(buffer)) <= 0:
        return None
    return os.path.realpath(buffer.value.decode('utf-8', errors='surrogateescape'))


def check(host, wine, *, prefix=None, timeout=300, env=None):
    """Raise HostIdentityError unless `host` is still the process's executable once a Windows program runs in it.

    `prefix` is a Wine prefix to use (made on first use; share one across hosts of the same runtime, since making it
    is most of the time). Without one, a scratch prefix is made and removed."""
    host = Path(host).resolve()
    server = Path(wine).parent / 'wineserver'
    scratch = Path(tempfile.mkdtemp(prefix='bom-host-identity-'))
    owned_prefix = prefix is None
    prefix = Path(prefix) if prefix else scratch / 'prefix'
    marker = scratch / 'windows-code-ran'
    child_env = {key: value for key, value in (env or os.environ).items()
                 if key not in DROPPED and not key.startswith('BOM_')}
    child_env.update(WINEPREFIX=str(prefix), WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml=;winemenubuilder.exe=d')
    # cmd.exe writes the marker from Windows code, then pings so the process stays up while it is checked.
    target = 'Z:' + str(marker).replace('/', '\\')
    command = [str(host), 'C:\\windows\\system32\\cmd.exe', '/c', 'echo', 'ok>' + target, '&',
               'ping', '-n', '60', '127.0.0.1']
    log = scratch / 'host.log'
    try:
        with open(log, 'wb') as output:
            child = subprocess.Popen(command, env=child_env, stdin=subprocess.DEVNULL, stdout=output,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + timeout
            while True:
                current = process_executable(child.pid) if child.poll() is None else None
                if current is None:
                    tail = log.read_text(errors='replace').strip().splitlines()[-8:]
                    raise HostIdentityError(f'{host.parent.parent.parent.name} exited ({child.returncode}) before '
                                            'Windows code ran in it:\n' + '\n'.join(tail))
                if current != str(host):
                    raise HostIdentityError(
                        f'{host.parent.parent.parent.name}: Wine replaced the host process with {current}. macOS would '
                        'show the game under that name, without the host app, Game Mode, the overlay or the quit '
                        'shortcuts. The Wine runtime re-execs through its own loader; make the host start the way that '
                        'runtime wants (see native/MinecraftGameHost/main.c), or fix the runtime.')
                if marker.is_file():
                    return current
                if time.monotonic() > deadline:
                    raise HostIdentityError(f'{host.parent.parent.parent.name}: Windows code did not run within '
                                            f'{timeout} seconds.')
                time.sleep(0.2)
        finally:
            subprocess.run([str(server), '-k'], env=child_env, capture_output=True, timeout=30)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    finally:
        if owned_prefix:
            subprocess.run([str(server), '-w'], env=child_env, capture_output=True, timeout=30)
        shutil.rmtree(scratch, ignore_errors=True)
