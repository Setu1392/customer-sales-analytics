"""
Phase 3, step 2: export Power BI-ready CSVs from data/retail.db into data/powerbi/.

Star schema:
    fact_sales ─┬─ dim_date      (invoice_day  -> date)
                ├─ dim_product   (stock_code)
                ├─ dim_customer  (customer_id; includes RFM scores and segment)
                └─ dim_country   (country)
    fact_returns has the same keys.
Plus two small pre-aggregated tables for visuals that are awkward in DAX:
    cohort_retention.csv  (cohort heatmap)
    rfm_segment_summary.csv (segment table, with a recommended action per segment)

Usage (PowerShell, from the project root):
    python src/05_export_powerbi.py
"""
import argparse
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

SEGMENT_INFO = {
    # segment: (sort order, who they are, recommended action)
    # Recency bands come from the data's R quintiles: R5 <= 20 days, R4 20-59, R3 59-187, R2 187-409, R1 409+.
    # Frequency bands: F1 = 1 order, F2 = 2, F3 = 3-4, F4 = 5-9, F5 = 10+.
    "Champions":           (1, "5+ orders, last order within about 3 weeks", "Reward and retain: early access to the Q4 range, account manager"),
    "Loyal":               (2, "5+ orders, last order 3 weeks to 6 months ago", "Upsell new ranges; invite to a loyalty or trade programme"),
    "Potential Loyalists": (3, "2 to 4 orders, last order within 2 months", "Nudge to a regular cadence: reorder reminders, bundles"),
    "New Customers":       (4, "1 order, placed within about 3 weeks", "Onboarding follow-up 30 to 45 days after the first order"),
    "Promising":           (5, "1 order, placed 3 to 8 weeks ago", "Second-order offer before they cool off"),
    "Need Attention":      (6, "3 to 4 orders, last order 2 to 6 months ago", "Personal check-in; show bestsellers they haven't tried"),
    "About to Sleep":      (7, "1 to 2 orders, last order 2 to 6 months ago", "Low-cost reactivation email"),
    "Cannot Lose Them":    (8, "10+ orders, nothing in over 6 months", "Personal win-back call before Q4"),
    "At Risk":             (9, "3 to 9 orders, nothing in over 6 months", "Win-back campaign in August, ahead of Q4"),
    "Hibernating":         (10, "1 to 2 orders, nothing in over 6 months", "Email only; no discounts"),
    "Net refund":          (11, "Returns exceed purchases", "Review accounts; exclude from campaigns"),
}


