# Phase 0 — Environment Setup

## Purpose

Get your development environment ready before writing any code. This phase has no coding — just installs, config, and a quick sanity check to confirm everything works.

---

## Step 1 — Python

Confirm Python 3.10+ is installed:

```bash
python --version
```

If not, download from python.org (Windows) or via package manager (Ubuntu).

---

## Step 2 — Create the repo and venv

```bash
mkdir congressional-trade-tracker
cd congressional-trade-tracker
git init
python -m venv venv
```

Activate it — you'll do this every time you work on the project:

```bash
venv\Scripts\activate       # Windows
source venv/bin/activate    # Ubuntu / homelab
```

---

## Step 3 — Install packages

Create `requirements.txt` in the project root:

```
quiverquant
yfinance
ib_insync
psycopg2-binary
apscheduler
python-dotenv
requests
twilio
```

Then install:

```bash
pip install -r requirements.txt
```

---

## Step 4 — Set up .gitignore

Create `.gitignore` in the project root:

```
venv/
.env
__pycache__/
*.pyc
docs/prev-versions/
```

`docs/prev-versions/` holds old versions of the spec docx for reference. They're gitignored so they don't clutter the repo or end up in context — the current spec (`docs/congressional_trade_tracker.docx`, currently v6) is the only one that matters.

---

## Step 5 — Set up .env

Copy `.env.example` to `.env` and fill in your values:

```
QUIVER_TOKEN=
IBKR_PORT=
IBKR_HOST=
DB_URL=
TWILIO_SID=
TWILIO_TOKEN=
```

You only need `QUIVER_TOKEN` for Phase 1. Leave the rest blank for now — fill them in as you reach each phase.

---

## Step 6 — Sanity check

Confirm the key packages import without errors:

```python
import quiverquant
import yfinance
import dotenv
print("all good")
```

If anything fails, fix it before moving to Phase 1.

---

## Done

Commit what you have:

```bash
git add requirements.txt .gitignore .env.example
git commit -m "phase 0: environment setup"
```

Move to `docs/tasks/phase-1.md`.