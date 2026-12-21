"""Render author descriptions as inert, allowlisted HTML for the native project view.

macOS ships libcmark-gfm (the CommonMark/GFM parser). Resolve it only when
rendering Markdown, so a missing parser cannot break project discovery.
"""
import ctypes
import html
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit


def markdown_html(source):
    """Convert CommonMark and GFM extensions, including author HTML."""
    lib = ctypes.CDLL('/usr/lib/libcmark-gfm.dylib')
    ptr, integer, string = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p

    def function(name, args, result):
        func = getattr(lib, name)
        func.argtypes = args
        func.restype = result
        return func

    class Allocator(ctypes.Structure):
        _fields_ = [('calloc', ptr), ('realloc', ptr), ('free', ctypes.CFUNCTYPE(None, ptr))]

    function('cmark_gfm_core_extensions_ensure_registered', [], None)()
    # CMARK_OPT_UNSAFE allows author HTML; our allowlist sanitizes ALL output below.
    options = 1 << 17
    parser = function('cmark_parser_new', [integer], ptr)(options)
    if not parser:
        raise RuntimeError('Could not create Markdown parser.')
    node = result = None
    try:
        lookup = function('cmark_find_syntax_extension', [string], ptr)
        attach = function('cmark_parser_attach_syntax_extension', [ptr, ptr], integer)
        for name in (b'table', b'strikethrough', b'autolink', b'tasklist'):
            extension = lookup(name)
            if extension:
                attach(parser, extension)
        raw = source.encode('utf-8')
        function('cmark_parser_feed', [ptr, string, ctypes.c_size_t], None)(parser, raw, len(raw))
        node = function('cmark_parser_finish', [ptr], ptr)(parser)
        if not node:
            raise RuntimeError('Could not parse Markdown.')
        extensions = function('cmark_parser_get_syntax_extensions', [ptr], ptr)(parser)
        result = function('cmark_render_html', [ptr, integer, ptr], ptr)(node, options, extensions)
        if not result:
            raise RuntimeError('Could not render Markdown.')
        return ctypes.string_at(result).decode('utf-8')
    finally:
        if result:
            function('cmark_get_default_mem_allocator', [], ctypes.POINTER(Allocator))().contents.free(result)
        if node:
            function('cmark_node_free', [ptr], None)(node)
        function('cmark_parser_free', [ptr], None)(parser)


class SafeDescription(HTMLParser):
    """Preserve formatting, but never allow author CSS, scripts, embeds or forms."""
    TAGS = set('h1 h2 h3 h4 h5 h6 p div span a img picture source br hr b strong i em u s del strike '
               'blockquote pre code kbd samp sub sup ul ol li dl dt dd table thead tbody tfoot tr th td '
               'details summary figure figcaption center input'.split())
    VOID = {'img', 'source', 'br', 'hr', 'input'}
    BLOCKED = {'script', 'style', 'iframe', 'object', 'embed', 'form', 'svg', 'math', 'template',
               'video', 'audio', 'noscript'}

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base = base_url or ''
        self.output = []
        self.hidden = []
        self.open_tags = []

    def _url(self, value, image=False):
        if not value:
            return None
        value = value.strip()
        if not image and value.startswith('#'):
            return value
        try:
            url = urljoin(self.base, value)
            parsed = urlsplit(url)
            if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password:
                return url
        except ValueError:
            pass
        return None

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag in self.BLOCKED and tag not in {'embed'}:
                self.hidden.append(tag)
            return
        if tag in self.BLOCKED:
            if tag != 'embed':
                self.hidden.append(tag)
            return
        if tag not in self.TAGS:
            return
        attrs = dict(attrs)
        safe = {}
        if tag == 'a':
            safe['href'] = self._url(attrs.get('href'))
            safe['rel'] = 'noreferrer noopener'
        elif tag == 'img':
            safe['src'] = self._url(attrs.get('src'), image=True)
            safe['alt'] = attrs.get('alt') or ''
            if not safe['src']:
                self.output.append(html.escape(safe['alt']))
                return
            for key in ('width', 'height'):
                if (attrs.get(key) or '').isdigit() and 0 < int(attrs[key]) <= 8192:
                    safe[key] = attrs[key]
        elif tag == 'source':
            # picture elements fall back to their img; no arbitrary srcset requests.
            return
        elif tag == 'input':
            if attrs.get('type') != 'checkbox':
                return
            safe = {'type': 'checkbox', 'disabled': ''}
            if 'checked' in attrs:
                safe['checked'] = ''
        elif tag == 'details' and 'open' in attrs:
            safe['open'] = ''
        elif tag == 'ol' and (attrs.get('start') or '').lstrip('-').isdigit():
            safe['start'] = attrs['start']
        elif tag in ('td', 'th'):
            for key in ('colspan', 'rowspan'):
                if (attrs.get(key) or '').isdigit() and 0 < int(attrs[key]) <= 100:
                    safe[key] = attrs[key]
            if attrs.get('align') in ('left', 'right', 'center'):
                safe['align'] = attrs['align']
        if attrs.get('title'):
            safe['title'] = attrs['title']
        if attrs.get('id') and attrs['id'] != 'project-description':
            safe['id'] = attrs['id']
        self.output.append('<' + tag + ''.join(' ' + k + '="' + html.escape(v, quote=True) + '"'
                                                for k, v in safe.items() if v is not None) + '>')
        if tag not in self.VOID:
            self.open_tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag in self.open_tags:
            while self.open_tags:
                last = self.open_tags.pop()
                self.output.append('</' + last + '>')
                if last == tag:
                    break

    def handle_data(self, data):
        if not self.hidden:
            self.output.append(html.escape(data))


def render_description(source, *, is_html=False, base_url=None):
    """Return a safe HTML fragment, keeping a readable fallback on non-macOS."""
    if not is_html:
        try:
            source = markdown_html(source)
        except (OSError, AttributeError, RuntimeError):
            source = '<p>' + html.escape(source).replace('\n', '<br>') + '</p>'
    parser = SafeDescription(base_url)
    parser.feed(source)
    parser.close()
    return ''.join(parser.output) + ''.join('</' + tag + '>' for tag in reversed(parser.open_tags))
