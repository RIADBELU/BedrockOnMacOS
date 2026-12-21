"""Java Edition's renderers: WineMetalGL's OpenGL 4.6 on Metal, Minecraft's own Vulkan on MoltenVK, Apple's OpenGL 4.1.

The glue (scripts/build-winemetalgl-java.py) re-exports the game's own LWJGL window library, so it is staged per
LWJGL version: meta/winemetalgl/<glfw|sdl>-<version>/ holds the glue, the GL stubs and WineMetalGL's core, copied
from the app, and libglfw-real.dylib or libSDL3-real.dylib taken unchanged from that version's natives jar. The
launch then points LWJGL at them (jvm_arguments). LWJGL 2 versions (1.12.2 and older) have no glue: they use
Apple's OpenGL.

Iris tells shader packs the system, and they take macOS to mean Apple's OpenGL 4.1 (Complementary's colored lighting
stops with "not supported on Apple devices"). With WineMetalGL the launch also loads a Java agent
(native/java_shader_os, shader_os_agent) that has Iris tell them Windows. Nothing else about the system changes.

Minecraft draws with Vulkan itself from 26.2 on, through LWJGL and the MoltenVK in its natives. The Vulkan renderer has
it load Blockintosh Wine's instead, MetalVulkan's, and starts the game on that backend (game_arguments). The game's own
window library is used as it is. Those versions are told OpenGL for the other two renderers, which the game would
otherwise choose for itself.
"""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

from launcher_paths import INTEL, PACKAGED, ROOT
import launcher_java_meta as meta
import launcher_metalsharp as metalsharp

RENDERERS = ('winemetalgl', 'vulkan', 'apple')
DEFAULT = 'winemetalgl'
NAMES = {'winemetalgl': 'WineMetalGL (OpenGL 4.6)', 'vulkan': 'Vulkan (MoltenVK)', 'apple': 'Apple OpenGL'}
STAGED = meta.META / 'winemetalgl'
MODULES = {'glfw': ('lwjgl-glfw', 'libglfw.dylib', 'libglfw-real.dylib', 'org/lwjgl/glfw/libglfw.dylib'),
           'sdl': ('lwjgl-sdl', 'libSDL3.dylib', 'libSDL3-real.dylib', 'org/lwjgl/sdl/libSDL3.dylib')}
AGENT = 'wmgl-shader-os.jar'


def bundled():
    return ROOT / ('java/winemetalgl' if PACKAGED else 'artifacts/winemetalgl-java')


def record():
    path = bundled() / 'winemetalgl-java.json'
    return json.loads(path.read_text()) if path.is_file() else None


def available(info=None):
    """Whether WineMetalGL can render this version (or, with none, any): (bool, reason)."""
    if INTEL:
        return False, 'WineMetalGL\'s Java Edition glue is built for Apple silicon.'
    if record() is None:
        return False, 'This Blockintosh has no WineMetalGL for Java Edition.'
    if info is not None:
        window = meta.lwjgl_window_library(info)
        if window is None or window[0] not in MODULES:
            return False, 'Minecraft versions before 1.13 (LWJGL 2) use Apple\'s OpenGL.'
    return True, None


def moltenvk():
    """MetalVulkan's MoltenVK, from the arm64 Blockintosh Wine."""
    return metalsharp.installed_root() / 'lib/libMoltenVK.dylib'


def has_vulkan(info):
    """Whether this version can draw with Vulkan itself: it brings LWJGL's Vulkan bindings (26.2-snapshot-2 and later)."""
    classpath, natives = meta.resolve_libraries(info)
    return any('/org/lwjgl/lwjgl-vulkan/' in '/' + file['path'] for file in classpath + (natives or []))


def vulkan_available(info=None):
    """Whether the Vulkan renderer can play this version (or, with none, any): (bool, reason)."""
    if INTEL:
        return False, 'Vulkan for Java Edition is built for Apple silicon.'
    if not moltenvk().is_file():
        return False, 'This Blockintosh has no MoltenVK. Reinstall Blockintosh to restore it.'
    if info is not None and not has_vulkan(info):
        return False, 'Minecraft can use Vulkan from version 26.2 on.'
    return True, None


def _real_library(info, module):
    """The game's own window library: its natives jar's arm64 dylib, as bytes."""
    artifact, _, _, member = MODULES[module]
    classpath, natives = meta.resolve_libraries(info)
    for file in natives + classpath:
        parts = file['path'].split('/')
        if len(parts) < 3 or parts[-3] != artifact or 'natives' not in parts[-1]:
            continue
        if 'arm64' not in parts[-1] and not INTEL:
            continue
        with zipfile.ZipFile(meta.LIBRARIES / file['path']) as archive:
            names = archive.namelist()
            # current jars: macos/arm64/org/lwjgl/...; the arm64 builds for old versions: the library at the root
            for candidate in ('macos/arm64/' + member, Path(member).name):
                if candidate in names:
                    return archive.read(candidate)
    raise RuntimeError('This Minecraft version\'s ' + artifact + ' library was not found. Repair the instance.')


