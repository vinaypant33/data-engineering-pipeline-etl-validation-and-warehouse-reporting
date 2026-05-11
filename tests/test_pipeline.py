import json

import pandas as pd
import pytest

from conftest import RUN_DATE
from etl import warehouse
from etl.extract import extract_all
from etl.rules import load_rules
from etl.runner import run
from etl.transform import to_usd, transform
from etl.validate import CriticalCheckFailed, validate_all


@pytest.fixture(scope="module")
def validated(incoming):
    return validate_all(extract_all(incoming), load_rules(), RUN_DATE)


def test_every_row_is_either_valid_or_quarantined(incoming, validated):
    extracted = extract_all(incoming)
    for name, v in validated.items():
        assert len(v.valid) + len(v.quarantine) == len(extracted[name].data) + len(extracted[name].errors)


def test_quarantine_keeps_lineage_and_reasons(validated):
    q = validated["invoices_eu"].quarantine
    assert len(q) > 0
    assert q["_file"].eq("erp/invoices_eu.csv").all() and q["_row"].gt(1).all()
    assert q["reasons"].str.len().gt(0).all()
    # the raw text is kept as received (decimal comma)
    assert q["raw"].str.contains(",").any()


def test_known_defects_are_caught(validated):
    issues = pd.concat([v.issues for v in validated.values()])
    caught = set(issues["rule_id"])
    assert {"INV-003", "INV-004", "INV-008", "INV-009", "INV-010", "CUS-004", "CUS-007"} <= caught
    web_q = validated["web_order_lines"].quarantine
    assert (web_q["rule_ids"] == "PARSE").any()


def test_eu_prices_parsed_from_decimal_comma(validated):
    prices = validated["invoices_eu"].valid["unit_price"]
    assert prices.dtype.kind == "f" and prices.between(0.01, 1000).all()


def test_customers_are_merged_and_web_buyers_matched(validated):
    out = transform({k: v.valid for k, v in validated.items()})
    dim, xref = out["dim_customer"], out["customer_xref"]
    assert out["_stats"]["customers_merged"] > 0
    assert dim["customer_id"].is_unique and dim["email"].dropna().is_unique
    crm_ids = set(validated["customers"].valid["customer_id"])
    assert crm_ids <= set(xref.loc[xref["source_system"] == "crm", "source_id"])
    sales = out["fact_sales"]
    assert sales["customer_key"].isin(dim["customer_key"]).all()


def test_fx_as_of_join_uses_previous_business_day():
    lines = pd.DataFrame({"date": pd.to_datetime(["2025-01-04", "2025-01-06"]), "currency": ["EUR", "EUR"],
                          "amount_local": [92.0, 92.0]})
    fx = pd.DataFrame({"rate_date": pd.to_datetime(["2025-01-03", "2025-01-06"]), "currency": ["EUR", "EUR"],
                       "rate": [0.92, 0.80]})
    out = to_usd(lines, fx)
    assert out["fx_rate"].tolist() == [0.92, 0.80]  # Saturday uses Friday's rate
    assert out["amount_usd"].tolist() == [100.0, 115.0]


def test_end_to_end_run_loads_and_reconciles(incoming, tmp_path):
    db = str(tmp_path / "wh.db")
    result = run(incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)
    assert result["status"] == "success"
    conn = warehouse.connect(db)
    valid_lines = sum(len(result["validated"][d].valid) for d in ("invoices_us", "invoices_eu", "web_order_lines"))
    assert conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0] == valid_lines
    local = conn.execute("""SELECT ROUND(SUM(amount_local), 2) FROM fact_sales WHERE currency = 'USD'""").fetchone()[0]
    usd = conn.execute("""SELECT ROUND(SUM(amount_usd), 2) FROM fact_sales WHERE currency = 'USD'""").fetchone()[0]
    assert local == usd
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0] > 0


