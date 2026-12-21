"""Java Edition's launcher settings: what every installation uses unless its own settings say otherwise.

The bigger Java launchers agree on these. CurseForge has an allocated-memory slider, a Java path and extra arguments
that each modpack can override. The Modrinth App has instance defaults for Java and memory, window and launch hooks,
which each instance can override. Prism Launcher has global Java and memory, window size, custom commands (pre-launch,
wrapper, post-exit) and environment variables, all of which an instance can override.

DATA/java/settings.json holds:
- memory: the most memory (MB) an installation that doesn't set its own may use
- java: {major: java}, a Java the player chose for a major version, used in place of the one Blockintosh downloads
- jvmArguments: Java arguments for every installation, ahead of an installation's own
- environment: variables for the game ({name: value})
- width, height, fullscreen: the game window of an installation that doesn't set its own size
- preLaunch, wrapper, postExit: shell commands run before the game, in front of it, and after it quits (as Prism and
  MultiMC run them, with INST_ID, INST_NAME, INST_DIR and INST_MC_DIR set)
"""
import json
from pathlib import Path
import re
import shlex

from launcher_profiles import atomic_json
import launcher_java_meta as meta

PATH = meta.JAVA / 'settings.json'
LIMIT = 64 * 1024
MEMORY = (1024, 65536)
DEFAULTS = {'memory': 4096, 'java': {}, 'jvmArguments': [], 'environment': {}, 'width': None, 'height': None,
            'fullscreen': False, 'preLaunch': '', 'wrapper': '', 'postExit': ''}
# Java majors Minecraft versions ask for (launcher_java_runtime.MAJORS)
MAJORS = ('8', '16', '17', '21', '25')
# settings that are checked together
GROUPS = (('memory',), ('java',), ('jvmArguments',), ('environment',), ('width', 'height'), ('fullscreen',),
          ('preLaunch',), ('wrapper',), ('postExit',))
VARIABLE = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,127}')
# set by the launch itself, or able to load code into Java
RESERVED = ('JAVA_HOME', 'INST_ID', 'INST_NAME', 'INST_DIR', 'INST_MC_DIR', 'INST_JAVA')
# the launch's own: classpath, natives, OpenGL and Vulkan libraries, log config and the memory setting
OWN_ARGUMENTS = ('-cp', '-classpath', '-Djava.library.path', '-Dorg.lwjgl.opengl.libname', '-Dorg.lwjgl.glfw.libname',
                 '-Dorg.lwjgl.sdl.libname', '-Dorg.lwjgl.vulkan.libname', '-Dlog4j.configurationFile')


def checked_arguments(arguments):
    """Java arguments a player typed: a list of strings, none of them ones the launch sets itself."""
    if not isinstance(arguments, list) or len(arguments) > 64 or not all(isinstance(a, str) and len(a) < 1024 for a in arguments):
        raise RuntimeError('The Java arguments could not be read.')
    for argument in arguments:
        if argument.split('=', 1)[0] in OWN_ARGUMENTS or argument.startswith('-Xmx'):
            raise RuntimeError(argument.split('=', 1)[0] + ' is set by Blockintosh; remove it from the Java arguments.')
    return list(arguments)


def checked_memory(value):
    memory = int(value)
    if not MEMORY[0] <= memory <= MEMORY[1]:
        raise RuntimeError('Memory must be between 1 and 64 GB.')
    return memory


def _command(value, title):
    value = value if isinstance(value, str) else ''
    if len(value) > 4096 or '\x00' in value:
        raise RuntimeError('The ' + title + ' command is too long.')
    return value.strip()


def _java(chosen, probe):
    result = {}
    if not isinstance(chosen, dict):
        raise RuntimeError('The Java choices could not be read.')
    for major, path in chosen.items():
        if not path:
            continue
        if str(major) not in MAJORS or not isinstance(path, str) or not Path(path).is_absolute():
            raise RuntimeError('Choose a java program for Java ' + str(major) + '.')
        java = Path(path)
        if java.is_dir():
            # a JDK's or JRE's folder: its java, as Modrinth and Prism accept
            for candidate in (java / 'bin/java', java / 'Contents/Home/bin/java'):
                if candidate.is_file():
                    java = candidate
                    break
        if not java.is_file():
            raise RuntimeError(str(java) + ' is not a java program.')
        if probe is not None:
            found = probe(java)
            version = str(found.get('version') or '')
            running_major = version.split('.')[1] if version.startswith('1.') else version.split('.')[0]
            if running_major != str(major):
                raise RuntimeError(str(java) + ' is Java ' + (running_major or '?') + ', not Java ' + str(major) + '.')
        result[str(major)] = str(java)
    return result


