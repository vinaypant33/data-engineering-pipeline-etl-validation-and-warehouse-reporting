# Data dictionary

Warehouse tables (`sql/schema.sql`). Model tables are replaced by every
successful run inside one transaction; audit tables are append-only.

## Model

| table | grain | notes |
|---|---|---|
| `dim_customer` | one customer after duplicate merge | `customer_id` is the surviving CRM id, or `WEB-xxxxxxxx` for web buyers the CRM does not know (segment `Unknown`); `source` says which |
| `customer_xref` | one source identifier | maps every CRM id (`source_system = 'crm'`) and every e-mail (`'email'`) to a `customer_key`; merged duplicates point at the survivor |
| `dim_product` | one SKU | from the product master; `active` 0/1 |
| `dim_date` | one day | covers the first to the last sales date |
| `fact_sales` | one document line | ERP invoice lines (`channel = 'erp'`, status `invoiced` or `credit_note`) and web order lines (`'web'`, status `paid`, `refunded` or `pending`) |

`fact_sales` measures: `quantity` (negative on credit notes), `unit_price` and
`amount_local` in the document currency, `fx_rate` (units of that currency per
USD, from the transaction date or the last business day before it) and
`amount_usd`.

Lineage on every fact row: `_source` (system), `_file` (path under the
incoming folder), `_row` (line in that file), `_file_sha` (first 12 hex digits
of the file's SHA-256) and `_run_id`. `python -m etl trace <document>` shows
them together with any quarantined lines of the same document.

Net revenue in the reports = `invoiced` + `credit_note` + `paid` lines.

## Audit

| table | contents |
|---|---|
| `etl_run` | one row per run: running / success / failed / skipped, timestamps, error message |
| `etl_stage` | per run and stage: success / reused (from checkpoint), rows out, seconds, checkpoint folder |
| `file_manifest` | input file hashes of each successful run; identical inputs skip the next run |
| `dq_rule_result` | per run, dataset and rule: rows checked, rows failed, pass rate |
| `dq_check` | per run and dataset: critical checks (`min_rows`, `max_error_rate`) |
| `quarantine` | every rejected row with lineage, broken rule ids, reasons and the raw values |

## Sources

| file | system | format |
|---|---|---|
| `crm/customers.csv` | CRM | CSV, ISO dates |
| `erp/invoices_us.csv` | US ERP | CSV, `MM/DD/YYYY`, USD |
| `erp/invoices_eu.csv` | EU ERP | `;`-separated, decimal comma, `DD.MM.YYYY`, German headers, EUR/GBP |
| `web/orders.jsonl` | web shop | JSON lines, nested items, buyer identified by e-mail |
| `reference/products.csv` | product master | CSV |
| `reference/fx_rates.json` | FX API | `{"base": "USD", "rates": {"YYYY-MM-DD": {"EUR": .., "GBP": ..}}}`, weekdays only |
