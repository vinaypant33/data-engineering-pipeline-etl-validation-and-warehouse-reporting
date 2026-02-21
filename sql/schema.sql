-- Warehouse schema. Dimensions and fact are replaced as a whole by each run
-- (inside one transaction); audit tables are append-only and keyed by run_id.

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_key  INTEGER PRIMARY KEY,
    customer_id   TEXT NOT NULL UNIQUE,      -- surviving CRM id, or WEB-xxxxxxxx
    company_name  TEXT NOT NULL,
    email         TEXT,
    phone         TEXT,
    country       TEXT NOT NULL,
    segment       TEXT NOT NULL,
    created_date  TEXT,
    source        TEXT NOT NULL              -- crm | web
);

CREATE TABLE IF NOT EXISTS customer_xref (
    source_system TEXT NOT NULL,             -- crm (customer id) | email
    source_id     TEXT NOT NULL,
    customer_key  INTEGER NOT NULL REFERENCES dim_customer (customer_key),
    PRIMARY KEY (source_system, source_id)
);

CREATE TABLE IF NOT EXISTS dim_product (
    product_key    INTEGER PRIMARY KEY,
    sku            TEXT NOT NULL UNIQUE,
    product_name   TEXT NOT NULL,
    category       TEXT NOT NULL,
    list_price_usd REAL NOT NULL,
    active         INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key   INTEGER PRIMARY KEY,
    date       TEXT NOT NULL,
    year       INTEGER, quarter INTEGER, month INTEGER, month_name TEXT,
    iso_week   INTEGER, weekday TEXT, is_weekend INTEGER
);

CREATE TABLE IF NOT EXISTS fact_sales (
    channel      TEXT NOT NULL,              -- erp | web
    document_no  TEXT NOT NULL,
    line_no      INTEGER NOT NULL,
    date_key     INTEGER NOT NULL REFERENCES dim_date (date_key),
    customer_key INTEGER NOT NULL REFERENCES dim_customer (customer_key),
    product_key  INTEGER NOT NULL REFERENCES dim_product (product_key),
    status       TEXT NOT NULL,              -- invoiced | credit_note | paid | refunded | pending
    quantity     INTEGER NOT NULL,
    unit_price   REAL NOT NULL,
    currency     TEXT NOT NULL,
    amount_local REAL NOT NULL,
    fx_rate      REAL NOT NULL,
    amount_usd   REAL NOT NULL,
    _source      TEXT NOT NULL,              -- lineage: system, file, line, file hash
    _file        TEXT NOT NULL,
    _row         INTEGER NOT NULL,
    _file_sha    TEXT NOT NULL,
    _run_id      TEXT NOT NULL,
    PRIMARY KEY (channel, document_no, line_no)
);

-- audit ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS etl_run (
    run_id      TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL,               -- running | success | failed | skipped
    message     TEXT
);

CREATE TABLE IF NOT EXISTS etl_stage (
    run_id      TEXT NOT NULL,
    stage       TEXT NOT NULL,               -- extract | validate | transform | load | report
    status      TEXT NOT NULL,
    rows_out    INTEGER,
    seconds     REAL,
    checkpoint  TEXT,
    PRIMARY KEY (run_id, stage)
);

CREATE TABLE IF NOT EXISTS dq_rule_result (
    run_id      TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    rule_id     TEXT NOT NULL,
    type        TEXT,
    severity    TEXT,
    description TEXT,
    checked     INTEGER,
    failed      INTEGER,
    pass_rate   REAL,
    PRIMARY KEY (run_id, dataset, rule_id)
);

CREATE TABLE IF NOT EXISTS dq_check (
    run_id      TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    "check"     TEXT NOT NULL,
    "limit"     REAL,
    value       REAL,
    passed      INTEGER,
    PRIMARY KEY (run_id, dataset, "check")
);

CREATE TABLE IF NOT EXISTS quarantine (
    run_id      TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    _source     TEXT, _file TEXT, _row INTEGER, _file_sha TEXT,
    rule_ids    TEXT,
    reasons     TEXT,
    raw         TEXT
);

CREATE TABLE IF NOT EXISTS file_manifest (
    run_id      TEXT NOT NULL,
    path        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    bytes       INTEGER NOT NULL,
    PRIMARY KEY (run_id, path)
);
