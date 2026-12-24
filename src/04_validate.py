"""
Phase 3, step 1: independent check of the key findings.

This script does NOT read the cleaned SQL tables. It starts again from the raw
Excel file, re-applies the cleaning rules in pandas, recomputes the headline
numbers, and compares them with what the SQL pipeline stored in data/retail.db.
If both routes agree, the numbers in the findings can be trusted.

Usage (PowerShell, from the project root):
    python src/04_validate.py
"""
import argparse
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

NON_MERCH = {"POST", "DOT", "C2", "M", "D", "S", "B", "BANK CHARGES", "AMAZONFEE", "CRUK",
             "ADJUST", "ADJUST2", "TEST001", "TEST002", "GIFT"} | {f"GIFT_0001_{n}" for n in range(10, 100, 10)}
KEY = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]


def ntile(n: int, k: int) -> np.ndarray:
    """Same bucketing as SQL NTILE(k): the first n % k buckets get one extra row."""
    base, extra = divmod(n, k)
    sizes = [base + (1 if i < extra else 0) for i in range(k)]
    return np.repeat(np.arange(1, k + 1), sizes)


def clean_in_pandas(xlsx: Path):
    sheets = pd.read_excel(xlsx, sheet_name=None, dtype={"Invoice": str, "StockCode": str, "Description": str})
    (n1, a), (n2, b) = sheets.items()
    # 1. sheet overlap: drop the second sheet's copy of invoices that are in both
    b = b[~b["Invoice"].isin(set(a["Invoice"]))]
    df = pd.concat([a, b], ignore_index=True)
    # 2. exact duplicates on all source columns
    df = df[~df.duplicated(subset=KEY, keep="first")].copy()
    df["code"] = df["StockCode"].str.strip().str.upper()
    inv = df["Invoice"].str.strip()
    is_a = inv.str.startswith("A")
    is_nm = df["code"].isin(NON_MERCH) & ~is_a
    rest = ~is_a & ~is_nm
    returns = df[rest & inv.str.startswith("C") & (df["Quantity"] < 0)].copy()
    sales = df[rest & ~inv.str.startswith("C") & (df["Quantity"] > 0) & (df["Price"] > 0)].copy()
    for t in (sales, returns):
        t["rev"] = (t["Quantity"].abs() * t["Price"]).round(2)
        t["month"] = t["InvoiceDate"].dt.strftime("%Y-%m")
        t["cust"] = t["Customer ID"].astype("Int64")
    return sales, returns


