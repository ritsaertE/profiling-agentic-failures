"""
    test_ext_autodoc_autoproperty
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    Test the autodoc extension.  This tests mainly the Documenters; the auto
    directives are tested in a test source file translated by test_build.

    :copyright: Copyright 2007-2021 by the Sphinx team, see AUTHORS.
    :license: BSD, see LICENSE for details.
"""

import sys

import pytest

from .test_ext_autodoc import do_autodoc


@pytest.mark.sphinx('html', testroot='ext-autodoc')
def test_properties(app):
    actual = do_autodoc(app, 'property', 'target.properties.Foo.prop')
    assert list(actual) == [
        '',
        '.. py:property:: Foo.prop',
        '   :module: target.properties',
        '   :type: int',
        '',
        '   docstring',
        '',
    ]


@pytest.mark.skipif(sys.version_info < (3, 9),
                    reason='classmethod can wrap property since python3.9')
@pytest.mark.sphinx('html', testroot='root')
def test_classmethod_properties(app):
    options = {'members': None}
    actual = do_autodoc(app, 'class', 'autodoc_class_property.Base', options)
    output = '\n'.join(actual)

    assert '.. py:property:: Base.class_property' in output
    assert 'Base class property.' in output
    assert '.. py:property:: Base.abstract_class_property' in output
    assert 'Abstract class property.' in output
    assert ':abstractmethod:' in output
    assert '.. py:property:: Base.inherited_class_property' in output
    assert 'Inherited class property.' in output

    actual = do_autodoc(app, 'property',
                        'autodoc_class_property.Base.class_property')
    output = '\n'.join(actual)

    assert '.. py:property:: Base.class_property' in output
    assert 'Base class property.' in output


@pytest.mark.skipif(sys.version_info < (3, 9),
                    reason='classmethod can wrap property since python3.9')
@pytest.mark.sphinx('html', testroot='root')
def test_classmethod_properties_inherited(app):
    options = {'members': None, 'inherited-members': None}
    actual = do_autodoc(app, 'class',
                        'autodoc_class_property.Subclass', options)
    output = '\n'.join(actual)

    assert '.. py:property:: Subclass.class_property' in output
    assert 'Subclass class property.' in output
    assert '.. py:property:: Subclass.abstract_class_property' in output
    assert 'Concrete subclass class property.' in output
    assert '.. py:property:: Subclass.inherited_class_property' in output
    assert 'Inherited class property.' in output
