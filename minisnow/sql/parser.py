"""Recursive-descent parser for minisnow SQL.

Precedence, lowest to highest:
    OR < AND < NOT < comparison / IS [NOT] NULL < + - < * / < unary minus < primary
"""

from minisnow.errors import ParseError
from minisnow.sql import ast
from minisnow.sql.lexer import Token, tokenize

COMPARISON_OPS = {"=", "!=", "<", "<=", ">", ">="}
TYPE_NAMES = {"INT", "INTEGER", "FLOAT", "DOUBLE", "TEXT", "VARCHAR", "STRING", "BOOL", "BOOLEAN"}


def parse(sql: str):
    """Parse exactly one statement (a trailing semicolon is allowed)."""
    statements = parse_script(sql)
    if len(statements) != 1:
        raise ParseError(f"expected one statement, found {len(statements)}")
    return statements[0]


def parse_script(sql: str) -> list:
    """Parse a script of statements separated by semicolons."""
    parser = _Parser(tokenize(sql))
    statements = []
    while not parser.at("EOF"):
        if parser.accept("PUNCT", ";"):
            continue
        statements.append(parser.statement())
        if not parser.at("EOF"):
            parser.expect("PUNCT", ";")
    return statements


class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.i = 0

    # -- token helpers -------------------------------------------------
    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def at(self, kind, value=None) -> bool:
        return self.tok.kind == kind and (value is None or self.tok.value == value)

    def accept(self, kind, value=None):
        if self.at(kind, value):
            tok = self.tok
            self.i += 1
            return tok
        return None

    def expect(self, kind, value=None) -> Token:
        tok = self.accept(kind, value)
        if tok is None:
            want = value if value is not None else kind
            raise ParseError(f"expected {want} at position {self.tok.pos}, found {self.tok.value!r}")
        return tok

    def ident(self) -> str:
        return self.expect("IDENT").value

    # -- statements ----------------------------------------------------
    def statement(self):
        if self.at("KEYWORD", "SELECT"):
            return self.select()
        if self.at("KEYWORD", "CREATE"):
            return self.create_table()
        if self.at("KEYWORD", "INSERT"):
            return self.insert()
        raise ParseError(f"unsupported statement starting with {self.tok.value!r}")

    def select(self) -> ast.Select:
        self.expect("KEYWORD", "SELECT")
        items = [self.select_item()]
        while self.accept("PUNCT", ","):
            items.append(self.select_item())
        self.expect("KEYWORD", "FROM")
        table = self.ident()
        where = None
        if self.accept("KEYWORD", "WHERE"):
            where = self.expr()
        group_by = []
        if self.accept("KEYWORD", "GROUP"):
            self.expect("KEYWORD", "BY")
            group_by.append(self.expr())
            while self.accept("PUNCT", ","):
                group_by.append(self.expr())
        order_by = []
        if self.accept("KEYWORD", "ORDER"):
            self.expect("KEYWORD", "BY")
            order_by.append(self.order_item())
            while self.accept("PUNCT", ","):
                order_by.append(self.order_item())
        limit = None
        if self.accept("KEYWORD", "LIMIT"):
            tok = self.expect("NUMBER")
            if not isinstance(tok.value, int) or tok.value < 0:
                raise ParseError("LIMIT must be a non-negative integer")
            limit = tok.value
        return ast.Select(items, table, where, group_by, order_by, limit)

    def select_item(self) -> ast.SelectItem:
        if self.accept("OP", "*"):
            return ast.SelectItem(ast.Star())
        expr = self.expr()
        alias = None
        if self.accept("KEYWORD", "AS"):
            alias = self.ident()
        elif self.at("IDENT"):
            alias = self.ident()
        return ast.SelectItem(expr, alias)

    def order_item(self) -> ast.OrderItem:
        expr = self.expr()
        desc = False
        if self.accept("KEYWORD", "DESC"):
            desc = True
        else:
            self.accept("KEYWORD", "ASC")
        return ast.OrderItem(expr, desc)

    def create_table(self) -> ast.CreateTable:
        self.expect("KEYWORD", "CREATE")
        self.expect("KEYWORD", "TABLE")
        name = self.ident()
        self.expect("PUNCT", "(")
        columns = []
        while True:
            col = self.ident()
            type_tok = self.expect("IDENT")
            type_name = type_tok.value.upper()
            if type_name not in TYPE_NAMES:
                raise ParseError(f"unknown type {type_name}")
            columns.append((col, type_name))
            if self.accept("PUNCT", ")"):
                break
            self.expect("PUNCT", ",")
        return ast.CreateTable(name, columns)

    def insert(self) -> ast.Insert:
        self.expect("KEYWORD", "INSERT")
        self.expect("KEYWORD", "INTO")
        table = self.ident()
        columns = []
        if self.accept("PUNCT", "("):
            columns.append(self.ident())
            while self.accept("PUNCT", ","):
                columns.append(self.ident())
            self.expect("PUNCT", ")")
        self.expect("KEYWORD", "VALUES")
        rows = [self.value_row()]
        while self.accept("PUNCT", ","):
            rows.append(self.value_row())
        return ast.Insert(table, columns, rows)

    def value_row(self) -> list:
        self.expect("PUNCT", "(")
        values = [self.expr()]
        while self.accept("PUNCT", ","):
            values.append(self.expr())
        self.expect("PUNCT", ")")
        return values

    # -- expressions ---------------------------------------------------
    def expr(self):
        return self.or_expr()

    def or_expr(self):
        left = self.and_expr()
        while self.accept("KEYWORD", "OR"):
            left = ast.BinaryOp("OR", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept("KEYWORD", "AND"):
            left = ast.BinaryOp("AND", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept("KEYWORD", "NOT"):
            return ast.UnaryOp("NOT", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.additive()
        if self.at("OP") and self.tok.value in COMPARISON_OPS:
            op = self.accept("OP").value
            return ast.BinaryOp(op, left, self.additive())
        if self.accept("KEYWORD", "IS"):
            negated = bool(self.accept("KEYWORD", "NOT"))
            self.expect("KEYWORD", "NULL")
            return ast.IsNull(left, negated)
        return left

    def additive(self):
        left = self.multiplicative()
        while self.at("OP") and self.tok.value in ("+", "-"):
            op = self.accept("OP").value
            left = ast.BinaryOp(op, left, self.multiplicative())
        return left

    def multiplicative(self):
        left = self.unary()
        while self.at("OP") and self.tok.value in ("*", "/"):
            op = self.accept("OP").value
            left = ast.BinaryOp(op, left, self.unary())
        return left

    def unary(self):
        if self.accept("OP", "-"):
            operand = self.unary()
            if isinstance(operand, ast.Literal) and isinstance(operand.value, (int, float)) \
                    and not isinstance(operand.value, bool):
                return ast.Literal(-operand.value)
            return ast.UnaryOp("-", operand)
        return self.primary()

    def primary(self):
        tok = self.tok
        if self.accept("NUMBER") or self.accept("STRING"):
            return ast.Literal(tok.value)
        if self.accept("KEYWORD", "NULL"):
            return ast.Literal(None)
        if self.accept("KEYWORD", "TRUE"):
            return ast.Literal(True)
        if self.accept("KEYWORD", "FALSE"):
            return ast.Literal(False)
        if self.accept("PUNCT", "("):
            inner = self.expr()
            self.expect("PUNCT", ")")
            return inner
        if self.accept("IDENT"):
            name = tok.value
            if self.accept("PUNCT", "("):
                return self.call(name.upper())
            return ast.Column(name)
        raise ParseError(f"unexpected token {tok.value!r} at position {tok.pos}")

    def call(self, name: str) -> ast.FuncCall:
        if self.accept("OP", "*"):
            if name != "COUNT":
                raise ParseError(f"{name}(*) is not supported")
            self.expect("PUNCT", ")")
            return ast.FuncCall(name, (), star=True)
        args = []
        if not self.at("PUNCT", ")"):
            args.append(self.expr())
            while self.accept("PUNCT", ","):
                args.append(self.expr())
        self.expect("PUNCT", ")")
        return ast.FuncCall(name, tuple(args))
