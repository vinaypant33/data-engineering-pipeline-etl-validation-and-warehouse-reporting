"""Synthetic source extracts for a wholesale distributor.

Five systems drop files into an ``incoming/`` folder, each with its own
format and its own problems - which is the point of the pipeline:

    crm/customers.csv          CRM export: duplicates by e-mail, messy country names,
                               invalid or missing e-mails, padded strings
    erp/invoices_us.csv        US ERP: MM/DD/YYYY dates, USD
    erp/invoices_eu.csv        EU ERP: ';' delimiter, decimal comma, DD.MM.YYYY,
                               German headers, EUR and GBP
    web/orders.jsonl           web shop: nested line items, customers by e-mail only,
                               an occasional truncated line
    reference/products.csv     product master
    reference/fx_rates.json    daily FX rates from an API, weekdays only

Both ERPs also carry zero-quantity lines, unknown SKUs, invoices for unknown
customers, exact duplicate lines and a few dates in the future. Credit notes
(``CN-`` prefix) legitimately have negative quantities.
"""
import datetime as dt
import json
import random
from pathlib import Path

COUNTRIES = {"US": ["USA", "United States", "US", "u.s.a."], "DE": ["Germany", "DE", "Deutschland"],
             "GB": ["United Kingdom", "UK", "GB", "Great Britain"], "FR": ["France", "FR"],
             "IN": ["India", "IN"]}
SEGMENTS = ["Retail", "Wholesale", "Hospitality"]
CATEGORIES = {"Beverages": (8, 40), "Dairy": (5, 30), "Bakery": (3, 15), "Produce": (2, 12), "Pantry": (4, 25)}
WORDS = ["Blue", "River", "Oak", "Summit", "Harbor", "Golden", "Maple", "Union", "North", "Bright"]
KINDS = ["Foods", "Market", "Traders", "Cafe", "Grocers", "Supplies", "Deli"]


def _company(rng):
    return f"{rng.choice(WORDS)} {rng.choice(WORDS)} {rng.choice(KINDS)}"


def _phone(rng):
    digits = "".join(str(rng.randrange(10)) for _ in range(10))
    style = rng.randrange(3)
    if style == 0:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    if style == 1:
        return f"+1-{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return digits