def compute(sales: pd.DataFrame, returns: pd.DataFrame) -> dict:
    out = {}
    y1 = sales["month"].between("2009-12", "2010-11")
    y2 = sales["month"].between("2010-12", "2011-11")
    r1 = returns["month"].between("2009-12", "2010-11")
    r2 = returns["month"].between("2010-12", "2011-11")
    out["sales lines"] = len(sales)
    out["return lines"] = len(returns)
    out["gross revenue, all"] = sales["rev"].sum()
    out["gross revenue Y1"] = sales.loc[y1, "rev"].sum()
    out["gross revenue Y2"] = sales.loc[y2, "rev"].sum()
    out["net revenue Y1"] = out["gross revenue Y1"] - returns.loc[r1, "rev"].sum()
    out["net revenue Y2"] = out["gross revenue Y2"] - returns.loc[r2, "rev"].sum()
    out["orders Y1"] = sales.loc[y1, "Invoice"].nunique()
    out["orders Y2"] = sales.loc[y2, "Invoice"].nunique()
    out["AOV Y2"] = out["gross revenue Y2"] / out["orders Y2"]
    out["guest revenue share"] = sales.loc[sales["cust"].isna(), "rev"].sum() / out["gross revenue, all"]

    # products: top-10 share of net revenue
    p = sales.groupby("code")["rev"].sum().sub(returns.groupby("code")["rev"].sum(), fill_value=0)
    p = p[p.index.isin(sales["code"].unique())]
    out["top-10 product share of net revenue"] = p.nlargest(10).sum() / p.sum()

    # countries
    c = sales.groupby("Country")["rev"].sum().sub(returns.groupby("Country")["rev"].sum(), fill_value=0)
    c = c[c.index.isin(sales["Country"].unique())]
    out["UK share of net revenue"] = c["United Kingdom"] / c.sum()
    out["EIRE customers"] = sales.loc[sales["Country"] == "EIRE", "cust"].nunique()

    # customers
    ks = sales.dropna(subset=["cust"])
    kr = returns.dropna(subset=["cust"])
    cust = ks.groupby("cust").agg(first=("InvoiceDate", "min"), last=("InvoiceDate", "max"),
                                  orders=("Invoice", "nunique"), gross=("rev", "sum"))
    cust["net"] = cust["gross"] - kr.groupby("cust")["rev"].sum().reindex(cust.index).fillna(0)
    out["identified customers"] = len(cust)
    out["repeat rate (2+ orders)"] = (cust["orders"] >= 2).mean()

    # RFM, same rules as SQL
    scored = cust[cust["net"] > 0].copy()
    snap = sales["InvoiceDate"].max().normalize() + pd.Timedelta(days=1)
    scored["recency"] = (snap - scored["last"].dt.normalize()).dt.days
    scored = scored.reset_index().sort_values(["recency", "cust"])
    scored["r"] = 6 - ntile(len(scored), 5)
    scored["f"] = pd.cut(scored["orders"], [0, 1, 2, 4, 9, np.inf], labels=[1, 2, 3, 4, 5]).astype(int)
    out["Champions customers"] = int(((scored["r"] == 5) & (scored["f"] >= 4)).sum())
    out["Champions share of net revenue"] = scored.loc[(scored["r"] == 5) & (scored["f"] >= 4), "net"].sum() / cust["net"].sum()
    top = cust.loc[cust["net"] > 0, "net"].sort_values(ascending=False)
    out["top-10% customers share of net revenue"] = top.head(int(np.ceil(len(top) / 10))).sum() / top.sum()

    # cohorts: month-1 retention for Y2 cohorts (Dec 2010 - Nov 2011)
    ks = ks.assign(cohort=ks["cust"].map(cust["first"].dt.strftime("%Y-%m")))
    act = ks[["cust", "cohort", "month"]].drop_duplicates()
    to_i = lambda s: s.str[:4].astype(int) * 12 + s.str[5:7].astype(int)
    act["idx"] = to_i(act["month"]) - to_i(act["cohort"])
    size = act[act["idx"] == 0].groupby("cohort").size()
    m1 = act[(act["idx"] == 1) & act["cohort"].between("2010-12", "2011-11") & (act["month"] != "2011-12")]
    y2_sizes = size[size.index.isin(m1["cohort"].unique())]
    out["month-1 retention, Y2 cohorts"] = len(m1) / y2_sizes.sum()

    # 90-day repeat for brand-new Y2 customers with a full 90-day window
    orders = (ks.groupby(["cust", "Invoice"])["InvoiceDate"].min().reset_index()
                .sort_values(["cust", "InvoiceDate", "Invoice"]))
    orders["k"] = orders.groupby("cust").cumcount() + 1
    f = orders[orders["k"] <= 2].pivot(index="cust", columns="k", values="InvoiceDate").rename(columns={1: "t1", 2: "t2"})
    f["cohort"] = f["t1"].dt.strftime("%Y-%m")
    last_day = sales["InvoiceDate"].max().normalize()
    ok_cohorts = [m for m, g in f.groupby("cohort") if g["t1"].max().normalize() + pd.Timedelta(days=90) <= last_day]
    g = f[f["cohort"].between("2010-12", "2011-11") & f["cohort"].isin(ok_cohorts)]
    out["90-day repeat rate, new Y2 customers"] = ((g["t2"] - g["t1"]).dt.total_seconds() / 86400 <= 90).mean()
    return out


