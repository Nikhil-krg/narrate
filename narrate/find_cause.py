"""Step 3 - FIND THE CAUSE: why did it happen?

The numbers tell you WHERE. The WHY comes from three places:

  3a. Support tickets  - what are customers suddenly complaining about?
  3b. Driver metrics   - did an operational signal (delivery time, rider
                         availability, rain) move abnormally in the same window?
  3c. Event log        - was there a logged event (outage, weather warning,
                         marketing change) that lines up in time?

For each candidate cause we do a simple TIMING/PRECEDENCE check: the cause
should show up during (or just before) the change, not after. We're honest
that this is correlation with good timing, not proof - the story says
"likely caused by".
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import db
from .config import (
    QUERY_TERMS, ENTITY_COLUMN,
    TICKETS_TABLE, TICKETS_DATE_COLUMN, TICKETS_TAG_COLUMN, TICKETS_TEXT_COLUMN,
    EVENTS_TABLE, EVENTS_DATE_COLUMN, EVENTS_DESC_COLUMN,
    DRIVER_TABLE, DRIVER_DATE_COLUMN, DRIVER_METRICS,
)


@dataclass
class TagSpike:
    tag: str
    current_count: int
    baseline_avg: float
    change_pct: float
    is_new: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DriverShift:
    metric: str
    label: str
    unit: str
    current: float
    baseline: float
    change_pct: float
    is_worse: bool          # did it move in the bad direction?
    z_score: float          # how abnormal vs recent history

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EventHit:
    event_date: str
    entity: str
    description: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CauseResult:
    entity: str
    period: str
    total_tickets_current: int
    tag_spikes: list = field(default_factory=list)
    driver_shifts: list = field(default_factory=list)   # DriverShift, worst first
    related_tickets: list = field(default_factory=list)
    events: list = field(default_factory=list)
    top_theme: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["tag_spikes"] = [t.to_dict() for t in self.tag_spikes]
        d["driver_shifts"] = [s.to_dict() for s in self.driver_shifts]
        d["events"] = [e.to_dict() for e in self.events]
        return d


def _months_before(period: str, n: int) -> list[str]:
    year, month = map(int, period.split("-"))
    out = []
    for _ in range(n):
        month -= 1
        if month == 0:
            month = 12
            year -= 1
        out.append(f"{year:04d}-{month:02d}")
    return out


# ---------------------------------------------------------------------------
# 3b. Driver-metric shifts  (the operational root cause)
# ---------------------------------------------------------------------------
def _driver_shifts(con, entity, period, baseline_months) -> list[DriverShift]:
    baseline_periods = _months_before(period, baseline_months)
    all_periods = [period] + baseline_periods

    cols = ", ".join(f"AVG({m}) AS {m}" for m in DRIVER_METRICS)
    df = con.execute(
        f"""
        SELECT strftime({DRIVER_DATE_COLUMN},'%Y-%m') AS period, {cols}
        FROM {DRIVER_TABLE}
        WHERE {ENTITY_COLUMN} = ?
          AND strftime({DRIVER_DATE_COLUMN},'%Y-%m') IN ({','.join('?'*len(all_periods))})
        GROUP BY 1
        """,
        [entity, *all_periods],
    ).df().set_index("period")

    shifts: list[DriverShift] = []
    if period not in df.index:
        return shifts

    for metric, (higher_is_worse, label, unit) in DRIVER_METRICS.items():
        cur = float(df.loc[period, metric])
        base_vals = [float(df.loc[p, metric]) for p in baseline_periods if p in df.index]
        if not base_vals:
            continue
        base = sum(base_vals) / len(base_vals)
        std = pd.Series(base_vals).std(ddof=0) or 1e-9
        z = (cur - base) / std
        change_pct = (cur - base) / base * 100.0 if base else 0.0
        moved_up = cur > base
        is_worse = (moved_up and higher_is_worse) or ((not moved_up) and (not higher_is_worse))
        shifts.append(
            DriverShift(
                metric=metric, label=label, unit=unit,
                current=round(cur, 1), baseline=round(base, 1),
                change_pct=round(change_pct, 1), is_worse=is_worse,
                z_score=round(z, 2),
            )
        )

    # Surface the most abnormal, bad-direction shifts first.
    shifts.sort(key=lambda s: (s.is_worse, abs(s.z_score)), reverse=True)
    return shifts


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def find_cause(
    entity: str,
    period: str,
    db_path: str | None = None,
    baseline_months: int = 3,
    max_examples: int = 3,
) -> CauseResult:
    con = db.connect(db_path)
    try:
        tickets = con.execute(
            f"""
            SELECT strftime({TICKETS_DATE_COLUMN},'%Y-%m') AS period,
                   {TICKETS_TAG_COLUMN} AS tag, {TICKETS_TEXT_COLUMN} AS text
            FROM {TICKETS_TABLE} WHERE {ENTITY_COLUMN} = ?
            """,
            [entity],
        ).df()
        events = con.execute(
            f"""
            SELECT strftime({EVENTS_DATE_COLUMN},'%Y-%m-%d') AS event_date,
                   {ENTITY_COLUMN} AS entity, {EVENTS_DESC_COLUMN} AS description
            FROM {EVENTS_TABLE}
            WHERE ({ENTITY_COLUMN} = ? OR {ENTITY_COLUMN} = 'All')
            ORDER BY event_date
            """,
            [entity],
        ).df()
        driver_shifts = _driver_shifts(con, entity, period, baseline_months)
    finally:
        con.close()

    current = tickets.loc[tickets["period"] == period]
    baseline_periods = _months_before(period, baseline_months)
    baseline = tickets.loc[tickets["period"].isin(baseline_periods)]

    # ---- 3a. Ticket-tag spikes ----
    cur_counts = current["tag"].value_counts().to_dict()
    base_counts = baseline["tag"].value_counts().to_dict()

    spikes: list[TagSpike] = []
    for tag, cur in cur_counts.items():
        base_avg = base_counts.get(tag, 0) / max(baseline_months, 1)
        is_new = base_avg < 1.0
        change = float(cur) if base_avg == 0 else (cur - base_avg) / base_avg * 100.0
        spikes.append(TagSpike(tag, int(cur), round(base_avg, 1), round(change, 1), is_new))
    spikes.sort(key=lambda s: (s.current_count if s.is_new else 0, s.change_pct), reverse=True)

    # ---- Representative tickets via TF-IDF similarity ----
    related: list[str] = []
    if len(current) > 0:
        corpus = current["text"].tolist()
        vec = TfidfVectorizer(stop_words="english")
        matrix = vec.fit_transform(corpus + [QUERY_TERMS])
        sims = cosine_similarity(matrix[-1], matrix[:-1]).ravel()
        seen = set()
        for idx in sims.argsort()[::-1]:
            if sims[idx] <= 0:
                break
            text = corpus[idx]
            if text not in seen:
                seen.add(text)
                related.append(text)
            if len(related) >= max_examples:
                break

    # ---- 3c. Events in the window (this month + previous month) ----
    window = {period, *_months_before(period, 1)}
    ev_hits = [
        EventHit(str(r["event_date"]), str(r["entity"]), str(r["description"]))
        for _, r in events.iterrows()
        if r["event_date"][:7] in window
    ]

    top_theme = None
    if spikes and spikes[0].tag != "general":
        top = spikes[0]
        if (top.is_new and top.current_count >= 10) or (not top.is_new and top.change_pct > 50):
            top_theme = top.tag.replace("_", " ")

    return CauseResult(
        entity=entity,
        period=period,
        total_tickets_current=int(len(current)),
        tag_spikes=spikes,
        driver_shifts=driver_shifts,
        related_tickets=related,
        events=ev_hits,
        top_theme=top_theme,
    )
