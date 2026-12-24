"""
Phase 1, step 2: run sql/02_clean.sql, validate the result, and write the
cleaning log (docs/cleaning_log.md) with every number computed from the data.

Usage (PowerShell, from the project root):
    python src/02_clean.py
"""
import argparse
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

OUTCOME_ORDER = ["dup_sheet_overlap", "dup_exact", "bad_debt_adjustment", "non_merchandise",
                 "return", "stock_adjustment", "zero_price", "sale"]


def q(con, sql):
    return pd.read_sql(sql, con)


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def gbp(x):
    sign = "-" if x < 0 else ""
    return f"{sign}£{abs(x):,.0f}"


def pct(a, b):
    return f"{100 * a / b:.1f}%"


def md_table(df):
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for row in df.itertuples(index=False):
        out.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(out)


def run_checks(con):
    """Hard assertions: the pipeline fails loudly if any of these break."""
    checks = {
        "every raw row has exactly one outcome":
            one(con, "SELECT COUNT(*) FROM raw_transactions") == one(con, "SELECT COUNT(*) FROM row_outcome"),
        "fact_sales has no non-positive quantity or price":
            one(con, "SELECT COUNT(*) FROM fact_sales WHERE quantity <= 0 OR price <= 0") == 0,
        "fact_sales has no cancellation or adjustment invoices":
            one(con, "SELECT COUNT(*) FROM fact_sales WHERE invoice NOT GLOB '[0-9]*'") == 0,
        "fact_returns are all 'C' invoices with positive returned qty":
            one(con, "SELECT COUNT(*) FROM fact_returns WHERE invoice NOT LIKE 'C%' OR quantity_returned <= 0") == 0,
        "no non-merchandise codes in fact tables":
            one(con, """SELECT COUNT(*) FROM (SELECT stock_code FROM fact_sales UNION ALL SELECT stock_code FROM fact_returns)
                        WHERE stock_code IN (SELECT stock_code FROM ref_non_merch_codes)""") == 0,
        "no exact duplicate lines left in fact_sales":
            one(con, """SELECT COUNT(*) FROM (SELECT 1 FROM fact_sales GROUP BY invoice, stock_code, description_raw,
                        quantity, invoice_date, price, customer_id, country HAVING COUNT(*) > 1)""") == 0,
        "every sold stock code is in dim_product":
            one(con, "SELECT COUNT(DISTINCT stock_code) FROM fact_sales") == one(con, "SELECT COUNT(*) FROM dim_product"),
        "every known customer is in dim_customer":
            one(con, "SELECT COUNT(DISTINCT customer_id) FROM fact_sales WHERE customer_id IS NOT NULL")
            == one(con, "SELECT COUNT(*) FROM dim_customer"),
    }
    for name, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not all(checks.values()):
        raise SystemExit("Validation failed: see FAIL lines above.")
    return checks


