"""Test the include-read event."""

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read(app, status, warning):
    received = []

    def on_include_read(app, relative_path, parent_docname, content):
        received.append((relative_path, parent_docname))
        assert relative_path == 'included.rst'
        assert parent_docname == 'index'
        content[0] = content[0].replace('PLACEHOLDER_TEXT', 'REPLACED_TEXT')

    app.connect('include-read', on_include_read)
    app.build()

    assert received == [('included.rst', 'index')]
    html = (app.outdir / 'index.html').read_text(encoding='utf-8')
    assert 'REPLACED_TEXT' in html
    assert 'PLACEHOLDER_TEXT' not in html
