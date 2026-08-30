"""Load YOUR OWN data into Narrate from CSV files.

Narrate reads four tables from data/narrate.duckdb:

    orders          -> order_date, city, cuisine, channel, payment_method,
                       order_count, gmv, discount_amount
    driver_metrics  -> metric_date, city, rain_mm, avg_delivery_time_min,
                       rider_availability_pct
    tickets         -> ticket_id, created_date, city, tag, text
    events          -> event_date, city, description

This script builds that database from CSV files with those same columns. It's
the "feed real data" path: swap the demo generator for your exports.

Usage:
    python data/load_csv.py --orders orders.csv --drivers driver_metrics.csv \
                            --tickets tickets.csv --events events.csv

Only --orders is strictly required; the others are optional (the "why" step
just has less to work with if they're missing).
"""

from __future__ import annotations

import argparse
import os

import duckdb

DB_PATH = os.path.join(os.path.dirname(__file__), "narrate.duckdb")

# The columns each table must have. Narrate's SQL depends on these names.
REQUIRED = {
    "orders": [
        "order_date", "city", "cuisine", "channel", "payment_method",
        "order_count", "gmv", "discount_amount",
    ],
    "driver_metrics": [
        "metric_date", "city", "rain_mm", "avg_delivery_time_min",
        "rider_availability_pct",
    ],
    "tickets": ["ticket_id", "created_date", "city", "tag", "text"],
    "events": ["event_date", "city", "description"],
}

EMPTY_SCHEMAS = {
    "driver_metrics": (
        "(metric_date DATE, city VARCHAR, rain_mm DOUBLE, "
        "avg_delivery_time_min DOUBLE, rider_availability_pct DOUBLE)"
    ),
    "tickets": "(ticket_id INTEGER, created_date DATE, city VARCHAR, tag VARCHAR, text VARCHAR)",
    "events": "(event_date DATE, city VARCHAR, description VARCHAR)",
}


def _load_table(con, name: str, csv_path: str):
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM read_csv_auto(?)", [csv_path])
    cols = [r[0] for r in con.execute(f"DESCRIBE {name}").fetchall()]
    missing = [c for c in REQUIRED[name] if c not in cols]
    if missing:
        raise ValueError(
            f"'{name}' CSV is missing required columns: {missing}\n"
            f"  found:    {cols}\n"
            f"  expected: {REQUIRED[name]}"
        )
    n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    print(f"  loaded {name}: {n:,} rows from {csv_path}")


def main():
    ap = argparse.ArgumentParser(description="Load your own CSVs into Narrate")
    ap.add_argument("--orders", required=True, help="path to orders CSV")
    ap.add_argument("--drivers", default=None, help="path to driver_metrics CSV (optional)")
    ap.add_argument("--tickets", default=None, help="path to tickets CSV (optional)")
    ap.add_argument("--events", default=None, help="path to events CSV (optional)")
    args = ap.parse_args()

    optional = {"driver_metrics": args.drivers, "tickets": args.tickets, "events": args.events}

    con = duckdb.connect(DB_PATH)
    try:
        _load_table(con, "orders", args.orders)
        for name, path in optional.items():
            if path:
                _load_table(con, name, path)
            else:
                con.execute(f"CREATE OR REPLACE TABLE {name} {EMPTY_SCHEMAS[name]}")
                print(f"  {name}: none provided (created empty)")
    finally:
        con.close()

    print(f"\nDatabase written to: {DB_PATH}")
    print("Now analyze it, e.g.:")
    print("  python -m narrate.cli analyze --metric gmv --city Bangalore --period 2026-07")


if __name__ == "__main__":
    main()
