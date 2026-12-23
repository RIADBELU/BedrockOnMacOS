"""Say why an operation failed in words a player can act on, for the launcher's alert.

The service prints one line before a non-zero exit:
{"type": "failure", "class": ..., "message": ..., "action": ..., "detail": ...}
class names the cause (FailureAdvice.swift keys its advice by it), message says it plainly, action is the one thing
the alert offers to do about it (None for nothing), and detail is the technical line it was read from.
"""
from collections import deque
import errno
import json
import subprocess
import sys

import launcher_diagnostics as diagnostics

# What the alert's button does (FailureAdvice.swift)
STORE_SIGN_IN, XBOX_SIGN_IN = 'store-sign-in', 'xbox-sign-in'
INSTALL_ROSETTA, REPAIR_WINDOWS = 'install-rosetta', 'repair-windows'
REINSTALL_BUILD, RUNTIME_SETTINGS, MANAGE_DEVICES = 'reinstall-build', 'runtime-settings', 'manage-devices'

KEPT = ' Your worlds, add-ons, skins and sign-ins are kept.'
# class: (message, action); a None message keeps the error's own words, which carry details (versions, names)
CLASSES = {
    'windows-environment': ('Windows couldn’t start in this profile: its Windows files are damaged, or an earlier '
                            'setup didn’t finish. Repair Windows environment sets them up again.' + KEPT,
                            REPAIR_WINDOWS),
    'windows-setup': ('Setting up Windows for this profile didn’t finish. Repair Windows environment sets it up '
                      'again.' + KEPT, REPAIR_WINDOWS),
    'setup-timeout': ('Setting up Windows took too long and was stopped. Press Play again and Blockintosh starts it '
                      'over. If it happens again, use Repair Windows environment.' + KEPT, REPAIR_WINDOWS),
    'runtime-incomplete': ('Blockintosh is missing some of its own files, which happens when a download or copy is '
                           'interrupted. Download Blockintosh again and replace the app.' + KEPT, None),
    'crash': ('Minecraft closed unexpectedly. Press Play again. If it keeps happening, choose another graphics option '
              'in Settings → Runtime.', RUNTIME_SETTINGS),
    'disk-full': ('Your Mac is out of storage space. Free up some space, then try again.', None),
    'already-running': (None, None),
    'rosetta-missing': ('Minecraft needs Rosetta 2, Apple’s tool for running Intel apps, and this Mac doesn’t have it '
                        'yet. Install Rosetta, then try again.', INSTALL_ROSETTA),
    'macos-too-old': (None, RUNTIME_SETTINGS),
    'app-location': (None, None),
    'device-group-full': (None, MANAGE_DEVICES),
    'not-entitled': (None, STORE_SIGN_IN),
    'store-sign-in': ('This profile’s Microsoft Store sign-in has expired or is missing. Sign in again with the '
                      'account that owns Minecraft. Your worlds and settings are kept.', STORE_SIGN_IN),
    'xbox-sign-in': ('Your Xbox sign-in needs to be renewed. Sign in again in Accounts.', XBOX_SIGN_IN),
    'graphics-missing': ('The graphics option this profile uses isn’t installed. Choose or install one in '
                         'Settings → Runtime.', RUNTIME_SETTINGS),
    'build-damaged': ('This Minecraft build is incomplete or damaged. Install it again in Builds. Your worlds are '
                      'kept.', REINSTALL_BUILD),
    'unknown': (None, None),
}

