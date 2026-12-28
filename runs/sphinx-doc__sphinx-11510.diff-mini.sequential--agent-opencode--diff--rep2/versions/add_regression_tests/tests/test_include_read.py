"""Test the include-read event."""

from pathlib import Path

import pytest


@pytest.mark.sphinx('html', testroot='include-read')
def test_include_read_event(app):
    events = []

    def on_include_read(app, relative_path, parent_docname, content):
        events.append((relative_path, parent_docname))
        content[0] = content[0].replace('INCLUDE_READ_PLACEHOLDER', 'REPLACED_CONTENT')

    app.connect('include-read', on_include_read)
    app.build()

    assert events == [('included.rst', 'index')]
    html = (Path(app.outdir) / 'index.html').read_text(encoding='utf-8')
    assert 'REPLACED_CONTENT' in html
    assert 'INCLUDE_READ_PLACEHOLDER' not in html
