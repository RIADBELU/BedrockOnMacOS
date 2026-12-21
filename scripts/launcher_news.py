"""Official Bedrock and Java Edition changelogs and the launcher's editable news feed."""
from datetime import datetime, timedelta, timezone
import html
from html.parser import HTMLParser
import json
from pathlib import Path
from launcher_paths import ARTIFACTS
import re
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = {'release': 360001186971, 'preview': 360001185332}
BASE = 'https://feedback.minecraft.net'
# Java Edition's patch notes, as the Minecraft Launcher reads them: an index, and one file per version.
JAVA_BASE = 'https://launchercontent.mojang.com/v2/'
TTL = 15 * 60
# Windows 10 Edition builds are fixed versions: their changelogs don't change.
VERSION_TTL = 24 * 60 * 60


class ArticleText(HTMLParser):
    """Keep headings, paragraphs and lists; never execute publisher HTML."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.parts = []
        self.kind = 'paragraph'
        self.hidden = 0

    def flush(self):
        text = re.sub(r'\s+', ' ', ''.join(self.parts)).strip()
        if text:
            self.blocks.append({'kind': self.kind, 'text': text})
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'iframe'):
            self.hidden += 1
        if self.hidden:
            return
        if tag in ('p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'blockquote'):
            self.flush()
            self.kind = 'heading' if tag.startswith('h') else 'bullet' if tag == 'li' else 'paragraph'
        elif tag == 'br':
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'iframe'):
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in ('p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'blockquote'):
            self.flush()

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def fetch_document(url):
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'BedrockOnMacOS/0.5'})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('News response too large')
    return json.loads(data)


def fetch_json(url, key):
    articles = fetch_document(url)[key]
    if not isinstance(articles, list) or not all(isinstance(article, dict) for article in articles):
        raise ValueError('Invalid article list')
    return articles


def fetch_articles(edition):
    return fetch_json(f'{BASE}/api/v2/help_center/en-us/sections/{SECTIONS[edition]}/articles.json'
                      '?sort_by=created_at&sort_order=desc&per_page=30', 'articles')


def minecraft_article(edition):
    articles = fetch_articles(edition)
    candidates = [a for a in articles if not a.get('draft') and not a.get('outdated')
                  and re.search(r'\d+\.\d+', a.get('title', ''))
                  and (('preview' in a['title'].lower() or 'beta' in a['title'].lower())
                       if edition == 'preview' else 'bedrock' in a['title'].lower())]
    if not candidates:
        raise ValueError('No Bedrock changelog found')
    # by the date Mojang posted it: a drop's changelog is drafted (created) weeks before the drop
    return article_payload(max(candidates, key=lambda a: (published_at(a), a.get('created_at', ''))))


MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
          'november', 'december')


def published_at(article):
    """When Mojang published a changelog: its "Posted: 8 December 2026" line, at noon UTC so the day is the same
    across the Americas and Europe; else the article's created_at. Zendesk's created_at is when the draft was
    started, weeks early for drops, and edited_at moves with every correction."""
    created = article.get('created_at') or ''
    text = html.unescape(re.sub(r'<[^>]*>', ' ', article.get('body') or ''))
    match = re.search(r'Posted:\s*(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})', text[:4000])
    if not match or match.group(2).lower() not in MONTHS:
        return created
    try:
        posted = datetime(int(match.group(3)), MONTHS.index(match.group(2).lower()) + 1, int(match.group(1)), 12,
                          tzinfo=timezone.utc)
    except ValueError:
        return created
    try:
        drafted = datetime.fromisoformat(created.replace('Z', '+00:00'))
    except ValueError:
        drafted = None
    if drafted and drafted.tzinfo is None:
        drafted = drafted.replace(tzinfo=timezone.utc)
    # a mistyped year or month must not move a changelog far from when it was written
    if drafted and not drafted - timedelta(days=7) <= posted <= drafted + timedelta(days=120):
        return created
    return posted.strftime('%Y-%m-%dT%H:%M:%SZ')


def article_payload(article):
    parser = ArticleText()
    parser.feed(article.get('body') or '')
    parser.flush()
    if not parser.blocks:
        raise ValueError('Empty changelog')
    # Article IDs come from Mojang; construct the source URL on the official host.
    identifier = int(article['id'])
    summary = next((b['text'] for b in parser.blocks if b['kind'] == 'paragraph'
                    and len(b['text']) > 50 and not b['text'].startswith(('Posted:', 'Information on'))), '')
    return {'id': f'minecraft-{identifier}', 'title': article['title'],
            'summary': summary[:220] or 'Read the latest changes, fixes and features from Mojang Studios.',
            'publishedAt': published_at(article), 'source': 'Mojang Studios',
            'sourceUrl': f'{BASE}/hc/en-us/articles/{identifier}', 'blocks': parser.blocks}


def java_article():
    """The newest Java Edition release's patch notes (snapshots, pre-releases and release candidates are left out)."""
    entries = fetch_json(JAVA_BASE + 'javaPatchNotes.json', 'entries')
    releases = [e for e in entries if e.get('type') == 'release' and isinstance(e.get('title'), str)
                and isinstance(e.get('date'), str)
                and re.fullmatch(r'javaPatchNotes/[A-Za-z0-9._-]+\.json', e.get('contentPath') or '')]
    if not releases:
        raise ValueError('No Java Edition patch notes found')
    entry = max(releases, key=lambda e: e['date'])
    body = fetch_document(JAVA_BASE + entry['contentPath']).get('body')
    parser = ArticleText()
    parser.feed(body if isinstance(body, str) else '')
    parser.flush()
    if not parser.blocks:
        raise ValueError('Empty patch notes')
    summary = re.sub(r'\s+', ' ', entry.get('shortText') or '').strip() if isinstance(entry.get('shortText'), str) else ''
    return {'id': 'java-' + re.sub(r'[^A-Za-z0-9._-]', '-', str(entry.get('version') or entry['title'])),
            'title': entry['title'],
            'summary': summary[:220] or 'Read the latest changes, fixes and features from Mojang Studios.',
            # whole seconds: the launcher's date parser does not take fractions
            'publishedAt': re.sub(r'\.\d+(?=Z|[+-]\d\d:?\d\d$)', '', entry['date']), 'source': 'Mojang Studios',
            'sourceUrl': f'{BASE}/hc/en-us/sections/{SECTIONS["release"]}', 'blocks': parser.blocks}


