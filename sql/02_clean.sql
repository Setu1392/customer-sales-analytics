-- =====================================================================
-- Phase 1, step 2: clean raw_transactions into analysis-ready tables.
--
-- Design: every raw row gets exactly ONE outcome in row_outcome, so the
-- cleaning is a complete, auditable waterfall (nothing silently dropped).
-- Rules are applied in priority order; the first rule that matches wins.
--
--   1  dup_sheet_overlap     2010-2011 sheet repeats 1-9 Dec 2010 from the 2009-2010 sheet
--   2  dup_exact             identical line (all 8 source columns) within the data
--   3  bad_debt_adjustment   invoice starts with 'A' (accounting write-offs)
--   4  non_merchandise       postage, fees, manual adjustments, vouchers, test lines
--   5  return                cancellation invoice ('C' prefix), negative quantity
--   6  stock_adjustment      negative quantity on a non-cancellation invoice
--                            (warehouse write-offs: damaged, missing, 'check', ...)
--   7  zero_price            positive quantity at price 0 (free / internal lines)
--   8  sale                  everything else: a real merchandise sale
--
-- Rows with a missing Customer ID are NOT removed: they stay as sales /
-- returns with is_guest = 1 and are left out only of customer-level work
-- (RFM, cohorts, repeat rate).
-- =====================================================================

PRAGMA foreign_keys = OFF;

-- ---------------------------------------------------------------------
-- 0. Standardised copy of the raw data (no rows removed here)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS stg_transactions;
CREATE TABLE stg_transactions AS
SELECT
    raw_id,
    TRIM(invoice)                                          AS invoice,
    UPPER(TRIM(stock_code))                                AS stock_code,      -- '85123a' -> '85123A'
    -- trim and collapse repeated spaces (up to 4 in a row) in descriptions
    NULLIF(TRIM(REPLACE(REPLACE(REPLACE(description, '    ', ' '), '   ', ' '), '  ', ' ')), '')
                                                           AS description,
    quantity,
    invoice_date,
    price,
    customer_id,
    TRIM(country)                                          AS country,
    source_sheet,
    source_row
FROM raw_transactions;

CREATE INDEX ix_stg_inv ON stg_transactions(invoice);

-- ---------------------------------------------------------------------
-- 1. Duplicate detection
-- ---------------------------------------------------------------------
-- 1a. Invoices that appear in BOTH sheets (the sheets overlap on 1-9 Dec 2010).
DROP TABLE IF EXISTS tmp_overlap_invoices;
CREATE TABLE tmp_overlap_invoices AS
SELECT invoice
FROM stg_transactions
GROUP BY invoice
HAVING COUNT(DISTINCT source_sheet) > 1;

-- 1b. Exact duplicate lines, judged on the ORIGINAL source values,
--     after the overlap copy is set aside. Keep the first occurrence.
DROP TABLE IF EXISTS tmp_exact_dups;
CREATE TABLE tmp_exact_dups AS
SELECT raw_id
FROM (
    SELECT r.raw_id,
           ROW_NUMBER() OVER (
               PARTITION BY r.invoice, r.stock_code, r.description, r.quantity,
                            r.invoice_date, r.price, r.customer_id, r.country
               ORDER BY r.raw_id) AS rn
    FROM raw_transactions r
    WHERE NOT (r.source_sheet = 'Year 2010-2011'
               AND r.invoice IN (SELECT invoice FROM tmp_overlap_invoices))
)
WHERE rn > 1;

