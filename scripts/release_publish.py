#!/usr/bin/env python3
"""Prepare a release's public files for multision/blockintosh-releases.

From release.json and news/launcher.json this writes, in a checkout of the releases repository:
- updates/<stem>.html, the release notes Sparkle shows, and updates/<stem>.json, the launcher's own copy;
- a new first <item> in updates/appcast.xml for the Sparkle-signed zip, with the deltas from release_deltas.py;
and, in --out, release-body.md (the GitHub release text) and release.env (tag, title, stem) for the workflow.

With --intel, after that: Blockintosh Intel's zip (Blockintosh-Intel-<version>-build<build>.zip, in the same release)
as the first <item> of its own feed, updates/appcast-intel.xml, which Blockintosh Intel.app reads, and a line in
release-body.md pointing players at the two disk images (scripts/build-dmg.py), which they install from.
"""
import argparse
from email.utils import format_datetime
from datetime import datetime
import html
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_deltas import sign, verify_signature, SPARKLE_BIN  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = 'multision/blockintosh-releases'
STYLE = ('body{font:14px/1.6 -apple-system,BlinkMacSystemFont,sans-serif;max-width:780px;margin:36px auto;'
         'padding:0 24px;color:#202324}h1{font-size:25px;line-height:1.2}h2{font-size:17px;margin-top:28px}'
         '@media(prefers-color-scheme:dark){body{background:#111114;color:#e8eeec}h2{color:#cce8e0}}')


def identity(release):
    channel = release['channel']
    stem = f"Blockintosh-{release['version']}-build{release['build']}"
    tag = f"v{release['version']}-{channel}.{release['build']}"
    title = f"Blockintosh {release['version']} {channel.capitalize()} · Build {release['build']}"
    return stem, tag, title


def intel_stem(stem):
    return stem.replace('Blockintosh-', 'Blockintosh-Intel-', 1)


INTEL_APPCAST = ("<?xml version='1.0' encoding='utf-8'?>\n"
                 '<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0">\n'
                 '  <channel>\n    <title>Blockintosh</title>\n  </channel>\n</rss>\n')


def notes_html(news):
    escape = html.escape
    parts = ['<!doctype html><html lang="en"><head><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             f"<title>{escape(news['title'])}</title><style>{STYLE}</style></head><body>",
             f"<h1>{escape(news['title'])}</h1><p>{escape(news['summary'])}</p>"]
    for block in news['blocks']:
        text = escape(block['text'])
        parts.append({'heading': f'<h2>{text}</h2>', 'bullet': f'<p class="bullet">• {text}</p>'}
                     .get(block['kind'], f'<p>{text}</p>'))
    return ''.join(parts) + '</body></html>\n'


def notes_markdown(news):
    lines = [news['summary']]
    for block in news['blocks']:
        lines.append({'heading': '## ' + block['text'], 'bullet': '- ' + block['text']}.get(block['kind'], block['text']))
    return '\n\n'.join(lines) + '\n'


