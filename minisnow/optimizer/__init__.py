"""Optimizer (owned by the optimizer team): turns a SELECT AST into a physical plan."""

from minisnow.optimizer.planner import Plan, plan_select, extract_pushdown

__all__ = ["Plan", "plan_select", "extract_pushdown"]