-- ---------------------------------------------------------------------
-- 2. Non-merchandise stock codes (identified by profiling every
--    stock code that is not a 5-digit product code)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS ref_non_merch_codes;
CREATE TABLE ref_non_merch_codes (stock_code TEXT PRIMARY KEY, meaning TEXT);
INSERT INTO ref_non_merch_codes VALUES
 ('POST',         'Postage'),
 ('DOT',          'Dotcom postage'),
 ('C2',           'Carriage'),
 ('M',            'Manual price adjustment'),
 ('D',            'Discount'),
 ('S',            'Samples'),
 ('B',            'Adjust bad debt'),
 ('BANK CHARGES', 'Bank charges'),
 ('AMAZONFEE',    'Amazon marketplace fee'),
 ('CRUK',         'Cancer Research UK commission'),
 ('ADJUST',       'Manual stock adjustment'),
 ('ADJUST2',      'Manual stock adjustment'),
 ('TEST001',      'Test product'),
 ('TEST002',      'Test product'),
 ('GIFT',         'Gift voucher'),
 ('GIFT_0001_10', 'Gift voucher'),
 ('GIFT_0001_20', 'Gift voucher'),
 ('GIFT_0001_30', 'Gift voucher'),
 ('GIFT_0001_40', 'Gift voucher'),
 ('GIFT_0001_50', 'Gift voucher'),
 ('GIFT_0001_60', 'Gift voucher'),
 ('GIFT_0001_70', 'Gift voucher'),
 ('GIFT_0001_80', 'Gift voucher'),
 ('GIFT_0001_90', 'Gift voucher');

-- ---------------------------------------------------------------------
-- 3. One outcome per raw row
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS row_outcome;
CREATE TABLE row_outcome AS
SELECT
    s.raw_id,
    CASE
        WHEN s.source_sheet = 'Year 2010-2011'
             AND s.invoice IN (SELECT invoice FROM tmp_overlap_invoices)    THEN 'dup_sheet_overlap'
        WHEN s.raw_id IN (SELECT raw_id FROM tmp_exact_dups)                THEN 'dup_exact'
        WHEN s.invoice LIKE 'A%'                                            THEN 'bad_debt_adjustment'
        WHEN s.stock_code IN (SELECT stock_code FROM ref_non_merch_codes)   THEN 'non_merchandise'
        WHEN s.invoice LIKE 'C%' AND s.quantity < 0                         THEN 'return'
        WHEN s.quantity < 0                                                 THEN 'stock_adjustment'
        WHEN s.price = 0                                                    THEN 'zero_price'
        ELSE 'sale'
    END AS outcome
FROM stg_transactions s;

CREATE UNIQUE INDEX ix_outcome ON row_outcome(raw_id);

-- ---------------------------------------------------------------------
-- 4. Clean fact tables
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS fact_sales;
CREATE TABLE fact_sales AS
SELECT
    s.raw_id,
    s.invoice,
    s.stock_code,
    s.description                                AS description_raw,
    s.quantity,
    s.price,
    ROUND(s.quantity * s.price, 2)               AS line_revenue,
    s.invoice_date,
    DATE(s.invoice_date)                         AS invoice_day,
    STRFTIME('%Y-%m', s.invoice_date)            AS invoice_month,
    s.customer_id,
    CASE WHEN s.customer_id IS NULL THEN 1 ELSE 0 END AS is_guest,
    s.country
FROM stg_transactions s
JOIN row_outcome o USING (raw_id)
WHERE o.outcome = 'sale';

DROP TABLE IF EXISTS fact_returns;
CREATE TABLE fact_returns AS
SELECT
    s.raw_id,
    s.invoice,
    SUBSTR(s.invoice, 2)                         AS invoice_number,
    s.stock_code,
    s.description                                AS description_raw,
    -s.quantity                                  AS quantity_returned,   -- stored positive
    s.price,
    ROUND(-s.quantity * s.price, 2)              AS return_value,        -- stored positive
    s.invoice_date,
    DATE(s.invoice_date)                         AS invoice_day,
    STRFTIME('%Y-%m', s.invoice_date)            AS invoice_month,
    s.customer_id,
    CASE WHEN s.customer_id IS NULL THEN 1 ELSE 0 END AS is_guest,
    s.country
FROM stg_transactions s
JOIN row_outcome o USING (raw_id)
WHERE o.outcome = 'return';

