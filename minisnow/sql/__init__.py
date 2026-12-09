"""SQL front end (owned by the sql-frontend team): lexer, AST and parser."""

from minisnow.sql.parser import parse, parse_script

__all__ = ["parse", "parse_script"]
