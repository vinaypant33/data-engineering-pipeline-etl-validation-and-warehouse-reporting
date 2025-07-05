"""Extract: read every source file into a DataFrame with canonical column names.

Values stay as text at this point: turning "12,93" or "01.02.2025" into
numbers and dates is a validation concern, so a value that does not parse is
reported with its row instead of becoming a silent NaN here.

Every row carries its lineage, which follows it into the warehouse:

    _source   system name (crm, erp_us, erp_eu, web, reference)
    _file     path relative to the incoming folder
    _row      line number in that file (header = line 1)
    _file_sha first 12 hex digits of the file's SHA-256
"""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

LINEAGE = ["_source", "_file", "_row", "_file_sha"]


@dataclass
class Source:
    name: str
    path: str
    system: str
    reader: str
    options: dict = field(default_factory=dict)


SOURCES = [
    Source("customers", "crm/customers.csv", "crm", "delimited"),
    Source("invoices_us", "erp/invoices_us.csv", "erp_us", "delimited"),
    Source("invoices_eu", "erp/invoices_eu.csv", "erp_eu", "delimited", {
        "sep": ";",
        "rename": {"Rechnungsnr": "invoice_no", "Pos": "line_no", "Kundennr": "customer_id", "Datum": "invoice_date",
                   "Artikel": "sku", "Menge": "quantity", "Preis": "unit_price", "Waehrung": "currency"}}),
    Source("web_order_lines", "web/orders.jsonl", "web", "orders_jsonl"),
    Source("products", "reference/products.csv", "reference", "delimited"),
    Source("fx_rates", "reference/fx_rates.json", "reference", "fx_json"),
]


@dataclass
class Extracted:
    source: Source
    data: pd.DataFrame
    errors: pd.DataFrame  # rows that could not even be parsed
    sha256: str
    bytes: int


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _lineage(df: pd.DataFrame, src: Source, sha: str) -> pd.DataFrame:
    df["_source"], df["_file"], df["_file_sha"] = src.system, src.path, sha[:12]
    return df


def read_delimited(path: Path, src: Source, sha: str):
    df = pd.read_csv(path, sep=src.options.get("sep", ","), dtype=str, keep_default_na=False, encoding="utf-8")
    df = df.rename(columns=src.options.get("rename", {}))
    df["_row"] = range(2, len(df) + 2)
    return _lineage(df, src, sha), pd.DataFrame(columns=["_row", "error", "raw"])


def read_orders_jsonl(path: Path, src: Source, sha: str):
    """One output row per order line; order fields repeated on each line."""
    lines, errors = [], []
    with open(path, encoding="utf-8") as f:
        for n, text in enumerate(f, start=1):
            if not text.strip():
                continue
            try:
                order = json.loads(text)
            except json.JSONDecodeError as e:
                errors.append({"_row": n, "error": f"malformed_json: {e.msg}", "raw": text[:200]})
                continue
            items = order.get("items") or []
            if not items:
                errors.append({"_row": n, "error": "order_without_items", "raw": text[:200]})
                continue
            buyer = order.get("customer") or {}
            for i, item in enumerate(items, start=1):
                lines.append({
                    "order_id": order.get("order_id", ""), "line_no": str(i), "placed_at": order.get("placed_at", ""),
                    "email": buyer.get("email", ""), "company_name": buyer.get("name", ""),
                    "country": buyer.get("country", ""), "currency": order.get("currency", ""),
                    "status": order.get("status", ""), "sku": item.get("sku", ""),
                    "quantity": str(item.get("qty", "")), "unit_price": str(item.get("price", "")), "_row": n,
                })
    return _lineage(pd.DataFrame(lines), src, sha), pd.DataFrame(errors, columns=["_row", "error", "raw"])


def read_fx_json(path: Path, src: Source, sha: str):
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = [{"rate_date": day, "currency": cur, "rate": str(rate), "_row": 0}
            for day, rates in doc["rates"].items() for cur, rate in rates.items()]
    rows += [{"rate_date": day, "currency": doc["base"], "rate": "1", "_row": 0} for day in doc["rates"]]
    return _lineage(pd.DataFrame(rows), src, sha), pd.DataFrame(columns=["_row", "error", "raw"])


READERS = {"delimited": read_delimited, "orders_jsonl": read_orders_jsonl, "fx_json": read_fx_json}


def extract(incoming: Path, src: Source) -> Extracted:
    path = Path(incoming) / src.path
    sha = sha256(path)
    data, errors = READERS[src.reader](path, src, sha)
    return Extracted(src, data, errors, sha, path.stat().st_size)


def extract_all(incoming: Path) -> dict:
    return {s.name: extract(incoming, s) for s in SOURCES}
