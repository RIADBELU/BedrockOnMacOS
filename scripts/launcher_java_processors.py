"""Forge's and NeoForge's installer steps, run on the Mac as the Modrinth App runs them.

Since 1.13, Forge (and NeoForge after it) doesn't ship a ready game: its installer runs "processors", small Java
tools that split Mojang's client jar, rename it to Forge's mappings and apply Forge's binary patches, writing the
patched client into the libraries folder, where the loader finds it at launch. Modrinth's launcher metadata
(launcher_java_meta.py) carries each version's processors and the data they use, with the installer's own files
(the binary patches) published on Modrinth's Maven, so the installer jar itself is never downloaded or run.

Each processor is `java -cp <its jar and classpath> <its jar's Main-Class> <args>`, with these replaced in its
arguments: [group:artifact:version:classifier@ext] by that library's path, and {KEY} by the version's data (itself a
library, or a 'literal'), plus SIDE, MINECRAFT_JAR, MINECRAFT_VERSION, ROOT and LIBRARY_DIR. Only the client's
processors run. A processor that names outputs with SHA-1s is skipped when they already match, and its outputs are
checked once it has run.
"""
import re
import subprocess
import zipfile
from pathlib import Path

import launcher_java_http as http
import launcher_java_meta as meta

TOKEN = re.compile(r'\{([A-Z0-9_]+)\}')
TIMEOUT = 15 * 60


def needed(info):
    """Whether this version has installer steps to run (Forge and NeoForge from 1.13 on)."""
    return any(not p.get('sides') or 'client' in p['sides'] for p in info.get('processors') or [])


def _library(name):
    return meta.LIBRARIES / meta.maven_path(name)


def data(info, root):
    """{KEY: value} for the client: libraries become paths, 'literals' lose their quotes."""
    jar_id = meta.checked_version_id(info.get('inheritsFrom') or info['id'])
    values = {}
    for key, entry in (info.get('data') or {}).items():
        value = str((entry or {}).get('client') or '')
        if value.startswith('[') and value.endswith(']'):
            value = str(_library(value[1:-1]))
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        elif value.startswith('/'):
            raise RuntimeError('This mod loader needs a file from its installer that Modrinth doesn\'t publish: ' + value)
        values[key] = value
    values.update(SIDE='client', MINECRAFT_JAR=str(meta.VERSIONS / jar_id / (jar_id + '.jar')),
                  MINECRAFT_VERSION=jar_id, ROOT=str(root), LIBRARY_DIR=str(meta.LIBRARIES))
    return values


def _replace(text, values):
    if text.startswith('[') and text.endswith(']'):
        return str(_library(text[1:-1]))

    def one(match):
        if match.group(1) not in values:
            raise RuntimeError('A mod loader installer step names data Blockintosh doesn\'t have: ' + match.group(1))
        return values[match.group(1)]
    return TOKEN.sub(one, text)


def main_class(jar):
    with zipfile.ZipFile(jar) as archive:
        manifest = archive.read('META-INF/MANIFEST.MF').decode('utf-8', 'replace')
    # (a header's value can continue on the next line, after one space)
    manifest = manifest.replace('\r\n', '\n').replace('\n ', '')
    for line in manifest.splitlines():
        if line.startswith('Main-Class:'):
            return line.split(':', 1)[1].strip()
    raise RuntimeError('A mod loader installer step has no main class: ' + Path(jar).name)


def _outputs(processor, values):
    return {Path(_replace(path, values)): _replace(digest, values).lower()
            for path, digest in (processor.get('outputs') or {}).items()}


def _done(outputs):
    return bool(outputs) and all(path.is_file() and http.matches(path, sha1=digest) for path, digest in outputs.items())


def run(info, java, root, emit=None):
    """Run the client's installer steps with java; root is the game folder (ROOT, used by server steps only)."""
    emit = emit or (lambda event: None)
    values = data(info, root)
    steps = [p for p in info.get('processors') or [] if not p.get('sides') or 'client' in p['sides']]
    for number, processor in enumerate(steps, 1):
        outputs = _outputs(processor, values)
        if _done(outputs):
            continue
        jar = _library(processor['jar'])
        classpath = [str(_library(name)) for name in processor.get('classpath') or []] + [str(jar)]
        missing = [path for path in classpath if not Path(path).is_file()]
        if missing:
            raise RuntimeError('A mod loader installer step is missing ' + Path(missing[0]).name + '. Repair and try again.')
        arguments = [_replace(str(arg), values) for arg in processor.get('args') or []]
        tool = processor['jar'].split(':')[1]
        emit({'type': 'progress', 'message': 'Setting up the mod loader (' + str(number) + ' of ' + str(len(steps)) +
              ', ' + tool + ')…'})
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = subprocess.run([str(java), '-cp', ':'.join(classpath), main_class(jar)] + arguments,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=TIMEOUT, cwd=str(meta.LIBRARIES))
        except subprocess.TimeoutExpired:
            raise RuntimeError('Setting up the mod loader took too long (' + tool + ').') from None
        if result.returncode:
            tail = result.stdout.decode('utf-8', 'replace').strip().splitlines()[-12:]
            print('\n'.join(tail), flush=True)
            raise RuntimeError('Setting up the mod loader failed at ' + tool + ' (exit ' + str(result.returncode) + ').')
        for path, digest in outputs.items():
            if not http.matches(path, sha1=digest):
                path.unlink(missing_ok=True)
                raise RuntimeError('Setting up the mod loader made a file that doesn\'t match Forge\'s: ' + path.name)
    patched = values.get('PATCHED')
    if patched and not Path(patched).is_file():
        raise RuntimeError('Setting up the mod loader didn\'t make the patched game.')


def complete(info, root=None):
    """Whether the installer steps have made what the game needs (the patched client, where there is one)."""
    if not needed(info):
        return True
    try:
        patched = data(info, root or meta.JAVA).get('PATCHED')
    except RuntimeError:
        return False
    return not patched or Path(patched).is_file()
