# Validation report

`src/04_validate.py` re-cleans the raw Excel file in pandas, without reading any cleaned SQL table,
and recomputes the headline numbers. It then compares them with the SQL pipeline's results.
Tolerances: counts must match exactly, money within £1, and percentages within 0.01 percentage points.

**Result: 21 of 21 checks pass.**

| Metric | Python (pandas, from raw Excel) | SQL (data/retail.db) | Check |
|---|---|---|---|
| sales lines | 1,003,357 | 1,003,357 | PASS |
| return lines | 17,915 | 17,915 | PASS |
| gross revenue, all | £19,643,861.62 | £19,643,861.62 | PASS |
| gross revenue Y1 | £9,396,642.30 | £9,396,642.30 | PASS |
| gross revenue Y2 | £9,632,728.40 | £9,632,728.40 | PASS |
| net revenue Y1 | £9,156,080.89 | £9,156,080.89 | PASS |
| net revenue Y2 | £9,330,918.60 | £9,330,918.60 | PASS |
| orders Y1 | 19,743 | 19,743 | PASS |
| orders Y2 | 18,957 | 18,957 | PASS |
| AOV Y2 | £508.14 | £508.14 | PASS |
| guest revenue share | 13.11% | 13.11% | PASS |
| top-10 product share of net revenue | 7.63% | 7.63% | PASS |
| UK share of net revenue | 85.43% | 85.43% | PASS |
| EIRE customers | 3 | 3 | PASS |
| identified customers | 5,852 | 5,852 | PASS |
| repeat rate (2+ orders) | 72.35% | 72.35% | PASS |
| Champions customers | 803 | 803 | PASS |
| Champions share of net revenue | 52.24% | 52.24% | PASS |
| top-10% customers share of net revenue | 63.21% | 63.21% | PASS |
| month-1 retention, Y2 cohorts | 22.81% | 22.81% | PASS |
| 90-day repeat rate, new Y2 customers | 41.42% | 41.42% | PASS |
