"""Distant Horizons warns about Java's G1 garbage collector: installations with it start on ZGC where Java has it."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_java_launch as launch
import launcher_java_meta as meta


class CollectorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.mods = self.root / 'minecraft/mods'
        self.mods.mkdir(parents=True)

    def arguments(self, major, given=()):
        home = self.root / ('jre' + str(major))
        (home / 'bin').mkdir(parents=True, exist_ok=True)
        (home / 'release').write_text('JAVA_VERSION="' + str(major) + '.0.1"\n')
        return launch.collector_arguments({}, home / 'bin/java', self.root / 'minecraft', list(given))

    def add_mod(self, name='DistantHorizons-3.4.1-1.21.1-fabric-neoforge.jar'):
        (self.mods / name).write_bytes(b'')

    def test_zgc_with_the_mod(self):
        self.add_mod()
        self.assertEqual(self.arguments(21), ['-XX:+UseZGC', '-XX:+ZGenerational'])
        self.assertEqual(self.arguments(25), ['-XX:+UseZGC'])

    def test_older_java_keeps_its_collector(self):
        self.add_mod()
        self.assertEqual(self.arguments(17), [])

    def test_nothing_without_the_mod_or_with_it_turned_off(self):
        self.assertEqual(self.arguments(21), [])
        self.add_mod('DistantHorizons-3.4.1-1.21.1-fabric-neoforge.jar.disabled')
        self.assertEqual(self.arguments(21), [])

    def test_a_chosen_collector_stays(self):
        self.add_mod()
        self.assertEqual(self.arguments(21, ['-XX:+UseG1GC']), [])
        self.assertEqual(self.arguments(21, ['-XX:+UseShenandoahGC']), [])


class LibraryNameTests(unittest.TestCase):
    def test_extensions_of_two_parts(self):
        # NeoForge 1.21.10 and 1.21.11 could not be installed
        self.assertEqual(meta.maven_path('net.neoforged:neoform:1.21.11-20251209.172050:mappings@tsrg.lzma'),
                         'net/neoforged/neoform/1.21.11-20251209.172050/neoform-1.21.11-20251209.172050-mappings.tsrg.lzma')

    def test_names_that_leave_the_folder_are_refused(self):
        for name in ('a:b:1@../x', 'a:b:1@x/y', 'a:b:1@.', 'a:b:1@x..y', '..:b:1'):
            with self.assertRaises(RuntimeError):
                meta.maven_path(name)


if __name__ == '__main__':
    unittest.main()
