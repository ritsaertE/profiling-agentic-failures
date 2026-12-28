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
                    reason='property support for classmethod is available since python3.9.')
@pytest.mark.sphinx('html', testroot='root')
def test_classmethod_property(app):
    options = {"members": None}
    actual = list(do_autodoc(app, 'class',
                             'autodoc_class_property.BaseClass', options))
    assert any('.. py:property:: BaseClass.baseclass_class_property' in line
               for line in actual)
    assert any('Base class property.' in line for line in actual)
    assert any('.. py:property:: BaseClass.baseclass_abstract_class_property' in line
               for line in actual)
    assert any('Base class abstract property.' in line for line in actual)

    options = {"members": None, "inherited-members": None}
    actual = list(do_autodoc(app, 'class',
                             'autodoc_class_property.SubClass', options))
    assert any('.. py:property:: SubClass.baseclass_class_property' in line
               for line in actual)
    assert any('Base class property.' in line for line in actual)
    assert any('.. py:property:: SubClass.subclass_class_property' in line
               for line in actual)
    assert any('Subclass property.' in line for line in actual)
    assert any('.. py:property:: SubClass.baseclass_abstract_class_property' in line
               for line in actual)
    assert any('Overridden abstract property.' in line for line in actual)
