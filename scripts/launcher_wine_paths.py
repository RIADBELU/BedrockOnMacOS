"""Give Wine a stable prefix path without Windows-normalized components."""
import hashlib
import os
from pathlib import Path
import stat

ALIAS_ROOT = Path('/private/tmp') / ('blockintosh-wine-' + str(os.getuid()))

def wine_prefix(path):
    """Alias only affected prefixes; never move or copy player data.

    Wine's DOS path conversion strips trailing dots/spaces from Unix path
    components, including the macOS home directory, breaking kernel32 loading.
    Do not resolve the returned alias again before passing it to Wine.
    """
    prefix = Path(path).expanduser().resolve()
    if not any(part.endswith(('.', ' ')) for part in prefix.parts):
        return prefix
    root = ALIAS_ROOT
    root.mkdir(mode=0o700, exist_ok=True)
    metadata = root.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise RuntimeError('The private Wine path alias directory is unsafe: ' + str(root))
    alias = root / hashlib.sha256(os.fsencode(prefix)).hexdigest()
    # Create the real directory first: Wine must be able to stat the alias.
    prefix.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        alias.symlink_to(prefix, target_is_directory=True)
    except FileExistsError:
        if not alias.is_symlink() or os.readlink(alias) != str(prefix):
            raise RuntimeError('The Wine prefix path alias points to unexpected data.') from None
    return alias


def profile_prefix(path):
    """The profile's own prefix directory, for a path that may be wine_prefix()'s alias.

    Wine is given the alias. Whatever checks a file against the profile it belongs to
    (the shared library, data recovery, backups) needs the directory the alias stands
    for: those checks compare paths, and the alias is neither inside the profile nor
    spelled like it. Only an alias made here is followed, and only to the directory it
    was made for; any other path, linked or not, comes back as given, so a linked
    prefix is still seen and refused by those checks.
    """
    path = Path(path).expanduser().absolute()
    if path.parent != ALIAS_ROOT or not path.is_symlink():
        return path
    target = Path(os.readlink(path))
    if not target.is_absolute() or path.name != hashlib.sha256(os.fsencode(target)).hexdigest():
        raise RuntimeError('The Wine prefix path alias points to unexpected data.')
    return target
