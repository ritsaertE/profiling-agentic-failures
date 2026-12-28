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
                    reason='classmethod can wrap property() only on Python 3.9+')
@pytest.mark.sphinx('html', testroot='root')
def test_classmethod_properties(app):
    options = {"members": None, "undoc-members": None}
    actual = do_autodoc(app, 'class', 'autodoc_class_property.BaseClass', options)
    text = '\n'.join(actual)

    assert '.. py:property:: BaseClass.baseclass_class_property' in text
    assert 'A class property.' in text
    assert '.. py:property:: BaseClass.baseclass_abstract_class_property' in text
    assert 'An abstract class property.' in text

    options = {"members": None, "undoc-members": None,
               "inherited-members": None}
    actual = do_autodoc(app, 'class', 'autodoc_class_property.SubClass', options)
    text = '\n'.join(actual)

    assert '.. py:property:: SubClass.subclass_class_property' in text
    assert 'A subclass class property.' in text
    assert '.. py:property:: SubClass.baseclass_inherited_class_property' in text
    assert 'An inherited class property.' in text
    assert '.. py:property:: SubClass.baseclass_overridden_class_property' in text
    assert 'Subclass override of a class property.' in text
    assert '.. py:property:: SubClass.baseclass_abstract_class_property' in text
    assert 'An abstract class property.' in text