def export(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, encoding="utf-8", date_format="%Y-%m-%d")
    print(f"  {path.name:28s} {len(df):>10,} rows  {path.stat().st_size / 1e6:6.1f} MB")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=ROOT / "data" / "retail.db", type=Path)
    ap.add_argument("--out", default=ROOT / "data" / "powerbi", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(args.db)
    q = lambda s: pd.read_sql(s, con)
    print(f"Exporting to {args.out}")

    # ---------------- facts ----------------
    export(q("""SELECT invoice, invoice_date AS invoice_datetime, invoice_day AS date, stock_code,
                       customer_id, country, quantity, price AS unit_price, line_revenue, is_guest
                FROM fact_sales ORDER BY invoice_date, invoice"""), args.out / "fact_sales.csv")
    export(q("""SELECT invoice, invoice_date AS invoice_datetime, invoice_day AS date, stock_code,
                       customer_id, country, quantity_returned, price AS unit_price, return_value, is_guest
                FROM fact_returns ORDER BY invoice_date, invoice"""), args.out / "fact_returns.csv")

    # ---------------- dim_date: one row per calendar day ----------------
    d0, d1 = con.execute("SELECT MIN(invoice_day), MAX(invoice_day) FROM fact_sales").fetchone()
    dates = pd.DataFrame({"date": pd.date_range(d0, d1, freq="D")})
    dates["year"] = dates.date.dt.year
    dates["quarter"] = "Q" + dates.date.dt.quarter.astype(str)
    dates["month_number"] = dates.date.dt.month
    dates["month_name"] = dates.date.dt.strftime("%b")
    dates["year_month"] = dates.date.dt.strftime("%Y-%m")
    dates["month_start"] = dates.date.dt.to_period("M").dt.start_time
    dates["weekday"] = dates.date.dt.strftime("%a")
    dates["weekday_number"] = dates.date.dt.dayofweek + 1  # Monday = 1
    ym = dates["year_month"]
    dates["period"] = ym.map(lambda m: "Y1 (Dec09-Nov10)" if "2009-12" <= m <= "2010-11"
                             else "Y2 (Dec10-Nov11)" if "2010-12" <= m <= "2011-11" else "Dec 2011 (partial)")
    partial = set(q("SELECT invoice_month FROM dim_month WHERE is_partial_month=1").invoice_month)
    dates["is_partial_month"] = ym.isin(partial).astype(int)
    dates["is_q4_season"] = dates.month_number.isin([9, 10, 11]).astype(int)
    export(dates, args.out / "dim_date.csv")

    # ---------------- dim_product ----------------
    export(q("""SELECT p.stock_code, p.description, p.first_sold, p.last_sold, p.avg_unit_price,
                       a.gross_revenue, a.returns_value, a.net_revenue, a.units_sold, a.net_units,
                       a.return_rate_value, a.customers
                FROM dim_product p JOIN a_product_perf a USING (stock_code)"""), args.out / "dim_product.csv")

    # ---------------- dim_customer (+ RFM) ----------------
    cust = q("""SELECT c.customer_id, c.primary_country, c.cohort_month, DATE(c.first_purchase) AS first_purchase,
                       DATE(c.last_purchase) AS last_purchase, c.n_orders,
                       r.recency_days, r.gross_spend, r.returns_value, r.monetary AS net_spend,
                       r.r_score, r.f_score, r.m_score, r.rfm_code, r.segment
                FROM dim_customer c JOIN a_rfm r USING (customer_id)""")
    for c in ["r_score", "f_score", "m_score"]:
        cust[c] = cust[c].astype("Int64")
    cust["segment_order"] = cust.segment.map(lambda s: SEGMENT_INFO[s][0])
    cust["is_repeat_customer"] = (cust.n_orders >= 2).astype(int)
    cust["cohort_month_start"] = pd.to_datetime(cust.cohort_month + "-01")
    export(cust, args.out / "dim_customer.csv")

    # ---------------- dim_country ----------------
    ctry = q("""SELECT country, gross_revenue, net_revenue, orders, customers, avg_order_value,
                       gross_y1, gross_y2, growth_y2_vs_y1 FROM a_country_perf""")
    ctry["market"] = ctry.country.map(lambda c: "United Kingdom" if c == "United Kingdom" else "International")
    export(ctry, args.out / "dim_country.csv")

    # ---------------- cohort heatmap ----------------
    coh = q("""SELECT cohort_month, month_index, activity_month, cohort_size, active_customers, retention_rate
               FROM a_cohort_retention WHERE activity_month_partial = 0 ORDER BY cohort_month, month_index""")
    coh["cohort_month_start"] = pd.to_datetime(coh.cohort_month + "-01")
    export(coh, args.out / "cohort_retention.csv")

    # ---------------- RFM segment summary ----------------
    seg = q("SELECT * FROM a_rfm_segments")
    seg["segment_order"] = seg.segment.map(lambda s: SEGMENT_INFO[s][0])
    seg["description"] = seg.segment.map(lambda s: SEGMENT_INFO[s][1])
    seg["recommended_action"] = seg.segment.map(lambda s: SEGMENT_INFO[s][2])
    export(seg.sort_values("segment_order"), args.out / "rfm_segment_summary.csv")

    # ---------------- monthly KPIs (for checking the PBI measures) ----------------
    export(q("SELECT * FROM a_monthly_kpis"), args.out / "monthly_kpis_reference.csv")

    # ---------------- integrity checks on the exported files ----------------
    fs = pd.read_csv(args.out / "fact_sales.csv", dtype={"customer_id": "string", "stock_code": "string"})
    dc = pd.read_csv(args.out / "dim_customer.csv", dtype={"customer_id": "string"})
    dp = pd.read_csv(args.out / "dim_product.csv", dtype={"stock_code": "string"})
    dd = pd.read_csv(args.out / "dim_date.csv")
    checks = {
        "fact_sales revenue matches the database":
            abs(fs.line_revenue.sum() - con.execute("SELECT SUM(line_revenue) FROM fact_sales").fetchone()[0]) < 0.01,
        "every fact_sales stock_code is in dim_product": fs.stock_code.isin(dp.stock_code).all(),
        "every non-blank fact_sales customer_id is in dim_customer": fs.customer_id.dropna().isin(dc.customer_id).all(),
        "every fact_sales date is in dim_date": fs.date.isin(dd.date).all(),
        "dim keys are unique": dc.customer_id.is_unique and dp.stock_code.is_unique and dd.date.is_unique,
    }
    for k, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {k}")
    if not all(checks.values()):
        raise SystemExit("Export checks failed.")


if __name__ == "__main__":
    main()