def test_resume_reuses_checkpoints(incoming, tmp_path):
    db = str(tmp_path / "wh.db")
    first = run(incoming, db, tmp_path / "runs", RUN_DATE, fail_at="load", log=lambda m: None)
    assert first["status"] == "failed"
    again = run(incoming, db, tmp_path / "runs", RUN_DATE, resume=first["run_id"], log=lambda m: None)
    assert again["status"] == "success"
    assert [again["stages"][s]["status"] for s in ("extract", "validate", "transform", "load")] == \
        ["reused", "reused", "reused", "success"]


def test_tampered_checkpoint_is_recomputed(incoming, tmp_path):
    db = str(tmp_path / "wh.db")
    first = run(incoming, db, tmp_path / "runs", RUN_DATE, fail_at="load", log=lambda m: None)
    target = tmp_path / "runs" / first["run_id"] / "transform" / "fact_sales.parquet"
    target.write_bytes(target.read_bytes()[:-10])
    again = run(incoming, db, tmp_path / "runs", RUN_DATE, resume=first["run_id"], log=lambda m: None)
    assert again["stages"]["transform"]["status"] == "success"


def test_unchanged_inputs_skip_and_changed_inputs_run(fresh_incoming, tmp_path):
    db = str(tmp_path / "wh.db")
    assert run(fresh_incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)["status"] == "success"
    assert run(fresh_incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)["status"] == "skipped"
    with open(fresh_incoming / "reference/products.csv", "a") as f:
        f.write("SKU-0999,Test Tea 999,Beverages,4.5,Y\n")
    assert run(fresh_incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)["status"] == "success"


def test_critical_check_stops_the_run_before_load(fresh_incoming, tmp_path):
    path = fresh_incoming / "erp/invoices_us.csv"
    lines = path.read_text().splitlines()
    broken = [lines[0]] + [l.replace(",USD", ",XXX") for l in lines[1:]]  # wrong currency everywhere
    path.write_text("\n".join(broken) + "\n")
    with pytest.raises(CriticalCheckFailed, match="invoices_us.max_error_rate"):
        validate_all(extract_all(fresh_incoming), load_rules(), RUN_DATE)
    db = str(tmp_path / "wh.db")
    result = run(fresh_incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)
    assert result["status"] == "failed"
    conn = warehouse.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0] == 0


def test_failed_load_leaves_previous_data(incoming, tmp_path):
    db = str(tmp_path / "wh.db")
    run(incoming, db, tmp_path / "runs", RUN_DATE, log=lambda m: None)
    conn = warehouse.connect(db)
    before = conn.execute("SELECT COUNT(*), SUM(amount_usd) FROM fact_sales").fetchone()
    tables = transform({k: v.valid for k, v in validate_all(extract_all(incoming), load_rules(), RUN_DATE).items()})
    tables["fact_sales"].loc[0, "product_key"] = 99999  # dangling key
    with pytest.raises(warehouse.LoadError):
        warehouse.load(conn, tables, "bad-run")
    assert conn.execute("SELECT COUNT(*), SUM(amount_usd) FROM fact_sales").fetchone() == before


def test_reports_are_written(incoming, tmp_path):
    result = run(incoming, str(tmp_path / "wh.db"), tmp_path / "runs", RUN_DATE, reports_dir=tmp_path / "out",
                 log=lambda m: None)
    out = tmp_path / "out" / result["run_id"]
    score = (out / "dq_scorecard.md").read_text()
    assert "## Rules with failures" in score and "INV-009" in score
    kpi = (out / "kpi_report.md").read_text()
    assert "## Net revenue by month (USD)" in kpi and "2025-01" in kpi
    assert (out / "kpi_report.html").read_text().startswith("<!doctype html>")
    detail = pd.read_csv(out / "sales_detail.csv")
    assert len(detail) == len(pd.read_sql_query("SELECT 1 FROM fact_sales", warehouse.connect(str(tmp_path / "wh.db"))))
    assert {"erp_us.csv", "erp_eu.csv", "web.csv"} <= {p.name for p in (out / "quarantine").iterdir()}
