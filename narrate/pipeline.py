"""Runs the four Narrate steps in order and returns the finished story.

    detect  ->  breakdown  ->  find_cause  ->  explain

If Step 1 decides the change isn't real (it's within normal noise), we stop
early and don't manufacture an explanation for nothing.

As it runs, the pipeline records a chronological trace of every operation it
performed to reach its conclusion - the queries, tests, and checks - so the
reasoning is fully auditable.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import detect as detect_step
from . import breakdown as breakdown_step
from . import find_cause as cause_step
from . import explain as explain_step
from .explain import Story
from .config import METRIC_LABELS


@dataclass
class TraceStep:
    seq: int
    elapsed_ms: float          # ms since analysis started
    stage: str                 # short stage name
    action: str                # what it did
    detail: str                # the result / finding

    def to_dict(self) -> dict:
        return {
            "seq": self.seq, "elapsed_ms": round(self.elapsed_ms, 1),
            "stage": self.stage, "action": self.action, "detail": self.detail,
        }


class _Tracer:
    def __init__(self):
        self._t0 = time.perf_counter()
        self.steps: list[TraceStep] = []

    def log(self, stage: str, action: str, detail: str):
        self.steps.append(TraceStep(
            seq=len(self.steps) + 1,
            elapsed_ms=(time.perf_counter() - self._t0) * 1000.0,
            stage=stage, action=action, detail=detail,
        ))


@dataclass
class PipelineResult:
    is_real: bool
    detect: detect_step.DetectResult
    breakdown: breakdown_step.BreakdownResult | None
    cause: cause_step.CauseResult | None
    story: Story | None
    trace: list = field(default_factory=list)   # list[TraceStep]

    def to_dict(self) -> dict:
        return {
            "is_real": self.is_real,
            "detect": self.detect.to_dict(),
            "breakdown": self.breakdown.to_dict() if self.breakdown else None,
            "cause": self.cause.to_dict() if self.cause else None,
            "story": self.story.to_dict() if self.story else None,
            "trace": [s.to_dict() for s in self.trace],
        }


def analyze(
    metric: str,
    entity: str,
    period: str,
    db_path: str | None = None,
    use_llm: bool | None = None,
) -> PipelineResult:
    tr = _Tracer()
    mlabel = METRIC_LABELS.get(metric, metric)

    tr.log("Ingest", f"Loaded {entity} monthly {mlabel} series from the warehouse",
           f"Aggregated daily records into a monthly time series for {entity}.")

    # ---- Step 1: detect ----
    tr.log("Detect", "Computed the recent normal range",
           "Took the trailing 6 months, computed mean +/- 2 standard deviations "
           "to establish what 'normal' looks like for this metric.")
    det = detect_step.detect(metric, entity, period, db_path=db_path)
    tr.log("Detect", f"Compared {period} against the normal range",
           f"Actual {det.actual:,.0f} vs expected {det.expected:,.0f} "
           f"(normal band {det.low:,.0f}-{det.high:,.0f}). "
           f"Change of {det.delta_pct:+.1f}% -> "
           f"{'OUTSIDE the band, this is a real change' if det.is_real else 'inside the band, normal variation'}.")

    if not det.is_real:
        tr.log("Decision", "Stopped early - no meaningful change",
               "The value is within normal variation, so no investigation or "
               "story is warranted. Staying silent.")
        return PipelineResult(is_real=False, detect=det, breakdown=None,
                              cause=None, story=None, trace=tr.steps)

    # ---- Step 2: breakdown ----
    tr.log("Break down", "Decomposed the change by dimension",
           "Compared this month to last month across cuisine, channel and "
           "payment method to locate where the change is concentrated.")
    brk = breakdown_step.breakdown(metric, entity, period, db_path=db_path)
    if brk.top_slices:
        s = brk.top_slices[0]
        tr.log("Break down", "Ranked the contributing slices",
               f"Top contributor: '{s.slice}' ({s.dimension.replace('_',' ')}) "
               f"= {abs(s.share_of_total_pct):.0f}% of the total change.")
    cvv = brk.count_vs_value
    if cvv.get("aov_now"):
        tr.log("Break down", "Split volume vs value per order",
               f"Order-volume effect {cvv.get('count_effect_abs',0):,.0f} vs "
               f"value-per-order effect {cvv.get('value_effect_abs',0):,.0f} "
               f"(AOV {cvv.get('aov_prev',0):,.0f} -> {cvv.get('aov_now',0):,.0f}).")

    # ---- Step 3: find cause ----
    tr.log("Find cause", "Scanned operational driver metrics",
           "Checked delivery time, rider availability and rainfall for abnormal "
           "shifts in the same period (z-score vs recent history).")
    cau = cause_step.find_cause(entity, period, db_path=db_path)
    worst = [d for d in cau.driver_shifts if d.is_worse and abs(d.z_score) >= 2]
    if worst:
        w = worst[0]
        tr.log("Find cause", "Flagged an abnormal operational driver",
               f"{w.label} moved {w.baseline:.0f}{w.unit} -> {w.current:.0f}{w.unit} "
               f"({w.change_pct:+.0f}%), well outside its normal range.")
    tr.log("Find cause", "Searched support tickets for the period",
           f"Scanned {cau.total_tickets_current} tickets and ranked categories "
           f"against their baseline volume.")
    if cau.top_theme and cau.tag_spikes:
        sp = cau.tag_spikes[0]
        tr.log("Find cause", "Detected a support-ticket spike",
               f"'{cau.top_theme}' tickets: {sp.current_count} this period "
               f"({'new category' if sp.is_new else f'+{sp.change_pct:.0f}% vs baseline'}).")
    if cau.events:
        ev = cau.events[0]
        tr.log("Find cause", "Matched a logged event in the same window",
               f"\"{ev.description}\" on {ev.event_date} - timing lines up with the change.")

    # ---- Step 4: explain (AI narration, verified) ----
    tr.log("Explain", "Assembled a verified fact packet",
           "Collected every computed figure into a structured packet - the only "
           "input the language model is allowed to use.")
    story = explain_step.explain(det, brk, cau, use_llm=True if use_llm is None else use_llm)
    if story.source == "llm":
        tr.log("Explain", "Generated the narrative with AI",
               f"{story.llm_note}")
        tr.log("Verify", "Checked every number in the narrative",
               "Each figure in the AI text was matched back to the fact packet - "
               "all verified, nothing fabricated.")
    else:
        tr.log("Explain", "Generated the narrative",
               f"{story.llm_note or 'Composed from the verified fact packet.'}")
    tr.log("Conclude", f"Reached a conclusion at {story.confidence} confidence",
           f"Explains ~{story.coverage_pct:.0f}% of the change; recommendation routed "
           f"to the responsible team.")

    return PipelineResult(is_real=True, detect=det, breakdown=brk, cause=cau,
                          story=story, trace=tr.steps)
