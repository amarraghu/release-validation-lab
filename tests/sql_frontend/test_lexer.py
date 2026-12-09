import pytest

from minisnow.errors import ParseError
from minisnow.sql.lexer import tokenize

pytestmark = pytest.mark.unit


def kinds(sql):
    return [(t.kind, t.value) for t in tokenize(sql)[:-1]]


def test_keywords_are_case_insensitive():
    assert kinds("select FROM wHeRe") == [
        ("KEYWORD", "SELECT"), ("KEYWORD", "FROM"), ("KEYWORD", "WHERE")]


def test_identifiers_are_lowercased():
    assert kinds("Orders") == [("IDENT", "orders")]


def test_integer_and_float_literals():
    assert kinds("42 3.5 .25") == [("NUMBER", 42), ("NUMBER", 3.5), ("NUMBER", 0.25)]


def test_string_with_escaped_quote():
    assert kinds("'it''s'") == [("STRING", "it's")]


def test_unterminated_string_is_an_error():
    with pytest.raises(ParseError):
        tokenize("'oops")


def test_two_character_operators():
    assert [v for _, v in kinds("<= >= != <>")] == ["<=", ">=", "!=", "!="]


def test_line_comments_are_skipped():
    assert kinds("SELECT -- a comment\n 1") == [("KEYWORD", "SELECT"), ("NUMBER", 1)]


def test_unexpected_character_is_an_error():
    with pytest.raises(ParseError):
        tokenize("SELECT @")


def test_tokenize_returns_tokens():
    # A weak test: it only checks that something came back.
    assert tokenize("SELECT 1")
