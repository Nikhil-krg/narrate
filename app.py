"""Narrate - a KPI storytelling engine for a food-delivery business.

Run with:   streamlit run app.py

Pick a metric and city; Narrate detects whether the change is real, locates it,
finds the operational root cause, and writes an AI narrative with every number
verified against the data.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from narrate.env import load_dotenv
load_dotenv()  # pick up GEMINI_API_KEY etc. from a local .env, if present

from narrate import pipeline
from narrate import db
from narrate import charts
from narrate.config import (
    METRICS, METRIC_LABELS, MONEY_METRICS, FACT_TABLE, DATE_COLUMN,
    ENTITY_COLUMN, ENTITY_LABEL,
)

st.set_page_config(
    page_title="Narrate - KPI Intelligence",
    page_icon="🍽",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Design system
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

      html, body, [class*="css"] { font-family: 'Inter', system-ui, sans-serif; }

      [data-testid="stAppViewContainer"], [data-testid="stMain"],
      .main, .stApp { background:#ffffff !important; color:#1f2937 !important; }
      [data-testid="stHeader"] { background:rgba(255,255,255,0.6) !important; }
      .block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1220px; }

      .hero {
        background: linear-gradient(125deg, #e23744 0%, #d61f69 48%, #7c3aed 100%);
        padding: 2rem 2.2rem; border-radius: 20px; color:#fff; margin-bottom: 1.4rem;
        box-shadow: 0 10px 30px rgba(226,55,68,.25);
      }
      .hero h1 { color:#fff; margin:0; font-size:2.3rem; font-weight:800; letter-spacing:-1px; }
      .hero .tag { color:#ffe4ea; margin:.5rem 0 0; font-size:1.05rem; max-width:760px; line-height:1.5; }
      .hero .chips { margin-top:1rem; }
      .hero .chip {
        display:inline-block; background:rgba(255,255,255,.16); backdrop-filter:blur(4px);
        color:#fff; padding:.28rem .7rem; border-radius:999px; font-size:.8rem;
        font-weight:600; margin-right:.5rem; border:1px solid rgba(255,255,255,.25);
      }

      .sec { font-size:1.05rem; font-weight:700; color:#111827; margin:1.4rem 0 .5rem;
             display:flex; align-items:center; gap:.5rem; }
      .sec .bar { width:4px; height:18px; border-radius:2px; background:#e23744; display:inline-block; }

      .pill { display:inline-block; padding:.22rem .7rem; border-radius:999px;
              font-size:.78rem; font-weight:600; margin-right:.45rem; margin-bottom:.3rem;
              border:1px solid transparent; }
      .pill-green { background:#dcfce7; color:#166534 !important; border-color:#bbf7d0; }
      .pill-amber { background:#fef3c7; color:#92400e !important; border-color:#fde68a; }
      .pill-red   { background:#fee2e2; color:#991b1b !important; border-color:#fecaca; }
      .pill-gray  { background:#eef2f7; color:#374151 !important; border-color:#e2e8f0; }
      .pill-blue  { background:#dbeafe; color:#1e40af !important; border-color:#bfdbfe; }

      .story-card {
        background:#fff; border:1px solid #eceef3; border-left:5px solid #e23744;
        border-radius:14px; padding:1.15rem 1.35rem; margin:.4rem 0 1rem;
        box-shadow:0 2px 10px rgba(17,24,39,.05); font-size:1.02rem; line-height:1.65; color:#1f2937;
      }
      .rec-card {
        background:linear-gradient(180deg,#fff7f8,#fff1f2); border:1px solid #fecdd3;
        border-radius:14px; padding:1.1rem 1.3rem; color:#7f1d1d; line-height:1.6; font-weight:500;
      }
      .rec-card, .rec-card * { color:#7f1d1d; }

      /* ---- backend trace timeline ---- */
      .tl { position:relative; margin:.2rem 0 .5rem .4rem; padding-left:1.4rem;
            border-left:2px solid #f1d3d6; }
      .tl-item { position:relative; padding:.35rem 0 .75rem; }
      .tl-item::before {
        content:''; position:absolute; left:-1.63rem; top:.5rem; width:11px; height:11px;
        border-radius:50%; background:#e23744; border:2px solid #fff; box-shadow:0 0 0 2px #f1d3d6;
      }
      .tl-item.done::before { background:#16a34a; box-shadow:0 0 0 2px #bbf7d0; }
      .tl-head { font-weight:700; color:#111827; font-size:.95rem; }
      .tl-stage { display:inline-block; font-size:.68rem; font-weight:700; letter-spacing:.04em;
                  text-transform:uppercase; color:#be123c; background:#fff1f2; border:1px solid #fecdd3;
                  border-radius:6px; padding:.05rem .4rem; margin-right:.5rem; }
      .tl-time { float:right; font-size:.72rem; color:#94a3b8; font-variant-numeric:tabular-nums; }
      .tl-detail { color:#475569; font-size:.9rem; margin-top:.15rem; line-height:1.5; }

      .step-num { display:inline-flex; align-items:center; justify-content:center;
        width:24px; height:24px; border-radius:50%; background:#e23744; color:#fff;
        font-weight:700; font-size:.8rem; margin-right:.5rem; }

      section[data-testid="stSidebar"] { background:#0f1117; }
      section[data-testid="stSidebar"] * { color:#e5e7eb !important; }
      section[data-testid="stSidebar"] .stButton>button {
        background:#e23744; color:#fff !important; border:none; font-weight:700; }
      section[data-testid="stSidebar"] div[data-baseweb="select"] > div,
      section[data-testid="stSidebar"] input {
        background:#1b2130 !important; color:#f1f5f9 !important; }

      div[data-testid="stMetric"] { background:#fff; border:1px solid #eceef3;
        border-radius:12px; padding:.7rem .9rem; box-shadow:0 1px 4px rgba(17,24,39,.04); }
      div[data-testid="stMetricValue"] { font-weight:700; color:#111827; }
      div[data-testid="stMetricLabel"] p { color:#64748b !important; font-weight:600; }

      div[data-testid="stAlert"] { background:#f1f5f9 !important; border-radius:10px; }
      div[data-testid="stAlert"] * { color:#1f2937 !important; }
      [data-testid="stMain"] .stMarkdown, [data-testid="stMain"] p,
      [data-testid="stMain"] li, [data-testid="stMain"] span { color:#1f2937; }
      [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * { color:#64748b !important; }
      details summary, details summary * { color:#111827 !important; font-weight:600; }
      .hero, .hero * { color:#fff; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def money(x: float) -> str:
    ax = abs(x)
    sign = "-" if x < 0 else ""
    if ax >= 1_00_00_000:
        return f"{sign}Rs {ax/1_00_00_000:.2f}Cr"
    if ax >= 1_00_000:
        return f"{sign}Rs {ax/1_00_000:.1f}L"
    if ax >= 1_000:
        return f"{sign}Rs {ax/1_000:.0f}K"
    return f"{sign}Rs {ax:,.0f}"


def fmt(metric: str, x: float) -> str:
    return money(x) if metric in MONEY_METRICS else f"{x:,.0f}"


def sec(title: str):
    st.markdown(f'<div class="sec"><span class="bar"></span>{title}</div>', unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def get_entities() -> list[str]:
    try:
        con = db.connect()
        rows = con.execute(f"SELECT DISTINCT {ENTITY_COLUMN} FROM {FACT_TABLE} ORDER BY 1").fetchall()
        con.close()
        return [r[0] for r in rows]
    except Exception:
        return []


@st.cache_data(show_spinner=False)
def get_trend(metric: str, entity: str) -> pd.DataFrame:
    con = db.connect()
    df = con.execute(
        f'SELECT strftime({DATE_COLUMN}, \'%Y-%m\') AS period, SUM({metric}) AS "value" '
        f"FROM {FACT_TABLE} WHERE {ENTITY_COLUMN} = ? GROUP BY 1 ORDER BY 1",
        [entity],
    ).df()
    con.close()
    return df


def conf_pill(conf: str) -> str:
    cls = {"HIGH": "pill-green", "MEDIUM-HIGH": "pill-green", "MEDIUM": "pill-amber",
           "LOW-MEDIUM": "pill-amber", "LOW": "pill-red"}.get(conf, "pill-gray")
    return f'<span class="pill {cls}">◆ {conf} confidence</span>'


def render_trace(trace):
    """Render the chronological backend trace as a timeline."""
    rows = []
    for s in trace:
        rows.append(
            f'<div class="tl-item done">'
            f'<span class="tl-time">{s.elapsed_ms:.0f} ms</span>'
            f'<div class="tl-head"><span class="tl-stage">{s.stage}</span>{s.action}</div>'
            f'<div class="tl-detail">{s.detail}</div>'
            f'</div>'
        )
    st.markdown(f'<div class="tl">{"".join(rows)}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
st.markdown(
    """
    <div class="hero">
      <h1>Narrate</h1>
      <div class="tag">KPI intelligence for a food-delivery business. It explains
      <b>why</b> a metric moved and <b>what to do</b> next &mdash; tracing the cause
      through operations, support and events, then writing it up with every number
      verified against the data.</div>
      <div class="chips">
        <span class="chip">Detect</span>
        <span class="chip">Locate</span>
        <span class="chip">Diagnose</span>
        <span class="chip">Explain</span>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Sidebar controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### Analyze a metric")
    metric = st.selectbox("Metric", METRICS, index=0, format_func=lambda m: METRIC_LABELS.get(m, m))
    entities = get_entities()
    entity = st.selectbox(ENTITY_LABEL.title(), entities, index=0)
    period = st.text_input("Period (YYYY-MM)", value="2026-07")
    run = st.button("Analyze", type="primary", use_container_width=True)

    st.markdown("---")
    st.markdown("#### Watched")
    st.markdown(
        "<div style='font-size:.85rem;line-height:1.7'>"
        "GMV &amp; Orders across all cities<br>"
        "Cuisine · Channel · Payment breakdowns<br>"
        "Delivery time · Rider supply · Weather<br>"
        "Support tickets &amp; the event log"
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown("---")
    st.caption(
        "Every figure is computed from the data and verified. The AI writes the "
        "narrative but cannot invent a number."
    )

# ---------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------
if not run:
    st.markdown(
        "<div class='story-card' style='border-left-color:#7c3aed'>"
        "Select a metric, city and period, then press <b>Analyze</b>. Narrate will "
        "check whether the movement is significant, trace it to its root cause across "
        "operations, support tickets and events, and explain what to do &mdash; showing "
        "every step it took to get there."
        "</div>",
        unsafe_allow_html=True,
    )
    st.stop()

with st.spinner("Analyzing..."):
    try:
        result = pipeline.analyze(metric=metric, entity=entity, period=period)
    except FileNotFoundError as e:
        st.error(str(e)); st.stop()
    except ValueError as e:
        st.warning(str(e)); st.stop()

det = result.detect
mlabel = METRIC_LABELS.get(metric, metric)

# ---------------------------------------------------------------------------
# KPI tiles
# ---------------------------------------------------------------------------
c1, c2, c3, c4 = st.columns(4)
c1.metric(f"{mlabel} · {period}", fmt(metric, det.actual),
          delta=f"{det.delta_pct:+.1f}% vs expected",
          delta_color="inverse" if det.direction == "down" else "normal")
c2.metric("Expected", fmt(metric, det.expected))
c3.metric("Normal range", fmt(metric, det.low),
          delta=f"up to {fmt(metric, det.high)}", delta_color="off")
c4.metric("Verdict", "Real change" if det.is_real else "Normal noise")

# ---------------------------------------------------------------------------
# Trend
# ---------------------------------------------------------------------------
trend = get_trend(metric, entity)
if not trend.empty:
    st.plotly_chart(charts.trend_with_band(trend, det.low, det.high, period), use_container_width=True)
    st.caption(
        "The line is the actual monthly value; the shaded band is the normal range "
        "learned from recent months. The analyzed month is red when it breaks the band."
    )

if not result.is_real:
    st.success(
        f"**No action needed.** {mlabel} in {entity} for {period} is within its normal "
        f"range, so this is routine variation rather than a meaningful change."
    )
    sec("How this was determined")
    render_trace(result.trace)
    st.stop()

story = result.story

# ---------------------------------------------------------------------------
# The story + confidence gauge
# ---------------------------------------------------------------------------
sec("The story")
st.markdown(f"#### {story.headline}")

pills = conf_pill(story.confidence)
pills += f'<span class="pill pill-gray">explains ~{story.coverage_pct:.0f}% of the change</span>'
pills += ('<span class="pill pill-green">✓ numbers verified</span>' if story.verified
          else '<span class="pill pill-red">✗ unverified</span>')
pills += '<span class="pill pill-blue">✨ AI narration</span>'
st.markdown(pills, unsafe_allow_html=True)

story_col, gauge_col = st.columns([2, 1])
with story_col:
    st.markdown(f'<div class="story-card">{story.narrative}</div>', unsafe_allow_html=True)
    st.markdown('<div class="sec"><span class="bar"></span>Recommended next step</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="rec-card">{story.recommendation}</div>', unsafe_allow_html=True)
with gauge_col:
    st.plotly_chart(charts.confidence_gauge(story.confidence, story.coverage_pct), use_container_width=True)

# ---------------------------------------------------------------------------
# Chronological backend trace
# ---------------------------------------------------------------------------
sec("How Narrate reached this — step by step")
st.caption("Every operation the engine ran, in order, to arrive at the conclusion above.")
render_trace(result.trace)

# ---------------------------------------------------------------------------
# Operational drivers
# ---------------------------------------------------------------------------
if result.cause and result.cause.driver_shifts:
    sec("Operational drivers — the root cause")
    st.plotly_chart(charts.driver_shifts(result.cause.driver_shifts), use_container_width=True)
    st.caption(
        "How much each operational signal moved from its normal level this month. "
        "Red bars moved in the bad direction and are candidate root causes."
    )

# ---------------------------------------------------------------------------
# Where it's from | ticket evidence
# ---------------------------------------------------------------------------
left, right = st.columns(2)
with left:
    sec("Where the change is coming from")
    if result.breakdown and result.breakdown.top_slices:
        st.plotly_chart(
            charts.contribution_waterfall(
                result.breakdown.top_slices,
                result.breakdown.total_previous,
                result.breakdown.total_current,
            ),
            use_container_width=True,
        )
        cvv = result.breakdown.count_vs_value
        if metric in MONEY_METRICS:
            st.caption(
                f"Volume effect {money(cvv.get('count_effect_abs',0))} vs value-per-order "
                f"effect {money(cvv.get('value_effect_abs',0))} "
                f"(AOV {money(cvv.get('aov_prev',0))} → {money(cvv.get('aov_now',0))})."
            )
    else:
        st.write("No dominant slice found.")

with right:
    sec("Evidence from support tickets")
    if result.cause and result.cause.tag_spikes:
        st.plotly_chart(charts.ticket_spikes(result.cause.tag_spikes), use_container_width=True)
        for ev in result.cause.events:
            st.markdown(f"📌 **Event:** *{ev.description}* — {ev.event_date}")
        if result.cause.related_tickets:
            st.info(f"💬 Example ticket: \u201c{result.cause.related_tickets[0]}\u201d")
    else:
        st.write("No text evidence available.")

# ---------------------------------------------------------------------------
# Verified fact packet
# ---------------------------------------------------------------------------
sec("Audit trail")
with st.expander("Show the verified fact packet (the only input the AI could use)"):
    st.json(story.fact_packet)
