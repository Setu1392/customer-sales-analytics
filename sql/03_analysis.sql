-- =====================================================================
-- Phase 2: SQL analysis. Builds a_* tables from the clean model.
--
-- Conventions
--   * gross revenue = fact_sales; returns = fact_returns; net = gross - returns
--   * "Year 1" = Dec 2009 - Nov 2010, "Year 2" = Dec 2010 - Nov 2011
--     (two complete 12-month periods; Dec 2011 is partial and left out of
--     period comparisons)
--   * customer-level tables use identified customers only (is_guest = 0)
--   * snapshot date for recency = day after the last sale (2011-12-10)
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Monthly KPIs
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_monthly_kpis;
CREATE TABLE a_monthly_kpis AS
WITH s AS (
    SELECT invoice_month,
           SUM(line_revenue)                                   AS gross_revenue,
           COUNT(DISTINCT invoice)                             AS orders,
           COUNT(DISTINCT customer_id)                         AS active_customers,
           SUM(quantity)                                       AS units,
           SUM(CASE WHEN is_guest = 1 THEN line_revenue END)   AS guest_revenue
    FROM fact_sales GROUP BY invoice_month
), r AS (
    SELECT invoice_month, SUM(return_value) AS returns_value
    FROM fact_returns GROUP BY invoice_month
), n AS (   -- customers whose first purchase is in this month
    SELECT cohort_month AS invoice_month, COUNT(*) AS new_customers
    FROM dim_customer GROUP BY cohort_month
)
SELECT s.invoice_month,
       m.is_partial_month,
       CASE WHEN s.invoice_month BETWEEN '2009-12' AND '2010-11' THEN 'Y1'
            WHEN s.invoice_month BETWEEN '2010-12' AND '2011-11' THEN 'Y2' END AS period,
       ROUND(s.gross_revenue, 2)                                  AS gross_revenue,
       ROUND(COALESCE(r.returns_value, 0), 2)                     AS returns_value,
       ROUND(s.gross_revenue - COALESCE(r.returns_value, 0), 2)   AS net_revenue,
       s.orders,
       ROUND(s.gross_revenue / s.orders, 2)                       AS avg_order_value,
       s.active_customers,
       COALESCE(n.new_customers, 0)                               AS new_customers,
       s.active_customers - COALESCE(n.new_customers, 0)          AS returning_customers,
       s.units,
       ROUND(COALESCE(s.guest_revenue, 0), 2)                     AS guest_revenue
FROM s
JOIN dim_month m USING (invoice_month)
LEFT JOIN r USING (invoice_month)
LEFT JOIN n USING (invoice_month)
ORDER BY s.invoice_month;

-- ---------------------------------------------------------------------
-- 2. Product performance (net of returns)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_product_perf;
CREATE TABLE a_product_perf AS
WITH s AS (
    SELECT stock_code, SUM(line_revenue) AS gross_revenue, SUM(quantity) AS units_sold,
           COUNT(DISTINCT invoice) AS orders, COUNT(DISTINCT customer_id) AS customers,
           SUM(CASE WHEN invoice_month BETWEEN '2009-12' AND '2010-11' THEN line_revenue ELSE 0 END) AS gross_y1,
           SUM(CASE WHEN invoice_month BETWEEN '2010-12' AND '2011-11' THEN line_revenue ELSE 0 END) AS gross_y2
    FROM fact_sales GROUP BY stock_code
), r AS (
    SELECT stock_code, SUM(return_value) AS returns_value, SUM(quantity_returned) AS units_returned
    FROM fact_returns GROUP BY stock_code
)
SELECT p.stock_code, p.description,
       ROUND(s.gross_revenue, 2)                                  AS gross_revenue,
       ROUND(COALESCE(r.returns_value, 0), 2)                     AS returns_value,
       ROUND(s.gross_revenue - COALESCE(r.returns_value, 0), 2)   AS net_revenue,
       s.units_sold,
       COALESCE(r.units_returned, 0)                              AS units_returned,
       s.units_sold - COALESCE(r.units_returned, 0)               AS net_units,
       ROUND(1.0 * COALESCE(r.returns_value, 0) / s.gross_revenue, 4) AS return_rate_value,
       s.orders, s.customers,
       ROUND(s.gross_y1, 2) AS gross_y1, ROUND(s.gross_y2, 2) AS gross_y2
FROM s JOIN dim_product p USING (stock_code)
LEFT JOIN r USING (stock_code);

