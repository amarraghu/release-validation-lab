"""The Engine ties the components together: parse -> plan -> execute."""

from dataclasses import dataclass, field

from minisnow.errors import ExecutionError
from minisnow.execution import evaluate, execute_plan
from minisnow.optimizer import plan_select
from minisnow.sql import ast, parse, parse_script
from minisnow.storage import Catalog


@dataclass
class Result:
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    message: str = ""

    @property
    def rowcount(self) -> int:
        return len(self.rows)

    def as_dicts(self) -> list:
        return [dict(zip(self.columns, row)) for row in self.rows]

    def scalar(self):
        if len(self.rows) != 1 or len(self.rows[0]) != 1:
            raise ExecutionError("scalar() needs exactly one row and one column")
        return self.rows[0][0]


class Engine:
    def __init__(self, partition_size: int = 4):
        self.catalog = Catalog(partition_size=partition_size)

    def execute(self, sql: str) -> Result:
        return self._run(parse(sql))

    def execute_script(self, sql: str) -> list:
        return [self._run(stmt) for stmt in parse_script(sql)]

    def explain(self, sql: str) -> str:
        stmt = parse(sql)
        if not isinstance(stmt, ast.Select):
            raise ExecutionError("EXPLAIN only supports SELECT")
        return plan_select(stmt, self.catalog).explain()

    def _run(self, stmt) -> Result:
        if isinstance(stmt, ast.CreateTable):
            self.catalog.create_table(stmt.name, stmt.columns)
            return Result(message=f"table {stmt.name} created")
        if isinstance(stmt, ast.Insert):
            table = self.catalog.get(stmt.table)
            rows = [[evaluate(e, {}) for e in row] for row in stmt.rows]
            count = table.insert(rows, stmt.columns or None)
            return Result(message=f"{count} rows inserted")
        if isinstance(stmt, ast.Select):
            plan = plan_select(stmt, self.catalog)
            columns, rows, stats = execute_plan(plan, self.catalog)
            return Result(columns=columns, rows=rows, stats=stats.as_dict())
        raise ExecutionError(f"unsupported statement {type(stmt).__name__}")
