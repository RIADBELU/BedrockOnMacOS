"""CurseForge for Java Edition installations, through the Blockintosh CurseForge proxy.

CurseForge's API needs a key, which the proxy (a Cloudflare worker run for Blockintosh) adds, so the launcher holds
none. Search takes the installation's game version (and, for mods, its loader). A file comes from CurseForge's CDN
and is checked against the SHA-1 CurseForge lists for it. Some authors turn off downloads outside CurseForge's own
site: those files have no download address, and the player is sent to the project's page instead.

Projects are kept as 'cf:<id>' in the content manifest, so they never mix with Modrinth's project IDs.
"""
import re
import urllib.parse

import launcher_java_http as http

API = 'https://cf-proxy.djkiid-mason.workers.dev'
PREFIX = 'cf:'
PROJECT = re.compile(r'^cf:[0-9]{1,10}$')
# kind: CurseForge class
TYPES = {'mod': 'mods', 'resourcepack': 'resourcepacks', 'shader': 'shaders'}
# the launcher's sort: CurseForge's
SORTS = {'relevance': 'relevancy', 'downloads': 'downloads', 'follows': 'popularity', 'newest': 'released',
         'updated': 'updated'}
REQUIRED = 3
RELEASE = 1


class Blocked(RuntimeError):
    """The author allows downloads only on CurseForge's site."""

    def __init__(self, title, url):
        super().__init__(title + '\'s author allows downloads only on CurseForge\'s site. Open its page to download it.')
        self.url = url


def number(project):
    if not PROJECT.match(str(project)):
        raise RuntimeError('That CurseForge project could not be found.')
    return project[len(PREFIX):]


def _get(path, **parameters):
    query = urllib.parse.urlencode({key: value for key, value in parameters.items() if value not in (None, '')})
    return http.fetch_json(API + path + ('?' + query if query else ''))


def _search_loader(kind, loader):
    # Quilt runs Fabric mods, and CurseForge tags most of them Fabric only
    return ('fabric' if loader == 'quilt' else loader) if kind == 'mod' else None


def search(record, kind, query, offset, sort, limit):
    size = max(1, min(50, int(limit)))
    page = max(0, int(offset)) // size
    result = _get('/java/search', q=str(query)[:200], type=TYPES[kind], version=record['game'],
                  loader=_search_loader(kind, record['loader']), sort=SORTS.get(sort, 'relevancy'),
                  order='desc', page=page, pageSize=size)
    hits = []
    for hit in (result or {}).get('results') or []:
        if not isinstance(hit, dict) or not isinstance(hit.get('id'), int):
            continue
        icon, url = hit.get('thumbnailUrl'), hit.get('websiteUrl')
        hits.append({'id': PREFIX + str(hit['id']), 'slug': hit.get('slug'), 'title': str(hit.get('name') or '')[:120],
                     'description': str(hit.get('summary') or '')[:400], 'author': hit.get('author'),
                     'downloads': hit.get('downloads') or 0, 'follows': 0,
                     'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
                     'url': url if isinstance(url, str) and url.startswith('https://www.curseforge.com/') else None,
                     'categories': [c for c in hit.get('categories') or [] if isinstance(c, str)][:6],
                     'updated': hit.get('dateModified')})
    return {'total': int((result or {}).get('total') or 0), 'offset': page * size, 'hits': hits}


def details(project):
    value = (_get('/project/' + number(project)) or {}).get('data') or {}
    icon = (value.get('logo') or {}).get('thumbnailUrl')
    url = (value.get('links') or {}).get('websiteUrl')
    return {'title': str(value.get('name') or project)[:120],
            'icon': icon if isinstance(icon, str) and http.allowed(icon) else None,
            'url': url if isinstance(url, str) and url.startswith('https://www.curseforge.com/') else None}


def _files(project, game, loader):
    listed = (_get('/java/project/' + number(project) + '/files', version=game, loader=loader) or {}).get('data')
    return [f for f in listed or [] if isinstance(f, dict) and f.get('isAvailable', True)]


def newest(project, record, kind):
    """CurseForge's newest file for the installation, preferring releases, as the launcher's release record."""
    if kind == 'mod':
        loaders = ['quilt', 'fabric'] if record['loader'] == 'quilt' else [record['loader']]
        files = next((found for found in (_files(project, record['game'], loader) for loader in loaders) if found), [])
    else:
        files = _files(project, record['game'], None) or _files(project, None, None)
    files.sort(key=lambda f: str(f.get('fileDate') or ''), reverse=True)
    chosen = next((f for f in files if f.get('releaseType') == RELEASE), files[0] if files else None)
    return _release(project, chosen) if chosen else None


def _release(project, item):
    name = str(item.get('fileName') or '')
    sha1 = next((h.get('value') for h in item.get('hashes') or [] if isinstance(h, dict) and h.get('algo') == 1), None)
    if not isinstance(sha1, str) or not re.match(r'^[0-9a-f]{40}$', sha1.lower()):
        raise RuntimeError('CurseForge listed a file Blockintosh cannot verify.')
    url = item.get('downloadUrl')
    if not url:
        url = (_get('/project/' + number(project) + '/files/' + str(int(item['id'])) + '/download-url') or {}).get('data')
    if not url:
        info = details(project)
        raise Blocked(info['title'], info['url'])
    return {'project': project, 'version': str(item.get('displayName') or name)[:120], 'file': name, 'url': url,
            'hashes': {'sha1': sha1.lower()}, 'size': item.get('fileLength'),
            'dependencies': [(PREFIX + str(d['modId']), None) for d in item.get('dependencies') or []
                             if isinstance(d, dict) and d.get('relationType') == REQUIRED and isinstance(d.get('modId'), int)]}
