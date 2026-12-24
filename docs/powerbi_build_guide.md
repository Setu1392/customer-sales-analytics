# Power BI build guide: Customer & Sales Analytics

A step-by-step guide to building the report in **Power BI Desktop on Windows**: 4 pages, about 20 measures, and a
check value for each step, so you know your numbers are right before you move on.

**Time:** about 3 to 4 hours the first time. **You need:** Power BI Desktop (free from the Microsoft Store), and the
CSVs in `data\powerbi\` (from `python src\05_export_powerbi.py`, or the copy already in your Downloads folder).

**Report plan**

| Page | Question it answers | Main visuals |
|---|---|---|
| 1. Overview | How is the business doing? | 6 KPI cards, monthly revenue trend, period slicer |
| 2. Customer segments | Who are our customers and who needs action? | RFM segment bars, segment action table, recency vs spend scatter |
| 3. Retention | Do new customers come back? | Cohort heatmap, repeat-rate cards |
| 4. Products & countries | What sells, and where? | Country drill-down, top-10 products, decomposition tree, product drill-through page |

---

## Step 1. Load the data (15 min)

1. Open Power BI Desktop, then **File > Options and settings > Options > Data Load** (under *Current File*):
   untick **Auto date/time**. Our `dim_date` table replaces it, and leaving it on bloats the file.
2. **Home > Get data > Text/CSV**, pick `fact_sales.csv`, then click **Transform Data** (not Load).
3. Repeat **New Source > Text/CSV** inside Power Query for the other 8 files.
4. Set the data types in Power Query. This is the step that most often breaks a model, so check every table:

| Table | Column | Type |
|---|---|---|
| all tables | `customer_id`, `stock_code`, `invoice` | **Text** (Power BI guesses Whole Number for some of them; relationships fail if the two sides differ) |
| fact_sales / fact_returns | `date` | Date |
| fact_sales / fact_returns | `invoice_datetime` | Date/Time |
| fact_sales / fact_returns | `line_revenue`, `return_value`, `unit_price` | Fixed decimal number |
| dim_date | `date`, `month_start` | Date |
| dim_customer | `first_purchase`, `last_purchase`, `cohort_month_start` | Date |
| cohort_retention | `cohort_month_start` | Date |
| any `*_rate*` / `share_*` / `growth_*` column | | Decimal number |

   If your Windows region uses a comma as the decimal separator, use **Change Type > Using Locale > English (United Kingdom)** on the money columns.
5. **Close & Apply.** Expected row counts (Table view, bottom-left): fact_sales **1,003,357**, fact_returns **17,915**,
   dim_customer **5,852**, dim_product **4,725**, dim_date **739**.

## Step 2. Build the model (15 min)

1. **Model view.** Delete any relationships Power BI created automatically, then create these (Manage relationships > New).
   All are *many-to-one*, *single* cross-filter direction:

| From (many) | To (one) |
|---|---|
| fact_sales[date] | dim_date[date] |
| fact_sales[stock_code] | dim_product[stock_code] |
| fact_sales[customer_id] | dim_customer[customer_id] |
| fact_sales[country] | dim_country[country] |
| fact_returns[date] | dim_date[date] |
| fact_returns[stock_code] | dim_product[stock_code] |
| fact_returns[customer_id] | dim_customer[customer_id] |
| fact_returns[country] | dim_country[country] |

   `cohort_retention`, `rfm_segment_summary` and `monthly_kpis_reference` stay **unconnected**. They are pre-aggregated tables for single visuals.
2. Select `dim_date` and choose **Table tools > Mark as date table**, using the `date` column.
3. Sort columns (select the column in Data pane, **Column tools > Sort by column**):
   `dim_date[month_name]` by `month_number`, `dim_customer[segment]` by `segment_order`, `rfm_segment_summary[segment]` by `segment_order`.
4. Set formats: money columns as Currency **£ English (United Kingdom)**, and `retention_rate`, `share_*` and `return_rate_value` as Percentage.
5. Hide the key columns on the fact tables (right-click > Hide in report view) so report builders always use the dimension version:
   `date`, `stock_code`, `customer_id`, `country` in both fact tables.
6. Create a hierarchy for drill-down: in `dim_country`, right-click `market` > **Create hierarchy**, then add `country` to it.

## Step 3. Measures (30 min)

Create an empty table to hold them: **Home > Enter data**, name it `_Measures`, and load it. Then add each measure
with **New measure** while `_Measures` is selected. After you add the first measure, you can delete the dummy column.

```DAX
Gross Revenue = SUM ( fact_sales[line_revenue] )

