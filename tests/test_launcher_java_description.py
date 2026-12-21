"""CommonMark/GFM descriptions and the renderer's untrusted-HTML boundary."""
from pathlib import Path
import ctypes
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from launcher_java_description import render_description


class DescriptionTests(unittest.TestCase):
    def test_full_markdown(self):
        try:
            ctypes.CDLL('/usr/lib/libcmark-gfm.dylib')
        except OSError:
            self.skipTest('macOS GFM parser unavailable')
        result = render_description('''# Heading

**Bold** and *italic* and ~~deleted~~.

1. First
2. Second

- [x] Complete

> Quote

```java
System.out.println("Hello");
```

| Version | Loader |
|---|---|
| 1.21 | Fabric |

![Screenshot](https://cdn.modrinth.com/image.png)

<details><summary>More</summary><img src="https://example.org/extra.png"></details>

[Project](https://modrinth.com/mod/test)
''')
        for expected in ('<h1>Heading</h1>', '<strong>Bold</strong>', '<em>italic</em>', '<del>deleted</del>',
                         '<ol>', 'type="checkbox"', '<blockquote>', '<pre><code', '<table>', '<th>Version</th>',
                         '<img src="https://cdn.modrinth.com/image.png" alt="Screenshot">', '<details>', '<summary>More</summary>',
                         '<img src="https://example.org/extra.png"', 'href="https://modrinth.com/mod/test"'):
            self.assertIn(expected, result)

    def test_sanitizes_author_html_from_both_sources(self):
        source = '''<div onclick="evil()"><h2>Title</h2><script>alert(1)</script>
<style>body{display:none}</style><iframe src="https://example.org"></iframe>
<img src="file:///etc/passwd"><img src="https://example.org/a.png" onerror="evil()" style="position:fixed">
<a href="javascript:evil()">Link</a><a href="/project">Original</a>
<form action="https://example.org"><input type="text"></form><input type="checkbox" checked>
</div></div><div id="project-description">wrapper attack'''
        result = render_description(source, is_html=True, base_url='https://modrinth.com/mod/example')
        self.assertIn('<h2>Title</h2>', result)
        self.assertIn('src="https://example.org/a.png"', result)
        self.assertIn('href="https://modrinth.com/project"', result)
        self.assertIn('type="checkbox" disabled="" checked=""', result)
        for forbidden in ('<script', 'alert(1)', '<style', '<iframe', 'file://', 'onclick=', 'onerror=',
                          'javascript:', 'style=', '<form', 'id="project-description"'):
            self.assertNotIn(forbidden, result)
        self.assertEqual(result.count('<div>'), result.count('</div>'))

    def test_preserves_html_description(self):
        result = render_description('<h1>CF mod</h1><p>Look <strong>here</strong></p><img src="https://mediafilez.forgecdn.net/image.png">', is_html=True)
        self.assertIn('<h1>CF mod</h1>', result)
        self.assertIn('<strong>here</strong>', result)
        self.assertIn('<img src="https://mediafilez.forgecdn.net/image.png"', result)


if __name__ == '__main__':
    unittest.main()
