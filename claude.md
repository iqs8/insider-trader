# Congressional Trade Tracker

Automated system that polls congressional stock disclosures via the Quiver Quantitative API, scores each trade for signal quality, and executes copy trades through Interactive Brokers. Runs on a homelab (always-on), not cloud.

Full spec: `docs/congressional_trade_tracker.docx`
Task-specific references: `docs/tasks/`

---

## Tech Stack

- **Language:** Python 3.10+
- **Database:** PostgreSQL (local, homelab)
- **Broker:** Interactive Brokers via `ib_insync` (paper port 7497, live port 7496)
- **Scheduler:** APScheduler
- **Dashboard:** TBD — likely Streamlit but not decided yet, discuss when we get there
- **Price data:** yfinance (primary), custom fallback API planned for later
- **Alerts:** Claude API + Gmail MCP (email), Twilio (SMS)
- **Config:** `.env` file — never commit to git

## Key Python packages

```
quiverquant, yfinance, ib_insync, psycopg2-binary, apscheduler, python-dotenv, requests, twilio
```

---

## Project Structure

```
congressional-trade-tracker/
├── CLAUDE.md
├── docs/
│   ├── congressional_trade_tracker.docx   # Full spec (current: v6)
│   ├── prev-versions/                     # Old spec versions — gitignored, for reference only
│   └── tasks/                             # Per-phase task references
├── src/
│   ├── ingestion.py    # Phase 1 — Quiver polling, price fetch, scoring
│   ├── db.py           # Phase 2 — DB schema and queries
│   ├── broker.py       # Phase 3 — IBKR connection and order helpers
│   ├── trading.py      # Phase 4 — Automated buy/exit logic (consumes ingestion output)
│   ├── dashboard.py    # Phase 5 — UI (may become a folder if React is chosen over Streamlit)
│   └── alerts.py       # Phase 6 — AI emails and SMS
├── venv/               # Gitignored
├── .env                # Secrets — gitignored, never commit
├── .env.example        # Template with key names only, safe to commit
└── requirements.txt    # Committed — use to reproduce the environment
```

---

## Development Environment

- **Development:** Windows laptop — write and test code here (dry-run mode only; IBKR code cannot be fully tested locally since IB Gateway only runs on homelab)
- **Production:** Ubuntu homelab (always-on) — pull from git to deploy; IB Gateway, PostgreSQL, and APScheduler all run here
- **Workflow:** develop on Windows → git push → pull on homelab to deploy → test with paper trading before enabling autonomous mode

**Virtual environment**

Use a venv on both machines to keep dependencies isolated:

```bash
python -m venv venv
venv\Scripts\activate       # Windows
source venv/bin/activate    # Ubuntu / homelab
pip install -r requirements.txt
```

Commit `requirements.txt`, never `venv/`.

**`.env` setup**

You'll have a `.env` on your Windows laptop and one on the homelab — both with the same keys, both gitignored. The rule is simple: the file never touches the repo. Use `.env.example` to track key names:

```
QUIVER_TOKEN=
IBKR_PORT=
IBKR_HOST=
DB_URL=
TWILIO_SID=
TWILIO_TOKEN=
```

---

## Core Rules

- **Never delete DB rows.** Mark positions `status='closed'`, signals `acted_on=True/False`
- **Never sell manually in TWS.** All sells go through the dashboard only — maintains DB integrity
- **Dry-run mode always on during development.** Log "would buy X" without submitting real orders
- **Paper trade first** (port 7497). Switch to live (7496) only after weeks of validation
- **Secrets never touch git.** `.env` lives on each machine but never in the repo

## Deduplication

Before inserting a signal, query the DB for an existing row matching `(politician_name, ticker, transaction_date)`. If found, skip. Use `ON CONFLICT DO NOTHING` with a unique constraint on those three columns as a safety net.

---

## Build Order

Do not skip phases. Phases may be further broken down in their task files.

### Phase 0 — Environment Setup

Get the environment ready before writing any code. See `docs/tasks/phase-0.md`.

### Phase 1 — Data Ingestion

1. **Quiver API setup** — Sign up at quiverquant.com, get API token, install `quiverquant` package. Pull raw data from `GET /live/congresstrading`, print every field, confirm field names (politician_name, ticker, transaction_date, filing_date, transaction_type, amount_range). Health check: if API is unreachable or errors, log and exit cleanly.

2. **Price data setup** — Fetch closing price on `transaction_date` and current price via `yfinance`. Health check: if yfinance fails, log and skip the price check for that ticker — do not discard the signal. Custom fallback API is planned as a fully isolated module, not in scope yet.

3. **Scoring logic** — Pass/fail system. Score determines position size ($100 base, $200 if score ≥ 2). Active signals: trade amount > $50k (+1), stock not up > 7% since transaction date (+1), stock up > 7% (−1, no buy). Discard ETFs and index funds outright. Sell transactions: read from API but ignored. Deferred signals (not yet scored): filing lag ≤ 7 days, committee overlap, multi-politician clustering, insider alignment.

### Phase 2 — Database Setup

PostgreSQL on homelab. Two core tables: `signals` (one row per detected politician trade) and `positions` (one row per trade you open). `politician_stats` is computed on demand from those two tables — not stored. Deduplication via unique constraint on `(politician_name, ticker, transaction_date)` with `ON CONFLICT DO NOTHING`. Never delete rows. Phase 2 also includes updating `ingestion.py` to write scored buy signals into the `signals` table after scoring. Only signals with `transaction_date` within the last 50 days are inserted — older trades have no actionable signal value.

### Phase 3 — IBKR Setup + Test Orders

Install IB Gateway (headless) and IBC on homelab. Connect via `ib_insync`. Place manual test orders to verify the connection, confirm fills come back, and confirm orderRef tracking works. Every position involves two orders: a market buy (`cashQty=$100`) and an immediate trailing stop (14%) for the exact `filled_qty`. Reconciliation job runs every 30 min during market hours.

### Phase 4 — Automated Buy/Exit Logic

Wire the scored signal output from Phase 1 into the IBKR order flow from Phase 3. Run dry-run first, then paper trading, then autonomous mode. Time-limit exit: 6-month cleanup job for flat positions where neither the trailing stop nor a manual sell fired.

### Phase 5 — Dashboard

Tech stack TBD (Streamlit or React — decide at this phase). If React is chosen, `dashboard.py` becomes a `dashboard/` folder. Must-haves: open positions list with current P&L, manual sell button per position, signal feed with scores, politician leaderboard, closed position history.

### Phase 6 — Alerts + AI Analysis

AI-generated portfolio analysis via Claude API + Gmail MCP (email) and Twilio (SMS). Trigger: position up > 20% and held > 30 days. Weekly portfolio summary email. SMS for urgent alerts (trailing stop about to fire, position down hard).

---

## Task References

At the start of each session, check `docs/tasks/` to orient yourself on the current phase. Each file covers one phase in detail — sub-steps, logic, and decisions. Read the relevant one before writing any code for that phase. If unsure which phase we're on, ask.