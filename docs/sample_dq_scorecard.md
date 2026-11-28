# Data quality scorecard - run 20261218T174005-facf85

## Datasets

| dataset | rows_in | loaded | quarantined | warnings | quality_pct |
|---|---|---|---|---|---|
| customers | 412 | 412 | 0 | 37 | 100.00 |
| fx_rates | 825 | 825 | 0 | 0 | 100.00 |
| invoices_eu | 3,717 | 3,600 | 117 | 0 | 96.85 |
| invoices_us | 3,839 | 3,721 | 118 | 0 | 96.93 |
| products | 60 | 60 | 0 | 0 | 100.00 |
| web_order_lines | 5,636 | 5,615 | 21 | 0 | 99.63 |

## Rules with failures

| dataset | rule_id | severity | description | failed | pass_rate |
|---|---|---|---|---|---|
| invoices_us | INV-009 | error | unknown SKU | 42 | 0.9891 |
| invoices_us | INV-004 | error | zero quantity | 38 | 0.9901 |
| invoices_eu | INV-009 | error | unknown SKU | 35 | 0.9906 |
| invoices_eu | INV-004 | error | zero quantity | 33 | 0.9911 |
| invoices_eu | INV-010 | error | unknown customer | 21 | 0.9944 |
| invoices_us | INV-010 | error | unknown customer | 21 | 0.9945 |
| invoices_eu | INV-008 | error | invoice dated in the future | 20 | 0.9946 |
| customers | CUS-004 | warn | not_null | 15 | 0.9636 |
| customers | CUS-007 | warn | e-mail used by more than one customer id (merged in transform) | 12 | 0.9709 |
| invoices_us | INV-008 | error | invoice dated in the future | 12 | 0.9969 |
| customers | CUS-005 | warn | e-mail is not valid | 10 | 0.9757 |
| invoices_eu | INV-003 | error | duplicate invoice line (double export) | 8 | 0.9978 |
| invoices_us | INV-003 | error | duplicate invoice line (double export) | 8 | 0.9979 |

## Top quarantine reasons

| dataset | reasons | rows |
|---|---|---|
| invoices_us | unknown SKU | 40 |
| invoices_us | zero quantity | 38 |
| invoices_eu | unknown SKU | 35 |
| invoices_eu | zero quantity | 33 |
| invoices_eu | unknown customer | 21 |
| invoices_eu | invoice dated in the future | 20 |
| invoices_us | unknown customer | 20 |
| web_order_lines | order_without_items | 14 |
| invoices_us | invoice dated in the future | 12 |
| invoices_eu | duplicate invoice line (double export) | 8 |
| web_order_lines | malformed_json: Invalid control character at | 6 |
| invoices_us | duplicate invoice line (double export) | 5 |

## Dataset checks (critical)

| dataset | check | limit | value | result |
|---|---|---|---|---|
| customers | max_error_rate | 0.0500 | 0.00 | pass |
| customers | min_rows | 10.00 | 412.00 | pass |
| fx_rates | max_error_rate | 0.00 | 0.00 | pass |
| fx_rates | min_rows | 20.00 | 825.00 | pass |
| invoices_eu | max_error_rate | 0.1000 | 0.0315 | pass |
| invoices_eu | min_rows | 100.00 | 3,600.00 | pass |
| invoices_us | max_error_rate | 0.1000 | 0.0307 | pass |
| invoices_us | min_rows | 100.00 | 3,721.00 | pass |
| products | max_error_rate | 0.00 | 0.00 | pass |
| products | min_rows | 1.00 | 60.00 | pass |
| web_order_lines | max_error_rate | 0.0500 | 0.0037 | pass |
| web_order_lines | min_rows | 100.00 | 5,636.00 | pass |

## Recent runs

| run_id | status | finished_at | quarantined |
|---|---|---|---|
| 20261218T173901-00c43e | success | 2026-12-18T17:39:04 | 256 |
