# Data Engineering Pipeline: ETL, Validation & Warehouse Reporting

Takes extracts from five systems of a wholesale distributor (CRM, two regional
ERPs with different file formats, a web shop and reference data), validates
every row against declarative data quality rules, quarantines what fails with
the reason and its exact source line, conforms the rest into a SQLite
warehouse, and produces a data quality scorecard, a sales KPI report and
spreadsheet-ready extracts on every run.

**My role:** Data Engineer

## Pipeline

```mermaid
flowchart LR
    subgraph incoming
      crm[crm/customers.csv]
      us[erp/invoices_us.csv]
      eu[erp/invoices_eu.csv ; decimal comma]
      web[web/orders.jsonl]
      ref[reference/products.csv, fx_rates.json]
    end
    incoming --> E[extract\n+ lineage] --> V[validate\nrules/*.json]
    V -->|error rows| Q[(quarantine)]
    V --> T[transform\nmerge customers, FX as-of, unify sales] --> L[load\none transaction, FK check]
    L --> W[(warehouse.db)]
    W --> R[report\nscorecard, KPIs, CSV/Excel extracts]
    E & V & T -. Parquet checkpoints .-> C[(runs/run_id)]
```

* **Extract** reads each format into canonical columns, still as text, and
  tags every row with its system, file, line number and file hash.
* **Validate** cleans and types values (decimal commas, three date formats,
  country spellings), then applies the rules in `rules/*.json`: not_null,
  regex, range, allowed values, unique, foreign keys, expressions, relative
  date ranges. `error` rows go to quarantine, `warn` issues are recorded,
  dataset checks (`min_rows`, `max_error_rate`) stop the run before anything
  is loaded. Catalogue: [`docs/rule_catalogue.md`](docs/rule_catalogue.md).
* **Transform** merges CRM duplicates that share an e-mail, matches web buyers
  to CRM customers by e-mail (creating web-only customers otherwise),
  converts every amount to USD with the rate of that day or the last business
  day before it, and builds one sales fact for both ERPs and the web shop.
* **Load** replaces the model tables in one transaction and checks foreign
  keys before committing; a failed load leaves the previous data in place.
* **Report** writes a data quality scorecard and a KPI report (Markdown and
  HTML), `sales_detail.csv`, one quarantine CSV per source system to send back
  to its owner, and `sales_pack.xlsx`.

Checkpoints and traceability:

* After extract, validate and transform, the stage output is saved as Parquet
  with a hash manifest. `--resume <run_id>` re-uses every intact checkpoint
  and continues from the stage that failed; a tampered checkpoint is
  recomputed.
* Input file hashes are recorded per run; a run whose inputs are unchanged
  since the last success is skipped.
* `python -m etl trace <document>` shows every loaded line of a document with
  file, line and hash, and every quarantined line with the rule it broke.

Tables and columns: [`docs/data_dictionary.md`](docs/data_dictionary.md).

## Run it

Python 3.9+ with pandas and pyarrow (openpyxl optional, for the Excel pack).

```bash
python -m etl generate                         # synthetic source files -> data/incoming
python -m etl run --run-date 2026-01-10        # full pipeline; reports in out/<run_id>/
python -m etl run --run-date 2026-01-10        # again: skipped, inputs unchanged
python -m etl run --force --fail-at load       # inject a failure ...
python -m etl run --resume <run_id>            # ... and resume from the checkpoints
python -m etl runs                             # run history with stage status
python -m etl trace INV-EU000031               # lineage of one invoice
python -m etl rules                            # rule catalogue
python -m pytest -q
```

## Layout

```
etl/generate.py     synthetic source files with the defects listed below
etl/extract.py      readers per format, lineage columns
etl/rules.py        rule engine: clean, cast, row rules, dataset checks, catalogue
etl/validate.py     valid / quarantine split, rule summary, critical checks
etl/transform.py    customer merge and matching, FX as-of join, sales fact, date dimension
etl/warehouse.py    transactional load, audit tables
etl/runner.py       stages, Parquet checkpoints, resume, input-file manifest
etl/report.py       data quality scorecard and KPI report (Markdown + HTML)
etl/extracts.py     sales CSV, per-source quarantine CSVs, Excel pack
rules/*.json        one rule file per dataset
sql/schema.sql      warehouse schema; sql/reports/*.sql the KPI queries
tests/              29 tests
```

## Results on the synthetic data

Default generated set (seed 11: one year of 2025 activity), run with
`--run-date 2026-01-10` on a Windows laptop:

| dataset | rows in | loaded | quarantined | main reasons |
|---|---|---|---|---|
| CRM customers | 412 | 412 | 0 | 37 warnings: 15 missing e-mails, 10 invalid e-mails, 12 duplicate e-mails |
| US invoices | 3,839 | 3,721 | 118 | unknown SKU, zero quantity, unknown customer, future date, 8 duplicate lines |
| EU invoices | 3,717 | 3,600 | 117 | same defects, from the `;` / decimal-comma file |
| web order lines | 5,636 | 5,615 | 21 orders | 7 truncated JSON lines, 14 orders without items |
| products / FX rates | 60 / 825 | all | 0 | |

* 12 duplicate CRM customers merged; 262 web-only buyers added; 662 customers
  in `dim_customer`.
* `fact_sales`: 12,957 lines, net revenue 2,436,746.79 USD, credit notes
  53,548.66 USD, web refund rate 3.85%, average paid web order 253.26 USD.
* Whole run: about 3 seconds (extract 0.3 s, validate 0.8 s, transform 0.3 s,
  load 0.3 s, reports and extracts 1.3 s).

Full outputs: [`docs/sample_dq_scorecard.md`](docs/sample_dq_scorecard.md),
[`docs/sample_kpi_report.md`](docs/sample_kpi_report.md).

Found while building it: the `unique` rule first treated missing e-mails as
duplicates of each other (26 hits instead of 12), and all-caps company names
from the CRM reached the top-customer report until cleaning title-cased them.

## Next steps

- Incremental loads for append-only sources instead of full snapshots
- Fuzzy matching (name + country) for web buyers whose e-mail differs from the CRM
- Rule thresholds per source owner, and an e-mail of the quarantine CSV to each owner
- Port the warehouse to Postgres or a cloud warehouse; the load is plain SQL
