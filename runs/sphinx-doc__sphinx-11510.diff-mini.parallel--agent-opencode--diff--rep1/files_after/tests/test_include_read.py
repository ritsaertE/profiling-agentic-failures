"""Test the include-read event."""

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read(app):
    calls = []

    def on_include_read(app, relative_path, parent_docname, content):
        calls.append((relative_path, parent_docname))
        assert relative_path == 'included.rst'
        assert parent_docname == 'index'
        assert 'REPLACE_ME' in content[0]
        content[0] = content[0].replace('REPLACE_ME', 'REPLACED')

    app.connect('include-read', on_include_read)
    app.build()

    assert calls == [('included.rst', 'index')]
    html = (app.outdir / 'index.html').read_text(encoding='utf-8')
    assert 'REPLACED' in html
    assert 'REPLACE_ME' not in html