def checked(values, probe=None):
    """Settings as the player set them, refused with a reason when one can't be used. probe(java) -> {'version'}
    checks a chosen Java (launcher_java_runtime.probe); without one, Java choices are only checked to exist."""
    if not isinstance(values, dict):
        raise RuntimeError('The Java settings could not be read.')
    result = dict(DEFAULTS)
    result['memory'] = checked_memory(values.get('memory', DEFAULTS['memory']))
    result['java'] = _java(values.get('java') or {}, probe)
    result['jvmArguments'] = checked_arguments(values.get('jvmArguments') or [])
    environment = values.get('environment') or {}
    if not isinstance(environment, dict) or len(environment) > 64:
        raise RuntimeError('The environment variables could not be read.')
    for name, value in environment.items():
        if not VARIABLE.fullmatch(str(name)) or not isinstance(value, str) or len(value) > 4096 or '\x00' in value:
            raise RuntimeError(str(name) + ' is not an environment variable Blockintosh can set.')
        if name in RESERVED or name.startswith(('DYLD_', 'BOM_')):
            raise RuntimeError(name + ' is set by Blockintosh and can\'t be changed here.')
    result['environment'] = {str(name): value for name, value in environment.items()}
    width, height = values.get('width'), values.get('height')
    if (width is None) != (height is None):
        raise RuntimeError('Enter both the window\'s width and height, or neither.')
    if width is not None:
        if not (320 <= int(width) <= 16384 and 240 <= int(height) <= 16384):
            raise RuntimeError('The window size is out of range.')
        result['width'], result['height'] = int(width), int(height)
    result['fullscreen'] = bool(values.get('fullscreen'))
    result['preLaunch'] = _command(values.get('preLaunch'), 'pre-launch')
    result['wrapper'] = _command(values.get('wrapper'), 'wrapper')
    try:
        shlex.split(result['wrapper'])
    except ValueError:
        raise RuntimeError('The wrapper command could not be read: check its quotes.') from None
    result['postExit'] = _command(values.get('postExit'), 'post-exit')
    return result


def read():
    """The saved settings (defaults for anything unset or unreadable)."""
    try:
        if PATH.stat().st_size > LIMIT:
            return dict(DEFAULTS)
        saved = json.loads(PATH.read_text())
    except (OSError, ValueError):
        return dict(DEFAULTS)
    if not isinstance(saved, dict):
        return dict(DEFAULTS)
    try:
        return checked(saved)
    except (RuntimeError, ValueError, TypeError):
        pass
    # one bad value (a Java since removed, say) doesn't lose the rest
    result = dict(DEFAULTS)
    for keys in GROUPS:
        try:
            good = checked({key: saved[key] for key in keys if key in saved})
        except (RuntimeError, ValueError, TypeError):
            continue
        result.update({key: good[key] for key in keys})
    return result


def write(changes, probe=None):
    """Change some settings (the rest are kept; for java, the other versions too); returns them all."""
    if not isinstance(changes, dict) or not set(changes) <= set(DEFAULTS):
        raise RuntimeError('The Java settings could not be read.')
    current = read()
    changes = dict(changes)
    if 'java' in changes:
        # one Java version at a time: the others stay; an empty path goes back to Blockintosh's download
        if not isinstance(changes['java'], dict):
            raise RuntimeError('The Java choices could not be read.')
        probed = {str(major): path for major, path in changes['java'].items()
                  if path and current['java'].get(str(major)) != path}
        changes['java'] = {major: path for major, path in {**current['java'],
                                                           **{str(k): v for k, v in changes['java'].items()}}.items() if path}
    else:
        probed = {}
    values = checked({**current, **changes}, probe=None)
    if probed:
        _java(probed, probe)
    atomic_json(PATH, values)
    return values


def java_for(major, settings=None):
    """The java the player chose for this major version, if it's still there."""
    path = (settings or read())['java'].get(str(major))
    return Path(path) if path and Path(path).is_file() else None
