import datetime as dt

import pandas as pd
import pytest

from etl.rules import RuleSet, clean_and_cast, evaluate, evaluate_rule, load_rules

RD = dt.date(2026, 1, 10)


def rs(schema=None, rules=None, lookups=None):
    return RuleSet("t", schema or {}, rules or [], {}, lookups or {})


def test_cast_decimal_comma_and_dates():
    df = pd.DataFrame({"p": ["12,50", "x", ""], "d": ["31.12.2025", "2025-12-31", ""]})
    typed, issues = clean_and_cast(df, rs({"p": {"type": "decimal", "decimal": ","},
                                           "d": {"type": "date", "format": "%d.%m.%Y"}}))
    assert typed["p"].tolist()[0] == 12.5
    assert pd.isna(typed["p"][2]) and pd.isna(typed["d"][2])  # empty is missing, not an error
    assert sorted(zip(issues["_idx"], issues["column"])) == [(1, "d"), (1, "p")]


def test_cast_int_rejects_fractions():
    typed, issues = clean_and_cast(pd.DataFrame({"q": ["3", "2.5", "-4"]}), rs({"q": {"type": "int"}}))
    assert typed["q"].tolist()[0] == 3 and typed["q"].tolist()[2] == -4
    assert issues["_idx"].tolist() == [1]


def test_string_cleaning_and_lookup():
    df = pd.DataFrame({"c": ["  usa ", "Deutschland", "Mars"], "n": ["  A   B  ", "x", "y"]})
    typed, issues = clean_and_cast(df, rs({"c": {"type": "str", "map": "countries"}, "n": {"type": "str", "collapse": True}},
                                          lookups={"countries": {"USA": "US", "deutschland": "DE"}}))
    assert typed["c"].tolist() == ["US", "DE", "Mars"]
    assert typed["n"][0] == "A B"
    assert issues["_idx"].tolist() == [2]


@pytest.mark.parametrize("rule, expected", [
    ({"type": "not_null", "columns": ["a"]}, [1]),
    ({"type": "regex", "column": "b", "pattern": "x\\d"}, [2]),
    ({"type": "range", "column": "n", "min": 0, "max": 10}, [0]),
    ({"type": "allowed", "column": "b", "values": ["x1", "x2"]}, [2]),
    ({"type": "unique", "columns": ["a"]}, [2]),
    ({"type": "expression", "expr": "n > 0"}, [0]),
])
def test_row_rules(rule, expected):
    df = pd.DataFrame({"a": ["k", None, "k"], "b": ["x1", "x2", "y"], "n": [-1, 5, 7]})
    issues = evaluate_rule(df, dict(rule, id="R", severity="error"), {}, RD)
    assert sorted(issues["_idx"]) == expected


def test_unique_ignores_missing_values():
    df = pd.DataFrame({"e": [None, None, "a", "a"]})
    issues = evaluate_rule(df, {"id": "U", "type": "unique", "columns": ["e"]}, {}, RD)
    assert issues["_idx"].tolist() == [3]


def test_foreign_key_and_relative_dates():
    df = pd.DataFrame({"sku": ["A", "B"], "d": pd.to_datetime(["2026-01-01", "2026-02-01"])})
    fk = evaluate_rule(df, {"id": "F", "type": "foreign_key", "column": "sku", "ref": "p.sku"},
                       {"p": pd.DataFrame({"sku": ["A"]})}, RD)
    future = evaluate_rule(df, {"id": "D", "type": "date_range", "column": "d", "max": "run_date"}, {}, RD)
    grace = evaluate_rule(df, {"id": "D", "type": "date_range", "column": "d", "max": "run_date+30d"}, {}, RD)
    assert fk["_idx"].tolist() == [1] and future["_idx"].tolist() == [1] and grace.empty


def test_shipped_rule_files_load():
    rules = load_rules()
    assert set(rules) == {"customers", "invoices_us", "invoices_eu", "web_order_lines", "products", "fx_rates"}
    assert rules["invoices_eu"].schema["unit_price"]["decimal"] == ","


def test_evaluate_with_no_issues_returns_empty_frame():
    out = evaluate(pd.DataFrame({"a": [1]}), rs(rules=[{"id": "N", "type": "not_null", "columns": ["a"]}]))
    assert out.empty and list(out.columns) == ["_idx", "rule_id", "severity", "column", "message"]


def test_all_caps_names_become_title_case():
    df = pd.DataFrame({"n": ["  HARBOR RIVER TRADERS ", "Blue Oak Cafe", "ABC"]})
    typed, _ = clean_and_cast(df, rs({"n": {"type": "str", "title_if_upper": True}}))
    assert typed["n"].tolist() == ["Harbor River Traders", "Blue Oak Cafe", "ABC"]
