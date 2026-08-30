"""Configuration - the ONE place you adapt Narrate to a new business.

The four-step engine (detect -> breakdown -> find_cause -> explain) is generic.
Nothing in it is specific to food delivery. Everything that IS specific to this
dataset lives here, so pointing Narrate at a different business means editing
this file, not the engine.

This demo is a Zomato-style food-delivery company.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 1. WHERE the data lives (table + column names)
# ---------------------------------------------------------------------------
FACT_TABLE = "orders"
DATE_COLUMN = "order_date"

# The primary entity you analyze one-at-a-time (here: city).
ENTITY_COLUMN = "city"
ENTITY_LABEL = "city"          # how to say it in prose

# Metrics you can analyze (numeric columns worth watching).
METRICS = ["gmv", "order_count"]

# Human labels + whether a metric is money (for formatting).
METRIC_LABELS = {"gmv": "GMV", "order_count": "Orders"}
MONEY_METRICS = {"gmv"}

# Dimensions to slice by when locating a change (Step 2).
DIMENSIONS = ["cuisine", "channel", "payment_method"]

# For the "volume vs value" split in Step 2 (revenue-like metrics only).
COUNT_COLUMN = "order_count"
VALUE_METRIC = "gmv"

# ---------------------------------------------------------------------------
# 2. Operational "driver metrics" (Step 3b - the ops root cause)
# ---------------------------------------------------------------------------
# Daily per-entity signals that often EXPLAIN a change in the headline metric.
# Narrate checks whether any of these moved abnormally in the same window.
DRIVER_TABLE = "driver_metrics"
DRIVER_DATE_COLUMN = "metric_date"
# name -> (higher_is_worse?, human label, unit)
DRIVER_METRICS = {
    "avg_delivery_time_min": (True, "average delivery time", "min"),
    "rider_availability_pct": (False, "rider availability", "%"),
    "rain_mm": (True, "rainfall", "mm"),
}

# ---------------------------------------------------------------------------
# 3. The unstructured text sources (Step 3a)
# ---------------------------------------------------------------------------
TICKETS_TABLE = "tickets"
TICKETS_DATE_COLUMN = "created_date"
TICKETS_TAG_COLUMN = "tag"
TICKETS_TEXT_COLUMN = "text"

EVENTS_TABLE = "events"
EVENTS_DATE_COLUMN = "event_date"
EVENTS_DESC_COLUMN = "description"

# What "a problem" tends to sound like in support text. Seeds the keyword search.
QUERY_TERMS = (
    "late delivery slow delayed cold food rider unavailable no riders rain "
    "payment failed declined transaction error checkout refund cancelled app crash"
)

# ---------------------------------------------------------------------------
# 4. Detection sensitivity (Step 1)
# ---------------------------------------------------------------------------
LOOKBACK_MONTHS = 6     # how many recent months define "normal"
N_STD = 2.0             # how far outside normal counts as a real change
