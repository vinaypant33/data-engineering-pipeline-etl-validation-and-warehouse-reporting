"""Transform: conform the validated datasets into warehouse tables.

* **Customers.** The CRM has buyers entered twice under different ids; they
  share an e-mail address. Records with the same e-mail are merged into one
  customer (the earliest created record survives) and ``customer_xref`` maps
  every source id to the surviving key. Web-shop buyers are matched to CRM
  customers by e-mail; buyers the CRM has never seen become new customers.
* **Currency.** All amounts are converted to USD with the rate of the
  transaction date, or the last business day before it (the rate feed has no
  weekends): an as-of join.
* **Sales.** Both ERPs and the web shop become one fact table at document
  line grain, with each row's lineage (file, line number, file hash) kept.
"""
import hashlib

import pandas as pd


def conform_customers(crm: pd.DataFrame, web: pd.DataFrame):
    crm = crm.sort_values(["created_date", "customer_id"]).reset_index(drop=True)
    has_email = crm["email"].notna()
    survivor = crm[has_email].groupby("email")["customer_id"].transform("first")
    crm["survivor_id"] = crm["customer_id"]
    crm.loc[has_email, "survivor_id"] = survivor

    dim = crm[crm["customer_id"] == crm["survivor_id"]].copy()
    dim["source"] = "crm"
    dim = dim[["customer_id", "company_name", "email", "phone", "country", "segment", "created_date", "source"]]

    # web buyers the CRM does not know
    known = set(crm["email"].dropna())
    first_orders = (web.sort_values("placed_at").drop_duplicates("email")
                    [["email", "company_name", "country", "placed_at"]])
    new = first_orders[~first_orders["email"].isin(known)].copy()
    new["customer_id"] = "WEB-" + new["email"].map(lambda e: hashlib.sha1(e.encode()).hexdigest()[:8].upper())
    new["phone"], new["segment"], new["source"] = None, "Unknown", "web"
    new["created_date"] = new["placed_at"].dt.normalize()
    dim = pd.concat([dim, new[dim.columns]], ignore_index=True)
    dim.insert(0, "customer_key", range(1, len(dim) + 1))

    key_of = dict(zip(dim["customer_id"], dim["customer_key"]))
    xref = pd.concat([
        pd.DataFrame({"source_system": "crm", "source_id": crm["customer_id"],
                      "customer_key": crm["survivor_id"].map(key_of)}),
        pd.DataFrame({"source_system": "email", "source_id": dim["email"], "customer_key": dim["customer_key"]})
        .dropna(subset=["source_id"]),
    ], ignore_index=True)
    merged = int((crm["customer_id"] != crm["survivor_id"]).sum())
    return dim, xref, merged


def conform_products(products: pd.DataFrame) -> pd.DataFrame:
    dim = products[["sku", "product_name", "category", "list_price_usd", "active"]].sort_values("sku").copy()
    dim["active"] = dim["active"].eq("Y")
    dim.insert(0, "product_key", range(1, len(dim) + 1))
    return dim.reset_index(drop=True)


def to_usd(lines: pd.DataFrame, fx: pd.DataFrame) -> pd.DataFrame:
    """Add ``fx_rate`` and ``amount_usd`` using the latest rate on or before each date."""
    out = []
    lines = lines.assign(_order=range(len(lines)))
    for currency, part in lines.groupby("currency"):
        rates = fx[fx["currency"] == currency].sort_values("rate_date")[["rate_date", "rate"]]
        part = part.sort_values("date")
        merged = pd.merge_asof(part, rates, left_on="date", right_on="rate_date", direction="backward")
        missing = merged["rate"].isna()
        if missing.any():  # before the first published rate: use the first one
            merged.loc[missing, "rate"] = rates["rate"].iloc[0]
        out.append(merged.drop(columns="rate_date"))
    result = pd.concat(out).sort_values("_order").drop(columns="_order").rename(columns={"rate": "fx_rate"})
    result["amount_usd"] = (result["amount_local"] / result["fx_rate"]).round(2)
    return result.reset_index(drop=True)


LINEAGE = ["_source", "_file", "_row", "_file_sha"]


def build_sales(inv_us, inv_eu, web, xref, products, fx) -> pd.DataFrame:
    erp = pd.concat([inv_us, inv_eu], ignore_index=True)
    crm_keys = xref[xref["source_system"] == "crm"].set_index("source_id")["customer_key"]
    erp_lines = pd.DataFrame({
        "channel": "erp", "document_no": erp["invoice_no"], "line_no": erp["line_no"],
        "date": erp["invoice_date"], "customer_key": erp["customer_id"].map(crm_keys), "sku": erp["sku"],
        "quantity": erp["quantity"], "unit_price": erp["unit_price"], "currency": erp["currency"],
        "status": erp["invoice_no"].str.startswith("CN-").map({True: "credit_note", False: "invoiced"}),
        **{c: erp[c] for c in LINEAGE}})

    email_keys = xref[xref["source_system"] == "email"].set_index("source_id")["customer_key"]
    web_lines = pd.DataFrame({
        "channel": "web", "document_no": web["order_id"], "line_no": web["line_no"],
        "date": web["placed_at"].dt.normalize(), "customer_key": web["email"].map(email_keys), "sku": web["sku"],
        "quantity": web["quantity"], "unit_price": web["unit_price"], "currency": web["currency"],
        "status": web["status"], **{c: web[c] for c in LINEAGE}})

    sales = pd.concat([erp_lines, web_lines], ignore_index=True)
    if sales["customer_key"].isna().any():
        raise ValueError(f"{int(sales['customer_key'].isna().sum())} sales lines without a customer")
    sales["customer_key"] = sales["customer_key"].astype(int)
    sales["product_key"] = sales["sku"].map(products.set_index("sku")["product_key"]).astype(int)
    sales["quantity"] = sales["quantity"].astype(int)
    sales["amount_local"] = (sales["quantity"] * sales["unit_price"]).round(2)
    sales = to_usd(sales, fx)
    sales["date_key"] = sales["date"].dt.strftime("%Y%m%d").astype(int)
    cols = ["channel", "document_no", "line_no", "date_key", "customer_key", "product_key", "status", "quantity",
            "unit_price", "currency", "amount_local", "fx_rate", "amount_usd"] + LINEAGE
    return sales[cols]


def build_dates(sales: pd.DataFrame) -> pd.DataFrame:
    days = pd.to_datetime(sales["date_key"].astype(str), format="%Y%m%d")
    rng = pd.date_range(days.min(), days.max(), freq="D")
    return pd.DataFrame({"date_key": rng.strftime("%Y%m%d").astype(int), "date": rng.strftime("%Y-%m-%d"),
                         "year": rng.year, "quarter": rng.quarter, "month": rng.month,
                         "month_name": rng.strftime("%B"), "iso_week": rng.isocalendar().week.values,
                         "weekday": rng.strftime("%A"), "is_weekend": rng.weekday >= 5})


def transform(valid: dict) -> dict:
    """``valid`` maps dataset name -> validated DataFrame."""
    customers, xref, merged = conform_customers(valid["customers"], valid["web_order_lines"])
    products = conform_products(valid["products"])
    sales = build_sales(valid["invoices_us"], valid["invoices_eu"], valid["web_order_lines"], xref, products,
                        valid["fx_rates"])
    return {"dim_customer": customers, "customer_xref": xref, "dim_product": products,
            "dim_date": build_dates(sales), "fact_sales": sales, "_stats": {"customers_merged": merged}}
