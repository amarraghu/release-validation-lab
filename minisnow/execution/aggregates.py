"""Aggregate functions. NULL inputs are ignored, except by COUNT(*)."""

from minisnow.errors import ExecutionError


class Accumulator:
    def __init__(self, name: str, star: bool = False):
        self.name = name
        self.star = star
        self.count = 0
        self.total = None
        self.best = None

    def add(self, value) -> None:
        if self.star:
            self.count += 1
            return
        if value is None:
            return
        self.count += 1
        if self.name in ("SUM", "AVG"):
            if isinstance(value, (bool, str)):
                raise ExecutionError(f"{self.name} needs numeric input, got {value!r}")
            self.total = value if self.total is None else self.total + value
        elif self.name == "MIN":
            if self.best is None or value < self.best:
                self.best = value
        elif self.name == "MAX":
            if self.best is None or value > self.best:
                self.best = value

    def result(self):
        if self.name == "COUNT":
            return self.count
        if self.name == "SUM":
            return self.total  # NULL when there were no non-NULL inputs
        if self.name == "AVG":
            return None if self.count == 0 else self.total / self.count
        if self.name in ("MIN", "MAX"):
            return self.best
        raise ExecutionError(f"unknown aggregate {self.name}")