Returns Value = SUM ( fact_returns[return_value] )

Net Revenue = [Gross Revenue] - [Returns Value]

Orders = DISTINCTCOUNT ( fact_sales[invoice] )

Avg Order Value = DIVIDE ( [Gross Revenue], [Orders] )

Units Sold = SUM ( fact_sales[quantity] )

Return Rate = DIVIDE ( [Returns Value], [Gross Revenue] )

-- DISTINCTCOUNTNOBLANK so guest checkouts (blank customer_id) aren't counted as one extra "customer"
Active Customers = DISTINCTCOUNTNOBLANK ( fact_sales[customer_id] )

Guest Revenue Share =
    DIVIDE ( CALCULATE ( [Gross Revenue], fact_sales[is_guest] = 1 ), [Gross Revenue] )

-- Same months one year earlier. Y2 is Dec 2010 to Nov 2011, so its prior year is exactly Y1.
Net Revenue PY = CALCULATE ( [Net Revenue], DATEADD ( dim_date[date], -12, MONTH ) )
Net Revenue YoY % = DIVIDE ( [Net Revenue] - [Net Revenue PY], [Net Revenue PY] )
Orders PY = CALCULATE ( [Orders], DATEADD ( dim_date[date], -12, MONTH ) )
Orders YoY % = DIVIDE ( [Orders] - [Orders PY], [Orders PY] )
AOV PY = CALCULATE ( [Avg Order Value], DATEADD ( dim_date[date], -12, MONTH ) )
AOV YoY % = DIVIDE ( [Avg Order Value] - [AOV PY], [AOV PY] )

-- Customers acquired in the selected months (cohort_month = first purchase month)
New Customers =
    CALCULATE (
        COUNTROWS ( dim_customer ),
        TREATAS ( VALUES ( dim_date[year_month] ), dim_customer[cohort_month] )
    )

-- Customer-level measures use lifetime RFM values from dim_customer (not date-filtered)
Customers = COUNTROWS ( dim_customer )
Repeat Customer Rate =
    DIVIDE ( CALCULATE ( [Customers], dim_customer[is_repeat_customer] = 1 ), [Customers] )
Customer Net Spend = SUM ( dim_customer[net_spend] )
Share of Customers =
    DIVIDE ( [Customers], CALCULATE ( [Customers], REMOVEFILTERS ( dim_customer ) ) )
Share of Customer Spend =
    DIVIDE ( [Customer Net Spend], CALCULATE ( [Customer Net Spend], REMOVEFILTERS ( dim_customer ) ) )

-- Cohort heatmap (cohort_retention table)
Retention % =
    DIVIDE ( SUM ( cohort_retention[active_customers] ), SUM ( cohort_retention[cohort_size] ) )
