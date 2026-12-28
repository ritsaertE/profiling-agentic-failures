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


def _assert_property_documented(output, name, docstring):
    assert any('.. py:property:: %s' % name in line for line in output)
    assert any(docstring in line for line in output)


@pytest.mark.skipif(sys.version_info < (3, 9),
                    reason='classmethod can wrap a property descriptor only in Python 3.9+')
@pytest.mark.sphinx('html', testroot='root')
def test_classmethod_properties(app):
    options = {'members': None}
    actual = list(do_autodoc(app, 'class', 'autodoc_class_property.BaseClass', options))

    _assert_property_documented(actual, 'BaseClass.baseclass_class_property',
                                'Some class property.')
    _assert_property_documented(actual, 'BaseClass.baseclass_abstract_class_property',
                                'Some abstract class property.')

    options = {'members': None, 'inherited-members': None}
    actual = list(do_autodoc(app, 'class', 'autodoc_class_property.SubClass', options))

    _assert_property_documented(actual, 'SubClass.subclass_class_property',
                                'Some subclass class property.')
    _assert_property_documented(actual, 'SubClass.subclass_abstract_class_property',
                                'Some subclass abstract class property.')
    _assert_property_documented(actual, 'SubClass.baseclass_abstract_class_property',
                                'Some abstract class property.')
    _assert_property_documented(actual, 'SubClass.baseclass_class_property',
                                'Overridden class property.')