-- ---------------------------------------------------------------------
-- 3. Country performance
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_country_perf;
CREATE TABLE a_country_perf AS
WITH s AS (
    SELECT country, SUM(line_revenue) AS gross_revenue, COUNT(DISTINCT invoice) AS orders,
           COUNT(DISTINCT customer_id) AS customers,
           SUM(CASE WHEN invoice_month BETWEEN '2009-12' AND '2010-11' THEN line_revenue ELSE 0 END) AS gross_y1,
           SUM(CASE WHEN invoice_month BETWEEN '2010-12' AND '2011-11' THEN line_revenue ELSE 0 END) AS gross_y2
    FROM fact_sales GROUP BY country
), r AS (
    SELECT country, SUM(return_value) AS returns_value FROM fact_returns GROUP BY country
)
SELECT s.country,
       ROUND(s.gross_revenue, 2)                                  AS gross_revenue,
       ROUND(COALESCE(r.returns_value, 0), 2)                     AS returns_value,
       ROUND(s.gross_revenue - COALESCE(r.returns_value, 0), 2)   AS net_revenue,
       s.orders, s.customers,
       ROUND(s.gross_revenue / s.orders, 2)                       AS avg_order_value,
       ROUND(s.gross_y1, 2) AS gross_y1, ROUND(s.gross_y2, 2) AS gross_y2,
       ROUND(s.gross_y2 / NULLIF(s.gross_y1, 0) - 1, 4)           AS growth_y2_vs_y1
FROM s LEFT JOIN r USING (country);

-- ---------------------------------------------------------------------
-- 4. RFM segmentation (identified customers, full history)
--    R = days since last purchase (snapshot 2011-12-10)
--    F = number of distinct purchase invoices
--    M = net spend (sales - returns)
--    Scores 1-5. R and M by quintile (NTILE). F uses fixed bands because
--    27.6% of customers have exactly 1 order and NTILE would split ties
--    arbitrarily: 1 order=1, 2=2, 3-4=3, 5-9=4, 10+=5 (close to quintiles).
--    Customers with net spend <= 0 are not scored (segment 'Net refund').
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_rfm;
CREATE TABLE a_rfm AS
WITH snap AS (SELECT DATE(MAX(invoice_date), '+1 day') AS d FROM fact_sales),
base AS (
    SELECT c.customer_id, c.primary_country, c.cohort_month, c.first_purchase, c.last_purchase,
           CAST(JULIANDAY((SELECT d FROM snap)) - JULIANDAY(DATE(c.last_purchase)) AS INTEGER) AS recency_days,
           c.n_orders AS frequency,
           ROUND(COALESCE((SELECT SUM(line_revenue) FROM fact_sales s WHERE s.customer_id = c.customer_id), 0), 2) AS gross_spend,
           ROUND(COALESCE((SELECT SUM(return_value) FROM fact_returns r WHERE r.customer_id = c.customer_id), 0), 2) AS returns_value
    FROM dim_customer c
), scored AS (
    SELECT b.*, ROUND(gross_spend - returns_value, 2) AS monetary,
           6 - NTILE(5) OVER (ORDER BY recency_days, customer_id)                  AS r_score,
           CASE WHEN frequency = 1 THEN 1 WHEN frequency = 2 THEN 2
                WHEN frequency <= 4 THEN 3 WHEN frequency <= 9 THEN 4 ELSE 5 END     AS f_score,
           NTILE(5) OVER (ORDER BY gross_spend - returns_value, customer_id)          AS m_score
    FROM base b WHERE gross_spend - returns_value > 0
)
SELECT customer_id, primary_country, cohort_month, first_purchase, last_purchase,
       recency_days, frequency, gross_spend, returns_value, monetary,
       r_score, f_score, m_score,
       r_score || f_score || m_score AS rfm_code,
       CASE
           WHEN r_score = 5 AND f_score >= 4                      THEN 'Champions'
           WHEN r_score >= 3 AND f_score >= 4                     THEN 'Loyal'
           WHEN r_score >= 4 AND f_score BETWEEN 2 AND 3          THEN 'Potential Loyalists'
           WHEN r_score = 5 AND f_score = 1                       THEN 'New Customers'
           WHEN r_score = 4 AND f_score = 1                       THEN 'Promising'
           WHEN r_score = 3 AND f_score = 3                       THEN 'Need Attention'
           WHEN r_score = 3 AND f_score <= 2                      THEN 'About to Sleep'
           WHEN r_score <= 2 AND f_score = 5                      THEN 'Cannot Lose Them'
           WHEN r_score <= 2 AND f_score BETWEEN 3 AND 4          THEN 'At Risk'
           ELSE 'Hibernating'                                     -- r 1-2, f 1-2
       END AS segment
FROM scored
UNION ALL
SELECT customer_id, primary_country, cohort_month, first_purchase, last_purchase,
       recency_days, frequency, gross_spend, returns_value, ROUND(gross_spend - returns_value, 2),
       NULL, NULL, NULL, NULL, 'Net refund'
