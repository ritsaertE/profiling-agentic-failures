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


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_module(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": "_one"}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    assert list(actual) == [
        '',
        '.. py:module:: autodoc_private_members_target',
        '',
        '',
        '.. py:function:: _one()',
        '   :module: autodoc_private_members_target',
        '',
        '   Private function one.',
        '',
        '',
        '.. py:function:: public_function()',
        '   :module: autodoc_private_members_target',
        '',
        '   Public function.',
        '',
    ]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_module_with_all_private_members(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": None}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    assert list(actual) == [
        '',
        '.. py:module:: autodoc_private_members_target',
        '',
        '',
        '.. py:function:: _one()',
        '   :module: autodoc_private_members_target',
        '',
        '   Private function one.',
        '',
        '',
        '.. py:function:: _two()',
        '   :module: autodoc_private_members_target',
        '',
        '   Private function two.',
        '',
        '',
        '.. py:function:: public_function()',
        '   :module: autodoc_private_members_target',
        '',
        '   Public function.',
        '',
    ]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_module_with_nonmatching_private_member(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": "_missing"}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    assert list(actual) == [
        '',
        '.. py:module:: autodoc_private_members_target',
        '',
        '',
        '.. py:function:: public_function()',
        '   :module: autodoc_private_members_target',
        '',
        '   Public function.',
        '',
    ]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_module_without_private_members(app):
    app.config.autoclass_content = 'class'
    options = {"members": None}
    actual = do_autodoc(app, 'module', 'autodoc_private_members_target', options)
    assert list(actual) == [
        '',
        '.. py:module:: autodoc_private_members_target',
        '',
        '',
        '.. py:function:: public_function()',
        '   :module: autodoc_private_members_target',
        '',
        '   Public function.',
        '',
    ]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_class(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": "_first"}
    actual = do_autodoc(app, 'class', 'autodoc_private_members_target.SampleClass', options)
    assert list(actual) == [
        '',
        '.. py:class:: SampleClass(arg)',
        '   :module: autodoc_private_members_target',
        '',
        '   Sample class.',
        '',
        '',
        '   .. py:method:: SampleClass._first()',
        '      :module: autodoc_private_members_target',
        '',
        '      Private method first.',
        '',
        '',
        '   .. py:method:: SampleClass.public_method()',
        '      :module: autodoc_private_members_target',
        '',
        '      Public method.',
        '',
    ]


@pytest.mark.sphinx('html', testroot='root')
def test_private_members_for_class_with_all_private_members(app):
    app.config.autoclass_content = 'class'
    options = {"members": None,
               "private-members": None}
    actual = do_autodoc(app, 'class', 'autodoc_private_members_target.SampleClass', options)
    assert list(actual) == [
        '',
        '.. py:class:: SampleClass(arg)',
        '   :module: autodoc_private_members_target',
        '',
        '   Sample class.',
        '',
        '',
        '   .. py:method:: SampleClass._first()',
        '      :module: autodoc_private_members_target',
        '',
        '      Private method first.',
        '',
        '',
        '   .. py:method:: SampleClass._second()',
        '      :module: autodoc_private_members_target',
        '',
        '      Private method second.',
        '',
        '',
        '   .. py:method:: SampleClass.public_method()',
        '      :module: autodoc_private_members_target',
        '',
        '      Public method.',
        '',
    ]