def generate(out_dir, seed: int = 11, n_customers: int = 400, n_products: int = 60,
             start: dt.date = dt.date(2025, 1, 1), days: int = 365, today: dt.date = dt.date(2026, 1, 10)) -> dict:
    rng = random.Random(seed)
    out = Path(out_dir)
    for sub in ("crm", "erp", "web", "reference"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    stats = {}

    # --- products -----------------------------------------------------------
    products = []
    for i in range(1, n_products + 1):
        cat = rng.choice(list(CATEGORIES))
        lo, hi = CATEGORIES[cat]
        products.append({"sku": f"SKU-{i:04d}", "product_name": f"{rng.choice(WORDS)} {cat} {i}",
                         "category": cat, "list_price_usd": round(rng.uniform(lo, hi), 2),
                         "active": "Y" if rng.random() > 0.08 else "N"})
    with open(out / "reference/products.csv", "w", encoding="utf-8", newline="") as f:
        f.write("sku,product_name,category,list_price_usd,active\n")
        for p in products:
            f.write(f"{p['sku']},{p['product_name']},{p['category']},{p['list_price_usd']},{p['active']}\n")

    # --- fx rates (weekdays only, like most rate APIs) --------------------------
    rates, eur, gbp = {}, 0.92, 0.79
    for d in range(days + 20):
        day = start + dt.timedelta(days=d)
        eur = round(eur * (1 + rng.gauss(0, 0.003)), 4)
        gbp = round(gbp * (1 + rng.gauss(0, 0.003)), 4)
        if day.weekday() < 5:
            rates[day.isoformat()] = {"EUR": eur, "GBP": gbp}
    (out / "reference/fx_rates.json").write_text(json.dumps({"base": "USD", "rates": rates}, indent=1))

    # --- CRM customers --------------------------------------------------------
    customers, rows = [], []
    for i in range(1, n_customers + 1):
        country = rng.choices(list(COUNTRIES), [0.45, 0.2, 0.15, 0.1, 0.1])[0]
        name = _company(rng)
        email = f"buyer{i}@{name.split()[0].lower()}{i}.example.com"
        c = {"customer_id": f"CRM-{i:05d}", "company_name": name, "email": email, "country": country,
             "segment": rng.choice(SEGMENTS),
             "created_date": (start - dt.timedelta(days=rng.randrange(30, 900))).isoformat()}
        customers.append(c)
        row = dict(c, country=rng.choice(COUNTRIES[country]), phone=_phone(rng))
        r = rng.random()
        if r < 0.03:
            row["email"] = ""
        elif r < 0.05:
            row["email"] = email.replace("@", " at ")
        if rng.random() < 0.1:
            row["company_name"] = f"  {name.upper()} "
        rows.append(row)
    dupes = rng.sample(rows, 12)  # re-keyed duplicates: same buyer entered twice
    for k, d in enumerate(dupes):
        if d["email"] and "@" in d["email"]:
            rows.append(dict(d, customer_id=f"CRM-{n_customers + k + 1:05d}", email=d["email"].upper(),
                             created_date=(start + dt.timedelta(days=rng.randrange(0, 200))).isoformat()))
    stats["crm_rows"] = len(rows)
    with open(out / "crm/customers.csv", "w", encoding="utf-8", newline="") as f:
        f.write("customer_id,company_name,email,phone,country,segment,created_date\n")
        for r in rows:
            f.write(f"{r['customer_id']},\"{r['company_name']}\",{r['email']},{r['phone']},{r['country']},"
                    f"{r['segment']},{r['created_date']}\n")

    def line_defects(line):
        r = rng.random()
        if r < 0.01:
            line["qty"] = 0
        elif r < 0.02:
            line["sku"] = f"SKU-{rng.randrange(900, 999):04d}"
        elif r < 0.027:
            line["cust"] = f"CRM-{rng.randrange(90000, 99999)}"
        elif r < 0.03:
            line["date"] = today + dt.timedelta(days=rng.randrange(5, 60))
        return line

    # --- ERP invoices -----------------------------------------------------------
    by_region = {"US": [c for c in customers if c["country"] == "US"],
                 "EU": [c for c in customers if c["country"] != "US" and c["country"] != "IN"]}
    for region, path in (("US", "erp/invoices_us.csv"), ("EU", "erp/invoices_eu.csv")):
        lines, inv = [], 0
        for d in range(days):
            day = start + dt.timedelta(days=d)
            for _ in range(rng.randint(2, 7) if day.weekday() < 5 else rng.randint(0, 2)):
                inv += 1
                cust = rng.choice(by_region[region])
                credit = rng.random() < 0.03
                currency = "USD" if region == "US" else ("GBP" if cust["country"] == "GB" else "EUR")
                for ln in range(1, rng.randint(1, 5) + 1):
                    p = rng.choice(products)
                    fx = 1.0 if currency == "USD" else rates.get(day.isoformat(), {"EUR": 0.92, "GBP": 0.79})[currency]
                    qty = rng.randint(1, 40) * (-1 if credit else 1)
                    line = {"inv": f"{'CN' if credit else 'INV'}-{region}{inv:06d}", "line": ln,
                            "cust": cust["customer_id"], "date": day, "sku": p["sku"], "qty": qty,
                            "price": round(p["list_price_usd"] * fx * rng.uniform(0.85, 1.0), 2), "cur": currency}
                    lines.append(line_defects(line))
        lines += [dict(x) for x in rng.sample(lines, 8)]  # exact duplicates from a double export
        stats[f"erp_{region.lower()}_rows"] = len(lines)
        with open(out / path, "w", encoding="utf-8", newline="") as f:
            if region == "US":
                f.write("invoice_no,line_no,customer_id,invoice_date,sku,quantity,unit_price,currency\n")
                for x in lines:
                    f.write(f"{x['inv']},{x['line']},{x['cust']},{x['date']:%m/%d/%Y},{x['sku']},{x['qty']},"
                            f"{x['price']:.2f},{x['cur']}\n")
            else:
                f.write("Rechnungsnr;Pos;Kundennr;Datum;Artikel;Menge;Preis;Waehrung\n")
                for x in lines:
                    price = f"{x['price']:.2f}".replace(".", ",")  # decimal comma
                    f.write(f"{x['inv']};{x['line']};{x['cust']};{x['date']:%d.%m.%Y};{x['sku']};{x['qty']};"
                            f"{price};{x['cur']}\n")

    # --- web shop orders ----------------------------------------------------------
    n_orders = 0
    with open(out / "web/orders.jsonl", "w", encoding="utf-8") as f:
        for d in range(days):
            day = start + dt.timedelta(days=d)
            for _ in range(rng.randint(3, 9)):
                n_orders += 1
                if rng.random() < 0.7:
                    c = rng.choice(customers)
                    buyer = {"email": c["email"].upper() if rng.random() < 0.2 else c["email"],
                             "name": c["company_name"], "country": c["country"]}
                else:  # web-only buyer, not in the CRM
                    k = rng.randrange(1, 250)
                    buyer = {"email": f"shop{k}@mail.example.org", "name": f"{_company(rng)}",
                             "country": rng.choice(list(COUNTRIES))}
                currency = rng.choice(["USD", "USD", "EUR", "GBP"])
                fx = 1.0 if currency == "USD" else rates.get(day.isoformat(), {"EUR": 0.92, "GBP": 0.79})[currency]
                items = []
                for p in rng.sample(products, rng.randint(1, 4)):
                    price = round(p["list_price_usd"] * fx, 2)
                    items.append({"sku": p["sku"], "qty": rng.randint(1, 12),
                                  "price": str(price) if rng.random() < 0.03 else price})
                placed = dt.datetime.combine(day, dt.time()) + dt.timedelta(seconds=rng.randrange(86400))
                order = {"order_id": f"W{n_orders:07d}", "placed_at": placed.isoformat() + "Z", "customer": buyer,
                         "currency": currency, "status": rng.choices(["paid", "refunded", "pending"], [0.9, 0.04, 0.06])[0],
                         "items": items if rng.random() > 0.005 else []}
                text = json.dumps(order)
                if rng.random() < 0.003:
                    text = text[: len(text) // 2]  # truncated by a failed upload
                f.write(text + "\n")
    stats["web_orders"] = n_orders
    return stats
