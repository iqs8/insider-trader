# Phase 1 — Data Ingestion

## Purpose

Build the core data pipeline: pull congressional trade disclosures from Quiver, fetch price data, and score each trade. No orders are placed yet — the output is a scored list of signals, printed or logged, ready to be stored in Phase 2. Get clean data flowing and scoring logic working before adding any complexity.

**Pipeline order within each run:**

```
fetch from Quiver → fetch prices → score
```

---

## Step 1 — Quiver API Setup

Get data flowing before anything else.

**Install**

```bash
pip install quiverquant
```

Load your token from `.env` as `QUIVER_TOKEN`.

**Endpoint**

```
GET /live/congresstrading
```

Returns recent trades — roughly the last 30 days of filings. Auth is a Bearer token in the request header.

**Health check**

Before each run, verify the API is reachable. If it returns an error or times out, log it and exit cleanly — do not attempt to process anything.

**First task: print raw response**

Write a simple script that pulls the raw response and prints every field. Confirm the field names match before writing any further logic:

| Field | Description |
|---|---|
| `politician_name` | Name of the politician |
| `ticker` | Stock ticker |
| `transaction_date` | When the trade occurred |
| `filing_date` | When the disclosure was filed |
| `transaction_type` | `"Buy"` or `"Sell"` |
| `amount_range` | String e.g. `"$15,001 - $50,000"` — needs parsing |

Do not proceed until you've confirmed these fields are present and correctly named.

---

## Step 2 — Price Data Setup

**Install**

```bash
pip install yfinance
```

**What to fetch per ticker**

- Closing price on `transaction_date` (historical)
- Current price

**Health check**

If yfinance returns `None` or raises an exception:

- Log the failure with ticker and date
- Skip the price check for that ticker this run
- Do not discard the signal — mark it as price-unchecked and continue

**Fallback API**

A custom fallback price API is planned for later as a completely isolated module — if it breaks, an autonomous agent can diagnose and fix it without touching core ingestion logic. Do not build this now and do not couple anything to it.

---

## Step 3 — Scoring Logic

A pass/fail scoring system. Score determines position size in Phase 3. With only two active signals, possible scores are −1, 0, 1, 2.

**Active signals (score these now)**

| Check | Rule | Score |
|---|---|---|
| Trade amount | > $50k (parse from `amount_range` string) | +1 |
| Price movement | Stock not up > 7% since `transaction_date` | +1 |
| Price movement | Stock up > 7% since `transaction_date` | −1 |

**Parsing `amount_range`**

The field comes back as a string like `"$15,001 - $50,000"`. Parse out the lower bound: strip `$` and commas, split on `" - "`, take index 0. The $50k threshold may be tuned after seeing real data.

**Discard rules (regardless of score)**

- ETFs and index funds — no informational edge, skip entirely
- Sell transactions — only track buys; read from API but no action taken, not stored

**Position sizing based on score**

| Score | Action |
|---|---|
| ≤ 0 | No buy |
| 1 | Base buy ($100) |
| ≥ 2 | Double buy ($200) |

**Deferred signals — do not implement yet**

These are planned but intentionally deferred until the core pipeline is stable and you have real data to tune against:

- Filing lag ≤ 7 days (+1) — filed quickly = more timely signal
- Committee overlap (+1) — politician sits on a committee regulating this stock's sector
- Multi-politician clustering (+1) — 2+ politicians buying same ticker within 14 days
- Insider alignment (+1) — corporate insider also buying the same stock

Log `filing_date - transaction_date` in the output now so you have the data when you revisit — but do not score it yet.

---

## Output (end of Phase 1)

No DB writes yet — print or log to file. This becomes the input to Phase 2.

Each signal should show:

- Politician, ticker, transaction date, filing date, amount
- Score result: pass / fail / discard + reason
- Price data: price at transaction date, current price, % change since transaction
- Whether price check was skipped (yfinance failure)
- Filing lag (days between transaction and filing) — logged but not scored

---

## Notes

- Amount threshold ($50k) and price movement threshold (7%) are starting values. Tune after seeing real API data.
- The price fallback is an experiment for later. Do not let it touch the main pipeline.