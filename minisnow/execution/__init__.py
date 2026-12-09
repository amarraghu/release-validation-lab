"""Execution (owned by the execution team): expression evaluation and operators."""

from minisnow.execution.executor import execute_plan
from minisnow.execution.expressions import evaluate, is_true

__all__ = ["execute_plan", "evaluate", "is_true"]
