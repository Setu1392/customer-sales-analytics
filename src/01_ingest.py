"""
Phase 1, step 1: load the raw UCI Online Retail II workbook into SQLite, untouched.

The workbook has two sheets ("Year 2009-2010", "Year 2010-2011"). Both are loaded
as-is into one table, raw_transactions, with a source_sheet column and the original
Excel row number, so every later cleaning step can be traced back to the source.

Usage (PowerShell, from the project root):
    python src/01_ingest.py
    python src/01_ingest.py --xlsx data/raw/online_retail_II.xlsx --db data/retail.db

Get the data: https://archive.ics.uci.edu/dataset/502/online+retail+ii
(download the zip and extract online_retail_II.xlsx into data/raw/)
"""
import argparse
import sqlite3
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

RENAME = {
    "Invoice": "invoice",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_date",
    "Price": "price",
    "Customer ID": "customer_id",
    "Country": "country",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", default=ROOT / "data" / "raw" / "online_retail_II.xlsx", type=Path)
    ap.add_argument("--db", default=ROOT / "data" / "retail.db", type=Path)
    args = ap.parse_args()

    if not args.xlsx.exists():
        raise SystemExit(f"Workbook not found: {args.xlsx}\n"
                         "Download it from https://archive.ics.uci.edu/dataset/502/online+retail+ii")

    t0 = time.time()
    print(f"Reading {args.xlsx} (takes a few minutes; it is ~1M rows) ...")
    # Read identifiers as text so codes like '85123A' and invoices like 'C489449' survive.
    sheets = pd.read_excel(
        args.xlsx,
        sheet_name=None,
        dtype={"Invoice": str, "StockCode": str, "Description": str, "Country": str},
        engine="openpyxl",
    )

    frames = []
    for name, df in sheets.items():
        df = df.rename(columns=RENAME)
        missing = set(RENAME.values()) - set(df.columns)
        if missing:
            raise SystemExit(f"Sheet {name!r} is missing columns: {missing}")
        df["source_sheet"] = name
        df["source_row"] = df.index + 2  # +1 for header, +1 for 1-based Excel rows
        frames.append(df)
        print(f"  sheet {name!r}: {len(df):,} rows")

    raw = pd.concat(frames, ignore_index=True)
    # Customer ID arrives as float (NaN for missing). Store as nullable integer text.
    raw["customer_id"] = raw["customer_id"].astype("Int64").astype("string")
    raw["invoice_date"] = pd.to_datetime(raw["invoice_date"]).dt.strftime("%Y-%m-%d %H:%M:%S")

    args.db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.db) as con:
        con.execute("DROP TABLE IF EXISTS raw_transactions")
        con.execute(
            """
            CREATE TABLE raw_transactions (
                raw_id       INTEGER PRIMARY KEY,
                invoice      TEXT,
                stock_code   TEXT,
                description  TEXT,
                quantity     INTEGER,
                invoice_date TEXT,
                price        REAL,
                customer_id  TEXT,
                country      TEXT,
                source_sheet TEXT,
                source_row   INTEGER
            )"""
        )
        cols = ["invoice", "stock_code", "description", "quantity", "invoice_date",
                "price", "customer_id", "country", "source_sheet", "source_row"]
        rows = raw[cols].astype(object).where(raw[cols].notna(), None).itertuples(index=False, name=None)
        con.executemany(f"INSERT INTO raw_transactions ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)
        n = con.execute("SELECT COUNT(*) FROM raw_transactions").fetchone()[0]

    print(f"Loaded {n:,} rows into {args.db} :: raw_transactions in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
