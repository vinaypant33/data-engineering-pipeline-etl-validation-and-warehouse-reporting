-- One-row headline numbers.
SELECT
  ROUND(SUM(CASE WHEN status IN ('invoiced', 'credit_note', 'paid') THEN amount_usd END), 2) AS net_revenue_usd,
  ROUND(-SUM(CASE WHEN status = 'credit_note' THEN amount_usd END), 2)                       AS credit_notes_usd,
  COUNT(DISTINCT CASE WHEN channel = 'web' THEN document_no END)                             AS web_orders,
  ROUND(1.0 * COUNT(DISTINCT CASE WHEN channel = 'web' AND status = 'refunded' THEN document_no END)
        / COUNT(DISTINCT CASE WHEN channel = 'web' THEN document_no END), 4)                 AS web_refund_rate,
  ROUND(SUM(CASE WHEN channel = 'web' AND status = 'paid' THEN amount_usd END)
        / COUNT(DISTINCT CASE WHEN channel = 'web' AND status = 'paid' THEN document_no END), 2) AS web_avg_order_usd,
  COUNT(DISTINCT customer_key)                                                               AS active_customers
FROM fact_sales;
