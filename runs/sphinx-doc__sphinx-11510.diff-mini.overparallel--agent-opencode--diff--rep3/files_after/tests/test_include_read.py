"""Test the include-read event."""

from pathlib import Path

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read(app):
    content_seen = []

    def on_include_read(app, relative_path, parent_docname, content):
        assert relative_path == Path('included.rst')
        assert parent_docname == 'index'
        content[0] = content[0].replace('REPLACE_ME', 'REPLACED')
        content_seen.append(relative_path)

    app.connect('include-read', on_include_read)
    app.build()

    assert content_seen == [Path('included.rst')]

    html = (app.outdir / 'index.html').read_text(encoding='utf-8')
    assert 'REPLACED' in html
    assert 'REPLACE_ME' not in html