```

Format the money measures as £ with 0 decimals (AOV with 2), and the `%` / rate / share measures as percentages with 1 decimal.

**Check your measures:** put them in a table visual with `dim_date[period]` as rows. You should see:

| Measure | Y1 (Dec09-Nov10) | Y2 (Dec10-Nov11) |
|---|---|---|
| Gross Revenue | £9,396,642 | £9,632,728 |
| Net Revenue | £9,156,081 | £9,330,919 |
| Orders | 19,743 | 18,957 |
| Avg Order Value | £475.95 | £508.14 |
| Net Revenue YoY % | (blank) | 1.9% |
| Orders YoY % | (blank) | -4.0% |
| AOV YoY % | (blank) | 6.8% |
| Active Customers | 4,239 | 4,293 |
| New Customers | 4,239 | 1,585 |

With no filter at all: Gross Revenue **£19,643,862**, Net Revenue **£18,927,399**, Customers **5,852**,
Repeat Customer Rate **72.4%**. The `monthly_kpis_reference` table has every month if you need to find a mismatch.

(Y1's New Customers equals its Active Customers because the data starts in December 2009, so everyone is "new" at first.
That's the left-censoring caveat in the findings. Use the Y2 figure.)

## Step 4. Theme and page setup (10 min)

1. **View > Themes > Browse for themes** and pick `powerbi\retail_theme.json`. It sets a colour-blind-safe palette
   (validated blue, orange, aqua, yellow, ...), a light grey page with white visual cards, and consistent fonts.
2. Page size: **16:9** (default). Rename the pages: `Overview`, `Customer segments`, `Retention`, `Products & countries`.
3. Use the same layout on every page: a title text box across the top (one sentence that states the finding, not just
   the topic), slicers in one row under it, then the visuals. Leave 16 px gaps between visuals.

## Step 5. Page 1: Overview (40 min)

**Title:** "Revenue held flat in Y2 (+1.9% net) on fewer but larger orders"

1. **Period slicer:** Slicer with `dim_date[period]`, style **Tile** (Format > Slicer settings > Style).
   Select `Y2 (Dec10-Nov11)` as the default before saving.
2. **KPI cards (6 across):** use the **Card (new)** visual, or one Card per measure if you prefer:
   - Net Revenue (reference label: Net Revenue YoY %)
   - Orders (reference label: Orders YoY %)
   - Avg Order Value (reference label: AOV YoY %)
   - Active Customers
   - Return Rate
   - Guest Revenue Share

   To add the YoY line in the new card: **Format > Reference labels > Add**, and set the value to the YoY measure.
   Expected with Y2 selected: £9,330,919 (+1.9%), 18,957 (-4.0%), £508.14 (+6.8%), 4,293, 3.1%, 14.6%.
3. **Monthly trend:** **Line chart**, X-axis `dim_date[month_start]` (right-click it in the X-axis well and choose the
   field itself, not Date Hierarchy), Y-axis `Gross Revenue` and `Net Revenue`.
   - Make it ignore the period slicer, so it always shows the full 24 months: select the slicer, then **Format > Edit interactions**, and click the "None" icon on the line chart.
   - Visual-level filter: `dim_date[is_partial_month]` = 0. Add the subtitle "Dec 2011 excluded: data ends 9 Dec 2011".
   - Peak check: November 2011 gross should read **£1,452,116**.
4. **Seasonality bar:** **Clustered column chart**, X-axis `dim_date[month_name]`, Y `Gross Revenue`, legend `dim_date[year]`,
   filter `is_partial_month` = 0. Title: "Sep to Nov brings in over a third of the year's revenue".
5. **Small table (optional):** `dim_country[market]` with Net Revenue and Avg Order Value. International orders average
   about £853, against £464 for the UK. That supports the international story on page 4.

## Step 6. Page 2: Customer segments (RFM) (40 min)

**Title:** "14% of customers (Champions) bring in 52% of revenue; 712 lapsed regulars are worth winning back"

These visuals use lifetime customer values, so **don't connect the period slicer** to this page.

1. **Segment bars:** **Clustered bar chart**, Y-axis `dim_customer[segment]` (sorted by segment_order), X `Share of Customers`
   and `Share of Customer Spend`. Showing the two bars side by side makes the "few customers, most of the money" point visually.
   Check: Champions 13.7% / 52.2%, Hibernating 27.7% / 4.1%.
2. **Segment action table:** **Table** from `rfm_segment_summary`: `segment`, `customers`, `share_revenue`, `avg_recency_days`,
   `avg_orders`, `avg_net_spend`, `recommended_action`. Turn on word wrap for the action column. This is the visual
   a retail manager acts on.
3. **Recency vs spend scatter:** **Scatter chart**, X `dim_customer[recency_days]`, Y `dim_customer[net_spend]` (Don't summarize),
   Values `dim_customer[customer_id]`, Legend `dim_customer[segment]`. Use a **log scale** for Y (Format > Y-axis > Scale type).
   Keep colour to 3 groups so the colours stay distinct: add a calculated column first:
   ```DAX
   Segment Group =
       SWITCH ( TRUE (),
           dim_customer[segment] IN { "Champions", "Loyal" }, "Core (Champions + Loyal)",
           dim_customer[segment] IN { "At Risk", "Cannot Lose Them" }, "Win back (At Risk + Cannot Lose)",
           "Everyone else" )
   ```
   and use `Segment Group` as the legend instead.
4. **Win-back card:** Card with `Customers`, filtered to segment = At Risk and Cannot Lose Them (expect **712**), and a second
   card with `Customer Net Spend` for the same filter (expect **£1,370,341**).
5. **Segment slicer** (`dim_customer[segment]`, dropdown) so a manager can filter the scatter and cards together.

## Step 7. Page 3: Retention (40 min)

**Title:** "About 1 in 5 new customers orders again the next month, and Q4 customers come back next Q4"

1. **Cohort heatmap:** **Matrix** visual.
   - Rows: `cohort_retention[cohort_month]`. Columns: `cohort_retention[month_index]`. Values: `Retention %`.
   - Visual filter: `month_index` is greater than 0 (month 0 is always 100% and would dominate the colour scale), and
     `cohort_month` is not `2009-12` (that "cohort" is mostly existing customers, because the data starts there).
   - Conditional formatting: **Values > Retention % > Cell elements > Background color > Gradient**, lowest value
     `#cce3fd`, highest value `#0e3d7e`. Set **Font color** with rules: white when the value is 0.25 or more, otherwise `#191919`.
   - Format > Row headers and Column headers: font size 9. Values: 0 decimals.
   - Add `cohort_size` as a second value, or show it in a tooltip, so viewers know how big each cohort is.
   - Check: the 2010-11 row, column 12 shows **25%**. The 2011-10 row, column 1 shows **32%**.
