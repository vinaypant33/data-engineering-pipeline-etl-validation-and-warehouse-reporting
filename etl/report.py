"""Reporting outputs, written after every successful load.

* ``dq_scorecard``: what came in, what was kept, what was quarantined and why,
  per dataset and per rule, plus the trend over recent runs.
* ``kpi_report``: business numbers from the warehouse (queries in
  ``sql/reports/``), so reports are produced by the pipeline instead of by
  hand from spreadsheets.

Both are written as Markdown (for the repo / wiki) and HTML (to e-mail or open
in a browser).
"""
import html
import sqlite3
from pathlib import Path

import pandas as pd

REPORT_SQL = Path(__file__).resolve().parent.parent / "sql" / "reports"


def _q(conn: sqlite3.Connection, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)


def query(conn: sqlite3.Connection, name: str) -> pd.DataFrame:
    return _q(conn, (REPORT_SQL / f"{name}.sql").read_text())


def _md_table(df: pd.DataFrame) -> str:
    if df.empty:
        return "_none_\n"
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(_fmt(v) for v in row) + " |")
    return "\n".join(lines) + "\n"


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:,.4f}" if abs(v) < 1 and v != 0 else f"{v:,.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    return "" if v is None else str(v)


def _html(title: str, sections: list) -> str:
    body = []
    for heading, content in sections:
        body.append(f"<h2>{html.escape(heading)}</h2>")
        if isinstance(content, pd.DataFrame):
            body.append(content.to_html(index=False, border=0, classes="t", na_rep="",
                                        float_format=lambda x: f"{x:,.2f}"))
        else:
            body.append(f"<p>{html.escape(str(content))}</p>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;color:#1f2937}} h1{{font-size:20px}}
h2{{font-size:15px;margin-top:28px}} table.t{{border-collapse:collapse}}
.t td,.t th{{padding:4px 10px;border-bottom:1px solid #e5e7eb;text-align:right}}
.t td:first-child,.t th:first-child{{text-align:left}} .t th{{background:#f3f4f6}}</style></head>
<body><h1>{html.escape(title)}</h1>{''.join(body)}</body></html>"""


def scorecard(conn: sqlite3.Connection, run_id: str) -> list:
    datasets = _q(conn, """
        SELECT r.dataset,
               MAX(r.checked) AS rows_in,
               COALESCE((SELECT COUNT(*) FROM quarantine q WHERE q.run_id = r.run_id AND q.dataset = r.dataset), 0)
                   AS quarantined,
               SUM(CASE WHEN r.severity = 'warn' THEN r.failed ELSE 0 END) AS warnings
        FROM dq_rule_result r WHERE r.run_id = ? GROUP BY r.dataset ORDER BY r.dataset""", (run_id,))
    datasets["loaded"] = datasets["rows_in"] - datasets["quarantined"].clip(upper=datasets["rows_in"])
    datasets["quality_pct"] = (100 * datasets["loaded"] / datasets["rows_in"]).round(2)
    rules = _q(conn, """SELECT dataset, rule_id, severity, description, failed, pass_rate FROM dq_rule_result
                        WHERE run_id = ? AND failed > 0 ORDER BY failed DESC""", (run_id,))
    reasons = _q(conn, """SELECT dataset, reasons, COUNT(*) AS rows FROM quarantine WHERE run_id = ?
                          GROUP BY 1, 2 ORDER BY rows DESC LIMIT 12""", (run_id,))
    checks = _q(conn, """SELECT dataset, "check", "limit", value, CASE passed WHEN 1 THEN 'pass' ELSE 'FAIL' END
                         AS result FROM dq_check WHERE run_id = ? ORDER BY dataset""", (run_id,))
    trend = _q(conn, """SELECT r.run_id, r.status, r.finished_at,
                               (SELECT COUNT(*) FROM quarantine q WHERE q.run_id = r.run_id) AS quarantined
                        FROM etl_run r WHERE r.status != 'running' ORDER BY r.started_at DESC LIMIT 10""")
    return [("Datasets", datasets[["dataset", "rows_in", "loaded", "quarantined", "warnings", "quality_pct"]]),
            ("Rules with failures", rules), ("Top quarantine reasons", reasons),
            ("Dataset checks (critical)", checks), ("Recent runs", trend)]


def kpis(conn: sqlite3.Connection) -> list:
    return [("Headline", query(conn, "headline")), ("Net revenue by month (USD)", query(conn, "monthly_revenue")),
            ("Top 10 customers", query(conn, "top_customers")),
            ("Revenue by category and country", query(conn, "category_country"))]


def write_reports(conn: sqlite3.Connection, run_id: str, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, title, sections in (("dq_scorecard", f"Data quality scorecard - run {run_id}", scorecard(conn, run_id)),
                                  ("kpi_report", f"Sales KPIs - run {run_id}", kpis(conn))):
        md = [f"# {title}\n"] + [f"## {h}\n\n{_md_table(df)}" for h, df in sections]
        (out / f"{name}.md").write_text("\n".join(md), encoding="utf-8")
        (out / f"{name}.html").write_text(_html(title, sections), encoding="utf-8")
        written += [out / f"{name}.md", out / f"{name}.html"]
    return written
