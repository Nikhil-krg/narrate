"""Generate a Zomato-style food-delivery demo dataset for Narrate.

The data is synthetic but realistic, and it has THREE distinct problems baked in
so you can watch Narrate find each one - and importantly, find them for
DIFFERENT reasons and with different shapes:

  1) BANGALORE - a monsoon in July drives riders off the road. Delivery times
     spike, rider availability drops, and orders slide over the month.
     => a gradual CAUSAL CHAIN visible in the operational "driver metrics".

  2) DELHI - a payment gateway outage on 12-14 July causes a sharp 3-day
     collapse in orders, with a flood of "payment failed" tickets.
     => a sharp, short SPIKE tied to a single logged event.

  3) MUMBAI - a marketing pullback cuts the discount budget. Order count dips
     a little, but GMV per order rises, so revenue barely moves.
     => a PRICING / MIX case where the naive "orders are down" read is wrong.

Everything else stays roughly normal. A city with no incident (e.g. HYDERABAD)
should produce NO story - that's the noise control.

Tables produced in data/narrate.duckdb:
    orders          - the money + volume (city x cuisine x channel x payment)
    driver_metrics  - daily operational signals per city (the RCA "why" for ops)
    tickets         - unstructured support text
    events          - ops / product / marketing event log

Run:  python data/generate_demo_data.py
"""

from __future__ import annotations

import os
import random
from datetime import date, timedelta

import duckdb
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
SEED = 42
DB_PATH = os.path.join(os.path.dirname(__file__), "narrate.duckdb")

START = date(2025, 1, 1)
END = date(2026, 7, 31)

CITIES = ["Bangalore", "Delhi", "Mumbai", "Hyderabad", "Pune"]
CUISINES = ["North Indian", "South Indian", "Chinese", "Pizza", "Biryani", "Desserts"]
CHANNELS = ["App", "Web", "Partner"]
PAYMENTS = ["UPI", "Card", "Wallet", "Cash"]

random.seed(SEED)
np.random.seed(SEED)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def daterange(start: date, end: date):
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def city_scale(city: str) -> float:
    return {"Bangalore": 1.3, "Delhi": 1.25, "Mumbai": 1.2,
            "Hyderabad": 0.9, "Pune": 0.75}[city]


def cuisine_aov(cuisine: str) -> float:
    """Average order value (rupees) by cuisine."""
    return {"North Indian": 420, "South Indian": 260, "Chinese": 380,
            "Pizza": 550, "Biryani": 340, "Desserts": 220}[cuisine]


# ---------------------------------------------------------------------------
# 1. Orders  (structured money + volume)
# ---------------------------------------------------------------------------
def build_orders() -> pd.DataFrame:
    rows = []
    for d in daterange(START, END):
        # Weekends are busier for food delivery.
        weekday_factor = 1.25 if d.weekday() >= 5 else 1.0
        months_in = (d.year - START.year) * 12 + (d.month - START.month)
        trend = 1.0 + 0.012 * months_in  # steady growth

        for city in CITIES:
            # --- incident multipliers for this city/day ---
            order_mult, discount_mult = _order_incident(city, d)

            for cuisine in CUISINES:
                for channel in CHANNELS:
                    for pay in PAYMENTS:
                        lam = (
                            22 * city_scale(city) * weekday_factor * trend
                            / (len(CUISINES) * len(CHANNELS) * len(PAYMENTS))
                        )
                        lam *= order_mult

                        n = np.random.poisson(max(lam, 0.01))
                        if n == 0:
                            continue

                        aov = cuisine_aov(cuisine) * np.random.normal(1.0, 0.04)
                        gross = n * max(aov, 1.0)

                        # Discounts: normally ~12% of gross; Mumbai incident cuts it.
                        disc_rate = 0.12 * discount_mult
                        discount = gross * disc_rate
                        gmv = gross - discount

                        rows.append({
                            "order_date": d,
                            "city": city,
                            "cuisine": cuisine,
                            "channel": channel,
                            "payment_method": pay,
                            "order_count": int(n),
                            "gmv": round(gmv, 2),
                            "discount_amount": round(discount, 2),
                        })
    return pd.DataFrame(rows)


def _order_incident(city: str, d: date):
    """Return (order_multiplier, discount_multiplier) for incidents."""
    order_mult, discount_mult = 1.0, 1.0

    # 1) Bangalore monsoon: worsening through July, deepest mid-month.
    if city == "Bangalore" and d >= date(2026, 7, 1):
        day = d.day
        # ramps from ~0.92 down to ~0.70 by mid-July, partial recovery after.
        severity = min(day, 20) / 20.0
        order_mult *= 1.0 - 0.30 * severity

    # 2) Delhi payment outage: near-total collapse 10-17 July. A payment
    #    gateway failure blocks almost every checkout, so the loss is large
    #    enough to move the whole month.
    if city == "Delhi" and date(2026, 7, 10) <= d <= date(2026, 7, 17):
        order_mult *= 0.10  # almost all checkouts fail during the outage

    # 3) Mumbai discount pullback: whole of July, meaningfully fewer orders,
    #    but we also slash discounts (so GMV per order rises and GMV holds).
    if city == "Mumbai" and d >= date(2026, 7, 1):
        order_mult *= 0.82
        discount_mult *= 0.35  # discounts cut sharply

    return order_mult, discount_mult


