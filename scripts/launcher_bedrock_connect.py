"""Bedrock Edition joins a server on start: the game's own protocol activation, minecraft://connect/?serverUrl=…&serverPort=…,
passed to the game as its launch argument (as the Editor's minecraft://creator/?Editor=true is, wine-handoff.py)."""
import re
from urllib.parse import parse_qs, urlsplit

DEFAULT_PORT = 19132
HOST = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})')
SCHEMES = ('minecraft', 'minecraft-preview')


def address(text):
    """(host, port) from 'host' or 'host:port', checked; anything else is refused."""
    text = (text or '').strip()
    host, _, port = text.partition(':')
    if not HOST.fullmatch(host) or (port and not (port.isdigit() and 0 < int(port) < 65536)) or text.count(':') > 1:
        raise RuntimeError('That server address can\'t be joined: ' + text)
    return host, int(port) if port else DEFAULT_PORT


def uri(text, scheme='minecraft'):
    if scheme not in SCHEMES:
        raise RuntimeError('Unknown Minecraft scheme: ' + scheme)
    host, port = address(text)
    return scheme + '://connect/?serverUrl=' + host + '&serverPort=' + str(port)


def valid_uri(text):
    """Only a link uri() makes reaches the game's command line."""
    parts = urlsplit(text or '')
    query = parse_qs(parts.query)
    try:
        return (parts.scheme in SCHEMES and parts.netloc == 'connect' and parts.path == '/'
                and set(query) == {'serverUrl', 'serverPort'}
                and uri(query['serverUrl'][0] + ':' + query['serverPort'][0], parts.scheme) == text)
    except (RuntimeError, IndexError):
        return False
