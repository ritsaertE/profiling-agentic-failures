"""Test the include-read event."""

from pathlib import Path

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read(app):
    def on_include_read(app, relative_path, parent_docname, content):
        assert Path(relative_path) == Path('included.rst')
        assert parent_docname == 'index'
        content[0] = content[0].replace('PLACEHOLDER', 'REPLACED')

    app.connect('include-read', on_include_read)
    app.build()

    content = (app.outdir / 'index.html').read_text(encoding='utf8')
    assert 'REPLACED' in content
    assert 'PLACEHOLDER' not in content
