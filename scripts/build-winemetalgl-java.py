#!/usr/bin/env python3
"""Build WineMetalGL for Java Edition: its arm64 core and the Minecraft glue, from pinned sources.

  scripts/build-winemetalgl-java.py [--source /path/to/WineMetalGL] [--output artifacts/winemetalgl-java]

Minecraft makes its window and OpenGL context through LWJGL: GLFW up to 26.2, SDL3 from 26.3. WineMetalGL's glue
("Game Specific Patched Files/Minecraft (Java Edition)") stands in for that library: it re-exports LWJGL's own
(libglfw-real.dylib, libSDL3-real.dylib), gives each window a CAMetalLayer and makes the context on WineMetalGL's
core, and libwmglhost.dylib takes OpenGL.framework's place with a stub for every gl* name. LWJGL is pointed at them
with -Dorg.lwjgl.{glfw|sdl|opengl}.libname (launcher_java_glue.py), so Minecraft gets OpenGL 4.6 on Metal.

Everything is pinned in sources.lock.json (`winemetalgl_java`): WineMetalGL's commit, the GLFW and SDL3 releases
whose headers the glue is compiled against (the versions LWJGL ships), and LWJGL's natives the glue links against.
The real libraries are not shipped: at launch the glue sits beside the game's own LWJGL library.

Shader packs are told the system by Iris, and take macOS to mean Apple's OpenGL 4.1. A small Java agent
(native/java_shader_os) has Iris tell them Windows while WineMetalGL renders. It is the file in
WineMetalGL's own Minecraft glue, kept here too so that its tests need no WineMetalGL checkout. Building it needs a JDK 9 or later (JAVA_HOME, or
the one /usr/libexec/java_home finds); the agent itself runs on Java 8 and later.

Output (ad-hoc signed; release packaging signs them with the Developer ID):
  libwinemetalgl.dylib  WineMetalGL's core          libwmglhost.dylib  the GL stubs
  glfw/libglfw.dylib    the GLFW glue               sdl/libSDL3.dylib  the SDL3 glue
  wmgl-shader-os.jar    the shader agent            LICENSE            WineMetalGL's LGPL-3.0
  winemetalgl-java.json  what was built, with SHA-256s
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / 'sources.lock.json').read_text())['winemetalgl_java']
GLUE = 'Game Specific Patched Files/Minecraft (Java Edition)'
STUBS = 'Game Specific Patched Files/The Elder Scrolls III Morrowind (OpenMW)/gen_stubs.py'
MINIMUM = '15.0'
AGENT_SOURCE = ROOT / 'native/java_shader_os/ShaderOsAgent.java'
AGENT_CLASS = 'winemetalgl.minecraft.ShaderOsAgent'
AGENT_JAR = 'wmgl-shader-os.jar'


def run(command, **options):
    print('+', ' '.join(map(str, command)), flush=True)
    subprocess.run([str(part) for part in command], check=True, **options)


def fetch(url, destination, sha256=None, sha1=None):
    request = urllib.request.Request(url, headers={'User-Agent': 'Blockintosh build'})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(url + ': wrong SHA-256')
    if sha1 and hashlib.sha1(data).hexdigest() != sha1:
        raise SystemExit(url + ': wrong SHA-1')
    destination.write_bytes(data)
    return destination


def source_tree(source, work):
    commit = LOCK['commit']
    if source:
        head = subprocess.run(['git', '-C', source, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(['git', '-C', source, 'status', '--porcelain', '--untracked-files=no'],
                               capture_output=True, text=True, check=True).stdout.strip()
        if head != commit or dirty:
            raise SystemExit(f'{source} is not WineMetalGL {commit} without changes')
        return Path(source)
    tree = work / 'WineMetalGL'
    run(['git', 'clone', '--filter=blob:none', '--no-checkout', LOCK['repository'], tree])
    run(['git', '-C', tree, 'checkout', '-q', commit])
    return tree


def headers(work):
    """GLFW's and SDL3's public headers, from their pinned source releases."""
    include = work / 'include'
    include.mkdir()
    glfw = fetch(LOCK['glfw']['url'], work / 'glfw.zip', sha256=LOCK['glfw']['sha256'])
    with zipfile.ZipFile(glfw) as archive:
        for member in archive.namelist():
            if '/include/GLFW/' in member and member.endswith('.h'):
                target = include / 'GLFW' / Path(member).name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(archive.read(member))
    sdl = fetch(LOCK['sdl']['url'], work / 'sdl.tar.gz', sha256=LOCK['sdl']['sha256'])
    with tarfile.open(sdl) as archive:
        for member in archive.getmembers():
            if '/include/SDL3/' in member.name and member.name.endswith('.h') and member.isfile():
                target = include / 'SDL3' / Path(member.name).name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(archive.extractfile(member).read())
    for required in ('GLFW/glfw3.h', 'GLFW/glfw3native.h', 'SDL3/SDL.h'):
        if not (include / required).is_file():
            raise SystemExit('missing header ' + required)
    return include


def real_library(work, key, member, name):
    """LWJGL's own library, to link the glue against: its id becomes @loader_path/<name>, as at launch."""
    entry = LOCK['lwjgl'][key]
    jar = fetch(entry['url'], work / (key + '.jar'), sha1=entry['sha1'])
    folder = work / ('link-' + key)
    folder.mkdir()
    with zipfile.ZipFile(jar) as archive:
        (folder / name).write_bytes(archive.read(member))
    run(['install_name_tool', '-id', '@loader_path/' + name, folder / name])
    return folder / name


