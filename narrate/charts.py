"""Plotly chart builders for the Narrate web app.

Kept separate from app.py so the visuals are easy to tweak and reuse.
Every chart is built from values already computed by the pipeline - the
charts never do their own analysis.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

# A consistent palette across all charts (matches the app's Zomato-red theme).
RED_BRAND = "#e23744"          # primary brand
BAND = "rgba(124,58,237,0.10)" # soft normal-range fill
PURPLE = "#7c3aed"
PINK = "#db2777"
GREEN = "#16a34a"
AMBER = "#d97706"
RED = "#dc2626"
GREY = "#94a3b8"
INK = "#1f2937"

_LAYOUT = dict(
    template="plotly_white",
    font=dict(family="Inter, system-ui, sans-serif", size=13, color=INK),
    hoverlabel=dict(font_size=12, font_family="Inter"),
    title=dict(font=dict(size=15, color=INK), x=0.01, xanchor="left",
               y=0.97, yanchor="top"),
    plot_bgcolor="rgba(0,0,0,0)",
    paper_bgcolor="rgba(0,0,0,0)",
    xaxis=dict(showgrid=False, zeroline=False),
    yaxis=dict(gridcolor="#eef2f7", zeroline=False),
)

# Legend placed BELOW the plot so it never collides with the title.
_LEGEND_BOTTOM = dict(orientation="h", yanchor="top", y=-0.18, x=0,
                      bgcolor="rgba(0,0,0,0)")


def trend_with_band(
    trend: pd.DataFrame,      # columns: period, value
    low: float,
    high: float,
    highlight_period: str,
) -> go.Figure:
    """Monthly line with the 'normal range' shaded, and the analyzed month
    flagged red if it falls outside the band."""
    periods = trend["period"].tolist()
    values = trend["value"].tolist()

    fig = go.Figure()

    # Shaded normal band as a full-width horizontal rectangle spanning the whole
    # x-axis (edge to edge), so July clearly sits below it.
    fig.add_hrect(
        y0=low, y1=high, fillcolor=BAND, line_width=0, layer="below",
    )
    # Dashed edges of the band, for a crisp boundary.
    fig.add_hline(y=high, line=dict(color="#c4b5fd", width=1, dash="dot"))
    fig.add_hline(y=low, line=dict(color="#c4b5fd", width=1, dash="dot"))
    # Invisible trace so the band shows up in the legend.
    fig.add_trace(go.Scatter(
        x=[periods[0]], y=[high], mode="lines", line=dict(color=BAND, width=10),
        name="Normal range", hoverinfo="skip",
    ))

    # The actual metric line.
    fig.add_trace(go.Scatter(
        x=periods, y=values, mode="lines+markers",
        line=dict(color=RED_BRAND, width=3, shape="spline"),
        marker=dict(size=6, color=RED_BRAND),
        name="Actual",
        hovertemplate="%{x}<br>%{y:,.0f}<extra></extra>",
    ))

    # Highlight the analyzed month.
    if highlight_period in periods:
        i = periods.index(highlight_period)
        outside = values[i] < low or values[i] > high
        fig.add_trace(go.Scatter(
            x=[highlight_period], y=[values[i]], mode="markers",
            marker=dict(size=16, color=RED if outside else GREEN,
                        line=dict(color="#fff", width=2)),
            name=("Flagged: outside range" if outside else "In range"),
            hovertemplate=f"{highlight_period}<br>%{{y:,.0f}}<extra></extra>",
        ))

    fig.update_layout(
        **_LAYOUT, height=340, margin=dict(l=12, r=16, t=56, b=64),
        legend=_LEGEND_BOTTOM,
    )
    fig.update_layout(title_text="Metric trend vs. normal range")
    fig.update_yaxes(title_text=None)
    fig.update_xaxes(title_text=None)
    return fig


def contribution_waterfall(top_slices, total_prev: float, total_cur: float) -> go.Figure:
    """Waterfall from last period to this period, one bar per top slice."""
    labels = ["Previous"]
    values = [total_prev]
    measures = ["absolute"]

    for s in top_slices:
        labels.append(f"{s.slice}")
        values.append(s.delta_abs)
        measures.append("relative")

    # Reconciling remainder so the bars land exactly on the current total.
    explained = sum(s.delta_abs for s in top_slices)
    remainder = (total_cur - total_prev) - explained
    if abs(remainder) > 1:
        labels.append("Other")
        values.append(remainder)
        measures.append("relative")

    labels.append("Current")
    values.append(total_cur)
    measures.append("total")

    fig = go.Figure(go.Waterfall(
        orientation="v", measure=measures, x=labels, y=values,
        connector=dict(line=dict(color=GREY)),
        decreasing=dict(marker=dict(color=PINK)),
        increasing=dict(marker=dict(color=GREEN)),
        totals=dict(marker=dict(color=PURPLE)),
        hovertemplate="%{x}<br>%{y:,.0f}<extra></extra>",
    ))
    fig.update_layout(
        **_LAYOUT, height=340, margin=dict(l=12, r=16, t=56, b=70),
        showlegend=False,
    )
    fig.update_layout(title_text="How each slice moved the total (prev → current)")
    fig.update_xaxes(title_text=None, tickangle=-25)
    fig.update_yaxes(title_text=None)
    return fig


def ticket_spikes(tag_spikes) -> go.Figure:
    """Grouped bar: this month vs baseline for the top ticket categories."""
    tags = [s.tag.replace("_", " ") for s in tag_spikes[:5]]
    now = [s.current_count for s in tag_spikes[:5]]
    base = [round(s.baseline_avg) for s in tag_spikes[:5]]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=tags, y=base, name="Baseline (avg/month)", marker_color=GREY,
        hovertemplate="%{x}<br>baseline %{y}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=tags, y=now, name="This month", marker_color=PINK,
        hovertemplate="%{x}<br>this month %{y}<extra></extra>",
    ))
    fig.update_layout(
        **_LAYOUT, height=340, margin=dict(l=12, r=16, t=56, b=70),
        barmode="group", legend=_LEGEND_BOTTOM,
    )
    fig.update_layout(title_text="Ticket categories: this month vs baseline")
    fig.update_xaxes(title_text=None, tickangle=-20)
    fig.update_yaxes(title_text=None)
    return fig


def driver_shifts(shifts) -> go.Figure:
    """Horizontal bar of how much each operational driver moved this month
    (percent change), red when it moved in the bad direction.

    We plot percent change (not raw z-score) because z-scores across different
    signals have wildly different scales and don't compare cleanly. The
    before -> after values sit as clean labels to the right of each bar.
    """
    shifts = shifts[:4]
    labels = [s.label for s in shifts]
    # Plot the MAGNITUDE so every bar goes right from zero in a consistent
    # direction; the sign (rose/fell) lives in the colour and the label. This
    # keeps every value label to the right of its bar, clear of the y-axis text.
    mag = [abs(s.change_pct) for s in shifts]
    colors = [RED if s.is_worse else GREEN for s in shifts]
    text = [f"  {s.baseline:.0f}{s.unit} → {s.current:.0f}{s.unit}  ({s.change_pct:+.0f}%)"
            for s in shifts]

    fig = go.Figure(go.Bar(
        x=mag, y=labels, orientation="h", marker_color=colors,
        text=text, textposition="outside", cliponaxis=False,
        textfont=dict(size=12, color=INK),
        hovertemplate="%{y}<br>%{text}<extra></extra>",
    ))

    hi = max(mag) if mag else 1
    fig.update_layout(
        **_LAYOUT, height=300, margin=dict(l=160, r=200, t=56, b=48),
        showlegend=False, bargap=0.45,
    )
    fig.update_layout(title_text="Operational drivers: how much they moved this month")
    # Extra right headroom so the longest label ("... (+1090%)") never clips.
    fig.update_xaxes(title_text="magnitude of change vs normal (%)",
                     range=[0, hi * 1.45])
    fig.update_yaxes(title_text=None, automargin=True)
    return fig


def confidence_gauge(confidence: str, coverage_pct: float) -> go.Figure:
    """A gauge showing how much of the change we can explain, coloured by
    confidence tier."""
    color = {
        "HIGH": GREEN, "MEDIUM-HIGH": GREEN, "MEDIUM": AMBER,
        "LOW-MEDIUM": AMBER, "LOW": RED,
    }.get(confidence, GREY)

    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=min(coverage_pct, 100),
        number=dict(suffix="%", font=dict(size=30, color=INK)),
        title=dict(text=f"Change explained<br><span style='font-size:12px;color:#64748b'>"
                        f"{confidence} confidence</span>", font=dict(size=15, color=INK)),
        gauge=dict(
            axis=dict(range=[0, 100], tickwidth=1, tickcolor="#cbd5e1"),
            bar=dict(color=color, thickness=0.7),
            bgcolor="rgba(0,0,0,0)", borderwidth=0,
            steps=[
                dict(range=[0, 40], color="#f3f4f6"),
                dict(range=[40, 75], color="#ede9fe"),
                dict(range=[75, 100], color="#ddd6fe"),
            ],
        ),
    ))
    fig.update_layout(
        font=dict(family="Inter, system-ui, sans-serif", color=INK),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        height=290, margin=dict(l=40, r=40, t=70, b=24),
    )
    return fig
