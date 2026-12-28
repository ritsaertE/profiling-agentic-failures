from pathlib import Path

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read(app):
    def on_include_read(app, relative_path, parent_docname, content):
        assert relative_path == Path('included.rst')
        assert parent_docname == 'index'
        assert 'PLACEHOLDER' in content[0]
        content[0] = content[0].replace('PLACEHOLDER', 'REPLACED')

    app.connect('include-read', on_include_read)
    app.build()

    index_html = (app.outdir / 'index.html').read_text(encoding='utf-8')
    assert 'REPLACED' in index_html
    assert 'Included placeholder: PLACEHOLDER' not in index_html
    assert 'Outside placeholder: PLACEHOLDER' in index_html
    assert 'Included placeholder: REPLACED' in index_html
