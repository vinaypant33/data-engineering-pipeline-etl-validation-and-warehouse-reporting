-- Revenue by product category and customer country.
SELECT p.category, c.country, ROUND(SUM(f.amount_usd), 2) AS revenue_usd, SUM(f.quantity) AS units
FROM fact_sales f
JOIN dim_product p USING (product_key)
JOIN dim_customer c USING (customer_key)
WHERE f.status IN ('invoiced', 'credit_note', 'paid')
GROUP BY 1, 2
ORDER BY 1, 3 DESC;
