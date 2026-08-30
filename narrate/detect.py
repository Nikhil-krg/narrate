"""Step 1 - DETECT: is the change real, or just normal noise?

Idea (kept deliberately simple):
  - Add up the metric for each month for the chosen entity (a city here).
  - Look at the recent history (the months before the one we're checking).
  - Work out the "normal range" = average +/- 2 standard deviations.
  - If the current month is OUTSIDE that range, it's a real change.
    If it's inside, it's within normal wobble -> stay quiet.

This is how we separate a meaningful change from noise: we compare against
what the metric itself normally does, not a fixed "alert if > 5%" rule.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

import pandas as pd

from . import db
from .config import (
    LOOKBACK_MONTHS, N_STD, FACT_TABLE, DATE_COLUMN, ENTITY_COLUMN,
)


@dataclass
class DetectResult:
    metric: str
    entity: str            # e.g. the city
    period: str            # e.g. "2026-07"
    actual: float          # the metric value this period
    expected: float        # the recent average (what we'd expect)
    low: float             # bottom of normal range
    high: float            # top of normal range
    delta_abs: float       # actual - expected
    delta_pct: float       # percent change vs expected
    is_real: bool          # outside the normal range?
    direction: str         # "down", "up", or "flat"
    history_months: int    # how many months of history we used

    def to_dict(self) -> dict:
        return asdict(self)


def _monthly_series(con, metric: str, entity: str) -> pd.DataFrame:
    """Return one row per month: the total metric value for that entity."""
    sql = f"""
        SELECT
            strftime({DATE_COLUMN}, '%Y-%m') AS period,
            SUM({metric})                    AS "value"
        FROM {FACT_TABLE}
        WHERE {ENTITY_COLUMN} = ?
        GROUP BY 1
        ORDER BY 1
    """
    return con.execute(sql, [entity]).df()


def detect(
    metric: str,
    entity: str,
    period: str,
    db_path: str | None = None,
    n_std: float = N_STD,
    lookback_months: int = LOOKBACK_MONTHS,
) -> DetectResult:
    con = db.connect(db_path)
    try:
        series = _monthly_series(con, metric, entity)
    finally:
        con.close()

    if period not in set(series["period"]):
        raise ValueError(f"No data for period {period} in {ENTITY_COLUMN} {entity}.")

    current_row = series.loc[series["period"] == period].iloc[0]
    actual = float(current_row["value"])

    # Use a TRAILING window of recent months as the baseline, not all history.
    # Business metrics drift, so what's "normal" is best judged against the
    # recent past rather than data from two years ago.
    history = series.loc[series["period"] < period].tail(lookback_months)
    if len(history) < 3:
        raise ValueError(
            f"Not enough history before {period} to judge normal range "
            f"(found {len(history)} months, need at least 3)."
        )

    expected = float(history["value"].mean())
    std = float(history["value"].std(ddof=0))
    low = expected - n_std * std
    high = expected + n_std * std

    delta_abs = actual - expected
    delta_pct = (delta_abs / expected * 100.0) if expected else 0.0

    is_real = actual < low or actual > high
    direction = "flat" if not is_real else ("down" if delta_abs < 0 else "up")

    return DetectResult(
        metric=metric,
        entity=entity,
        period=period,
        actual=round(actual, 2),
        expected=round(expected, 2),
        low=round(low, 2),
        high=round(high, 2),
        delta_abs=round(delta_abs, 2),
        delta_pct=round(delta_pct, 2),
        is_real=is_real,
        direction=direction,
        history_months=len(history),
    )