# Words in an error or in the output before it, most specific first: (class, markers)
MARKERS = (
    ('disk-full', ('No space left on device',)),
    ('app-location', ('Move Blockintosh to Applications',)),
    ('rosetta-missing', ('Rosetta 2 is required',)),
    ('macos-too-old', ('or later with the', 'needs a newer macOS than', 'requires macOS')),
    ('already-running', ('Another launcher operation is already running', 'Close the current Minecraft session',
                         'is running with Blockintosh')),
    ('device-group-full', ('Device group is full', 'Too many devices are linked')),
    ('not-entitled', ('not entitled to this content', 'no Minecraft for Windows license',
                      'doesn’t own Minecraft for Windows')),
    ('store-sign-in', ('Microsoft Store sign-in is still required', 'saved Microsoft Store sign-in',
                       'Store credentials were not saved', 'Microsoft Store sign-in did not complete',
                       'Press Play again to sign in')),
    ('xbox-sign-in', ('Xbox account needs sign-in', 'Xbox credentials are missing', 'Xbox Keychain entry is missing',
                      'Saved Microsoft credentials could not be read', 'tickets do not match the selected Xbox')),
    ('runtime-incomplete', ('Wine runtime is incomplete',)),
    ('windows-environment', ('could not load kernel32.dll', 'status c0000135')),
    ('setup-timeout', ('Runtime setup timed out', 'Wine command timed out', 'did not respond. Retry')),
    ('graphics-missing', ('Install the selected graphics runtime', 'Missing runtime component',
                          'Select graphics for the active CPU runtime')),
    ('build-damaged', ('installation verification failed', 'missing or incomplete game files',
                       'Select a complete installed build', 'Select an installed Minecraft build')),
    ('windows-setup', ('Runtime setup failed during', 'Runtime preparation did not create')),
)
# a crash, as a shell status: SIGILL, SIGABRT, SIGBUS, SIGKILL, SIGSEGV
CRASH_STATUSES = (132, 134, 138, 137, 139)


class OutputTail:
    """Pass writes through to a stream, keeping its last lines: the child output a failure is classified by."""
    def __init__(self, stream, limit=300):
        self.stream, self.lines, self.partial = stream, deque(maxlen=limit), ''

    def write(self, text):
        written = self.stream.write(text)
        self.partial += text
        if '\n' in self.partial:
            *complete, self.partial = self.partial.split('\n')
            self.lines.extend(complete)
        if len(self.partial) > 65536:
            self.lines.append(self.partial)
            self.partial = ''
        return written

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def tail(self):
        return list(self.lines) + ([self.partial] if self.partial else [])


def watch_output():
    if not isinstance(sys.stdout, OutputTail):
        sys.stdout = OutputTail(sys.stdout)
    return sys.stdout


def meaningful(line):
    line = line.strip()
    return bool(line) and not line.startswith(('BOM_DIAGNOSTIC ', '{', 'Launch child process returned',
                                               'Child command failed'))


def matching(text):
    return next((name for name, markers in MARKERS if any(marker in text for marker in markers)), None)


def classify(error, lines=()):
    """{class, message, action, detail} for an exception the service exits with; lines: the output before it."""
    lines = [line for line in lines if line.strip()]
    text = str(error)
    child = error if isinstance(error, subprocess.CalledProcessError) else None
    if child is None and isinstance(error.__cause__, subprocess.CalledProcessError):
        child = error.__cause__  # runtime preparation after a download, which says only that it failed
    name = None
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        name = 'disk-full'
    elif isinstance(error, subprocess.TimeoutExpired):
        name = 'setup-timeout'
    elif child is None:
        name = matching(text)
    else:
        # The most specific cause the output names, since a rebuild that fixed an earlier failure; a crash's signal
        # only when nothing said more
        start = max((index for index, line in enumerate(lines) if '"self-heal"' in line), default=-1) + 1
        name = matching('\n'.join(lines[start:]))
        if name is None and diagnostics.exit_status(child.returncode) in CRASH_STATUSES:
            name = 'crash'
        if name is None and child is not error:
            name = matching(text)
    detail = next((line.strip() for line in reversed(lines) if meaningful(line)), '') if child is not None else text
    message, action = CLASSES[name or 'unknown']
    if message is None:
        if child is not None and name is None:
            message = ('Minecraft stopped before it finished starting (exit status ' +
                       str(diagnostics.exit_status(child.returncode)) + ').' +
                       (' The last thing it reported: ' + detail if detail else ''))
        else:
            message = text if child is None else detail or text
    return {'class': name or 'unknown', 'message': message, 'action': action, 'detail': detail}


def report(error):
    """Print the failure line for the launcher (stdout, where it reads operation output)."""
    stream = sys.stdout
    lines = stream.tail() if isinstance(stream, OutputTail) else ()
    try:
        failure = classify(error, lines)
    except Exception:  # the plain error has already been printed; never fail while reporting it
        return None
    print(json.dumps({'type': 'failure', **failure}), flush=True)
    return failure