def javac():
    home = os.environ.get('JAVA_HOME') or subprocess.run(['/usr/libexec/java_home'], capture_output=True,
                                                         text=True).stdout.strip()
    compiler = Path(home) / 'bin/javac' if home else None
    if compiler is None or not compiler.is_file():
        raise SystemExit('The shader agent needs a JDK to build: install one, or set JAVA_HOME to it.')
    return compiler


def agent(work, destination):
    """The shader agent's jar: Java 8 classes and a manifest naming them, the same bytes from the same source."""
    classes = work / 'agent-classes'
    run([javac(), '--release', '8', '-Xlint:-options', '-d', classes, AGENT_SOURCE])
    manifest = 'Manifest-Version: 1.0\nPremain-Class: ' + AGENT_CLASS + '\n\n'
    members = [('META-INF/MANIFEST.MF', manifest.encode())]
    members += [(path.relative_to(classes).as_posix(), path.read_bytes()) for path in sorted(classes.rglob('*.class'))]
    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as jar:
        for name, data in members:
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            jar.writestr(entry, data)
    return destination


def build(source, output):
    with tempfile.TemporaryDirectory(prefix='winemetalgl-java-') as temporary:
        work = Path(temporary)
        tree = source_tree(source, work)
        build_dir = work / 'build'
        run(['cmake', '-S', tree, '-B', build_dir, '-G', 'Ninja', '-DWMGL_HOST_ONLY=ON', '-DCMAKE_BUILD_TYPE=Release',
             '-DCMAKE_OSX_ARCHITECTURES=arm64', '-DCMAKE_OSX_DEPLOYMENT_TARGET=' + MINIMUM], stdout=subprocess.DEVNULL)
        run(['cmake', '--build', build_dir, '--target', 'winemetalgl_core'])
        core = build_dir / 'libwinemetalgl.dylib'
        generated = build_dir / 'generated/gl_entry.gen.cpp'
        include = headers(work)
        stubs = work / 'stubs'
        stubs.mkdir()
        run(['python3', tree / STUBS, generated, stubs])
        staged = work / 'out'
        (staged / 'glfw').mkdir(parents=True)
        (staged / 'sdl').mkdir()
        common = ['clang', '-dynamiclib', '-arch', 'arm64', '-mmacosx-version-min=' + MINIMUM, '-O2']
        run(common + ['-o', staged / 'libwmglhost.dylib', stubs / 'procs.c', stubs / 'stubs.S',
                      '-install_name', '@loader_path/libwmglhost.dylib',
                      '-compatibility_version', '1.0.0', '-current_version', '1.0.0'])
        objc = ['-fobjc-arc', '-Wall', '-I' + str(tree / 'include'), '-I' + str(include), '-I' + str(stubs),
                '-framework', 'Cocoa', '-framework', 'QuartzCore', '-framework', 'Metal']
        glfw_real = real_library(work, 'glfw', 'macos/arm64/org/lwjgl/glfw/libglfw.dylib', 'libglfw-real.dylib')
        run(common + objc + ['-o', staged / 'glfw/libglfw.dylib', tree / GLUE / 'glue_glfw.m', staged / 'libwmglhost.dylib',
                             '-Wl,-reexport_library,' + str(glfw_real), '-install_name', '@loader_path/libglfw.dylib'])
        sdl_real = real_library(work, 'sdl', 'macos/arm64/org/lwjgl/sdl/libSDL3.dylib', 'libSDL3-real.dylib')
        run(common + objc + ['-o', staged / 'sdl/libSDL3.dylib', tree / GLUE / 'glue.m', staged / 'libwmglhost.dylib',
                             '-Wl,-reexport_library,' + str(sdl_real), '-install_name', '@loader_path/libSDL3.dylib'])
        shutil.copy2(core, staged / 'libwinemetalgl.dylib')
        shutil.copy2(tree / 'LICENSE', staged / 'LICENSE')
        agent(work, staged / AGENT_JAR)
        libraries = sorted(path for path in staged.rglob('*.dylib'))
        for path in libraries:
            run(['codesign', '--force', '--sign', '-', path])
            if subprocess.run(['lipo', '-archs', path], capture_output=True, text=True).stdout.strip() != 'arm64':
                raise SystemExit(f'{path} is not arm64')
            if b'OpenGL.framework' in subprocess.run(['otool', '-L', path], capture_output=True).stdout:
                raise SystemExit(f'{path} links OpenGL.framework')
        record = {
            'winemetalgl': LOCK['version'], 'commit': LOCK['commit'], 'minimumMacOS': MINIMUM,
            'glfw': LOCK['glfw']['version'], 'sdl': LOCK['sdl']['version'],
            'sha256': {path.relative_to(staged).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in libraries + [staged / AGENT_JAR]},
        }
        (staged / 'winemetalgl-java.json').write_text(json.dumps(record, indent=2) + '\n')
        output.parent.mkdir(parents=True, exist_ok=True)
        previous = output.with_name(output.name + '.previous')
        if previous.exists():
            shutil.rmtree(previous)
        if output.exists():
            output.rename(previous)
        shutil.copytree(staged, output, symlinks=True)
        if previous.exists():
            shutil.rmtree(previous)
    print(json.dumps(record, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', help='an existing WineMetalGL checkout at the pinned commit, without changes')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/winemetalgl-java')
    args = parser.parse_args()
    build(args.source, args.output.resolve())


if __name__ == '__main__':
    main()