def appcast_item(release, news, title, url, length, signature, deltas, hardware='arm64', notes=None):
    published = datetime.fromisoformat(news['publishedAt'].replace('Z', '+00:00'))
    item = ['    <item>',
            f'      <title>{html.escape(title, quote=False)}</title>',
            f'      <pubDate>{format_datetime(published)}</pubDate>',
            f"      <sparkle:version>{release['build']}</sparkle:version>",
            f"      <sparkle:shortVersionString>{release['version']}</sparkle:shortVersionString>",
            f"      <sparkle:minimumSystemVersion>{release['minimumMacOS']}</sparkle:minimumSystemVersion>",
            *([f'      <sparkle:hardwareRequirements>{hardware}</sparkle:hardwareRequirements>'] if hardware else []),
            f'      <sparkle:releaseNotesLink>https://raw.githubusercontent.com/{REPOSITORY}/main/updates/'
            f'{notes or url.rsplit("/", 1)[1].removesuffix(".zip")}.html</sparkle:releaseNotesLink>',
            f'      <enclosure url="{url}" length="{length}" type="application/octet-stream" '
            f'sparkle:edSignature="{signature}" />']
    return '\n'.join(item) + '\n' + (deltas or '') + '    </item>\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--zip', type=Path, required=True, help='The notarized release zip')
    parser.add_argument('--app', type=Path, required=True, help='The notarized app (its SUPublicEDKey checks the signature)')
    parser.add_argument('--deltas', type=Path, help='deltas.xml from release_deltas.py')
    parser.add_argument('--releases', type=Path, required=True, help='Checkout of multision/blockintosh-releases')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--ed-key-file', type=Path, help='Exported Sparkle private key (else the login keychain)')
    parser.add_argument('--sparkle-bin', type=Path, default=SPARKLE_BIN)
    parser.add_argument('--intel', action='store_true', help="Blockintosh Intel's zip and app, for appcast-intel.xml")
    args = parser.parse_args()
    if args.intel:
        return publish_intel(args)

    release = json.loads((ROOT / 'release.json').read_text())
    news_bytes = (ROOT / 'news/launcher.json').read_bytes()
    news = json.loads(news_bytes)
    stem, tag, title = identity(release)
    if news['title'] != title:
        raise SystemExit(f"news/launcher.json is titled {news['title']!r}; release.json makes this {title!r}.")
    if args.zip.name != stem + '.zip':
        raise SystemExit(f'Expected {stem}.zip, got {args.zip.name}.')
    import plistlib
    info = plistlib.loads((args.app / 'Contents/Info.plist').read_bytes())
    if str(info['CFBundleVersion']) != str(release['build']) or info['CFBundleShortVersionString'] != release['version']:
        raise SystemExit('The app is not the build release.json describes.')
    public_key = (args.releases / 'sparkle-public-key.txt').read_text().strip()
    if info.get('SUPublicEDKey') != public_key:
        raise SystemExit('The app\'s SUPublicEDKey is not the published Sparkle key.')

    appcast_path = args.releases / 'updates/appcast.xml'
    appcast = appcast_path.read_text()
    if re.search(rf"<sparkle:version>{re.escape(str(release['build']))}</sparkle:version>", appcast):
        raise SystemExit(f"The appcast already has build {release['build']}.")
    signature, length = sign(args.sparkle_bin, args.zip, args.ed_key_file)
    verify_signature(args.zip, signature, public_key)
    url = f'https://github.com/{REPOSITORY}/releases/download/{tag}/{stem}.zip'
    deltas = args.deltas.read_text() if args.deltas and args.deltas.is_file() else ''
    if deltas and '<enclosure ' not in deltas:
        deltas = ''
    item = appcast_item(release, news, title, url, length, signature, deltas)
    anchor = '    <title>Blockintosh</title>\n'
    if anchor not in appcast:
        raise SystemExit('The appcast channel title is missing.')
    appcast_path.write_text(appcast.replace(anchor, anchor + item, 1))

    updates = args.releases / 'updates'
    (updates / (stem + '.html')).write_text(notes_html(news))
    (updates / (stem + '.json')).write_bytes(news_bytes)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'release-body.md').write_text(notes_markdown(news))
    (args.out / 'release.env').write_text(f'RELEASE_TAG={tag}\nRELEASE_TITLE={title}\nRELEASE_STEM={stem}\n')
    shutil.copy2(appcast_path, args.out / 'appcast.xml')
    print(f'{title}: {stem}.zip signed ({length} bytes), appcast item added for tag {tag}')


def publish_intel(args):
    """Blockintosh Intel's item, in its own feed; the release notes and tag are the release's own."""
    release = json.loads((ROOT / 'release.json').read_text())
    news = json.loads((ROOT / 'news/launcher.json').read_bytes())
    stem, tag, title = identity(release)
    if args.zip.name != intel_stem(stem) + '.zip':
        raise SystemExit(f'Expected {intel_stem(stem)}.zip, got {args.zip.name}.')
    import plistlib
    info = plistlib.loads((args.app / 'Contents/Info.plist').read_bytes())
    if (str(info['CFBundleVersion']) != str(release['build']) or info['CFBundleShortVersionString'] != release['version']
            or info.get('LSArchitecturePriority') != ['x86_64']):
        raise SystemExit('The app is not the Blockintosh Intel build release.json describes.')
    public_key = (args.releases / 'sparkle-public-key.txt').read_text().strip()
    if info.get('SUPublicEDKey') != public_key or not info.get('SUFeedURL', '').endswith('/updates/appcast-intel.xml'):
        raise SystemExit("The app's Sparkle key or feed is not Blockintosh Intel's.")
    appcast_path = args.releases / 'updates/appcast-intel.xml'
    appcast = appcast_path.read_text() if appcast_path.is_file() else INTEL_APPCAST
    if re.search(rf"<sparkle:version>{re.escape(str(release['build']))}</sparkle:version>", appcast):
        raise SystemExit(f"The Intel appcast already has build {release['build']}.")
    signature, length = sign(args.sparkle_bin, args.zip, args.ed_key_file)
    verify_signature(args.zip, signature, public_key)
    url = f'https://github.com/{REPOSITORY}/releases/download/{tag}/{args.zip.name}'
    # no hardware requirement: Sparkle's is arm64 alone, and this feed is the Intel app's own
    item = appcast_item(release, news, title, url, length, signature, '', hardware=None, notes=stem)
    anchor = '    <title>Blockintosh</title>\n'
    if anchor not in appcast:
        raise SystemExit('The Intel appcast channel title is missing.')
    appcast_path.parent.mkdir(parents=True, exist_ok=True)
    appcast_path.write_text(appcast.replace(anchor, anchor + item, 1))
    args.out.mkdir(parents=True, exist_ok=True)
    body = args.out / 'release-body.md'
    if body.is_file():
        # players install from the disk images; the zips are Sparkle's update payloads
        body.write_text(body.read_text() + f'\n**Download:** {stem}.dmg for Apple-silicon Macs, or '
                        f'{intel_stem(stem)}.dmg (Blockintosh Intel) for Intel Macs, macOS {release["minimumMacOS"]} '
                        'or later. Open it and drag the app to Applications.\n')
    shutil.copy2(appcast_path, args.out / 'appcast-intel.xml')
    print(f'{title}: {args.zip.name} signed ({length} bytes), Intel appcast item added for tag {tag}')


if __name__ == '__main__':
    main()