def stage(info):
    """The folder of glue for this version's LWJGL window library, staged once; returns (module, folder)."""
    ok, reason = available(info)
    if not ok:
        raise RuntimeError(reason)
    module, version = meta.lwjgl_window_library(info)
    glue_name, real_name = MODULES[module][1], MODULES[module][2]
    source = bundled()
    built = record()
    real = _real_library(info, module)
    # the bundled files as they are now: a release signs them after the build recorded its checksums, and the app's
    # signature already guards them, so the staged copies are checked against these
    names = ('libwinemetalgl.dylib', 'libwmglhost.dylib', module + '/' + glue_name)
    bundled_sha256 = {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in names}
    if not PACKAGED and any(bundled_sha256[name] != built['sha256'].get(name) for name in names):
        raise RuntimeError('Blockintosh\'s WineMetalGL files are damaged. Rebuild them with build-winemetalgl-java.py.')
    stamp = {'commit': built['commit'], 'sha256': bundled_sha256, 'real': hashlib.sha256(real).hexdigest()}
    folder = STAGED / (module + '-' + meta.checked_version_id(version))
    marker = folder / 'staged.json'
    if marker.is_file():
        try:
            if json.loads(marker.read_text()) == stamp:
                return module, folder
        except ValueError:
            pass
    temporary = folder.with_name('.' + folder.name + '.staging')
    if temporary.exists():
        shutil.rmtree(temporary)
    temporary.mkdir(parents=True)
    for name in ('libwinemetalgl.dylib', 'libwmglhost.dylib'):
        shutil.copy2(source / name, temporary / name)
    shutil.copy2(source / module / glue_name, temporary / glue_name)
    (temporary / real_name).write_bytes(real)
    for name in names:
        copied = temporary / Path(name).name
        if hashlib.sha256(copied.read_bytes()).hexdigest() != bundled_sha256[name]:
            raise RuntimeError('Blockintosh\'s WineMetalGL files are damaged. Reinstall Blockintosh.')
    marker_value = json.dumps(stamp, indent=2) + '\n'
    (temporary / 'staged.json').write_text(marker_value)
    if folder.exists():
        shutil.rmtree(folder)
    temporary.rename(folder)
    return module, folder


def _loads_agents(java):
    """Whether this Java can load an agent: all but a runtime made without the java.instrument module."""
    home = Path(java).resolve().parents[1]
    if not (home / 'release').is_file():
        return True  # not a Java home this can read (a wrapper script, say): Java itself decides
    return any((home / folder / 'libinstrument.dylib').is_file() for folder in ('lib', 'jre/lib'))


def shader_os_agent(java=None):
    """The agent that has Iris tell shader packs Windows, not macOS, or None when this build or this Java has none."""
    expected = (record() or {}).get('sha256', {}).get(AGENT)
    if expected is None or (java is not None and not _loads_agents(java)):
        return None
    path = bundled() / AGENT
    # nothing signs a jar after the build recorded it, so a packaged app's is checked too
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise RuntimeError('Blockintosh\'s WineMetalGL files are damaged. ' +
                           ('Reinstall Blockintosh.' if PACKAGED else 'Rebuild them with build-winemetalgl-java.py.'))
    return path


def jvm_arguments(info, renderer, java=None):
    """The JVM arguments that select the renderer; [] for Apple's OpenGL."""
    if renderer == 'vulkan':
        arguments = ['-Dorg.lwjgl.vulkan.libname=' + str(moltenvk().resolve())]
        # packs take macOS to mean OpenGL 4.1 here too
        agent = shader_os_agent(java)
        return arguments + (['-javaagent:' + str(agent)] if agent else [])
    if renderer != 'winemetalgl':
        return []
    module, folder = stage(info)
    arguments = ['-Dorg.lwjgl.' + module + '.libname=' + str(folder / MODULES[module][1]),
                 '-Dorg.lwjgl.opengl.libname=' + str(folder / 'libwmglhost.dylib')]
    agent = shader_os_agent(java)
    if agent:
        arguments.append('-javaagent:' + str(agent))
    return arguments


def game_arguments(info, renderer):
    """Minecraft's own argument for its graphics backend, over the one in its video settings; [] before it had a choice."""
    if INTEL or not has_vulkan(info):
        return []
    return ['--graphicsBackend', 'vulkan' if renderer == 'vulkan' else 'opengl']


def environment(renderer, inherited):
    """What the renderer adds to the game's environment: MoltenVK logs errors alone, not its 200 extensions."""
    return {'MVK_CONFIG_LOG_LEVEL': '1'} if renderer == 'vulkan' and 'MVK_CONFIG_LOG_LEVEL' not in inherited else {}


def effective(info, renderer):
    """The renderer a launch uses: the chosen one when it can play this version, else WineMetalGL, else Apple's OpenGL."""
    if renderer == 'vulkan' and vulkan_available(info)[0]:
        return 'vulkan'
    if renderer != 'apple' and available(info)[0]:
        return 'winemetalgl'
    return 'apple'