2. **Repeat-rate cards:** Repeat Customer Rate (**72.4%**, all identified customers). Also add a text box with the Y2 new-customer
   figures from `docs\phase2_findings.md`: 18.8% reorder within 30 days and 41.4% within 90 days.
3. **New vs active customers:** **Line and clustered column chart**, X `dim_date[month_start]`, columns `New Customers`,
   line `Active Customers`. Filter out the partial month. It shows that most active customers each month are returning ones.

## Step 8. Page 4: Products & countries drill-down (50 min)

**Title:** "The UK is 85% of revenue, but international orders are nearly twice the size"

1. **Country drill-down:** **Clustered bar chart**, Y-axis the `market > country` hierarchy, X `Net Revenue`.
   Turn on drill-down (the down-arrow icon at the top of the visual). At market level you see United Kingdom vs International.
   Click International to drill into countries. Check: EIRE **£603,117**, Netherlands **£546,095**.
   Tooltip: add `Active Customers` and `Avg Order Value`. EIRE's tooltip then shows only **3** customers, which is the concentration risk.
2. **Top 10 products:** **Clustered bar chart**, Y `dim_product[description]`, X `Net Revenue`.
   Filter pane > description > **Filter type: Top N**, Show items Top **10**, By value `Net Revenue`.
   Check: #1 REGENCY CAKESTAND 3 TIER **£314,045**. Clicking a country bar should re-rank the products for that country.
3. **Decomposition tree:** Analyze `Net Revenue`, Explain by `dim_country[market]`, `dim_country[country]`, `dim_product[description]`.
   Expand with "High value" to show the path to the biggest contributors. This is a good visual for a demo or screenshot.
4. **Return-rate table:** **Table** with `dim_product[description]`, `Gross Revenue`, `Return Rate`. Filter: `Gross Revenue` is
   greater than or equal to 10,000, and `Return Rate` is less than 0.9 (to exclude the 2 orders that were placed and cancelled in full).
   Sort by Return Rate, descending. Top row: WHITE CHERRY LIGHTS **35.6%**.
5. **Product detail drill-through page** (a 5th, hidden page):
   - New page `Product detail`. In the **Build visual** pane, drag `dim_product[description]` into the **Drill through** well.
   - Add cards (Net Revenue, Units Sold, Return Rate, Active Customers), a monthly line chart of Gross Revenue, and a bar chart
     of Net Revenue by `dim_country[country]`.
   - Right-click the page tab > **Hide page**. Now right-clicking any product on page 4 > **Drill through > Product detail** opens it, filtered to that product.

## Step 9. Finish and check (20 min)

1. **Tooltips and alt text:** select each visual and set Format > General > Alt text (for example "Bar chart: Champions are 13.7% of customers and 52.2% of revenue").
2. **Mobile layout** (optional): View > Mobile layout, and lay out the KPI cards and one chart per page.
3. **Sanity pass:** click through each slicer value and check that nothing shows (Blank) where it shouldn't.
   The cohort and segment pages should not move when you change the period slicer.
4. **Save** as `powerbi\customer_sales_analytics.pbix`.
5. **Screenshots for the README and portfolio:** File > Export > **Export to PDF**, then screenshot each page at 1920x1080
   with Windows + Shift + S. Save them as `images\01_overview.png`, `images\02_segments.png`, `images\03_retention.png` and
   `images\04_products_countries.png`. Phase 5 uses these names.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Relationship can't be created / "columns must be the same type" | Set `customer_id` / `stock_code` to Text on **both** sides in Power Query |
| Active Customers is 1 too high | You used DISTINCTCOUNT; use DISTINCTCOUNTNOBLANK |
| YoY % is blank for Y2 | dim_date isn't marked as a date table, or the line chart uses the auto Date Hierarchy |
| Month names sort alphabetically | Sort `month_name` by `month_number` |
| Segments sort alphabetically | Sort `segment` by `segment_order` |
| Totals are too high | You loaded `fact_sales` twice, or related one of the pre-aggregated tables to the model; they must stay unconnected |
| Heatmap is all dark | Remove month_index 0 from the matrix (visual filter month_index > 0) |
