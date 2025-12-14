"""Load: write the conformed tables and the audit trail to the warehouse.

Dimensions and the fact are replaced in a single transaction, and foreign
keys are checked before it commits: a reader sees either the previous load or
the new one, never half of each.
"""
import datetime as dt
import sqlite3
from pathlib import Path

import pandas as pd

SCHEMA = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
MODEL_TABLES = ["dim_customer", "customer_xref", "dim_product", "dim_date", "fact_sales"]


class LoadError(Exception):
    pass


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text())
    return conn


def _records(df: pd.DataFrame) -> list:
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_bool_dtype(out[col]):
            out[col] = out[col].astype(int)
    out = out.astype(object).where(out.notna(), None)
    return [tuple(r) for r in out.itertuples(index=False)]


def _insert(conn, table: str, df: pd.DataFrame) -> int:
    cols = ", ".join(f'"{c}"' for c in df.columns)
    marks = ", ".join("?" for _ in df.columns)
    conn.executemany(f"INSERT INTO {table} ({cols}) VALUES ({marks})", _records(df))
    return len(df)


def load(conn: sqlite3.Connection, tables: dict, run_id: str) -> dict:
    counts = {}
    conn.execute("PRAGMA foreign_keys = OFF")  # checked explicitly below, before commit
    conn.execute("BEGIN")
    try:
        for t in reversed(MODEL_TABLES):
            conn.execute(f"DELETE FROM {t}")
        for t in MODEL_TABLES:
            df = tables[t].assign(_run_id=run_id) if t == "fact_sales" else tables[t]
            counts[t] = _insert(conn, t, df)
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise LoadError(f"{len(broken)} foreign key violations, e.g. {tuple(broken[0])}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return counts


def record_quality(conn: sqlite3.Connection, run_id: str, validated: dict) -> None:
    conn.execute("BEGIN")
    for name, v in validated.items():
        _insert(conn, "dq_rule_result", v.rule_summary.assign(run_id=run_id)[
            ["run_id", "dataset", "rule_id", "type", "severity", "description", "checked", "failed", "pass_rate"]])
        if v.checks:
            checks = pd.DataFrame(v.checks).assign(run_id=run_id)
            _insert(conn, "dq_check", checks[["run_id", "dataset", "check", "limit", "value", "passed"]])
        if len(v.quarantine):
            _insert(conn, "quarantine", v.quarantine.assign(run_id=run_id, dataset=name)[
                ["run_id", "dataset", "_source", "_file", "_row", "_file_sha", "rule_ids", "reasons", "raw"]])
    conn.execute("COMMIT")


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")
