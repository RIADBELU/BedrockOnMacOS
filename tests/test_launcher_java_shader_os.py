"""Shader packs are told Windows, not macOS, while WineMetalGL renders: when a launch loads the agent, and what the
agent changes in a class."""
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_java_glue as glue

_spec = importlib.util.spec_from_file_location('build_winemetalgl_java', ROOT / 'scripts/build-winemetalgl-java.py')
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def jdk():
    """A JDK's home, or None: the agent's own tests need javac."""
    home = os.environ.get('JAVA_HOME') or subprocess.run(['/usr/libexec/java_home'], capture_output=True,
                                                         text=True).stdout.strip()
    return Path(home) if home and (Path(home) / 'bin/javac').is_file() else None


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bundle = self.root / 'winemetalgl'
        self.bundle.mkdir()
        for name, value in (('bundled', lambda: self.bundle), ('stage', lambda info: ('glfw', self.root / 'staged'))):
            patcher = patch.object(glue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def built(self, agent=b'jar'):
        sha256 = {'libwinemetalgl.dylib': 'x'}
        if agent is not None:
            (self.bundle / glue.AGENT).write_bytes(agent)
            sha256[glue.AGENT] = hashlib.sha256(agent).hexdigest()
        (self.bundle / 'winemetalgl-java.json').write_text(json.dumps({'commit': 'c', 'sha256': sha256}))

    def java(self, instrument=True, release=True):
        home = self.root / 'jre/Contents/Home'
        (home / 'bin').mkdir(parents=True)
        (home / 'lib').mkdir()
        (home / 'bin/java').write_text('')
        if release:
            (home / 'release').write_text('JAVA_VERSION="21"\n')
        if instrument:
            (home / 'lib/libinstrument.dylib').write_text('')
        return home / 'bin/java'

    def test_winemetalgl_loads_the_agent_and_apples_opengl_does_not(self):
        self.built()
        java = self.java()
        arguments = glue.jvm_arguments({}, 'winemetalgl', java)
        self.assertEqual(arguments[-1], '-javaagent:' + str(self.bundle / glue.AGENT))
        self.assertEqual(len(arguments), 3)
        self.assertEqual(glue.jvm_arguments({}, 'apple', java), [])

    def test_a_build_without_the_agent_launches_without_it(self):
        self.built(agent=None)
        self.assertEqual(len(glue.jvm_arguments({}, 'winemetalgl', self.java())), 2)

    def test_a_java_that_cannot_load_agents_launches_without_it(self):
        self.built()
        self.assertEqual(len(glue.jvm_arguments({}, 'winemetalgl', self.java(instrument=False))), 2)

    def test_a_java_this_cannot_read_gets_the_agent(self):
        self.built()
        self.assertEqual(len(glue.jvm_arguments({}, 'winemetalgl', self.java(instrument=False, release=False))), 3)

    def test_a_changed_agent_stops_the_launch(self):
        self.built()
        java = self.java()
        (self.bundle / glue.AGENT).write_bytes(b'another jar')
        with self.assertRaisesRegex(RuntimeError, 'damaged'):
            glue.jvm_arguments({}, 'winemetalgl', java)
        (self.bundle / glue.AGENT).unlink()
        with self.assertRaisesRegex(RuntimeError, 'damaged'):
            glue.jvm_arguments({}, 'winemetalgl', java)


STAND_IN = '''package net.irisshaders.iris.gl.shader;
public class StandardMacros {
    static long wide = 123456789012L;
    public static String getOsString() {
        String name = System.getProperty("os.name").toLowerCase();
        return name.contains("mac") ? "MC_OS_MAC" : name.contains("linux") ? "MC_OS_LINUX" : "MC_OS_WINDOWS";
    }
    public static void main(String[] arguments) {
        System.out.println(getOsString() + " " + wide + " " + System.getProperty("os.name"));
    }
}
'''
OTHER = STAND_IN.replace('net.irisshaders.iris.gl.shader', 'net.example.shader')
# Distant Horizons' check for macOS, and the read buffer Minecraft 26.3 leaves off after a depth copy
DISTANT_HORIZONS = '''package com.seibel.distanthorizons.common.render.openGl.generic;
public class GlGenericObjectRenderer {
    enum EPlatform { WINDOWS, MACOS; static EPlatform get() { return MACOS; } }
    public static void main(String[] arguments) {
        System.out.println(EPlatform.get() == EPlatform.MACOS ? "no shader" : "shader");
    }
}
'''
ENCODER = '''package com.mojang.renderpearl.backend.opengl;
public class GlCommandEncoder {
    static class GlStateManager {
        static void _glReadBuffer(int buffer) { System.out.println("read buffer " + buffer); }
    }
    public static void main(String[] arguments) {
        System.out.println("before");
        GlStateManager._glReadBuffer(0);
        System.out.println("after");
    }
}
'''


@unittest.skipUnless(jdk(), 'needs a JDK')
class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = Path(cls.directory.name)
        cls.jar = build.agent(cls.root, cls.root / build.AGENT_JAR)
        for name, source in (('iris', STAND_IN), ('other', OTHER), ('horizons', DISTANT_HORIZONS), ('encoder', ENCODER)):
            file = cls.root / name / (re.search(r'public (?:final )?class (\w+)', source).group(1) + '.java')
            file.parent.mkdir()
            file.write_text(source)
            subprocess.run([jdk() / 'bin/javac', '--release', '8', '-Xlint:-options', '-d', cls.root / name, file],
                           check=True, capture_output=True)

    def run_class(self, folder, name, agent=True):
        command = [jdk() / 'bin/java'] + (['-javaagent:' + str(self.jar)] if agent else []) + ['-cp', self.root / folder, name]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines()

    def test_iris_tells_shader_packs_windows_and_java_still_sees_macos(self):
        lines = self.run_class('iris', 'net.irisshaders.iris.gl.shader.StandardMacros')
        self.assertIn('MC_OS_WINDOWS, not MC_OS_MAC', lines[0])
        self.assertEqual(lines[1], 'MC_OS_WINDOWS 123456789012 Mac OS X')

    def test_without_the_agent_it_is_macos(self):
        self.assertEqual(self.run_class('iris', 'net.irisshaders.iris.gl.shader.StandardMacros', agent=False),
                         ['MC_OS_MAC 123456789012 Mac OS X'])

    def test_other_classes_are_left_alone(self):
        self.assertEqual(self.run_class('other', 'net.example.shader.StandardMacros'), ['MC_OS_MAC 123456789012 Mac OS X'])

    def test_distant_horizons_makes_its_shader(self):
        name = 'com.seibel.distanthorizons.common.render.openGl.generic.GlGenericObjectRenderer'
        self.assertEqual(self.run_class('horizons', name, agent=False), ['no shader'])
        self.assertEqual(self.run_class('horizons', name)[1:], ['shader'])

    def test_a_depth_copy_leaves_the_read_buffer(self):
        name = 'com.mojang.renderpearl.backend.opengl.GlCommandEncoder'
        self.assertEqual(self.run_class('encoder', name, agent=False), ['before', 'read buffer 0', 'after'])
        self.assertEqual(self.run_class('encoder', name)[1:], ['before', 'after'])

    def test_the_jar_is_the_same_bytes_each_build(self):
        again = build.agent(self.root / 'again', self.root / 'again.jar')
        self.assertEqual(again.read_bytes(), self.jar.read_bytes())


if __name__ == '__main__':
    unittest.main()
