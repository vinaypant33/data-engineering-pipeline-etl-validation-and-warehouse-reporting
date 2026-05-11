"""Analytics-ready extracts for people who live in spreadsheets.

* ``sales_detail.csv`` - the fact joined to its dimensions, one row per
  document line, ready for a pivot table;
* ``quarantine/<source>.csv`` - rejected rows per source system with file,
  line number and reasons, to send back to the owner of that system;
* ``sales_pack.xlsx`` - monthly revenue, top customers and the quality
  summary in one workbook (needs openpyxl; skipped without it).
"""
import sqlite3
from pathlib import Path

import pandas as pd

from .report import query

DETAIL = """
SELECT d.date, f.channel, f.document_no, f.line_no, f.status,
       c.customer_id, c.company_name, c.country, c.segment,
       p.sku, p.product_name, p.category,
       f.quantity, f.unit_price, f.currency, f.amount_local, f.fx_rate, f.amount_usd,
       f._file AS source_file, f._row AS source_line
FROM fact_sales f
JOIN dim_date d USING (date_key)
JOIN dim_customer c USING (customer_key)
JOIN dim_product p USING (product_key)
ORDER BY d.date, f.channel, f.document_no, f.line_no
"""


def write_extracts(conn: sqlite3.Connection, run_id: str, out_dir) -> list:
    out = Path(out_dir)
    (out / "quarantine").mkdir(parents=True, exist_ok=True)
    written = []

    detail = pd.read_sql_query(DETAIL, conn)
    detail.to_csv(out / "sales_detail.csv", index=False)
    written.append(out / "sales_detail.csv")

    q = pd.read_sql_query("SELECT * FROM quarantine WHERE run_id = ? ORDER BY _source, _file, _row", conn,
                          params=(run_id,))
    for source, part in q.groupby("_source"):
        path = out / "quarantine" / f"{source}.csv"
        part.drop(columns=["run_id"]).to_csv(path, index=False)
        written.append(path)

    try:
        import openpyxl  # noqa: F401
    except ImportError:
        return written
    summary = q.groupby(["dataset", "reasons"]).size().reset_index(name="rows").sort_values("rows", ascending=False)
    with pd.ExcelWriter(out / "sales_pack.xlsx", engine="openpyxl") as xl:
        query(conn, "monthly_revenue").to_excel(xl, sheet_name="Monthly revenue", index=False)
        query(conn, "top_customers").to_excel(xl, sheet_name="Top customers", index=False)
        summary.to_excel(xl, sheet_name="Quarantine summary", index=False)
    written.append(out / "sales_pack.xlsx")
    return written