CREATE INDEX ix_sales_cust  ON fact_sales(customer_id);
CREATE INDEX ix_sales_code  ON fact_sales(stock_code);
CREATE INDEX ix_sales_month ON fact_sales(invoice_month);
CREATE INDEX ix_ret_cust    ON fact_returns(customer_id);
CREATE INDEX ix_ret_code    ON fact_returns(stock_code);

-- ---------------------------------------------------------------------
-- 5. Dimensions
-- ---------------------------------------------------------------------
-- Product: one canonical description per stock code = the description used
-- on the most sales lines (ties -> most recent).
DROP TABLE IF EXISTS dim_product;
CREATE TABLE dim_product AS
WITH d AS (
    SELECT stock_code, description_raw AS description,
           COUNT(*) AS n_lines, MAX(invoice_date) AS last_seen
    FROM fact_sales
    WHERE description_raw IS NOT NULL
    GROUP BY stock_code, description_raw
), ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY n_lines DESC, last_seen DESC) AS rn,
              COUNT(*)     OVER (PARTITION BY stock_code)                                     AS n_descriptions
    FROM d
)
SELECT p.stock_code,
       COALESCE(r.description, 'UNKNOWN (' || p.stock_code || ')') AS description,
       COALESCE(r.n_descriptions, 0)                                AS n_descriptions_seen,
       p.first_sold, p.last_sold, p.avg_unit_price
FROM (SELECT stock_code, MIN(invoice_date) AS first_sold, MAX(invoice_date) AS last_sold,
             ROUND(SUM(line_revenue) / SUM(quantity), 2) AS avg_unit_price
      FROM fact_sales GROUP BY stock_code) p
LEFT JOIN ranked r ON r.stock_code = p.stock_code AND r.rn = 1;

-- Customer: primary country = country on most of their invoices (ties -> latest),
-- first purchase defines the acquisition cohort.
DROP TABLE IF EXISTS dim_customer;
CREATE TABLE dim_customer AS
WITH inv AS (
    SELECT DISTINCT customer_id, invoice, invoice_date, country
    FROM fact_sales WHERE customer_id IS NOT NULL
), c AS (
    SELECT customer_id, country, COUNT(*) AS n_inv, MAX(invoice_date) AS last_inv
    FROM inv GROUP BY customer_id, country
), pc AS (
    SELECT customer_id, country,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY n_inv DESC, last_inv DESC) AS rn,
           COUNT(*)     OVER (PARTITION BY customer_id) AS n_countries
    FROM c
)
SELECT i.customer_id,
       pc.country                                  AS primary_country,
       pc.n_countries,
       MIN(i.invoice_date)                         AS first_purchase,
       MAX(i.invoice_date)                         AS last_purchase,
       STRFTIME('%Y-%m', MIN(i.invoice_date))      AS cohort_month,
       COUNT(DISTINCT i.invoice)                   AS n_orders
FROM inv i
JOIN pc ON pc.customer_id = i.customer_id AND pc.rn = 1
GROUP BY i.customer_id, pc.country, pc.n_countries;

-- Calendar: flag partial months so trend charts don't mislead. A month is partial
-- when the dataset starts after its first day or ends before its last day.
DROP TABLE IF EXISTS dim_month;
CREATE TABLE dim_month AS
WITH bounds AS (SELECT MIN(invoice_day) AS d0, MAX(invoice_day) AS d1 FROM fact_sales)
SELECT m.invoice_month,
       m.first_day_with_sales,
       m.last_day_with_sales,
       CASE WHEN b.d0 > m.invoice_month || '-01'
              OR b.d1 < DATE(m.invoice_month || '-01', '+1 month', '-1 day')
                 AND STRFTIME('%Y-%m', b.d1) = m.invoice_month
            THEN 1 ELSE 0 END AS is_partial_month
FROM (SELECT invoice_month, MIN(invoice_day) AS first_day_with_sales, MAX(invoice_day) AS last_day_with_sales
      FROM fact_sales GROUP BY invoice_month) m
CROSS JOIN bounds b;

DROP TABLE tmp_overlap_invoices;
DROP TABLE tmp_exact_dups;
