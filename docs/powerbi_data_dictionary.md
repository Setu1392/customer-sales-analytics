# Power BI data dictionary

`python src\05_export_powerbi.py` writes these files to `data\powerbi\`. Each file is exported from
`data\retail.db` and checked: revenue totals match the database, and every key has a match in its dimension.

## Model (star schema)

```
dim_date[date] ─────────┐
dim_product[stock_code] ┼──< fact_sales   (many-to-one, single direction)
dim_customer[customer_id]┤──< fact_returns
dim_country[country] ───┘
```

The 4 relationships are the same for both fact tables. Blank `customer_id` (guest checkouts) stays blank and
simply has no matching customer. That is expected: guests count toward revenue but not toward customer visuals.
`fact_returns` also has 23 customers with returns but no purchases, so they have no `dim_customer` row.

## Files

| File | Rows | Grain | Key columns |
|---|---|---|---|
| fact_sales.csv | 1,003,357 | one merchandise sale line | invoice, date, stock_code, customer_id, country, quantity, unit_price, line_revenue, is_guest |
| fact_returns.csv | 17,915 | one cancellation line (values positive) | invoice, date, stock_code, customer_id, country, quantity_returned, return_value |
| dim_date.csv | 739 | one calendar day, 2009-12-01 to 2011-12-09 | date, year, quarter, month_number, month_name, year_month, month_start, period (Y1/Y2/partial), is_partial_month, is_q4_season |
| dim_product.csv | 4,725 | one product | stock_code, description, plus lifetime gross/net revenue, units, return_rate_value |
| dim_customer.csv | 5,852 | one identified customer | customer_id, primary_country, cohort_month(_start), first/last purchase, n_orders, recency_days, net_spend, r/f/m_score, rfm_code, segment, segment_order, is_repeat_customer |
| dim_country.csv | 43 | one country | country, market (United Kingdom / International), revenue, customers, AOV, gross_y1, gross_y2, growth_y2_vs_y1 |
| cohort_retention.csv | 300 | cohort month x months since first purchase | cohort_month, month_index, cohort_size, active_customers, retention_rate |
| rfm_segment_summary.csv | 11 | one RFM segment | segment, customers, revenue and shares, description, recommended_action, segment_order |
| monthly_kpis_reference.csv | 25 | one month | reference totals to check your DAX measures against |

## Definitions

- **Gross revenue** = SUM(fact_sales[line_revenue]). **Returns** = SUM(fact_returns[return_value]). **Net** = gross minus returns.
- **Orders** = distinct invoices in fact_sales. **AOV** = gross revenue / orders.
- **Y1** = Dec 2009 to Nov 2010, **Y2** = Dec 2010 to Nov 2011. December 2011 is partial (data ends 9 Dec 2011).
- **RFM**: snapshot date 2011-12-10. R and M are quintiles; F bands are 1, 2, 3-4, 5-9 and 10+ orders.
  `segment_order` sorts segments from best to worst. Use it as the "Sort by column" for `segment`.
- **retention_rate** = active_customers / cohort_size. Month 0 is always 100%. Partial December 2011 is excluded.

## Reference values to check your Power BI build

| Measure | Expected |
|---|---|
| Gross revenue, all data | £19,643,861.62 |
| Gross revenue Y2 | £9,632,728.40 |
| Net revenue Y2 | £9,330,918.60 |
| Orders Y2 | 18,957 |
| AOV Y2 | £508.14 |
| Identified customers | 5,852 |
| Champions | 803 customers, 52.2% of net revenue |
