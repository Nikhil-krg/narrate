# Narrate — AI KPI Storytelling & Root-Cause Engine

> A dashboard tells you **what** happened. Narrate tells you **why** and **what to do** — tracing the root cause across operations, support tickets and events, and writing it up with **every number verified against the data**.

Demonstrated on a food-delivery business (GMV & orders across cities). The engine is generic — one config file adapts it to any domain.

```
"GMV in Bangalore fell 17% in July"
   ->  because the monsoon pushed delivery times up and riders down,
       triggering a wave of late-delivery complaints
   ->  Operations: add rider incentives and surge capacity.
   (every figure computed and verified; ~92% of the change attributed)
```

---

## Quickstart

Prerequisites: **Python 3.10+**. (Tested on 3.14. Windows/macOS/Linux.)

```bash
# 1. install
python -m pip install -r requirements.txt

# 2. build the sample warehouse (one-time; creates data/narrate.duckdb)
python data/generate_demo_data.py

# 3a. run in the terminal
python -m narrate.cli analyze --metric gmv --city Bangalore --period 2026-07 --explain

# 3b. or launch the web app
streamlit run app.py           # opens http://localhost:8501
```

That's it — no API key required. Narrate works fully offline with a deterministic
narrator. To turn on **AI narration**, see [AI narration](#ai-narration-optional).

> On Windows PowerShell the commands are identical.

---

## What you get

- **Detects** whether a metric move is real (vs. its own normal range) — stays silent on noise.
- **Locates** the change by cuisine / channel / payment, and splits volume vs. value-per-order.
- **Diagnoses** the root cause across operational drivers (delivery time, rider supply, weather), support-ticket spikes, and the event log — with timing checks.
- **Explains** it in plain English with a routed recommendation, and shows a **chronological trace** of every step it took.
- **Verifies** every number in the story against a computed fact packet — the AI cannot invent a figure.

Try these to see different root-cause shapes:

| Command | What it shows |
|---|---|
| `--metric gmv --city Bangalore` | Monsoon → slow deliveries → GMV drop (operational cause) |
| `--metric gmv --city Delhi` | Payment-gateway outage → sharp drop (event + tickets) |
| `--metric order_count --city Mumbai` | Discount pullback → fewer orders, value-per-order holds |
| `--metric gmv --city Hyderabad` | Nothing wrong → Narrate stays quiet |

---

## How it works

Four small, independently testable stages, run in order:

```
DETECT  ->  LOCATE  ->  DIAGNOSE  ->  EXPLAIN
 is it     where is    why (ops +    verified fact
 real?     it?         tickets +     packet -> AI
                       events)       story + action
```

1. **Detect** (`narrate/detect.py`) — compares the month against the metric's trailing normal range (mean ± 2 SD). Outside the band = real; inside = noise.
2. **Locate** (`narrate/breakdown.py`) — month-over-month contribution by each dimension; splits a money metric into order-volume vs. value-per-order effects.
3. **Diagnose** (`narrate/find_cause.py`) — flags abnormal operational drivers (z-score), finds ticket-category spikes (TF-IDF search), and matches logged events in the same window.
4. **Explain** (`narrate/explain.py`) — assembles a **fact packet** of pre-computed numbers, has the narrator write from *only that packet*, then a verifier checks every number. Anything fabricated is rejected.

**The core guarantee:** computation produces the facts; the narrator only phrases them; a verifier guards every number. See `architecture.png` for the high-level diagram.

---

## Project structure

```
.
├── app.py                       # Streamlit web app (story, charts, live trace)
├── requirements.txt
├── .env.example                 # copy to .env for AI narration keys
├── architecture.png             # generated diagram (make_architecture.py)
│
├── data/
│   ├── generate_demo_data.py    # builds the sample DuckDB warehouse
│   └── load_csv.py              # load YOUR OWN data from CSVs
│
├── narrate/                     # the engine
│   ├── config.py                # <- the one place you adapt it to a business
│   ├── detect.py                # step 1: is the change real?
│   ├── breakdown.py             # step 2: where is it coming from?
│   ├── find_cause.py            # step 3: operational drivers + tickets + events
│   ├── explain.py               # step 4: fact packet + AI narration + verifier
│   ├── pipeline.py              # runs the 4 steps + records the chronological trace
│   ├── charts.py                # Plotly charts for the web app
│   ├── cli.py                   # command-line entry point
│   ├── db.py                    # opens the DuckDB warehouse
│   └── env.py                   # loads .env (no external dependency)
│
├── make_architecture.py         # regenerate architecture.png
└── make_ppt.py                  # regenerate the 5-slide deck (Narrate.pptx)
```

---

## The data model

The sample warehouse (`data/narrate.duckdb`, built by `generate_demo_data.py`) has four tables:

| Table | Purpose | Key columns |
|---|---|---|
| `orders` | money + volume | `order_date, city, cuisine, channel, payment_method, order_count, gmv, discount_amount` |
| `driver_metrics` | daily operational signals | `metric_date, city, rain_mm, avg_delivery_time_min, rider_availability_pct` |
| `tickets` | support text | `ticket_id, created_date, city, tag, text` |
| `events` | ops / marketing event log | `event_date, city, description` |

---

## AI narration (optional)

By default the narrator is a deterministic template — no key needed. To have
**Google Gemini** write the narrative instead:

```bash
cp .env.example .env       # then edit .env and paste your key
# .env:
#   LLM_PROVIDER=gemini
#   GEMINI_API_KEY=your-key-here
```

Get a key at <https://aistudio.google.com/apikey>. Restart the app / re-run the CLI.
The verifier still checks every number Gemini writes; if it fabricates one, Narrate
falls back to the verified narrative automatically. OpenAI is also supported
(`LLM_PROVIDER=openai`, `OPENAI_API_KEY=...`).

> Never commit `.env` — it's gitignored.

---

## CLI reference

```bash
python -m narrate.cli analyze --metric <gmv|order_count> --city <City> --period <YYYY-MM> [flags]
```

| Flag | Effect |
|---|---|
| `--explain` | print the stage-by-stage backend trace |
| `--json` | print the full result as JSON |
| `--use-llm` | force AI narration on for this run |
| `--db <path>` | use a different DuckDB file |

---

## Use your own data

The engine doesn't care where the rows come from — only that the columns match.

```bash
python data/load_csv.py --orders orders.csv --drivers driver_metrics.csv \
                        --tickets tickets.csv --events events.csv
```

To adapt Narrate to a **different business**, edit `narrate/config.py`: the fact
table, date/entity columns, metrics, dimensions, operational drivers, and the
support-text vocabulary all live there. The four-step engine is unchanged.

For a live warehouse (Snowflake, BigQuery, Postgres), point `narrate/db.py` at it —
everything above `db.py` works on dataframes, so the engine stays the same.

---

## Regenerating the docs

```bash
python make_architecture.py    # -> architecture.png
python make_ppt.py             # -> Narrate.pptx (5-slide overview)
```

---

## Notes & limitations

- Detection is monthly (mean ± 2 SD over a trailing window). Weekly/daily granularity and formal forecasting are natural next steps.
- Causal claims are correlation-with-timing, stated as "likely" — not formal causal inference.
- Coverage is an evidence-weighted estimate, deliberately capped below 100% so a residual is always acknowledged.
- The sample data is generated; swap in real exports via `load_csv.py` or a warehouse connector.
