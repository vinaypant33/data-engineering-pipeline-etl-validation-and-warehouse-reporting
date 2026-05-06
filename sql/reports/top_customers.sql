-- Top customers by net revenue across both channels (after duplicate merge).
SELECT c.customer_id, c.company_name, c.country, c.segment,
       ROUND(SUM(f.amount_usd), 2)               AS revenue_usd,
       COUNT(DISTINCT f.channel || f.document_no) AS documents,
       GROUP_CONCAT(DISTINCT f.channel)           AS channels
FROM fact_sales f
JOIN dim_customer c USING (customer_key)
WHERE f.status IN ('invoiced', 'credit_note', 'paid')
GROUP BY c.customer_key
ORDER BY revenue_usd DESC
LIMIT 10;
