"""Tokenizer for the minisnow SQL dialect."""

from dataclasses import dataclass

from minisnow.errors import ParseError

KEYWORDS = {
    "SELECT", "FROM", "WHERE", "GROUP", "BY", "ORDER", "ASC", "DESC", "LIMIT",
    "AND", "OR", "NOT", "IS", "NULL", "TRUE", "FALSE", "AS",
    "CREATE", "TABLE", "INSERT", "INTO", "VALUES",
}

TWO_CHAR_OPS = {"<=", ">=", "!=", "<>"}
ONE_CHAR_OPS = {"=", "<", ">", "+", "-", "*", "/"}
PUNCTUATION = {"(", ")", ",", ";"}


@dataclass(frozen=True)
class Token:
    kind: str  # KEYWORD, IDENT, NUMBER, STRING, OP, PUNCT, EOF
    value: object
    pos: int


def tokenize(sql: str) -> list:
    tokens = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        if sql.startswith("--", i):  # line comment
            end = sql.find("\n", i)
            i = n if end == -1 else end + 1
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            word = sql[start:i]
            if word.upper() in KEYWORDS:
                tokens.append(Token("KEYWORD", word.upper(), start))
            else:
                tokens.append(Token("IDENT", word.lower(), start))
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            seen_dot = False
            while i < n and (sql[i].isdigit() or (sql[i] == "." and not seen_dot)):
                if sql[i] == ".":
                    seen_dot = True
                i += 1
            text = sql[start:i]
            value = float(text) if seen_dot else int(text)
            tokens.append(Token("NUMBER", value, start))
            continue
        if ch == "'":
            start = i
            i += 1
            chars = []
            while True:
                if i >= n:
                    raise ParseError(f"unterminated string starting at {start}")
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":  # escaped quote: ''
                        chars.append("'")
                        i += 2
                        continue
                    i += 1
                    break
                chars.append(sql[i])
                i += 1
            tokens.append(Token("STRING", "".join(chars), start))
            continue
        two = sql[i:i + 2]
        if two in TWO_CHAR_OPS:
            tokens.append(Token("OP", "!=" if two == "<>" else two, i))
            i += 2
            continue
        if ch in ONE_CHAR_OPS:
            tokens.append(Token("OP", ch, i))
            i += 1
            continue
        if ch in PUNCTUATION:
            tokens.append(Token("PUNCT", ch, i))
            i += 1
            continue
        raise ParseError(f"unexpected character {ch!r} at {i}")
    tokens.append(Token("EOF", None, n))
    return tokens
