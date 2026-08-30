"""Step 2 - BREAK DOWN: where is the change coming from?

A 17% drop across "everything" is useless. A 17% drop that's concentrated in
one cuisine or one payment method is a lead.

Idea:
  - Compare the current period against the previous period (month-over-month).
  - For each dimension (cuisine, channel, payment_method), and for each slice
    within it, compute how much that slice's change contributed to the total.
  - Rank slices by their share of the total change.

This is pure arithmetic, so it's always correct - no guessing involved.

We also split a money metric into "how much came from ORDER VOLUME vs from
value per order (AOV)", which often reframes the whole story - e.g. orders fell
but revenue held because value per order rose (a discount pullback).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict

import pandas as pd

from . import db
from .config import (
    DIMENSIONS, FACT_TABLE, DATE_COLUMN, ENTITY_COLUMN,
    COUNT_COLUMN, VALUE_METRIC,
)


@dataclass
class SliceContribution:
    dimension: str
    slice: str
    current: float
    previous: float
    delta_abs: float
    share_of_total_pct: float   # how much of the total change this slice explains

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BreakdownResult:
    metric: str
    entity: str
    period: str
    previous_period: str
    total_current: float
    total_previous: float
    total_delta_abs: float
    count_vs_value: dict                         # volume effect vs value-per-order effect
    top_slices: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["top_slices"] = [s.to_dict() for s in self.top_slices]
        return d


def _prev_period(period: str) -> str:
    """'2026-07' -> '2026-06'."""
    year, month = map(int, period.split("-"))
    month -= 1
    if month == 0:
        month = 12
        year -= 1
    return f"{year:04d}-{month:02d}"


def _dim_frame(con, metric, entity, period, prev, dim) -> pd.DataFrame:
    sql = f"""
        SELECT
            {dim} AS slice,
            SUM(CASE WHEN strftime({DATE_COLUMN},'%Y-%m') = ? THEN {metric} ELSE 0 END) AS current,
            SUM(CASE WHEN strftime({DATE_COLUMN},'%Y-%m') = ? THEN {metric} ELSE 0 END) AS previous
        FROM {FACT_TABLE}
        WHERE {ENTITY_COLUMN} = ?
          AND strftime({DATE_COLUMN},'%Y-%m') IN (?, ?)
        GROUP BY 1
    """
    return con.execute(sql, [period, prev, entity, period, prev]).df()


def _count_vs_value(con, entity, period, prev) -> dict:
    """Split a money metric change into a VOLUME effect and a VALUE-per-order
    effect.  value = orders * aov ; hold one factor to isolate the other."""
    sql = f"""
        SELECT
            strftime({DATE_COLUMN},'%Y-%m')  AS period,
            SUM({COUNT_COLUMN})              AS orders,
            SUM({VALUE_METRIC})              AS revenue
        FROM {FACT_TABLE}
        WHERE {ENTITY_COLUMN} = ?
          AND strftime({DATE_COLUMN},'%Y-%m') IN (?, ?)
        GROUP BY 1
    """
    df = con.execute(sql, [entity, period, prev]).df().set_index("period")
    if period not in df.index or prev not in df.index:
        return {"count_effect_abs": 0.0, "value_effect_abs": 0.0, "note": "insufficient data"}

    o_now, r_now = float(df.loc[period, "orders"]), float(df.loc[period, "revenue"])
    o_prev, r_prev = float(df.loc[prev, "orders"]), float(df.loc[prev, "revenue"])

    aov_prev = r_prev / o_prev if o_prev else 0.0
    aov_now = r_now / o_now if o_now else 0.0

    count_effect = (o_now - o_prev) * aov_prev      # volume change at old price
    value_effect = (aov_now - aov_prev) * o_now     # price change at new volume

    return {
        "count_effect_abs": round(count_effect, 2),
        "value_effect_abs": round(value_effect, 2),
        "orders_now": int(o_now),
        "orders_prev": int(o_prev),
        "aov_now": round(aov_now, 2),
        "aov_prev": round(aov_prev, 2),
    }


def breakdown(
    metric: str,
    entity: str,
    period: str,
    db_path: str | None = None,
    top_n: int = 5,
) -> BreakdownResult:
    prev = _prev_period(period)
    con = db.connect(db_path)
    try:
        totals = con.execute(
            f"""
            SELECT strftime({DATE_COLUMN},'%Y-%m') AS period, SUM({metric}) AS "value"
            FROM {FACT_TABLE} WHERE {ENTITY_COLUMN} = ?
              AND strftime({DATE_COLUMN},'%Y-%m') IN (?, ?)
            GROUP BY 1
            """,
            [entity, period, prev],
        ).df().set_index("period")

        total_current = float(totals.loc[period, "value"]) if period in totals.index else 0.0
        total_previous = float(totals.loc[prev, "value"]) if prev in totals.index else 0.0
        total_delta = total_current - total_previous

        contributions: list[SliceContribution] = []
        for dim in DIMENSIONS:
            frame = _dim_frame(con, metric, entity, period, prev, dim)
            for _, row in frame.iterrows():
                delta = float(row["current"]) - float(row["previous"])
                share = (delta / total_delta * 100.0) if total_delta else 0.0
                contributions.append(
                    SliceContribution(
                        dimension=dim,
                        slice=str(row["slice"]),
                        current=round(float(row["current"]), 2),
                        previous=round(float(row["previous"]), 2),
                        delta_abs=round(delta, 2),
                        share_of_total_pct=round(share, 1),
                    )
                )

        count_vs_value = _count_vs_value(con, entity, period, prev)
    finally:
        con.close()

    same_direction = [
        c for c in contributions
        if (c.delta_abs < 0) == (total_delta < 0) and c.delta_abs != 0
    ]
    same_direction.sort(key=lambda c: abs(c.delta_abs), reverse=True)

    return BreakdownResult(
        metric=metric,
        entity=entity,
        period=period,
        previous_period=prev,
        total_current=round(total_current, 2),
        total_previous=round(total_previous, 2),
        total_delta_abs=round(total_delta, 2),
        count_vs_value=count_vs_value,
        top_slices=same_direction[:top_n],
    )
