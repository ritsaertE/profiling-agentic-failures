# Licensed under the GPL: https://www.gnu.org/licenses/old-licenses/gpl-2.0.html
# For details: https://github.com/pylint-dev/pylint/blob/main/LICENSE
# Copyright (c) https://github.com/pylint-dev/pylint/blob/main/CONTRIBUTORS.txt

"""Tests for the ``regexp_csv`` option transformer."""

import pytest

from pylint.config.argument import _regexp_csv_transfomer


def test_ordinary_comma_separated_regexps() -> None:
    """Commas outside regex constructs still separate patterns."""
    patterns = _regexp_csv_transfomer("foo,bar")
    assert len(patterns) == 2
    assert patterns[0].pattern == "foo"
    assert patterns[1].pattern == "bar"


@pytest.mark.parametrize("value", ["(foo{1,3})", "foo{1,3}"])
def test_comma_inside_numeric_brace_quantifier(value: str) -> None:
    """Commas in numeric quantifiers are not pattern separators."""
    patterns = _regexp_csv_transfomer(value)
    assert len(patterns) == 1
    assert patterns[0].pattern == value
    assert patterns[0].fullmatch("foo")
    assert not patterns[0].fullmatch("fooooo")


def test_comma_inside_character_class_is_not_a_separator() -> None:
    """Commas in a character class remain part of the class."""
    patterns = _regexp_csv_transfomer("[a,b]")
    assert len(patterns) == 1
    assert patterns[0].pattern == "[a,b]"
    assert patterns[0].fullmatch(",")
    assert patterns[0].fullmatch("a")


def test_comma_inside_parenthesized_construct_is_not_a_separator() -> None:
    """Commas inside a group remain part of the grouped expression."""
    patterns = _regexp_csv_transfomer("(foo,bar)")
    assert len(patterns) == 1
    assert patterns[0].pattern == "(foo,bar)"
    assert patterns[0].fullmatch("foo,bar")


def test_escaped_comma_is_part_of_single_regexp() -> None:
    """An escaped comma is unescaped and matches a literal comma."""
    patterns = _regexp_csv_transfomer(r"foo\,bar")
    assert len(patterns) == 1
    assert patterns[0].pattern == "foo,bar"
    assert patterns[0].fullmatch("foo,bar")


def test_comma_after_closed_group_separates_patterns() -> None:
    """A comma after a closing parenthesis starts a new pattern."""
    patterns = _regexp_csv_transfomer("(foo),(bar)")
    assert len(patterns) == 2
    assert patterns[0].fullmatch("foo")
    assert patterns[1].fullmatch("bar")
