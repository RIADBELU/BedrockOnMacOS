"""Keep Wine setup failures visible in Activity and persistent runtime logs."""
from pathlib import Path
import subprocess

import launcher_diagnostics as diagnostics

# Wine cannot start a single program without these ("could not load kernel32.dll", exit 53)
CORE_LIBRARIES = ('ntdll.dll', 'kernel32.dll', 'kernelbase.dll')


def missing_runtime_files(wine):
    """The core Windows libraries missing beside a Wine executable (<runtime>/bin/wine), as paths.
    Empty for a complete runtime, and for a layout this does not know."""
    libraries = Path(wine).resolve().parent.parent / 'lib/wine'
    return [str(folder / name) for folder in (libraries / 'x86_64-windows', libraries / 'aarch64-windows')
            if folder.is_dir() for name in CORE_LIBRARIES if not (folder / name).is_file()]


def stop_wine(executable, env):
    """End the prefix's Wine session after a setup step was stopped for taking too long.

    The timeout kills only the step itself; the services it started (wineserver, services.exe) would keep the prefix
    busy and half-updated, so the next launch would wait on them and time out the same way.
    """
    server = Path(executable).parent / 'wineserver'
    if not server.is_file():
        return
    try:
        subprocess.run([str(server), '-k'], env=env, capture_output=True, timeout=25)
    except (OSError, subprocess.SubprocessError):
        print('Could not stop the Wine session after the timeout. Quit Blockintosh before trying again.', flush=True)



def run(command, *, env, stage, timeout, cwd=None, stdout=None):
    # Setup helpers need loader/registry errors even when Play uses quiet debug
    # channels. Inherit stderr so Wine services cannot retain a captured pipe.
    setup_env = dict(env, WINEDEBUG='-all,err+all,warn+seh')
    print(f'Runtime setup: {stage} (timeout: {timeout} seconds)…', flush=True)
    diagnostics.record({'type': 'setup-stage', 'stage': stage,
                        'executable': str(command[0]), 'timeoutSeconds': timeout,
                        'debugChannels': setup_env['WINEDEBUG']}, env)
    try:
        result = subprocess.run(command, env=setup_env, cwd=cwd, stdout=stdout,
                                timeout=timeout, check=True)
    except subprocess.CalledProcessError as error:
        if stdout is not None:
            stdout.flush()
            stdout.seek(0)
            print(stdout.read(), end='', flush=True)
        diagnostics.record_exit(stage, error.returncode, env)
        print(f'Runtime setup failed during {stage} (raw return code {error.returncode}, '
              f'exit status {diagnostics.exit_status(error.returncode)}).', flush=True)
        missing = missing_runtime_files(command[0])
        if missing:
            # exit 53 says nothing to the player, and Wine's own line names kernel32.dll whatever is missing
            print('Blockintosh\'s Wine runtime is incomplete: ' + missing[0] +
                  (' and ' + str(len(missing) - 1) + ' more' if len(missing) > 1 else '') + ' is missing. '
                  'Download Blockintosh again and replace the app: an interrupted download or copy leaves it like '
                  'this.', flush=True)
        raise
    except subprocess.TimeoutExpired:
        if stdout is not None:
            stdout.flush()
            stdout.seek(0)
            print(stdout.read(), end='', flush=True)
        diagnostics.record({'type': 'setup-timeout', 'stage': stage,
                            'timeoutSeconds': timeout}, env)
        print(f'Runtime setup timed out during {stage}.', flush=True)
        stop_wine(command[0], setup_env)
        raise
    except OSError as error:
        print(f'Runtime setup could not start {stage}: {error}', flush=True)
        raise
    diagnostics.record_exit(stage, 0, env)
    return result
