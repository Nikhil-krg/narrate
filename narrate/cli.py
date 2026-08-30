"""Command-line entry point for Narrate.

Usage:
    python -m narrate.cli analyze --metric gmv --city Bangalore --period 2026-07
    python -m narrate.cli analyze ... --explain      # show the stage-by-stage trace
    python -m narrate.cli analyze ... --json         # print raw JSON instead of a story
"""

from __future__ import annotations

import argparse
import json

from .env import load_dotenv
load_dotenv()  # pick up keys from a local .env, if present

from . import pipeline
from .config import METRICS, ENTITY_LABEL


def _print_story(result: pipeline.PipelineResult):
    det = result.detect

    if not result.is_real:
        print("\n=== No Story ===\n")
        print(
            f"{det.metric.replace('_',' ').title()} in {det.entity} for {det.period} "
            f"came in at {det.actual:,.0f}, which is within the normal range "
            f"({det.low:,.0f} to {det.high:,.0f})."
        )
        print("This looks like normal variation, not a meaningful change. Staying quiet.\n")
        return

    story = result.story
    print("\n=== KPI Story ===\n")
    print(f"Headline: {story.headline}\n")
    print("What happened:")
    print(f"  {story.narrative}\n")
    print("Recommended next step:")
    print(f"  {story.recommendation}\n")
    print(
        f"Confidence: {story.confidence}  |  "
        f"Explains ~{story.coverage_pct:.0f}% of the change  |  "
        f"Narration: {story.source}  |  Numbers verified: {story.verified}"
    )
    if story.llm_note:
        print(f"  (AI note: {story.llm_note})")
    print()


def _print_trace(result: pipeline.PipelineResult):
    print("\n--- TRACE: stage by stage ---\n")

    det = result.detect
    print("[1] DETECT - is the change real?")
    print(f"    actual={det.actual:,.0f}  expected={det.expected:,.0f}  "
          f"normal range=({det.low:,.0f} .. {det.high:,.0f})")
    print(f"    delta={det.delta_pct:+.1f}%  ->  real={det.is_real} ({det.direction})\n")

    if not result.is_real:
        print("    Change is within normal noise. Pipeline stops here.\n")
        return

    brk = result.breakdown
    print("[2] BREAK DOWN - where is it coming from?")
    cvv = brk.count_vs_value
    print(f"    volume effect={cvv.get('count_effect_abs',0):,.0f}   "
          f"value-per-order effect={cvv.get('value_effect_abs',0):,.0f}")
    print("    top contributing slices:")
    for s in brk.top_slices:
        print(f"      - {s.dimension}={s.slice}: {s.delta_abs:+,.0f} "
              f"({s.share_of_total_pct:+.0f}% of total change)")
    print()

    cau = result.cause
    print("[3] FIND CAUSE - why did it happen?")
    if cau.driver_shifts:
        print("    operational driver metrics (worst first):")
        for ds in cau.driver_shifts:
            flag = "  <-- abnormal" if (ds.is_worse and abs(ds.z_score) >= 1.5) else ""
            print(f"      - {ds.label}: {ds.baseline:.0f}{ds.unit} -> {ds.current:.0f}{ds.unit} "
                  f"({ds.change_pct:+.0f}%, z={ds.z_score:+.1f}){flag}")
    print(f"    tickets this month: {cau.total_tickets_current}")
    print("    biggest ticket spikes:")
    for sp in cau.tag_spikes[:3]:
        base = "new" if sp.is_new else f"{sp.baseline_avg:.0f} baseline"
        print(f"      - {sp.tag}: {sp.current_count} now vs {base} ({sp.change_pct:+.0f}%)")
    if cau.events:
        print("    events in the window:")
        for ev in cau.events:
            print(f"      - {ev.event_date} ({ev.entity}): {ev.description}")
    if cau.related_tickets:
        print(f"    example related ticket: \"{cau.related_tickets[0]}\"")
    print()

    story = result.story
    print("[4] EXPLAIN - narration + number check")
    print(f"    source={story.source}   verified={story.verified}   "
          f"confidence={story.confidence}")
    print()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="narrate", description="KPI storytelling engine (prototype)")
    sub = parser.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="Analyze a metric change and produce a story")
    a.add_argument("--metric", default=METRICS[0], help=f"metric column, one of {METRICS}")
    a.add_argument("--city", "--entity", dest="entity", default="Bangalore",
                   help=f"{ENTITY_LABEL} to analyze")
    a.add_argument("--period", default="2026-07", help="period as YYYY-MM")
    a.add_argument("--db", default=None, help="path to the DuckDB file (optional)")
    a.add_argument("--explain", action="store_true", help="show the stage-by-stage trace")
    a.add_argument("--json", action="store_true", help="print raw JSON instead of a story")
    a.add_argument("--use-llm", action="store_true",
                   help="use an LLM to write the story (needs OPENAI_API_KEY); "
                        "falls back to the template if unavailable or unverified")

    args = parser.parse_args(argv)

    if args.command == "analyze":
        result = pipeline.analyze(
            metric=args.metric, entity=args.entity, period=args.period,
            db_path=args.db, use_llm=args.use_llm,
        )
        if args.json:
            print(json.dumps(result.to_dict(), indent=2, default=str))
            return
        if args.explain:
            _print_trace(result)
        _print_story(result)


if __name__ == "__main__":
    main()
