import pytest

from mock_tools.analysis import calculate, run_sql


def test_calculator_is_exact_and_closed():
    assert calculate("(118500.5 - 86050.5) * 2") == 64900
    for bad in ("__import__('os')", "a + 1", "2 ** 999", "open('x')"):
        with pytest.raises((ValueError, SyntaxError)):
            calculate(bad)


def test_sql_is_select_only():
    rows = [{"a": 1}, {"a": 2}]
    assert run_sql(rows, "SELECT SUM(a) AS s FROM data") == [{"s": 3}]
    assert run_sql({"items": rows}, "SELECT COUNT(*) AS n FROM data;") == [{"n": 2}]
    for bad in ("DELETE FROM data", "SELECT 1; DROP TABLE data", "PRAGMA user_version"):
        with pytest.raises(ValueError):
            run_sql(rows, bad)