def version_key(version):
    """The changelog version for a Windows 10 Edition build: its first three numbers (1.21.51.1 is 1.21.51,
    0.16.1.0 is 0.16.1)."""
    parts = re.fullmatch(r'(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:\.\d{1,6})?', version or '')
    if not parts:
        raise RuntimeError('Invalid Windows 10 Edition version.')
    return '.'.join(str(int(p)) for p in parts.groups())


# Titles of changelogs that are not for Windows 10 Edition releases.
OTHER_PLATFORMS = ('java', 'beta', 'preview', 'ios only', 'ps4 only', 'android only', 'google play only',
                   'xbox one only', 'switch only', 'gear vr only')


def uwp_article(version):
    """Mojang's changelog for one Windows 10 Edition version: 'Minecraft - 1.21.51 (Bedrock)' and the like, or
    'MCPE/WIN 10/Gear VR - 0.16.1' for the 0.x builds. LookupError when Mojang has none."""
    key = version_key(version)
    results = fetch_json(f'{BASE}/api/v2/help_center/articles/search.json?'
                         + urllib.parse.urlencode({'query': key, 'per_page': 25}), 'results')
    # the version as a whole number: 1.21.51, not 1.21.510 or the 1.21.51.20 beta
    whole = re.compile(r'(?<![\d.])' + re.escape(key) + r'(?!\.?\d)')
    candidates = [a for a in results if a.get('section_id') in SECTIONS.values()
                  and not a.get('draft') and isinstance(a.get('title'), str) and whole.search(a['title'])
                  and not any(word in a['title'].lower() for word in OTHER_PLATFORMS)]
    if not candidates:
        raise LookupError(key)
    # the release section's article first, then one naming Windows 10
    return article_payload(min(candidates, key=lambda a: (a.get('section_id') != SECTIONS['release'],
                                                         'win' not in a['title'].lower(), a.get('created_at', ''))))


def no_changelog(key):
    """The card for a Windows 10 Edition version Mojang published no changelog for (0.14.2, 1.0.0 and others)."""
    text = ('Mojang didn\'t publish release notes for Minecraft for Windows 10 ' + key + ' on its changelog site. '
            'Its changelogs start with later versions.')
    return {'id': 'uwp-no-changelog-' + key, 'title': 'Minecraft for Windows 10 ' + key, 'summary': text,
            'publishedAt': '', 'source': 'Blockintosh',
            'sourceUrl': f'{BASE}/hc/en-us/search?' + urllib.parse.urlencode({'query': key}),
            'blocks': [{'kind': 'paragraph', 'text': text}]}


def latest(edition='release', force=False, cache_dir=None, version=None):
    if edition not in SECTIONS and edition not in ('uwp', 'java'):
        raise RuntimeError('Invalid news edition.')
    name = 'uwp-' + version_key(version) if edition == 'uwp' else edition
    cache = (Path(cache_dir) if cache_dir else ARTIFACTS / 'launcher/news') / f'{name}.json'
    ttl = VERSION_TTL if edition == 'uwp' else TTL
    saved = None
    try:
        saved = json.loads(cache.read_text())
        if not isinstance(saved.get('article'), dict) or not saved['article'].get('blocks'):
            saved = None
        if saved and not isinstance(saved.get('fetchedAt'), (int, float)):
            saved = None
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    stale = False
    message = None
    if saved and not force and time.time() - saved.get('fetchedAt', 0) < ttl:
        article = saved['article']
    else:
        try:
            article = (uwp_article(version) if edition == 'uwp' else java_article() if edition == 'java'
                       else minecraft_article(edition))
        except LookupError:
            article = no_changelog(version_key(version))
        except (OSError, ValueError, KeyError, TypeError):
            article = saved['article'] if saved else None
            stale = saved is not None
            message = ('Showing saved changelog. Could not check for newer news.' if stale
                       else 'Could not load Minecraft news. Check your connection and try again.')
        else:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                # Unique temporary file, then atomic replace: simultaneous views cannot truncate the cache.
                from tempfile import NamedTemporaryFile
                with NamedTemporaryFile(mode='w', dir=cache.parent, delete=False) as output:
                    json.dump({'fetchedAt': time.time(), 'article': article}, output)
                    temporary = Path(output.name)
                temporary.replace(cache)
            except OSError:
                pass  # News remains readable when the cache is unwritable.
    launcher = json.loads((ROOT / 'news/launcher.json').read_text())
    return {'minecraft': article, 'launcher': launcher, 'stale': stale, 'message': message}
