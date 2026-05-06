-- Net revenue in USD per month and channel. Credit notes are negative lines;
-- web orders count only when paid.
SELECT d.year || '-' || printf('%02d', d.month)              AS month,
       ROUND(SUM(CASE WHEN f.channel = 'erp' THEN f.amount_usd END), 2) AS erp_usd,
       ROUND(SUM(CASE WHEN f.channel = 'web' THEN f.amount_usd END), 2) AS web_usd,
       ROUND(SUM(f.amount_usd), 2)                           AS total_usd,
       COUNT(DISTINCT f.channel || f.document_no)            AS documents
FROM fact_sales f
JOIN dim_date d USING (date_key)
WHERE f.status IN ('invoiced', 'credit_note', 'paid')
GROUP BY 1
ORDER BY 1;
