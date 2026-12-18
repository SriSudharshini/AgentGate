"""Exact arithmetic. Numbers in reports come from here, never from the model."""

from __future__ import annotations

import ast
import json
import operator
import re
import sqlite3
from typing import Any

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def calculate(expression: str) -> float:
    """Evaluate + - * / and parentheses. No names, calls or attributes."""

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        raise ValueError("only numbers and + - * / ( ) are allowed")

    if len(expression) > 500:
        raise ValueError("expression is too long")
    return round(walk(ast.parse(expression, mode="eval").body), 2)


def run_sql(rows: Any, query: str) -> list[dict]:
    """Load rows into a throwaway table called ``data`` and run one SELECT on it."""
    if isinstance(rows, str):
        rows = json.loads(rows)
    if isinstance(rows, dict):
        rows = rows.get("items", [rows])
    rows = [r for r in rows or [] if isinstance(r, dict)]
    if not re.match(r"\s*(select|with)\b", query, re.I) or ";" in query.rstrip().rstrip(";"):
        raise ValueError("only one SELECT statement is allowed")
    columns = list(dict.fromkeys(k for r in rows for k in r))
    if not columns:
        return []
    db = sqlite3.connect(":memory:")
    try:
        names = ", ".join('"' + c.replace('"', "") + '"' for c in columns)
        db.execute(f"CREATE TABLE data({names})")
        marks = ", ".join("?" * len(columns))
        values = [[_cell(r.get(c)) for c in columns] for r in rows]
        db.executemany(f"INSERT INTO data VALUES ({marks})", values)
        db.execute("PRAGMA query_only = ON")
        cursor = db.execute(query)
        heads = [d[0] for d in cursor.description]
        return [dict(zip(heads, row, strict=True)) for row in cursor.fetchmany(200)]
    finally:
        db.close()


def _cell(value: Any) -> Any:
    return value if isinstance(value, (int, float, str, type(None))) else json.dumps(value)