FROM base WHERE gross_spend - returns_value <= 0;

DROP TABLE IF EXISTS a_rfm_segments;
CREATE TABLE a_rfm_segments AS
SELECT segment,
       COUNT(*)                                   AS customers,
       ROUND(1.0 * COUNT(*) / (SELECT COUNT(*) FROM a_rfm), 4)              AS share_customers,
       ROUND(SUM(monetary), 2)                    AS net_revenue,
       ROUND(SUM(monetary) / (SELECT SUM(monetary) FROM a_rfm), 4)          AS share_revenue,
       ROUND(AVG(recency_days), 0)                AS avg_recency_days,
       ROUND(AVG(frequency), 1)                   AS avg_orders,
       ROUND(AVG(monetary), 0)                    AS avg_net_spend
FROM a_rfm GROUP BY segment;

-- ---------------------------------------------------------------------
-- 5. Monthly cohort retention
--    cohort = month of first purchase; month_index 0 = acquisition month.
--    retained = customers of the cohort with >= 1 purchase in that month.
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_cohort_retention;
CREATE TABLE a_cohort_retention AS
WITH act AS (
    SELECT DISTINCT s.customer_id, s.invoice_month, c.cohort_month
    FROM fact_sales s JOIN dim_customer c USING (customer_id)
), sz AS (
    SELECT cohort_month, COUNT(*) AS cohort_size FROM dim_customer GROUP BY cohort_month
)
SELECT a.cohort_month,
       (CAST(SUBSTR(a.invoice_month,1,4) AS INTEGER) - CAST(SUBSTR(a.cohort_month,1,4) AS INTEGER)) * 12
     + (CAST(SUBSTR(a.invoice_month,6,2) AS INTEGER) - CAST(SUBSTR(a.cohort_month,6,2) AS INTEGER)) AS month_index,
       a.invoice_month                                AS activity_month,
       sz.cohort_size,
       COUNT(*)                                       AS active_customers,
       ROUND(1.0 * COUNT(*) / sz.cohort_size, 4)      AS retention_rate,
       m.is_partial_month                             AS activity_month_partial
FROM act a JOIN sz USING (cohort_month) JOIN dim_month m ON m.invoice_month = a.invoice_month
GROUP BY a.cohort_month, a.invoice_month;

-- ---------------------------------------------------------------------
-- 6. Repeat-purchase rate
--    Per cohort: share of new customers who placed a 2nd order within
--    30 / 90 / 180 days of their first (only counted when the whole
--    window fits inside the data, otherwise NULL).
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS a_repeat_by_cohort;
CREATE TABLE a_repeat_by_cohort AS
WITH last_day AS (SELECT MAX(invoice_day) AS d FROM fact_sales),
inv AS (
    SELECT customer_id, invoice, MIN(invoice_date) AS ts
    FROM fact_sales WHERE customer_id IS NOT NULL GROUP BY customer_id, invoice
), ranked AS (
    SELECT customer_id, ts, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY ts, invoice) AS k FROM inv
), firsts AS (
    SELECT r1.customer_id, r1.ts AS first_ts, r2.ts AS second_ts,
           STRFTIME('%Y-%m', r1.ts) AS cohort_month
    FROM ranked r1 LEFT JOIN ranked r2 ON r2.customer_id = r1.customer_id AND r2.k = 2
    WHERE r1.k = 1
)
SELECT cohort_month,
       COUNT(*) AS new_customers,
       SUM(second_ts IS NOT NULL) AS repeat_customers_to_date,
       ROUND(1.0 * SUM(second_ts IS NOT NULL) / COUNT(*), 4) AS repeat_rate_to_date,
       CASE WHEN DATE(MAX(first_ts), '+30 days')  <= (SELECT d FROM last_day)
            THEN ROUND(1.0 * SUM(JULIANDAY(second_ts) - JULIANDAY(first_ts) <= 30)  / COUNT(*), 4) END AS repeat_30d,
       CASE WHEN DATE(MAX(first_ts), '+90 days')  <= (SELECT d FROM last_day)
            THEN ROUND(1.0 * SUM(JULIANDAY(second_ts) - JULIANDAY(first_ts) <= 90)  / COUNT(*), 4) END AS repeat_90d,
       CASE WHEN DATE(MAX(first_ts), '+180 days') <= (SELECT d FROM last_day)
            THEN ROUND(1.0 * SUM(JULIANDAY(second_ts) - JULIANDAY(first_ts) <= 180) / COUNT(*), 4) END AS repeat_180d
FROM firsts GROUP BY cohort_month;
