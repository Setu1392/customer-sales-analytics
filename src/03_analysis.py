"""
Phase 2: run sql/03_analysis.sql and write docs/phase2_findings.md.
Every number in the findings is computed here from data/retail.db.

Usage (PowerShell, from the project root):
    python src/03_analysis.py
"""
import argparse
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def gbp(x, dp=0):
    s = "-" if x < 0 else ""
    x = abs(x)
    if dp == "M":
        return f"{s}£{x / 1e6:.2f}M"
    if dp == "K":
        return f"{s}£{x / 1e3:,.0f}K"
    return f"{s}£{x:,.{dp}f}"


def pct(x, dp=1):
    return f"{100 * x:.{dp}f}%"


def chg(new, old):
    v = new / old - 1
    return f"{'+' if v >= 0 else ''}{100 * v:.1f}%"


def drop(new, old):
    return f"{100 * (1 - new / old):.1f}%"


def md(df):
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    lines += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(lines)


def build(con) -> str:
    q = lambda s: pd.read_sql(s, con)
    one = lambda s: con.execute(s).fetchone()

    # ---------------- 1. Trends ----------------
    per = q("""SELECT period, SUM(gross_revenue) g, SUM(net_revenue) n, SUM(returns_value) r, SUM(orders) o
               FROM a_monthly_kpis WHERE period IS NOT NULL GROUP BY period""").set_index("period")
    y1, y2 = per.loc["Y1"], per.loc["Y2"]
    aov1, aov2 = y1.g / y1.o, y2.g / y2.o
    peak = one("SELECT invoice_month, gross_revenue FROM a_monthly_kpis ORDER BY gross_revenue DESC LIMIT 1")
    season = q("""SELECT period, SUM(CASE WHEN SUBSTR(invoice_month,6,2) IN ('09','10','11') THEN gross_revenue END) / SUM(gross_revenue) s
                  FROM a_monthly_kpis WHERE period IS NOT NULL GROUP BY period""").set_index("period")["s"]
    low = one("""SELECT invoice_month, gross_revenue FROM a_monthly_kpis WHERE period='Y2' ORDER BY gross_revenue LIMIT 1""")
    big_dec = one("SELECT MAX(return_value) FROM fact_returns WHERE invoice_month='2011-12'")[0]
    dec11 = one("SELECT last_day_with_sales FROM dim_month WHERE is_partial_month=1")[0]
    monthly = q("""SELECT invoice_month AS month, gross_revenue, returns_value, net_revenue, orders, avg_order_value, active_customers
                   FROM a_monthly_kpis ORDER BY invoice_month""")
    for c in ["gross_revenue", "returns_value", "net_revenue", "avg_order_value"]:
        monthly[c] = monthly[c].map(gbp)
    monthly["month"] = monthly["month"].where(monthly["month"] != "2011-12", "2011-12 (partial)")

    # ---------------- 2. Products ----------------
    tot_net = one("SELECT SUM(net_revenue) FROM a_product_perf")[0]
    n_prod = one("SELECT COUNT(*) FROM a_product_perf")[0]
    top10_share = one("SELECT SUM(net_revenue) FROM (SELECT net_revenue FROM a_product_perf ORDER BY net_revenue DESC LIMIT 10)")[0] / tot_net
    top100_share = one("SELECT SUM(net_revenue) FROM (SELECT net_revenue FROM a_product_perf ORDER BY net_revenue DESC LIMIT 100)")[0] / tot_net
    top_p = q("""SELECT description AS product, net_revenue, net_units, customers, gross_y1, gross_y2
                 FROM a_product_perf ORDER BY net_revenue DESC LIMIT 10""")
    top_p["Y2 vs Y1"] = [chg(b, a) for a, b in zip(top_p.gross_y1, top_p.gross_y2)]
    top_p["net_revenue"] = top_p["net_revenue"].map(gbp)
    top_p["net_units"] = top_p["net_units"].map("{:,}".format)
    top_p = top_p.drop(columns=["gross_y1", "gross_y2"])
    hh = one("SELECT description, gross_y1, gross_y2 FROM a_product_perf WHERE stock_code='85123A'")
    ret_p = q("""SELECT description AS product, gross_revenue, returns_value, return_rate_value
                 FROM a_product_perf WHERE gross_revenue >= 10000 AND return_rate_value < 0.9
                 ORDER BY return_rate_value DESC LIMIT 8""")
    overall_rr = one("SELECT SUM(returns_value)/SUM(gross_revenue) FROM a_product_perf")[0]
    ret_p["return_rate_value"] = ret_p["return_rate_value"].map(pct)
    ret_p["gross_revenue"] = ret_p["gross_revenue"].map(gbp)
    ret_p["returns_value"] = ret_p["returns_value"].map(gbp)
    n_rev_outliers = one("SELECT COUNT(*) FROM a_product_perf WHERE gross_revenue >= 10000 AND return_rate_value >= 0.9")[0]

    # ---------------- 3. Countries ----------------
    ctot = one("SELECT SUM(net_revenue) FROM a_country_perf")[0]
    uk = one("SELECT net_revenue, avg_order_value FROM a_country_perf WHERE country='United Kingdom'")
    intl_aov = one("SELECT SUM(gross_revenue)/SUM(orders) FROM a_country_perf WHERE country<>'United Kingdom'")[0]
    intl_cust = one("SELECT COUNT(DISTINCT customer_id) FROM fact_sales WHERE country<>'United Kingdom' AND customer_id IS NOT NULL")[0]
    n_country = one("SELECT COUNT(*) FROM a_country_perf")[0]
    top_c = q("""SELECT country, net_revenue, net_revenue / (SELECT SUM(net_revenue) FROM a_country_perf) AS share,
                        customers, avg_order_value, growth_y2_vs_y1
                 FROM a_country_perf ORDER BY net_revenue DESC LIMIT 10""")
    top_c["net_revenue"] = top_c["net_revenue"].map(gbp)
    top_c["share"] = top_c["share"].map(pct)
    top_c["avg_order_value"] = top_c["avg_order_value"].map(gbp)
    top_c["growth_y2_vs_y1"] = top_c["growth_y2_vs_y1"].map(lambda v: f"{'+' if v >= 0 else ''}{100 * v:.1f}%")
    eire = one("SELECT customers, net_revenue, growth_y2_vs_y1 FROM a_country_perf WHERE country='EIRE'")
    fast = q("""SELECT country, gross_y1, gross_y2 FROM a_country_perf
                WHERE gross_y1 >= 20000 AND country<>'United Kingdom' ORDER BY growth_y2_vs_y1 DESC LIMIT 3""")
    fast_txt = ", ".join(f"{r.country} ({gbp(r.gross_y1, 'K')} to {gbp(r.gross_y2, 'K')})" for r in fast.itertuples())
    intl_g = one("""SELECT SUM(gross_y1), SUM(gross_y2) FROM a_country_perf WHERE country<>'United Kingdom'""")
    uk_g = one("""SELECT gross_y1, gross_y2 FROM a_country_perf WHERE country='United Kingdom'""")

    # ---------------- 4. RFM ----------------
    seg = q("SELECT * FROM a_rfm_segments ORDER BY net_revenue DESC")
    n_cust = int(seg.customers.sum())
    s = seg.set_index("segment")
    seg_t = seg[["segment", "customers", "share_customers", "net_revenue", "share_revenue", "avg_recency_days", "avg_orders", "avg_net_spend"]].copy()
    seg_t["share_customers"] = seg_t["share_customers"].map(pct)
    seg_t["share_revenue"] = seg_t["share_revenue"].map(pct)
    seg_t["net_revenue"] = seg_t["net_revenue"].map(gbp)
    seg_t["avg_net_spend"] = seg_t["avg_net_spend"].map(gbp)
    seg_t["avg_recency_days"] = seg_t["avg_recency_days"].astype(int)
    top_dec = one("""WITH r AS (SELECT monetary, NTILE(10) OVER (ORDER BY monetary DESC, customer_id) d FROM a_rfm WHERE segment<>'Net refund')
                     SELECT SUM(CASE WHEN d=1 THEN monetary END)/SUM(monetary) FROM r""")[0]
    risk = one("""SELECT COUNT(*), SUM(monetary), SUM(STRFTIME('%m', last_purchase) IN ('09','10','11','12'))
                  FROM a_rfm WHERE segment IN ('At Risk','Cannot Lose Them')""")
    champ_loyal_c = s.loc[["Champions", "Loyal"], "customers"].sum()
    champ_loyal_r = s.loc[["Champions", "Loyal"], "share_revenue"].sum()

    # ---------------- 5. Cohorts & repeat ----------------
    def wavg(idx, lo, hi):
        return one(f"""SELECT 1.0*SUM(active_customers)/SUM(cohort_size) FROM a_cohort_retention
                       WHERE month_index={idx} AND activity_month_partial=0 AND cohort_month BETWEEN '{lo}' AND '{hi}'""")[0]
    m1_y2, m3_y2 = wavg(1, "2010-12", "2011-11"), wavg(3, "2010-12", "2011-11")
    m1_y1 = wavg(1, "2010-01", "2010-11")
    nov10_m12 = one("SELECT retention_rate FROM a_cohort_retention WHERE cohort_month='2010-11' AND month_index=12")[0]
    oct10_m12 = one("SELECT retention_rate FROM a_cohort_retention WHERE cohort_month='2010-10' AND month_index=12")[0]
    dec09 = one("SELECT cohort_size, retention_rate FROM a_cohort_retention WHERE cohort_month='2009-12' AND month_index=1")
    heat = q("""SELECT cohort_month, cohort_size,
                   MAX(CASE WHEN month_index=1 THEN retention_rate END) m1, MAX(CASE WHEN month_index=2 THEN retention_rate END) m2,
                   MAX(CASE WHEN month_index=3 THEN retention_rate END) m3, MAX(CASE WHEN month_index=6 THEN retention_rate END) m6,
                   MAX(CASE WHEN month_index=12 THEN retention_rate END) m12
                FROM a_cohort_retention WHERE activity_month_partial=0 GROUP BY cohort_month ORDER BY cohort_month""")
    for c in ["m1", "m2", "m3", "m6", "m12"]:
        heat[c] = heat[c].map(lambda v: "" if pd.isna(v) else pct(v, 0))

    rep_all = one("SELECT COUNT(*), SUM(n_orders>=2) FROM dim_customer")
    rep90 = one("""SELECT SUM(new_customers), SUM(repeat_90d*new_customers)/SUM(new_customers), SUM(repeat_30d*new_customers)/SUM(new_customers)
                   FROM a_repeat_by_cohort WHERE cohort_month BETWEEN '2010-12' AND '2011-11' AND repeat_90d IS NOT NULL""")
    rep180 = one("""SELECT SUM(repeat_180d*new_customers)/SUM(new_customers) FROM a_repeat_by_cohort
                    WHERE cohort_month BETWEEN '2010-12' AND '2011-11' AND repeat_180d IS NOT NULL""")[0]
    rep90_range = one("""SELECT MIN(cohort_month), MAX(cohort_month) FROM a_repeat_by_cohort
                         WHERE cohort_month BETWEEN '2010-12' AND '2011-11' AND repeat_90d IS NOT NULL""")

    # new vs reactivated, same look-back for both years (first purchase since 1 Dec of the prior year)
    arr = q("""WITH w AS (SELECT customer_id,
                       CASE WHEN invoice_month BETWEEN '2009-12' AND '2010-11' THEN 'Y1'
                            WHEN invoice_month BETWEEN '2010-12' AND '2011-11' THEN 'Y2' END p,
                       MIN(invoice_month) fm FROM fact_sales WHERE customer_id IS NOT NULL GROUP BY 1, 2)
               SELECT p, SUM(SUBSTR(fm,6,2) <> '12') AS arrivals,
                      SUM(SUBSTR(fm,6,2) <> '12' AND customer_id IN (SELECT customer_id FROM dim_customer WHERE cohort_month < '2010-12')) AS reactivated
               FROM w WHERE p IS NOT NULL GROUP BY p""").set_index("p")
    new_y2 = one("SELECT COUNT(*) FROM dim_customer WHERE cohort_month BETWEEN '2010-12' AND '2011-11'")[0]
    new_y2_rev = one("""SELECT SUM(s.line_revenue) FROM fact_sales s JOIN dim_customer c USING(customer_id)
                        WHERE c.cohort_month BETWEEN '2010-12' AND '2011-11' AND s.invoice_month BETWEEN '2010-12' AND '2011-11'""")[0]
    id_y2_rev = one("SELECT SUM(line_revenue) FROM fact_sales WHERE customer_id IS NOT NULL AND invoice_month BETWEEN '2010-12' AND '2011-11'")[0]

    return f"""# Phase 2 findings: Online Retail II

All figures come from `data/retail.db` via `sql/03_analysis.sql`; this file is regenerated by `src/03_analysis.py`.
Revenue is merchandise only, in GBP. **Y1** = Dec 2009 to Nov 2010, **Y2** = Dec 2010 to Nov 2011
(two complete 12-month periods; December 2011 stops on {dec11} and is left out of comparisons).

## Headline

- **Revenue is flat:** Y2 gross revenue was {gbp(y2.g, 'M')} vs {gbp(y1.g, 'M')} in Y1 ({chg(y2.g, y1.g)}); net of returns {gbp(y2.n, 'M')} vs {gbp(y1.n, 'M')} ({chg(y2.n, y1.n)}).
- **Fewer, bigger orders:** orders fell {drop(y2.o, y1.o)} ({int(y1.o):,} to {int(y2.o):,}) while average order value rose {chg(aov2, aov1)} ({gbp(aov1, 2)} to {gbp(aov2, 2)}).
- **A few customers carry the business:** the top 10% of customers bring in {pct(top_dec)} of net revenue; "Champions" are {pct(s.loc['Champions', 'share_customers'])} of customers and {pct(s.loc['Champions', 'share_revenue'])} of revenue.
- **Brand-new customers are a small slice:** customers acquired in Y2 ({new_y2:,}) generated {pct(new_y2_rev / id_y2_rev)} of identified-customer revenue in Y2.
- **{risk[0]:,} once-frequent customers have gone quiet** (At Risk + Cannot Lose Them), worth {gbp(risk[1], 'M')} in past net spend.

## 1. Revenue trends

- Strong Q4 seasonality: September to November is {pct(season['Y1'])} of Y1 revenue and {pct(season['Y2'])} of Y2. The best month is {peak[0]} ({gbp(peak[1], 'M')}); the weakest Y2 month is {low[0]} ({gbp(low[1], 'K')}).
- Returns are {pct(per.r.sum() / per.g.sum())} of gross revenue across Y1 and Y2 combined.

{md(monthly)}

December 2011 looks like a collapse only because the data stops on {dec11}, and its returns include one {gbp(big_dec, 'K')} order that was placed and cancelled the same morning (see the cleaning log, section 3.11).

## 2. Products

- {n_prod:,} products sold. Revenue is **spread thin**: the top 10 products are {pct(top10_share)} of net revenue, the top 100 are {pct(top100_share)}.
- The #2 product, {hh[0].title()}, fell {drop(hh[2], hh[1])} from Y1 to Y2. Only the Rotating Silver Angels T-light holder fell further among the top 10.

**Top 10 products by net revenue**

{md(top_p)}

**Highest return rates** (products with at least £10,000 gross sales; across all products and months the return rate is {pct(overall_rr)}). {n_rev_outliers} products are left out because a single order was placed and cancelled in full, which says nothing about product quality:

{md(ret_p)}

## 3. Countries

- {n_country} countries. The UK is {pct(uk[0] / ctot)} of net revenue.
- International orders are much larger: {gbp(intl_aov)} average order value vs {gbp(uk[1])} in the UK, from {intl_cust:,} identified international customers.
- International revenue grew {chg(intl_g[1], intl_g[0])} from Y1 to Y2, against {chg(uk_g[1], uk_g[0])} in the UK. Fastest growers (at least £20K in Y1): {fast_txt}.
- **Concentration risk:** EIRE is the #2 market but comes from just {eire[0]} customers, and it fell {pct(abs(eire[2]))} in Y2.

{md(top_c)}

## 4. RFM segmentation

{n_cust:,} identified customers, scored 1 to 5 on Recency (days since last order, as of 2011-12-10), Frequency
(orders) and Monetary (net spend). Segments use the standard R x F grid. {int(s.loc['Net refund', 'customers'])} customers whose returns exceed their purchases are
listed as "Net refund" and not scored.

{md(seg_t)}

- **Champions + Loyal** = {champ_loyal_c:,} customers ({pct(champ_loyal_c / n_cust)}) and {pct(champ_loyal_r)} of net revenue.
- **At Risk + Cannot Lose Them** = {risk[0]:,} customers with {gbp(risk[1], 'M')} of past spend. {risk[2]:,} of them ({pct(risk[2] / risk[0])}) last ordered between September and December, a little above the 33% you'd expect if last orders were spread evenly over the year. They are the obvious list for a win-back campaign before the next Q4.
- **Hibernating** is the biggest segment by headcount ({pct(s.loc['Hibernating', 'share_customers'])}) but only {pct(s.loc['Hibernating', 'share_revenue'])} of revenue. Low-cost email is enough for them; discounts would mostly go to customers who are unlikely to return.

## 5. Cohort retention

The share of each acquisition cohort that buys again in later months (partial December 2011 excluded):

{md(heat)}

- **Month-1 retention is about one in five:** {pct(m1_y2)} for Y2 cohorts and {pct(m1_y1)} for Jan to Nov 2010 cohorts. By month 3, Y2 cohorts sit at {pct(m3_y2)}.
- **Q4 cohorts come back for the next Q4:** {pct(nov10_m12)} of November 2010 customers and {pct(oct10_m12)} of October 2010 customers bought again 12 months later. That's higher than most of their months in between.
- **Caveat:** the data starts on 1 Dec 2009, so the December 2009 "cohort" ({dec09[0]:,} customers, {pct(dec09[1])} month-1 retention) is mostly existing customers, not new ones. 2010 cohorts will also include some returning customers from before the data starts. The Y2 cohorts are the cleanest read.

## 6. Repeat-purchase rate

- **{pct(rep_all[1] / rep_all[0])} of identified customers ordered more than once** ({rep_all[1]:,} of {rep_all[0]:,}) over the two years.
- For brand-new customers in Y2 cohorts ({rep90_range[0]} to {rep90_range[1]}, {int(rep90[0]):,} customers, where a full 90 days can be observed): **{pct(rep90[2])} reorder within 30 days and {pct(rep90[1])} within 90 days.** Within 180 days it's {pct(rep180)}, for cohorts with a full 180 days of data.
- **New vs reactivated, using the same look-back for both years:** {int(arr.loc['Y1', 'arrivals']):,} customers placed their first order of Y1 between January and November, and {int(arr.loc['Y2', 'arrivals']):,} did in Y2 ({chg(arr.loc['Y2', 'arrivals'], arr.loc['Y1', 'arrivals'])}). In Y2 we can tell them apart: {int(arr.loc['Y2', 'reactivated']):,} ({pct(arr.loc['Y2', 'reactivated'] / arr.loc['Y2', 'arrivals'])}) were lapsed customers coming back and {int(arr.loc['Y2', 'arrivals'] - arr.loc['Y2', 'reactivated']):,} were brand new. Y1 can't be split the same way, because purchases before December 2009 aren't in the data.

## Draft recommendations (for Phase 5's README)

1. **Protect the top 10%.** {pct(top_dec)} of revenue depends on about {round(n_cust / 10):,} accounts. Give Champions and Loyal customers an account manager or early access to the Q4 range. Watch the "Cannot Lose Them" group ({int(s.loc['Cannot Lose Them', 'customers'])} customers, average past spend {gbp(s.loc['Cannot Lose Them', 'avg_net_spend'])}) every month.
2. **Win back lapsed regulars before Q4.** {risk[0]:,} customers who used to order often (At Risk + Cannot Lose Them) have been quiet for about a year and spent {gbp(risk[1], 'M')} in the past. September to November brings in {pct(season['Y2'])} of annual revenue, and {pct(nov10_m12)} of November 2010's new customers came back the following November. Contact this list in August, before buyers place their Q4 orders.
3. **Turn first orders into second orders.** Only {pct(rep90[1])} of new customers reorder within 90 days. Brand-new customers brought in only {pct(new_y2_rev / id_y2_rev)} of Y2 revenue, so each one needs to be worth more. A follow-up offer 30 to 45 days after the first order is a cheap way to test this, with 90-day repeat rate as the success measure.
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=ROOT / "data" / "retail.db", type=Path)
    ap.add_argument("--sql", default=ROOT / "sql" / "03_analysis.sql", type=Path)
    ap.add_argument("--out", default=ROOT / "docs" / "phase2_findings.md", type=Path)
    args = ap.parse_args()
    with sqlite3.connect(args.db) as con:
        print(f"Running {args.sql.name} ...")
        con.executescript(args.sql.read_text(encoding="utf-8"))
        args.out.write_text(build(con), encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
