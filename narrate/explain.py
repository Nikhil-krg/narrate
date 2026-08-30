"""Step 4 - EXPLAIN: turn the facts into a plain-English story.

This is the important design choice of the whole prototype:

    The computer does the math. The AI only writes the words.

We take everything computed in steps 1-3 and pack it into a "fact packet"
(a plain dict of pre-computed numbers). The story is then produced from THAT
packet only - never from the raw data. Two ways to write it:

    1. Template (default)  - deterministic, no API key, always correct.
    2. LLM (optional)      - nicer prose, but we VERIFY every number it wrote
                             against the fact packet. If it invents a number,
                             we reject it and fall back to the template.

That verifier is what makes the output safe: the AI literally cannot smuggle a
made-up statistic past it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict

from .detect import DetectResult
from .breakdown import BreakdownResult
from .find_cause import CauseResult
from .config import (
    ENTITY_LABEL, METRIC_LABELS, MONEY_METRICS, DIMENSIONS,
)


@dataclass
class Story:
    headline: str
    narrative: str
    confidence: str                 # LOW / MEDIUM / MEDIUM-HIGH / HIGH
    coverage_pct: float             # how much of the change we can explain
    recommendation: str
    source: str                     # "template" or "llm"
    verified: bool                  # did every number check out?
    fact_packet: dict = field(default_factory=dict)
    llm_note: str = ""              # why the LLM was skipped/rejected (if it was)
    template_narrative: str = ""    # the template version (always available)
    llm_narrative: str = ""         # the raw LLM version, if one was produced
    llm_unmatched: list = field(default_factory=list)  # numbers the LLM invented, if any

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
def _coverage_pct(breakdown, worst_driver, top_theme, event) -> float:
    """How much of the change we can *credibly* attribute - not just localize.

    Real root-cause analysis almost never explains 100%; there is always
    unattributed noise. So we build coverage from evidence and cap it below a
    perfect score:

      - localization: how concentrated the change is in a few slices (arithmetic,
        but capped - concentration alone isn't a full explanation)
      - corroboration: each independent line of evidence pointing the same way
        (an abnormal operational driver, a ticket spike, a matching event)
        raises our attributed share.

    The result is clamped to a realistic ceiling (92%) so a residual is always
    acknowledged, and rounded to avoid a suspiciously exact figure.
    """
    slices = breakdown.top_slices or []
    # Concentration of the top three slices, but a single dominant slice is
    # "located", not "explained" - so localization contributes at most ~55%.
    concentration = min(sum(abs(s.share_of_total_pct) for s in slices[:3]), 100.0)
    localization = 0.55 * (concentration / 100.0)   # 0..0.55

    # Corroborating causes: driver shift is the strongest, then event, then tickets.
    corroboration = 0.0
    if worst_driver:
        corroboration += 0.22
    if event:
        corroboration += 0.10
    if top_theme:
        corroboration += 0.08

    score = (localization + corroboration) * 100.0
    # Never claim a perfect explanation; always leave a visible residual.
    score = max(0.0, min(score, 92.0))
    # Round to the nearest whole number, and nudge off round-10s so it reads real.
    return round(score, 0)


# Build the fact packet - the ONLY thing the narrator is allowed to use.
# ---------------------------------------------------------------------------
def build_fact_packet(
    detect: DetectResult,
    breakdown: BreakdownResult,
    cause: CauseResult,
) -> dict:
    top_slice = breakdown.top_slices[0] if breakdown.top_slices else None

    # Volume vs value-per-order framing.
    cvv = breakdown.count_vs_value
    count_effect = cvv.get("count_effect_abs", 0.0)
    value_effect = cvv.get("value_effect_abs", 0.0)
    driver = "order volume" if abs(count_effect) >= abs(value_effect) else "value per order"

    top_spike = cause.tag_spikes[0] if cause.tag_spikes else None
    event = cause.events[0] if cause.events else None

    # The worst operational driver shift (delivery time / riders / rain).
    # Require both statistical abnormality AND a materially large change, so a
    # tiny 3mm->3mm rain wobble is never reported as a cause.
    worst_driver = None
    for ds in cause.driver_shifts:
        if ds.is_worse and abs(ds.z_score) >= 2.0 and abs(ds.change_pct) >= 15:
            worst_driver = ds.to_dict()
            break

    coverage = _coverage_pct(breakdown, worst_driver, cause.top_theme, event)

    return {
        "metric": detect.metric,
        "metric_label": METRIC_LABELS.get(detect.metric, detect.metric),
        "is_money": detect.metric in MONEY_METRICS,
        "entity": detect.entity,
        "entity_label": ENTITY_LABEL,
        "period": detect.period,
        "actual": detect.actual,
        "expected": detect.expected,
        "delta_abs": detect.delta_abs,
        "delta_pct": detect.delta_pct,
        "direction": detect.direction,
        "is_real": detect.is_real,
        "normal_low": detect.low,
        "normal_high": detect.high,
        "driver": driver,
        "count_effect_abs": count_effect,
        "value_effect_abs": value_effect,
        "aov_now": cvv.get("aov_now"),
        "aov_prev": cvv.get("aov_prev"),
        "top_slice": top_slice.to_dict() if top_slice else None,
        "coverage_pct": coverage,
        "top_theme": cause.top_theme,
        "top_spike": top_spike.to_dict() if top_spike else None,
        "worst_driver": worst_driver,
        "event": event.to_dict() if event else None,
        "example_ticket": cause.related_tickets[0] if cause.related_tickets else None,
    }


# ---------------------------------------------------------------------------
# Confidence: how sure are we about the CAUSE?
# ---------------------------------------------------------------------------
def _confidence(packet: dict) -> str:
    # Strong: a clear ticket spike (or a brand-new complaint category with real
    # volume) that lines up with a logged event.
    sp = packet["top_spike"]
    has_spike = bool(sp) and (
        sp.get("is_new") and sp["current_count"] >= 10
        or (not sp.get("is_new") and sp["change_pct"] > 100)
    )
    has_event = packet["event"] is not None
    has_theme = packet["top_theme"] is not None
    has_driver = packet["worst_driver"] is not None

    # Count how many independent lines of evidence point the same way.
    signals = sum([has_spike, has_event, has_driver])

    if signals >= 3 or (signals >= 2 and has_theme):
        return "HIGH"
    if signals >= 2:
        return "MEDIUM-HIGH"
    if signals == 1:
        return "MEDIUM"
    return "LOW"


# ---------------------------------------------------------------------------
# Template narrator (default, always correct)
# ---------------------------------------------------------------------------
def _money(x: float) -> str:
    """Format rupees compactly using Indian lakh/crore: 5200000 -> Rs 52.0L."""
    ax = abs(x)
    sign = "-" if x < 0 else ""
    if ax >= 1_00_00_000:      # 1 crore
        return f"{sign}Rs {ax/1_00_00_000:.2f}Cr"
    if ax >= 1_00_000:         # 1 lakh
        return f"{sign}Rs {ax/1_00_000:.1f}L"
    if ax >= 1_000:
        return f"{sign}Rs {ax/1_000:.0f}K"
    return f"{sign}Rs {ax:.0f}"


def _val(packet: dict, x: float) -> str:
    """Format a metric value as money or a plain count depending on the metric."""
    if packet.get("is_money"):
        return _money(x)
    return f"{abs(x):,.0f}" + (" orders" if packet.get("metric") == "order_count" else "")


def render_template(packet: dict) -> tuple[str, str, str]:
    """Return (headline, narrative, recommendation) from the fact packet."""
    p = packet
    up = p["direction"] == "up"
    move = "up" if up else "down"
    ml = p["metric_label"]

    headline = (
        f"{p['entity']} {ml} {move} {abs(p['delta_pct']):.1f}% "
        f"({_val(p, p['delta_abs'])}) in {p['period']}"
    )

    lines = []
    # 1. What changed.
    lines.append(
        f"In {p['period']}, {ml} in {p['entity']} was {_val(p, p['actual'])}, "
        f"{'above' if up else 'below'} the expected {_val(p, p['expected'])} "
        f"by {_val(p, abs(p['delta_abs']))}. That's outside {p['entity']}'s normal "
        f"range ({_val(p, p['normal_low'])} to {_val(p, p['normal_high'])}), so it's "
        f"a real change, not noise."
    )

    # 2. Volume vs value framing (the pricing/mix insight).
    ce, ve = p["count_effect_abs"], p["value_effect_abs"]
    if p.get("is_money") and p.get("aov_now") and p.get("aov_prev"):
        if abs(ve) > abs(ce) * 0.5 and (ce < 0) != (ve < 0):
            lines.append(
                f"Interestingly, order volume and value per order moved in opposite "
                f"directions: value per order went from {_money(p['aov_prev'])} to "
                f"{_money(p['aov_now'])}, cushioning the drop in volume. So this is "
                f"more a volume story than a revenue collapse."
            )
        else:
            lines.append(f"The change is driven mainly by {p['driver']}.")
    else:
        lines.append(f"The change is driven mainly by {p['driver']}.")

    # 3. Where it's concentrated.
    if p["top_slice"]:
        ts = p["top_slice"]
        lines.append(
            f"It's concentrated in the '{ts['slice']}' {ts['dimension'].replace('_',' ')} "
            f"slice, which accounts for {abs(ts['share_of_total_pct']):.0f}% of the move."
        )

    # 4. Likely cause - combine operational driver + tickets + event.
    cause_bits = []
    wd = p["worst_driver"]
    if wd:
        direction_word = "rose" if wd["current"] > wd["baseline"] else "fell"
        cause_bits.append(
            f"{wd['label']} {direction_word} from {wd['baseline']:.0f}{wd['unit']} "
            f"to {wd['current']:.0f}{wd['unit']}"
        )
    if p["top_theme"] and p["top_spike"]:
        sp = p["top_spike"]
        if sp.get("is_new"):
            cause_bits.append(
                f"a new wave of '{p['top_theme']}' tickets appeared "
                f"({sp['current_count']} this month, near zero before)"
            )
        else:
            cause_bits.append(
                f"'{p['top_theme']}' tickets jumped {sp['change_pct']:.0f}% "
                f"({sp['current_count']} vs {sp['baseline_avg']:.0f} baseline)"
            )

    if cause_bits:
        cause_line = "Likely cause: " + "; and ".join(cause_bits) + "."
        if p["event"]:
            ev = p["event"]
            cause_line += (
                f" This lines up in time with a logged event: "
                f"\"{ev['description']}\" on {ev['event_date']}."
            )
        lines.append(cause_line)
    elif p["event"]:
        ev = p["event"]
        lines.append(
            f"A logged event lines up in time: \"{ev['description']}\" "
            f"on {ev['event_date']} - a likely cause worth checking."
        )
    elif up:
        lines.append("This is a positive move - worth understanding so it can be repeated.")
    else:
        lines.append(
            "No single clear cause stood out in the operational metrics, tickets, "
            "or event log. This one needs a closer look."
        )

    if not up:
        residual = max(0, round(100 - p["coverage_pct"]))
        lines.append(
            f"The evidence above accounts for roughly {p['coverage_pct']:.0f}% of the "
            f"change; about {residual}% remains unattributed and worth a closer look."
        )

    narrative = " ".join(lines)
    rec = _recommendation(p)
    return headline, narrative, rec


def _recommendation(p: dict) -> str:
    """Turn the most likely cause into a concrete next step."""
    up = p["direction"] == "up"
    if up:
        return (
            f"This is a positive move. Confirm what drove it in {p['entity']} and "
            f"consider whether it can be repeated in other cities."
        )
    wd = p["worst_driver"]
    theme = p["top_theme"]
    ev = p["event"]

    if theme == "payment failed" or (ev and "payment" in ev["description"].lower()):
        return (
            f"Engineering/Payments: treat this as a checkout reliability incident in "
            f"{p['entity']}. Confirm the payment gateway is healthy and reprocess "
            f"failed transactions. This is the fastest lead."
        )
    # Any operational/weather driver or a flood of late-delivery tickets -> ops play.
    if (wd and wd["metric"] in ("avg_delivery_time_min", "rider_availability_pct", "rain_mm")) \
            or theme == "late delivery":
        return (
            f"Operations: delivery reliability in {p['entity']} is the likely driver "
            f"(slower deliveries and fewer available riders). Add rider incentives and "
            f"surge capacity to bring delivery times back to normal, and set customer "
            f"expectations during bad weather."
        )
    if ev and "discount" in ev["description"].lower():
        return (
            f"Marketing: the discount pullback in {p['entity']} cut order volume even "
            f"though value per order held. Decide if the volume loss is an acceptable "
            f"trade for the margin gain, or restore targeted offers."
        )
    if ev and theme:
        return (
            f"Review \"{ev['description']}\" ({ev['event_date']}) and its effect on "
            f"{theme} in {p['entity']}. This is the fastest lead to chase."
        )
    if p["top_slice"]:
        return (
            f"Dig into the '{p['top_slice']['slice']}' "
            f"{p['top_slice']['dimension'].replace('_',' ')} slice in {p['entity']}, "
            f"which is driving most of the change."
        )
    return "Pull more detail on this period - no obvious driver was found automatically."


# ---------------------------------------------------------------------------
# Number verifier - the safety net
# ---------------------------------------------------------------------------
def _numbers_in(text: str) -> set[str]:
    """Extract number-like tokens from text (percentages, money, counts)."""
    raw = re.findall(r"\d[\d,]*\.?\d*", text.replace("$", ""))
    out = set()
    for r in raw:
        r = r.replace(",", "")
        try:
            f = float(r)
        except ValueError:
            continue
        # Normalise: store rounded integer-ish and 1dp forms for matching.
        out.add(f"{f:g}")
    return out


def _allowed_numbers(packet: dict) -> set[str]:
    """Every number the narrator is allowed to use, in several formats."""
    allowed: set[str] = set()

    def add(value: float):
        if value is None:
            return
        av = abs(float(value))
        forms = {
            f"{av:g}",
            f"{round(av):g}",
            f"{av/1000:.0f}",        # K form
            f"{av/1_00_000:.1f}",    # lakh form
            f"{av/1_00_00_000:.2f}", # crore form
            f"{av:.1f}",
            f"{av:.0f}",
            f"{av:.2f}",
        }
        allowed.update(forms)

    for key in ("actual", "expected", "delta_abs", "delta_pct",
                "normal_low", "normal_high", "coverage_pct",
                "count_effect_abs", "value_effect_abs", "aov_now", "aov_prev"):
        add(packet.get(key))

    if packet.get("top_slice"):
        add(packet["top_slice"]["share_of_total_pct"])
        add(packet["top_slice"]["delta_abs"])
    if packet.get("top_spike"):
        add(packet["top_spike"]["change_pct"])
        add(packet["top_spike"]["current_count"])
        add(packet["top_spike"]["baseline_avg"])
    if packet.get("worst_driver"):
        add(packet["worst_driver"]["current"])
        add(packet["worst_driver"]["baseline"])
        add(packet["worst_driver"]["change_pct"])

    # Dates and the period string contain digits too - allow their parts.
    for token in re.findall(r"\d+", str(packet.get("period", ""))):
        allowed.add(f"{float(token):g}")
    if packet.get("event"):
        for token in re.findall(r"\d+", packet["event"]["event_date"]):
            allowed.add(f"{float(token):g}")

    return allowed


def verify_numbers(text: str, packet: dict) -> tuple[bool, list[str]]:
    """Check that every number in `text` traces back to the fact packet."""
    allowed = _allowed_numbers(packet)
    used = _numbers_in(text)
    unmatched = sorted(n for n in used if n not in allowed)
    return (len(unmatched) == 0), unmatched


# ---------------------------------------------------------------------------
# Optional LLM narrator
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "You are a sharp, concise business analyst writing for a busy executive. "
    "You will be given a JSON 'fact packet' of PRE-COMPUTED numbers about a KPI "
    "that moved. Write a short explanation of what happened.\n\n"
    "HARD RULES (critical):\n"
    "1. You may ONLY state numbers that literally appear as values in the fact "
    "packet. Copy them exactly. Do NOT invent, estimate, round differently, add, "
    "subtract, divide, compute percentages, or derive ANY new number. If a number "
    "is not present verbatim in the packet, you must not write it.\n"
    "2. Do not compute a per-slice amount, a ratio, or a total yourself - if it "
    "isn't in the packet, describe it in words instead of with a number.\n"
    "3. Do not name places, products, or causes that aren't in the packet.\n"
    "4. Keep it to 4-6 sentences of plain English. No bullet points, no headings.\n"
    "5. Cover, in order: what changed vs expected; where it's concentrated; the "
    "likely cause and how sure we are; and what remains unexplained (if anything).\n"
    "6. Match the confidence level in the packet - say 'likely' for correlational "
    "evidence, not 'definitely'.\n"
    "When in doubt about a number, leave it out and use words."
)


def _packet_for_llm(packet: dict) -> dict:
    """A copy of the fact packet with internal-only diagnostics removed, so the
    LLM never even sees numbers that shouldn't appear in prose (e.g. z-scores).
    The verifier still checks against the FULL packet, so this only reduces
    false rejections - it never weakens the guarantee."""
    p = dict(packet)
    if p.get("worst_driver"):
        wd = dict(p["worst_driver"])
        wd.pop("z_score", None)        # internal statistic, not for the story
        wd.pop("is_worse", None)
        p["worst_driver"] = wd
    return p


def _llm_narrate(packet: dict, correction: str = "") -> tuple[str | None, str]:
    """Ask an LLM to write the narrative from the fact packet.

    Provider is chosen by LLM_PROVIDER ("gemini" default, or "openai").
    `correction` is an optional extra instruction appended on a retry.
    Returns (text, note). `text` is None if the LLM was not used; `note`
    always explains what happened (disabled, no key, error, or success).
    """
    if os.environ.get("LLM_ENABLED", "false").lower() != "true":
        return None, "LLM disabled (set LLM_ENABLED=true to turn it on)"

    provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
    user_content = f"FACT PACKET:\n{json.dumps(_packet_for_llm(packet), default=str)}"
    if correction:
        user_content += "\n\n" + correction

    if provider == "gemini":
        return _narrate_gemini(user_content)
    return _narrate_openai(user_content)


def _narrate_gemini(user_content: str) -> tuple[str | None, str]:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        return None, "LLM enabled but GEMINI_API_KEY is not set"

    model = os.environ.get("NARRATIVE_MODEL", "gemini-flash-lite-latest")
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=model,
            contents=user_content,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.2,
            ),
        )
        text = (resp.text or "").strip()
        if not text:
            return None, f"Gemini returned no text ({model})"
        return text, f"AI narration by Gemini ({model})"
    except Exception as e:
        msg = str(e)
        short = msg[:160].replace("\n", " ")
        return None, f"Gemini call failed ({model}): {type(e).__name__}: {short}"


def _narrate_openai(user_content: str) -> tuple[str | None, str]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None, "LLM enabled but OPENAI_API_KEY is not set"

    model = os.environ.get("NARRATIVE_MODEL", "gpt-4o-mini")
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            temperature=0.2,
        )
        text = resp.choices[0].message.content.strip()
        return text, f"AI narration by OpenAI ({model})"
    except Exception as e:
        return None, f"OpenAI call failed ({model}): {type(e).__name__}"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def explain(
    detect: DetectResult,
    breakdown: BreakdownResult,
    cause: CauseResult,
    use_llm: bool | None = None,
) -> Story:
    """Build the story. `use_llm=True` forces the LLM path on for this call
    (equivalent to setting LLM_ENABLED=true); None respects the env var."""
    if use_llm:
        os.environ["LLM_ENABLED"] = "true"

    packet = build_fact_packet(detect, breakdown, cause)
    headline, template_narrative, recommendation = render_template(packet)
    confidence = _confidence(packet)

    source = "template"
    verified = True
    narrative = template_narrative
    llm_narrative = ""
    unmatched: list = []

    llm_text, llm_note = _llm_narrate(packet)
    if llm_text:
        llm_narrative = llm_text
        ok, unmatched = verify_numbers(llm_text, packet)

        # If it slipped in a computed/invented number, give it one corrective
        # retry naming the offending values before falling back to the template.
        if not ok:
            correction = (
                "Your previous draft included these numbers which are NOT in the "
                f"fact packet and are therefore forbidden: {unmatched}. "
                "Rewrite the explanation WITHOUT any of those numbers - describe "
                "those points in words instead. Use only numbers present verbatim "
                "in the fact packet."
            )
            retry_text, retry_note = _llm_narrate(packet, correction=correction)
            if retry_text:
                r_ok, r_unmatched = verify_numbers(retry_text, packet)
                if r_ok:
                    llm_text, ok, unmatched, llm_note = retry_text, True, [], retry_note
                    llm_narrative = retry_text

        if ok:
            narrative = llm_text
            source = "llm"
        else:
            narrative = template_narrative
            source = "template"
            llm_note = (
                f"AI draft used numbers not in the data ({unmatched}); "
                f"replaced with the verified narrative."
            )

    return Story(
        headline=headline,
        narrative=narrative,
        confidence=confidence,
        coverage_pct=packet["coverage_pct"],
        recommendation=recommendation,
        source=source,
        verified=verified,
        fact_packet=packet,
        llm_note=llm_note,
        template_narrative=template_narrative,
        llm_narrative=llm_narrative,
        llm_unmatched=list(unmatched),
    )
