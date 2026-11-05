# Data quality rule catalogue

Generated from `rules/*.json` with `python -m etl rules`.

## customers

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| CUS-001 | not_null | customer_id, company_name, country | error | not_null |
| CUS-002 | regex | customer_id | error | customer id format CRM-00000 |
| CUS-003 | unique | customer_id | error | duplicate customer id |
| CUS-004 | not_null | email | warn | not_null |
| CUS-005 | regex | email | warn | e-mail is not valid |
| CUS-006 | allowed | segment | error | unknown segment |
| CUS-007 | unique | email | warn | e-mail used by more than one customer id (merged in transform) |

Dataset checks (critical): min_rows = 10, max_error_rate = 0.05

## fx_rates

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| FX-001 | not_null | rate_date, currency, rate | error | not_null |
| FX-002 | unique | rate_date, currency | error | two rates for one day |
| FX-003 | range | rate | error | implausible rate (units per USD) |

Dataset checks (critical): min_rows = 20, max_error_rate = 0.0

## invoices_eu

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| INV-001 | not_null | invoice_no, line_no, customer_id, invoice_date, sku, quantity, unit_price | error | not_null |
| INV-002 | regex | invoice_no | error | invoice number format |
| INV-003 | unique | invoice_no, line_no | error | duplicate invoice line (double export) |
| INV-004 | expression | quantity | error | zero quantity |
| INV-005 | expression | quantity | error | negative quantity on an invoice that is not a credit note |
| INV-006 | range | unit_price | error | unit price out of range |
| INV-007 | allowed | currency | error | EU ERP bills in EUR or GBP |
| INV-008 | date_range | invoice_date | error | invoice dated in the future |
| INV-009 | foreign_key | sku | error | unknown SKU |
| INV-010 | foreign_key | customer_id | error | unknown customer |

Dataset checks (critical): min_rows = 100, max_error_rate = 0.1

## invoices_us

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| INV-001 | not_null | invoice_no, line_no, customer_id, invoice_date, sku, quantity, unit_price | error | not_null |
| INV-002 | regex | invoice_no | error | invoice number format |
| INV-003 | unique | invoice_no, line_no | error | duplicate invoice line (double export) |
| INV-004 | expression | quantity | error | zero quantity |
| INV-005 | expression | quantity | error | negative quantity on an invoice that is not a credit note |
| INV-006 | range | unit_price | error | unit price out of range |
| INV-007 | allowed | currency | error | US ERP bills in USD only |
| INV-008 | date_range | invoice_date | error | invoice dated in the future |
| INV-009 | foreign_key | sku | error | unknown SKU |
| INV-010 | foreign_key | customer_id | error | unknown customer |

Dataset checks (critical): min_rows = 100, max_error_rate = 0.1

## products

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| PRD-001 | not_null | sku, product_name, category, list_price_usd | error | not_null |
| PRD-002 | unique | sku | error | duplicate SKU |
| PRD-003 | range | list_price_usd | error | list price must be positive |
| PRD-004 | allowed | active | error | active flag must be Y or N |

Dataset checks (critical): min_rows = 1, max_error_rate = 0.0

## web_order_lines

| id | type | column(s) | severity | description |
|---|---|---|---|---|
| WEB-001 | not_null | order_id, placed_at, email, sku, quantity, unit_price, currency | error | not_null |
| WEB-002 | unique | order_id, line_no | error | duplicate order line |
| WEB-003 | range | quantity | error | quantity out of range |
| WEB-004 | range | unit_price | error | unit price out of range |
| WEB-005 | allowed | currency | error | unsupported currency |
| WEB-006 | allowed | status | error | unknown order status |
| WEB-007 | foreign_key | sku | error | unknown SKU |
| WEB-008 | regex | email | error | e-mail is not valid |

Dataset checks (critical): min_rows = 100, max_error_rate = 0.05
