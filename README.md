# Customer & Sales Analytics: UK Online Retailer (Power BI)

Two years of transactions (1.07M rows, Dec 2009 to Dec 2011) from a UK online gift-ware wholesaler, turned into
customer segments, retention cohorts and a 4-page Power BI report, with three recommendations a retail manager can act on.

**Stack:** Python (pandas) · SQLite · SQL (window functions, CTEs) · Power BI Desktop (DAX, star schema)

![Overview page](images/01_overview.png)

## Three recommendations for the retail manager

**1. Protect the top 10% of accounts: they are 63% of revenue.**
584 customers bring in 63.2% of net revenue. The 803 "Champions" alone (13.7% of customers) bring in 52.2%.
Losing a handful of them costs more than any acquisition campaign can replace.
*Action:* give Champions and Loyal customers a named account contact and first access to the Q4 range. Review the 58
"Cannot Lose Them" accounts (average past spend £7,778) every month.
*Measure:* revenue retained from the top decile, year over year.

**2. Win back 712 lapsed regulars before Q4, not after it.**
712 customers who used to order often (RFM segments At Risk and Cannot Lose Them) have been quiet for about a year,
and they spent £1.37M in the past. Timing matters: September to November is 37.2% of annual revenue, and 25.1% of
November 2010's new customers came back the following November.
*Action:* run the win-back in August, while wholesale buyers are planning Q4 orders.
*Measure:* the share of the 712 who order again by 30 November.

**3. Turn first orders into second orders.**
Only 41.4% of brand-new customers reorder within 90 days (18.8% within 30), and customers acquired in Y2 brought in
just 17.6% of that year's revenue. Each new customer has to be worth more.
*Action:* a follow-up offer 30 to 45 days after the first order, tested against a holdout group.
*Measure:* the 90-day repeat rate for new cohorts, against the 41.4% baseline.

## What the data shows

| | Y1 (Dec 2009 to Nov 2010) | Y2 (Dec 2010 to Nov 2011) | Change |
|---|---|---|---|
| Net revenue | £9.16M | £9.33M | +1.9% |
| Orders | 19,743 | 18,957 | -4.0% |
| Average order value | £475.95 | £508.14 | +6.8% |

- **Flat revenue, fewer but bigger orders.** Growth came from order size, not order count.
- **Strong Q4 seasonality.** November is the peak month in both years (£1.45M in Nov 2011).
- **A long product tail.** 4,725 products; the top 10 are only 7.6% of net revenue. The #2 product (White Hanging Heart T-Light Holder) fell 32.8% year over year.
- **The UK is 85.4% of revenue, but international orders are larger:** £853 average order vs £464 in the UK. International revenue grew 12.1%, against 0.9% in the UK.
- **Concentration risk:** EIRE, the #2 market (£603K), comes from just 3 customers, and it fell 25.2% in Y2.
- **72.4% of identified customers ordered more than once.** About 1 in 5 new customers orders again the month after their first purchase.

Full write-up with every table: [docs/phase2_findings.md](docs/phase2_findings.md)

## The report

| Page | Answers | |
|---|---|---|
| Overview | How is the business doing? KPI cards with YoY, monthly trend, seasonality | [screenshot](images/01_overview.png) |
| Customer segments | Who are our customers and what should we do with each group? RFM segments, action table, recency vs spend | [screenshot](images/02_segments.png) |
| Retention | Do new customers come back? Monthly cohort heatmap, repeat rates | [screenshot](images/03_retention.png) |
| Products & countries | What sells, and where? Market drill-down, top products, return rates, decomposition tree, product drill-through | [screenshot](images/04_products_countries.png) |

![Customer segments](images/02_segments.png)
![Cohort retention](images/03_retention.png)

The `.pbix` file is in [powerbi/](powerbi/). Open it in Power BI Desktop (free).

## How it was built

```
UCI Excel (1,067,371 rows)
  → 01_ingest.py        raw load into SQLite, every row traceable to its Excel row
  → 02_clean.sql        8 ordered rules, one outcome per raw row (audit table)
  → 03_analysis.sql     trends, products, countries, RFM, cohorts, repeat rate
  → 04_validate.py      independent re-build in pandas: 21 of 21 headline numbers match
  → 05_export_powerbi.py star schema CSVs + integrity checks
  → Power BI            DAX measures, 4 report pages + drill-through
```

**Cleaning decisions** (all documented with counts in [docs/cleaning_log.md](docs/cleaning_log.md)):
- The two Excel sheets **overlap on 1 to 9 Dec 2010** (22,523 identical rows). The second copy is dropped, so that month isn't double-counted.
- **11,812 exact duplicate lines** are removed.
- **Revenue means merchandise only.** 5,794 lines are excluded as non-products: postage, Amazon fees, manual adjustments, vouchers and test lines.
- **Cancellations are kept as returns** (17,915 lines, £716K) instead of being deleted, so revenue is reported gross and net.
- **Guest checkouts are kept.** Lines with no customer ID are 13.1% of revenue: they count toward revenue but are left out of customer analysis.
- **Partial December 2011** (data ends on the 9th) is flagged and kept out of trend comparisons.

**Validation:** [docs/validation_report.md](docs/validation_report.md). A second, independent pandas pipeline starts from
the raw Excel file and reproduces every headline number. The Power BI measures were checked against the same reference values.

**One caveat worth knowing:** the data starts on 1 Dec 2009, so early "new customers" include existing customers who simply
hadn't ordered yet in the data. A naive count suggests acquisition halved in Y2. With the same look-back for both years,
arrivals were flat (+3.7%), and 56% of Y2's arrivals were lapsed customers coming back. The findings explain the method.

## Run it yourself (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# download the dataset and unzip online_retail_II.xlsx into data\raw\
# https://archive.ics.uci.edu/dataset/502/online+retail+ii

python src\01_ingest.py          # ~1 min
python src\02_clean.py           # ~30 s, writes docs\cleaning_log.md
python src\03_analysis.py        # seconds, writes docs\phase2_findings.md
python src\04_validate.py        # ~1 min, writes docs\validation_report.md
python src\05_export_powerbi.py  # writes data\powerbi\*.csv
```

Then follow [docs/powerbi_build_guide.md](docs/powerbi_build_guide.md) to rebuild the report, or open the `.pbix` file.

## Repository layout

```
src/        Python pipeline (ingest, clean, analysis, validation, export)
sql/        cleaning and analysis SQL (SQLite)
docs/       cleaning log, findings, validation report, Power BI guide and data dictionary
powerbi/    report (.pbix) and theme
images/     report screenshots
data/       git-ignored: raw Excel, SQLite database, exported CSVs
```

## Data

Chen, D. (2019). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
Licensed under CC BY 4.0.

---

**Setu Patel**, M.Sc. Big Data Analytics (Trent University) · [Portfolio](https://setu1392.github.io) · [GitHub](https://github.com/Setu1392)
