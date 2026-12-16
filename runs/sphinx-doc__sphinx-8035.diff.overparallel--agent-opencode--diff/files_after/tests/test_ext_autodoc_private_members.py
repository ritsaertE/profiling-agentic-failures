"""
    test_ext_autodoc_private_members
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    Test the autodoc extension.  This tests mainly for private-members option.

    :copyright: Copyright 2007-2020 by the Sphinx team, see AUTHORS.
    :license: BSD, see LICENSE for details.
"""

import pytest

from test_ext_autodoc import do_autodoc


@pytest.mark.sphinx('html', testroot='ext-autodoc')
def test_private_field(app):
    app.config.autoclass_content = 'class'
    options = {"members": None}
    actual = do_autodoc(app, 'module', 'target.private', options)
    assert list(actual) == [
        '',
        '.. py:module:: target.private',
        '',
        '',
        '.. py:function:: _public_function(name)',
        '   :module: target.private',
        '',
        '   public_function is a docstring().',
        '',
        '   :meta public:',
        '',
    ]


@pytest.mark.sphinx('html', testroot='ext-autodoc')
def test_private_field_and_private_members(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": None}
    actual = do_autodoc(app, 'module', 'target.private', options)
    assert list(actual) == [
        '',
        '.. py:module:: target.private',
        '',
        '',
        '.. py:function:: _public_function(name)',
        '   :module: target.private',
        '',
        '   public_function is a docstring().',
        '',
        '   :meta public:',
        '',
        '',
        '.. py:function:: private_function(name)',
        '   :module: target.private',
        '',
        '   private_function is a docstring().',
        '',
        '   :meta private:',
        '',
    ]


def _py_directives(actual):
    return [line.strip() for line in actual if line.strip().startswith('.. py:')]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_with_arguments_for_module(app):
    options = {"members": None,
               "private-members": "_one"}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    directives = _py_directives(actual)

    assert '.. py:function:: public_function()' in directives
    assert '.. py:function:: _one()' in directives
    assert '.. py:function:: _two()' not in directives


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_without_arguments_for_module(app):
    options = {"members": None,
               "private-members": None}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    directives = _py_directives(actual)

    assert '.. py:function:: public_function()' in directives
    assert '.. py:function:: _one()' in directives
    assert '.. py:function:: _two()' in directives


@pytest.mark.sphinx('html', testroot='root')
def test_public_members_require_members_option_for_module(app):
    options = {"private-members": "_one"}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    directives = _py_directives(actual)

    assert '.. py:function:: public_function()' not in directives


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_with_arguments_for_class(app):
    options = {"members": None,
               "private-members": "_one_method"}
    actual = do_autodoc(app, 'class',
                        'autodoc_private_members_target.SampleClass', options)
    directives = _py_directives(actual)

    assert any(line.startswith('.. py:method::') and 'public_method(' in line
               for line in directives)
    assert any(line.startswith('.. py:method::') and '_one_method(' in line
               for line in directives)
    assert not any(line.startswith('.. py:method::') and '_two_method(' in line
                   for line in directives)


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_without_arguments_for_class(app):
    options = {"members": None,
               "private-members": None}
    actual = do_autodoc(app, 'class',
                        'autodoc_private_members_target.SampleClass', options)
    directives = _py_directives(actual)

    assert any(line.startswith('.. py:method::') and 'public_method(' in line
               for line in directives)
    assert any(line.startswith('.. py:method::') and '_one_method(' in line
               for line in directives)
    assert any(line.startswith('.. py:method::') and '_two_method(' in line
               for line in directives)


@pytest.mark.sphinx('html', testroot='root')
def test_public_members_require_members_option_for_class(app):
    options = {"private-members": "_one_method"}
    actual = do_autodoc(app, 'class',
                        'autodoc_private_members_target.SampleClass', options)
    directives = _py_directives(actual)

    assert not any(line.startswith('.. py:method::') and 'public_method(' in line
                   for line in directives)