# ---------------------------------------------------------------------------
# 2. Driver metrics  (daily operational signals per city)
# ---------------------------------------------------------------------------
def build_driver_metrics() -> pd.DataFrame:
    rows = []
    for d in daterange(START, END):
        for city in CITIES:
            rain = max(0.0, np.random.normal(2, 3))          # mm
            delivery = np.random.normal(31, 2.5)             # minutes
            riders = np.random.normal(88, 3)                 # % availability

            # Bangalore monsoon: heavy rain -> riders drop -> delivery time up.
            if city == "Bangalore" and d >= date(2026, 7, 1):
                severity = min(d.day, 20) / 20.0
                rain += 35 * severity + np.random.normal(0, 4)
                riders -= 22 * severity
                delivery += 16 * severity

            # Delhi outage days: delivery time itself is fine (it's a payment
            # problem), so we leave ops metrics normal - this proves RCA
            # doesn't blame ops when ops is healthy.

            rows.append({
                "metric_date": d,
                "city": city,
                "rain_mm": round(max(rain, 0.0), 1),
                "avg_delivery_time_min": round(max(delivery, 12), 1),
                "rider_availability_pct": round(min(max(riders, 30), 100), 1),
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 3. Support tickets  (unstructured text)
# ---------------------------------------------------------------------------
NORMAL = [
    "How do I change my delivery address?",
    "Please add more vegetarian options near me",
    "The app is great, just wanted to say thanks",
    "How do I apply a coupon code at checkout?",
    "Can I schedule an order for tomorrow?",
    "Restaurant menu photos look outdated",
    "How do I rate my delivery partner?",
    "Requesting a refund for a missing item",
]
LATE = [
    "My order is very late, delivery time keeps increasing",
    "Food arrived cold because the delivery took over an hour",
    "Why is my order taking so long today, still not assigned a rider",
    "Delivery partner is stuck, my food is more than 40 minutes late",
    "The rain has made my delivery incredibly late again",
    "No riders available, my order has been waiting forever",
]
PAYMENT = [
    "Payment failed but money was deducted from my account",
    "Unable to complete checkout, payment keeps getting declined",
    "My UPI payment is not going through on the app",
    "Order cancelled because payment did not process",
    "Card payment error at checkout, cannot place my order",
    "Transaction failed three times, is the payment system down",
]


def build_tickets() -> pd.DataFrame:
    rows, tid = [], 100000
    for d in daterange(START, END):
        for city in CITIES:
            base = int(6 * city_scale(city))
            n = np.random.poisson(base)

            late_extra = 0
            pay_extra = 0
            # Bangalore monsoon -> late-delivery complaints ramp up.
            if city == "Bangalore" and d >= date(2026, 7, 1):
                late_extra = np.random.poisson(9 * (min(d.day, 20) / 20.0))
            # Delhi outage -> payment-failed complaints spike.
            if city == "Delhi" and date(2026, 7, 10) <= d <= date(2026, 7, 17):
                pay_extra = np.random.poisson(40)

            for _ in range(n):
                rows.append(_t(tid, d, city, "general", random.choice(NORMAL))); tid += 1
            for _ in range(int(late_extra)):
                rows.append(_t(tid, d, city, "late_delivery", random.choice(LATE))); tid += 1
            for _ in range(int(pay_extra)):
                rows.append(_t(tid, d, city, "payment_failed", random.choice(PAYMENT))); tid += 1
    return pd.DataFrame(rows)


def _t(tid, d, city, tag, text):
    return {"ticket_id": tid, "created_date": d, "city": city, "tag": tag, "text": text}


# ---------------------------------------------------------------------------
# 4. Event log
# ---------------------------------------------------------------------------
def build_events() -> pd.DataFrame:
    events = [
        (date(2025, 4, 10), "All", "New app version 5.0 released with faster checkout"),
        (date(2025, 8, 1), "Hyderabad", "Launched service in 12 new Hyderabad neighbourhoods"),
        (date(2026, 1, 15), "All", "Republic Day mega-discount campaign launched"),
        (date(2026, 7, 1), "Bangalore", "IMD issued heavy monsoon warning for Bangalore"),
        (date(2026, 7, 10), "Delhi", "Payment gateway provider reported a major outage"),
        (date(2026, 7, 1), "Mumbai", "Marketing reduced Mumbai discount budget by 65% for Q3"),
        (date(2026, 7, 20), "All", "Monsoon surge pricing enabled for rider incentives"),
    ]
    return pd.DataFrame(
        [{"event_date": d, "city": c, "description": desc} for (d, c, desc) in events]
    )


# ---------------------------------------------------------------------------
# Load into DuckDB
# ---------------------------------------------------------------------------
def main():
    print("Generating Zomato-style demo data (a few seconds)...")
    orders = build_orders()
    drivers = build_driver_metrics()
    tickets = build_tickets()
    events = build_events()

    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    con = duckdb.connect(DB_PATH)
    con.execute("CREATE TABLE orders AS SELECT * FROM orders")
    con.execute("CREATE TABLE driver_metrics AS SELECT * FROM drivers")
    con.execute("CREATE TABLE tickets AS SELECT * FROM tickets")
    con.execute("CREATE TABLE events AS SELECT * FROM events")

    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("orders", "driver_metrics", "tickets", "events")}
    con.close()

    print(f"  Database: {DB_PATH}")
    for t, n in counts.items():
        print(f"  {t:<15} {n:>8,} rows")
    print()
    print("Baked-in incidents (July 2026):")
    print("  1. Bangalore - monsoon: riders down, delivery time up, orders slide")
    print("  2. Delhi     - payment gateway outage 12-14 Jul: sharp order collapse")
    print("  3. Mumbai    - discount cut: fewer orders but GMV/order holds")
    print("  (Hyderabad / Pune have no incident - should stay quiet)")
    print()
    print("Try:")
    print("  python -m narrate.cli analyze --metric gmv --city Bangalore --period 2026-07 --explain")


if __name__ == "__main__":
    main()
