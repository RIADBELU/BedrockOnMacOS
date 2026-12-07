#!/usr/bin/env python3
"""Packs a signed Blockintosh app into a disk image that opens on a drag-to-Applications window.

The window shows the app beside an Applications shortcut over assets/dmg/background.tiff (from
scripts/render-dmg-background.swift), so a player drags one onto the other to install. dmgbuild writes the window's
layout (.DS_Store) itself, without Finder or AppleScript, so it works on a headless runner.

    python3 scripts/build-dmg.py work/build/Blockintosh.app --output work/publish/Blockintosh-0.7.1-build85.dmg

The image is compressed with LZFSE (ULFO). Signing and notarizing it are the caller's: the release workflow signs it
with the Developer ID identity, notarizes it and staples the ticket. dmgbuild comes from scripts/dmg-requirements.txt,
pinned by hash.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKGROUND = ROOT / 'assets' / 'dmg' / 'background.tiff'
# The window and the two icon centres, in points from its top left; scripts/render-dmg-background.swift draws to these.
WINDOW = (660, 400)
APP_POSITION = (170, 200)
APPLICATIONS_POSITION = (490, 200)
ICON_SIZE = 128


def image_size(app):
    """The writable image's size: the app's files plus a fifth and 256 MB. dmgbuild's own estimate (the files plus
    128 MB) runs out of room on APFS for an app of Blockintosh's size; the unused space compresses away."""
    total = 0
    for directory, _, files in os.walk(app):
        total += 4096
        for name in files:
            total += -(-os.lstat(os.path.join(directory, name)).st_size // 4096) * 4096
    return f'{(total + total // 5) // 2**20 + 256}M'


def settings(app, volume_name):
    return {
        'format': 'ULFO',
        'filesystem': 'APFS',
        'size': image_size(app),
        'files': [str(app)],
        'symlinks': {'Applications': '/Applications'},
        'icon_locations': {app.name: APP_POSITION, 'Applications': APPLICATIONS_POSITION},
        'background': str(BACKGROUND),
        'window_rect': ((200, 120), WINDOW),
        'default_view': 'icon-view',
        'show_status_bar': False,
        'show_tab_view': False,
        'show_toolbar': False,
        'show_pathbar': False,
        'show_sidebar': False,
        'icon_size': ICON_SIZE,
        'text_size': 13,
        'show_icon_preview': False,
        'include_icon_view_settings': True,
        'include_list_view_settings': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('app', type=Path, help='The signed (and notarized, stapled) .app to pack')
    parser.add_argument('--output', type=Path, required=True, help='The .dmg to write')
    parser.add_argument('--volume-name', help="The mounted volume's name (default: the app's file name, as Blockintosh Intel)")
    args = parser.parse_args()

    app = args.app.resolve()
    if app.suffix != '.app' or not (app / 'Contents' / 'Info.plist').is_file():
        raise SystemExit(f'{args.app} is not an app bundle.')
    if args.output.suffix != '.dmg':
        raise SystemExit(f'{args.output} must end in .dmg.')
    if not BACKGROUND.is_file():
        raise SystemExit(f'{BACKGROUND} is missing; run scripts/render-dmg-background.swift assets/dmg.')
    try:
        import dmgbuild
    except ImportError:
        raise SystemExit('dmgbuild is not installed: pip install --require-hashes -r scripts/dmg-requirements.txt')

    volume = args.volume_name or app.stem
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.unlink(missing_ok=True)
    dmgbuild.build_dmg(str(args.output), volume, settings=settings(app, volume))
    print(f'{args.output}: {app.name} on the volume {volume!r} ({args.output.stat().st_size} bytes)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