def build_log(con, checks) -> str:
    raw_n = one(con, "SELECT COUNT(*) FROM raw_transactions")
    sheets = q(con, """SELECT source_sheet AS sheet, COUNT(*) AS rows, MIN(invoice_date) AS first, MAX(invoice_date) AS last
                       FROM raw_transactions GROUP BY 1 ORDER BY 1""")
    sheets["rows"] = sheets["rows"].map("{:,}".format)

    wf = q(con, """SELECT o.outcome, COUNT(*) AS rows,
                          ROUND(SUM(r.quantity * r.price), 2) AS value_gbp,
                          SUM(r.customer_id IS NULL) AS rows_without_customer
                   FROM row_outcome o JOIN raw_transactions r USING (raw_id) GROUP BY 1""")
    wf["order"] = wf["outcome"].map({k: i for i, k in enumerate(OUTCOME_ORDER)})
    wf = wf.sort_values("order").drop(columns="order")
    w = wf.set_index("outcome")

    remaining = raw_n
    wf_rows = []
    for k in OUTCOME_ORDER:
        n = int(w.loc[k, "rows"]) if k in w.index else 0
        if k in ("return", "sale"):
            wf_rows.append((k, f"{n:,}", "kept", gbp(w.loc[k, "value_gbp"]) if n else "£0"))
        else:
            remaining -= n
            wf_rows.append((k, f"{n:,}", f"{remaining:,} left", gbp(w.loc[k, "value_gbp"]) if n else "£0"))
    wf_md = md_table(pd.DataFrame(wf_rows, columns=["Rule (in priority order)", "Raw rows", "Effect", "Qty x price of those rows"]))

    overlap_inv = one(con, "SELECT COUNT(*) FROM (SELECT invoice FROM raw_transactions GROUP BY invoice HAVING COUNT(DISTINCT source_sheet)>1)")
    overlap_dates = con.execute("""SELECT MIN(invoice_date), MAX(invoice_date) FROM raw_transactions
                                   WHERE raw_id IN (SELECT raw_id FROM row_outcome WHERE outcome='dup_sheet_overlap')""").fetchone()
    dup_val_sales = one(con, """SELECT ROUND(SUM(r.quantity*r.price),2) FROM row_outcome o JOIN raw_transactions r USING(raw_id)
                                WHERE o.outcome='dup_exact' AND r.quantity>0 AND r.invoice GLOB '[0-9]*'""")

    nm = q(con, """SELECT n.stock_code AS code, n.meaning, COUNT(*) AS rows, ROUND(SUM(s.quantity*s.price),0) AS net_value_gbp
                   FROM row_outcome o JOIN stg_transactions s USING(raw_id) JOIN ref_non_merch_codes n USING(stock_code)
                   WHERE o.outcome='non_merchandise' GROUP BY 1,2 ORDER BY rows DESC""")
    nm["net_value_gbp"] = nm["net_value_gbp"].map(gbp)
    postage = one(con, """SELECT ROUND(SUM(s.quantity*s.price),0) FROM row_outcome o JOIN stg_transactions s USING(raw_id)
                          WHERE o.outcome='non_merchandise' AND s.stock_code IN ('POST','DOT','C2')""")

    bad_debt = q(con, """SELECT invoice, invoice_date, price FROM raw_transactions WHERE invoice LIKE 'A%' ORDER BY invoice""")
    bad_debt["price"] = bad_debt["price"].map(gbp)

    adj_desc = q(con, """SELECT COALESCE(LOWER(s.description),'(blank)') AS description, COUNT(*) AS rows, -SUM(s.quantity) AS units_written_off
                         FROM row_outcome o JOIN stg_transactions s USING(raw_id) WHERE o.outcome='stock_adjustment'
                         GROUP BY 1 ORDER BY rows DESC LIMIT 8""")
    adj_n = int(w.loc["stock_adjustment", "rows"])
    adj_nocust = int(w.loc["stock_adjustment", "rows_without_customer"])
    adj_zero_price = one(con, """SELECT COUNT(*) FROM row_outcome o JOIN raw_transactions r USING(raw_id)
                                 WHERE o.outcome='stock_adjustment' AND r.price=0""")

    zp_n = int(w.loc["zero_price", "rows"])
    zp_cust = zp_n - int(w.loc["zero_price", "rows_without_customer"])
    zp_blank = one(con, """SELECT COUNT(*) FROM row_outcome o JOIN stg_transactions s USING(raw_id)
                           WHERE o.outcome='zero_price' AND s.description IS NULL""")

    # Facts
    s_lines, s_inv, s_rev = con.execute("SELECT COUNT(*), COUNT(DISTINCT invoice), ROUND(SUM(line_revenue),2) FROM fact_sales").fetchone()
    r_lines, r_inv, r_val = con.execute("SELECT COUNT(*), COUNT(DISTINCT invoice), ROUND(SUM(return_value),2) FROM fact_returns").fetchone()
    g_lines, g_inv, g_rev = con.execute("SELECT COUNT(*), COUNT(DISTINCT invoice), ROUND(SUM(line_revenue),2) FROM fact_sales WHERE is_guest=1").fetchone()
    r_guest = one(con, "SELECT COUNT(*) FROM fact_returns WHERE is_guest=1")
    n_cust = one(con, "SELECT COUNT(*) FROM dim_customer")
    n_prod = one(con, "SELECT COUNT(*) FROM dim_product")
    n_multi_desc = one(con, "SELECT COUNT(*) FROM dim_product WHERE n_descriptions_seen > 1")
    n_multi_country = one(con, "SELECT COUNT(*) FROM dim_customer WHERE n_countries > 1")
    n_countries = one(con, "SELECT COUNT(DISTINCT country) FROM fact_sales")
    lower_codes = one(con, "SELECT COUNT(DISTINCT stock_code) FROM raw_transactions WHERE stock_code GLOB '*[a-z]*'")
    codes_before = one(con, "SELECT COUNT(DISTINCT stock_code) FROM raw_transactions")
    codes_after = one(con, "SELECT COUNT(DISTINCT stock_code) FROM stg_transactions")
    desc_ws = one(con, "SELECT COUNT(*) FROM raw_transactions WHERE description <> TRIM(description) OR description LIKE '%  %'")
    guest_country = q(con, """SELECT country, COUNT(DISTINCT invoice) AS guest_invoices FROM fact_sales WHERE is_guest=1
                              GROUP BY 1 ORDER BY 2 DESC LIMIT 3""")
    unspecified = one(con, "SELECT COUNT(*) FROM fact_sales WHERE country='Unspecified'")

    big = q(con, """SELECT s.invoice AS sale_invoice, s.invoice_date AS sold_at, s.customer_id, s.stock_code, p.description,
                           s.quantity, s.line_revenue, r.invoice AS return_invoice, r.invoice_date AS returned_at
                    FROM fact_sales s JOIN dim_product p USING(stock_code)
                    LEFT JOIN fact_returns r ON r.customer_id=s.customer_id AND r.stock_code=s.stock_code
                         AND r.quantity_returned=s.quantity AND r.invoice_date>=s.invoice_date
                    ORDER BY s.quantity DESC LIMIT 2""")
    big_rev = big["line_revenue"].sum()
    big["line_revenue"] = big["line_revenue"].map(gbp)

    neg_net = one(con, """SELECT COUNT(*) FROM (SELECT c.customer_id,
                            COALESCE((SELECT SUM(line_revenue) FROM fact_sales s WHERE s.customer_id=c.customer_id),0)
                          - COALESCE((SELECT SUM(return_value) FROM fact_returns r WHERE r.customer_id=c.customer_id),0) AS net
                          FROM dim_customer c) WHERE net < 0""")
    ret_no_sale_cust = one(con, """SELECT COUNT(DISTINCT customer_id) FROM fact_returns
                                   WHERE customer_id IS NOT NULL AND customer_id NOT IN (SELECT customer_id FROM dim_customer)""")
    months = q(con, "SELECT * FROM dim_month WHERE is_partial_month=1")
    d0, d1 = con.execute("SELECT MIN(invoice_date), MAX(invoice_date) FROM fact_sales").fetchone()

    check_md = "\n".join(f"- [x] {k}" for k, v in checks.items() if v)

    return f"""# Cleaning log: UCI Online Retail II

Every number in this file is generated by `src/02_clean.py` from `data/retail.db`.
Re-running the pipeline regenerates it. Rules live in `sql/02_clean.sql`.

## 1. Source

- **Dataset:** Online Retail II, UCI Machine Learning Repository (ID 502), CC BY 4.0.
  A UK-based online gift-ware retailer; many customers are wholesalers.
- **File:** `online_retail_II.xlsx`, two sheets, **{raw_n:,} rows** in total (matches the UCI record).

{md_table(sheets)}

Columns: Invoice, StockCode, Description, Quantity, InvoiceDate, Price (GBP per unit), Customer ID, Country.
Loaded untouched into `raw_transactions`, with the sheet name and Excel row number kept on every row.

## 2. How the cleaning works

Each raw row gets **exactly one outcome** in the `row_outcome` table. Rules run in priority
order and the first match wins, so nothing is dropped silently and every exclusion can be
traced back to an Excel row.

{wf_md}

"Qty x price" is the raw quantity times unit price of the rows in each bucket, so you can see how
much money each rule touches. Returns are negative because their quantities are negative.

## 3. Decisions, one by one

### 3.1 The two sheets overlap: drop the second copy ({w.loc['dup_sheet_overlap','rows']:,} rows)
**Found:** {overlap_inv:,} invoices from {overlap_dates[0][:10]} to {overlap_dates[1][:10]} appear in **both** sheets, line for line.
**Decision:** keep the copy in the "Year 2009-2010" sheet and drop the one in "Year 2010-2011".
**Why:** otherwise early December 2010 would be counted twice, inflating that month and every customer who bought in it.

### 3.2 Exact duplicate lines: keep one ({w.loc['dup_exact','rows']:,} rows removed)
**Found:** lines identical on all 8 source columns (same invoice, product, quantity, price, minute, customer, country).
**Decision:** keep the first, remove the rest. Of these, the ones that would have been sales were worth {gbp(dup_val_sales)}.
**Why:** a second identical line on the same invoice at the same minute is far more likely a system double-write than a
real second purchase. **Trade-off:** a few could be genuine repeat scans; the effect is about
{pct(dup_val_sales, s_rev)} of clean sales revenue, so conclusions don't depend on it.

### 3.3 Bad-debt write-offs: exclude ({w.loc['bad_debt_adjustment','rows']:,} rows)
**Found:** invoices starting with "A", all described "Adjust bad debt", with no customer:

{md_table(bad_debt)}

**Decision:** exclude. These are accounting entries, not customer activity.

### 3.4 Non-merchandise codes: exclude from product and customer analysis ({w.loc['non_merchandise','rows']:,} rows)
**Found:** by profiling every stock code that isn't a product code:

{md_table(nm)}

**Decision:** exclude all of them, so revenue means **merchandise revenue**.
**Why:** postage, Amazon fees, bank charges and manual adjustments are not products. Keeping them would put
"POSTAGE" in the top-products list and give "Manual" price corrections to customers as purchases.
**Note for the manager:** postage and carriage (POST, DOT, C2) were worth {gbp(postage)} on their own; that is
real income, just not product sales, and is left out of every revenue figure in this project.
Dotcom gift shop products (codes starting DCGS) are real products and are kept.

### 3.5 Cancellations: keep, as returns ({w.loc['return','rows']:,} rows)
**Found:** invoices starting with "C" are cancellations/credit notes with negative quantities.
**Decision:** move them to their own table, `fact_returns` (quantity and value stored as positive numbers),
instead of deleting them. One "C" line had a positive quantity; it was a "Manual" adjustment and
is already covered by rule 3.4.
**Why:** returns are a business metric in their own right (return rate by product, by customer). Revenue in
Phase 2 is reported both **gross** (sales) and **net** (sales minus returns).
**Caveat:** a return can reference a purchase made before 1 Dec 2009 (outside the data), so returns can't
always be matched to a sale. {ret_no_sale_cust} customers have returns but no purchases in the clean data,
and {neg_net} customers have negative net spend. Phase 2 handles these explicitly in RFM.

### 3.6 Negative quantities that are NOT cancellations: exclude ({adj_n:,} rows)
**Found:** {adj_n:,} lines with negative quantity on normal invoice numbers. {adj_nocust:,} of them have no customer
and {adj_zero_price:,} have a price of 0, so they carry no revenue. Their descriptions are warehouse notes (top 8):

{md_table(adj_desc)}

**Decision:** exclude. These are stock write-offs (damaged, lost, recounted), not customer returns.

### 3.7 Zero-price sales lines: exclude ({zp_n:,} rows)
**Found:** {zp_n:,} positive-quantity lines priced at £0; {zp_blank:,} have a blank description and only
{zp_cust:,} belong to a known customer.
**Decision:** exclude. They carry no revenue, and most are stock "found"/"check" entries, not orders.
Counting them as orders would inflate purchase frequency.

### 3.8 Missing Customer ID: keep for revenue, exclude from customer analysis
**Found:** in the clean sales table, {g_lines:,} lines ({pct(g_lines, s_lines)}) on {g_inv:,} invoices
({pct(g_inv, s_inv)}) have no Customer ID. They are worth {gbp(g_rev)}, which is
**{pct(g_rev, s_rev)} of merchandise revenue**. {r_guest:,} return lines also have no customer.
**Decision:** keep these rows in `fact_sales` with `is_guest = 1`.
- Revenue, product and country analysis: **include** them (the money was real).
- RFM, cohort retention, repeat-purchase rate: **exclude** them (we can't tell who bought).
**Why not drop them?** Dropping would understate revenue by {pct(g_rev, s_rev)}.
**Why not impute?** There is no reliable key to guess the customer from.

### 3.9 Standardising text
- **Stock codes:** {lower_codes} raw codes contained lower-case letters, mostly product suffixes that duplicate an
  upper-case code with the same name (e.g. `85123a` next to `85123A`). Upper-cased everything: {codes_before:,} distinct
  codes became {codes_after:,}.
- **Descriptions:** {desc_ws:,} raw lines had leading/trailing or double spaces; trimmed and collapsed.
- **One name per product:** {n_multi_desc:,} of {n_prod:,} products were sold under more than one description
  (spelling variants, renames). `dim_product` uses the description seen on the most sales lines.
  Raw descriptions are still kept on each fact row.

### 3.10 Customers in more than one country
**Found:** {n_multi_country} customers bought under more than one country.
**Decision:** `dim_customer.primary_country` = the country on most of their invoices (ties go to the latest).
Fact rows keep the country recorded on each invoice. "Unspecified" is kept as its own country
({unspecified:,} sales lines).

### 3.11 Extreme orders: keep, but report net
**Found:** the two largest lines in the data were reversed by a matching cancellation minutes later:

{md_table(big)}

Together they are {gbp(big_rev)} of gross revenue that never stuck.
**Decision:** keep both the sale and the return (no ad-hoc deletion). Phase 2 uses **net** revenue
and net quantity for product rankings and RFM, which cancels them out exactly. Gross-only views will be labelled.

### 3.12 Partial month
Sales run from {d0} to {d1}. Partial months are flagged in `dim_month.is_partial_month`:

{md_table(months)}

**Decision:** keep the data but exclude partial months from month-over-month growth and trend lines.

## 4. Output tables (in `data/retail.db`)

| Table | Rows | What it is |
|---|---|---|
| raw_transactions | {raw_n:,} | Untouched source |
| row_outcome | {raw_n:,} | One outcome per raw row (the audit trail) |
| fact_sales | {s_lines:,} | Merchandise sale lines, {s_inv:,} invoices, {gbp(s_rev)} revenue |
| fact_returns | {r_lines:,} | Cancellation lines, {r_inv:,} credit notes, {gbp(r_val)} returned |
| dim_product | {n_prod:,} | One row per product, canonical description |
| dim_customer | {n_cust:,} | One row per identified customer: primary country, first purchase, cohort month |
| dim_month | {len(q(con, 'SELECT * FROM dim_month')):,} | Calendar months with a partial-month flag |
| ref_non_merch_codes | {len(q(con, 'SELECT * FROM ref_non_merch_codes')):,} | The excluded service/adjustment codes |

Clean sales cover **{n_countries} countries** (including "Unspecified").

## 5. Automated checks (all passing)

{check_md}
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=ROOT / "data" / "retail.db", type=Path)
    ap.add_argument("--sql", default=ROOT / "sql" / "02_clean.sql", type=Path)
    ap.add_argument("--log", default=ROOT / "docs" / "cleaning_log.md", type=Path)
    args = ap.parse_args()

    with sqlite3.connect(args.db) as con:
        print(f"Running {args.sql.name} ...")
        con.executescript(args.sql.read_text(encoding="utf-8"))
        print("Validating ...")
        checks = run_checks(con)
        args.log.parent.mkdir(parents=True, exist_ok=True)
        args.log.write_text(build_log(con, checks), encoding="utf-8")
        # stg_transactions was only needed to build the log; drop it to keep the file small.
        con.execute("DROP TABLE IF EXISTS stg_transactions")
    with sqlite3.connect(args.db) as con:
        con.execute("VACUUM")
    print(f"Wrote {args.log}")


if __name__ == "__main__":
    main()