def from_sql(con) -> dict:
    one = lambda s: con.execute(s).fetchone()[0]
    o = {}
    o["sales lines"] = one("SELECT COUNT(*) FROM fact_sales")
    o["return lines"] = one("SELECT COUNT(*) FROM fact_returns")
    o["gross revenue, all"] = one("SELECT SUM(line_revenue) FROM fact_sales")
    o["gross revenue Y1"] = one("SELECT SUM(gross_revenue) FROM a_monthly_kpis WHERE period='Y1'")
    o["gross revenue Y2"] = one("SELECT SUM(gross_revenue) FROM a_monthly_kpis WHERE period='Y2'")
    o["net revenue Y1"] = one("SELECT SUM(net_revenue) FROM a_monthly_kpis WHERE period='Y1'")
    o["net revenue Y2"] = one("SELECT SUM(net_revenue) FROM a_monthly_kpis WHERE period='Y2'")
    o["orders Y1"] = one("SELECT SUM(orders) FROM a_monthly_kpis WHERE period='Y1'")
    o["orders Y2"] = one("SELECT SUM(orders) FROM a_monthly_kpis WHERE period='Y2'")
    o["AOV Y2"] = o["gross revenue Y2"] / o["orders Y2"]
    o["guest revenue share"] = one("SELECT SUM(CASE WHEN is_guest=1 THEN line_revenue END)/SUM(line_revenue) FROM fact_sales")
    o["top-10 product share of net revenue"] = one("""SELECT (SELECT SUM(net_revenue) FROM (SELECT net_revenue FROM a_product_perf
                                                      ORDER BY net_revenue DESC LIMIT 10)) / SUM(net_revenue) FROM a_product_perf""")
    o["UK share of net revenue"] = one("SELECT SUM(CASE WHEN country='United Kingdom' THEN net_revenue END)/SUM(net_revenue) FROM a_country_perf")
    o["EIRE customers"] = one("SELECT customers FROM a_country_perf WHERE country='EIRE'")
    o["identified customers"] = one("SELECT COUNT(*) FROM dim_customer")
    o["repeat rate (2+ orders)"] = one("SELECT AVG(n_orders >= 2) FROM dim_customer")
    o["Champions customers"] = one("SELECT customers FROM a_rfm_segments WHERE segment='Champions'")
    o["Champions share of net revenue"] = one("SELECT share_revenue FROM a_rfm_segments WHERE segment='Champions'")
    o["top-10% customers share of net revenue"] = one("""WITH r AS (SELECT monetary, NTILE(10) OVER (ORDER BY monetary DESC, customer_id) d
                                                         FROM a_rfm WHERE segment<>'Net refund')
                                                         SELECT SUM(CASE WHEN d=1 THEN monetary END)/SUM(monetary) FROM r""")
    o["month-1 retention, Y2 cohorts"] = one("""SELECT 1.0*SUM(active_customers)/SUM(cohort_size) FROM a_cohort_retention
                                               WHERE month_index=1 AND activity_month_partial=0 AND cohort_month BETWEEN '2010-12' AND '2011-11'""")
    o["90-day repeat rate, new Y2 customers"] = one("""SELECT SUM(repeat_90d*new_customers)/SUM(new_customers) FROM a_repeat_by_cohort
                                                      WHERE cohort_month BETWEEN '2010-12' AND '2011-11' AND repeat_90d IS NOT NULL""")
    return o


def fmt(k, v):
    if any(w in k for w in ("share", "rate", "retention")):
        return f"{100 * v:.2f}%"
    if "revenue" in k or "AOV" in k:
        return f"£{v:,.2f}"
    return f"{int(v):,}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", default=ROOT / "data" / "raw" / "online_retail_II.xlsx", type=Path)
    ap.add_argument("--db", default=ROOT / "data" / "retail.db", type=Path)
    ap.add_argument("--out", default=ROOT / "docs" / "validation_report.md", type=Path)
    args = ap.parse_args()

    print("Re-cleaning the raw Excel file in pandas (about a minute) ...")
    sales, returns = clean_in_pandas(args.xlsx)
    py = compute(sales, returns)
    with sqlite3.connect(args.db) as con:
        sq = from_sql(con)

    rows, all_ok = [], True
    for k in py:
        a, b = float(py[k]), float(sq[k])
        # money: within 1p per 10,000 lines of rounding; ratios: within 0.01 percentage points; counts: exact
        if any(w in k for w in ("share", "rate", "retention")):
            ok = abs(a - b) < 1e-4
        elif "revenue" in k or "AOV" in k:
            ok = abs(a - b) < 1.0
        else:
            ok = a == b
        all_ok &= ok
        rows.append((k, fmt(k, a), fmt(k, b), "PASS" if ok else "FAIL"))
        print(f"  [{'PASS' if ok else 'FAIL'}] {k}: pandas {fmt(k, a)} | SQL {fmt(k, b)}")

    table = "\n".join(f"| {k} | {a} | {b} | {s} |" for k, a, b, s in rows)
    passed = sum(r[3] == "PASS" for r in rows)
    args.out.write_text(f"""# Validation report

`src/04_validate.py` re-cleans the raw Excel file in pandas, without reading any cleaned SQL table,
and recomputes the headline numbers. It then compares them with the SQL pipeline's results.
Tolerances: counts must match exactly, money within £1, and percentages within 0.01 percentage points.

**Result: {passed} of {len(rows)} checks pass.**

| Metric | Python (pandas, from raw Excel) | SQL (data/retail.db) | Check |
|---|---|---|---|
{table}
""", encoding="utf-8")
    print(f"Wrote {args.out}")
    if not all_ok:
        raise SystemExit("Some checks failed.")


if __name__ == "__main__":
    main()
