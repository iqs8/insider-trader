"""Phase 1 — Quiver API polling, price fetch, and trade scoring."""

import os
import sys
import logging
from datetime import date, timedelta

import requests
import yfinance as yf
import quiverquant
from dotenv import load_dotenv

# ── ENVIRONMENT + LOGGING ─────────────────────────────────────────────────────

load_dotenv()

QUIVER_TOKEN = os.getenv("QUIVER_TOKEN")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ── CONSTANTS ─────────────────────────────────────────────────────────────────

QUIVER_LIVE_URL = "https://api.quiverquant.com/beta/live/congresstrading"
PRICE_MOVE_THRESHOLD = 0.07   # 7%
AMOUNT_THRESHOLD = 50_000
STALENESS_THRESHOLD_DAYS = 50  # trades >= 50 days old are too stale to act on

KNOWN_ETFS: frozenset = frozenset({
    # Broad market
    "SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "VXX",
    # Commodities
    "GLD", "SLV", "USO", "UNG",
    # Fixed income
    "TLT", "IEF", "SHY", "HYG", "LQD", "BND",
    # SPDR sectors
    "XLF", "XLK", "XLE", "XLV", "XLI", "XLB", "XLU", "XLRE", "XLC", "XLP", "XLY",
    # ARK funds
    "ARKK", "ARKG", "ARKW", "ARKF", "ARKQ",
    # Other common ETFs
    "EEM", "EFA", "VNQ", "IEMG", "AGG",
})


# ── STEP 1: QUIVER API ────────────────────────────────────────────────────────

def health_check() -> bool:
    """Ping the Quiver live endpoint. Returns True if reachable and returning data."""
    if not QUIVER_TOKEN:
        log.error("QUIVER_TOKEN is not set. Check your .env file.")
        sys.exit(1)

    headers = {
        "Authorization": f"Token {QUIVER_TOKEN}",
        "accept": "application/json",
    }
    try:
        r = requests.get(QUIVER_LIVE_URL, headers=headers, timeout=10)
        if r.status_code != 200:
            log.error("Quiver API returned status %d — aborting.", r.status_code)
            return False
        data = r.json()
        if not isinstance(data, list) or len(data) == 0:
            log.error("Quiver API returned an empty or unexpected response.")
            return False
        log.info("Quiver API health check passed (%d records visible).", len(data))
        return True
    except requests.RequestException as e:
        log.error("Quiver API is unreachable: %s", e)
        return False


def yfinance_health_check() -> bool:
    """Verify yfinance is reachable by fetching a price for a known ticker (SPY)."""
    try:
        price = yf.Ticker("SPY").fast_info.last_price
        if not price:
            log.error("yfinance health check failed: no price returned for SPY.")
            return False
        log.info("yfinance health check passed (SPY = $%.2f).", price)
        return True
    except Exception as e:
        log.error("yfinance is unreachable: %s", e)
        return False


def fetch_trades() -> list[dict]:
    """Pull congressional trades from Quiver and return as a normalized list of dicts."""
    COLUMN_MAP = {
        "Representative": "politician_name",
        "Ticker":         "ticker",
        "TransactionDate": "transaction_date",
        "ReportDate":     "filing_date",
        "Transaction":    "transaction_type",
        "Range":          "amount_range",
    }

    try:
        client = quiverquant.quiver(QUIVER_TOKEN)
        df = client.congress_trading()

        # Keep only the columns we care about, rename to normalized names
        df = df[[col for col in COLUMN_MAP if col in df.columns]].rename(columns=COLUMN_MAP)

        trades = df.to_dict(orient="records")
        log.info("Fetched %d trades from Quiver.", len(trades))
        return trades
    except Exception as e:
        log.error("Failed to fetch trades from Quiver: %s", e)
        return []


# ── STEP 2: PRICE DATA ────────────────────────────────────────────────────────

def _yf_ticker(ticker: str) -> str:
    """Normalize ticker for Yahoo Finance (e.g. BRK.B -> BRK-B)."""
    return ticker.replace(".", "-")


def fetch_prices(ticker: str, transaction_date) -> dict | None:
    """
    Fetch closing price on transaction_date and current price via yfinance.

    Returns dict with keys: price_at_transaction, current_price, pct_change.
    Returns None if yfinance fails — the signal is kept and marked price-unchecked.
    """
    try:
        # pd.Timestamp → datetime.date for yfinance compatibility
        if hasattr(transaction_date, "date"):
            tx_date = transaction_date.date()
        else:
            tx_date = transaction_date

        ticker_obj = yf.Ticker(_yf_ticker(ticker))

        # Historical close on transaction_date (look up to 7 days forward to clear weekends/holidays)
        hist = ticker_obj.history(start=tx_date, end=tx_date + timedelta(days=5))
        if hist.empty:
            log.warning("yfinance: no historical data for %s on %s — skipping price check.", ticker, tx_date)
            return None
        price_at_transaction = float(hist["Close"].iloc[0])

        # Current price
        current_price = float(ticker_obj.fast_info.last_price)

        pct_change = (current_price - price_at_transaction) / price_at_transaction
        return {
            "price_at_transaction": price_at_transaction,
            "current_price": current_price,
            "pct_change": pct_change,
        }
    except Exception as e:
        log.warning("yfinance failed for %s on %s: %s — marking price-unchecked.", ticker, transaction_date, e)
        return None


# ── STEP 3: SCORING ───────────────────────────────────────────────────────────

def parse_amount(amount_range: str) -> int:
    """
    Parse the lower bound from an amount_range string like '$15,001 - $50,000'.
    Handles open-ended ranges like '$1,000,001 +'. Returns 0 on parse failure.
    """
    try:
        cleaned = amount_range.replace("$", "").replace(",", "").strip()
        lower = cleaned.split(" - ")[0].split(" ")[0]  # handles both "- X" and "+ X" suffixes
        return int(lower)
    except (ValueError, IndexError, AttributeError):
        log.warning("Could not parse amount_range '%s' — defaulting to 0.", amount_range)
        return 0


def is_etf_or_index(ticker: str) -> bool:
    """
    Return True if the ticker is an ETF, mutual fund, or index.
    Layer 1: hardcoded KNOWN_ETFS set (fast, no network).
    Layer 2: yfinance quote_type check (network fallback).
    On any failure in layer 2, defaults to False (do not discard on uncertainty).
    """
    if ticker.upper() in KNOWN_ETFS:
        return True

    try:
        qt = yf.Ticker(_yf_ticker(ticker)).fast_info.quote_type
        return qt in {"ETF", "MUTUALFUND", "INDEX"}
    except Exception:
        return False


def score_trade(trade: dict, price_data: dict | None) -> tuple[str, int, str]:
    """
    Score a single trade. Returns (verdict, score, reason).

    Verdicts: 'discard', 'skip', 'no_buy', 'buy'
    - discard: ETF/index — no informational edge
    - skip:    Sell transaction — we only track buys
    - no_buy:  Score <= 0
    - buy:     Score >= 1 (position size determined by caller via score value)
    """
    ticker = trade.get("ticker", "")
    tx_type = str(trade.get("transaction_type", "")).strip().lower()

    # 1. Discard ETFs and index funds
    if is_etf_or_index(ticker):
        return ("discard", 0, "etf_or_index")

    # 2. Skip sell transactions (API returns "Purchase" or "Buy" for buys)
    if "buy" not in tx_type and "purchase" not in tx_type:
        return ("skip", 0, "sell")

    # 3. Score active signals
    score = 0
    reasons = []

    amount_lower = parse_amount(str(trade.get("amount_range", "")))
    if amount_lower > AMOUNT_THRESHOLD:
        score += 1
        reasons.append("amount_over_50k")

    if price_data is not None:
        if price_data["pct_change"] > PRICE_MOVE_THRESHOLD:
            score = max(score - 1, 0)
            reasons.append("price_up_over_7pct")
        else:
            score += 1
            reasons.append("price_up_under_7pct")

    reason_str = ", ".join(reasons) if reasons else "no_signals"

    if score <= 0:
        return ("no_buy", 0, reason_str)
    elif score == 1:
        return ("buy", 1, reason_str)
    else: # score == 2 (max currently; expand here if new signals are added)
        return ("buy", score, reason_str)


# ── OUTPUT FORMATTING ─────────────────────────────────────────────────────────

_LINE = "-" * 62
_SECTION = "--- "


def _format_signal(
    trade: dict,
    price_data: dict | None,
    verdict: str,
    score: int,
    reason: str,
    filing_lag: int,
    position_size: int,
) -> str:
    ticker = trade.get("ticker", "?")
    politician = trade.get("politician_name", "?")
    tx_type = trade.get("transaction_type", "?")
    tx_date = trade.get("transaction_date", "?")
    filing_date = trade.get("filing_date", "?")
    amount = trade.get("amount_range", "?")

    # Format dates cleanly
    def fmt_date(d):
        if hasattr(d, "strftime"):
            return d.strftime("%Y-%m-%d")
        return str(d)

    lines = [
        _LINE,
        f"{'Politician':<11}: {politician}",
        f"{'Ticker':<11}: {ticker}     Type: {tx_type}",
        f"{'Tx Date':<11}: {fmt_date(tx_date)}   Filing Date: {fmt_date(filing_date)}   Lag: {filing_lag} days",
        f"{'Amount':<11}: {amount}",
    ]

    # Price section
    lines.append(_SECTION + "Price " + "-" * 40)
    if price_data is not None:
        sign = "+" if price_data["pct_change"] >= 0 else ""
        lines.append(
            f"  At Tx Date : ${price_data['price_at_transaction']:.2f}"
            f"   Current: ${price_data['current_price']:.2f}"
            f"   Change: {sign}{price_data['pct_change']:.1%}"
        )
    elif verdict == "skip":
        lines.append("  [N/A — sell transaction]")
    elif verdict == "discard":
        lines.append("  [N/A — ETF/index]")
    elif verdict == "too_old":
        lines.append("  [N/A — trade too old]")
    else:
        lines.append("  [yfinance failed or no data]")

    # Score section
    lines.append(_SECTION + "Score " + "-" * 40)
    verdict_display = verdict.upper().replace("_", " ")
    lines.append(f"  Verdict : {verdict_display}   Score: {score}   Reason: {reason}")
    if verdict == "buy":
        lines.append(f"  Position: ${position_size}")

    lines.append(_LINE)
    return "\n".join(lines)


# ── MAIN PIPELINE ─────────────────────────────────────────────────────────────

def run_ingestion() -> list[dict]:
    """
    Full ingestion pipeline:
      1. Health check Quiver API
      2. Fetch trades
      3. For each trade: score (pre-check), fetch prices, final score
      4. Print results and summary
    Returns a list of result dicts for downstream phases.
    """

    # ── STEP 1: HEALTH CHECKS ─────────────────────────────────────────────────
    if not health_check():
        log.error("Aborting ingestion - Quiver API unavailable.")
        sys.exit(1)

    if not yfinance_health_check():
        log.error("Aborting ingestion - yfinance unavailable.")
        sys.exit(1)

    trades = fetch_trades()
    if not trades:
        log.warning("No trades returned from Quiver. Nothing to process.")
        return []

    # ── STEP 2 + 3: PRICE DATA + SCORING ─────────────────────────────────────
    results = []
    output_lines = []
    counts = {"too_old": 0, "discard": 0, "skip": 0, "no_buy": 0, "buy_100": 0, "buy_200": 0, "price_unchecked": 0}

    for trade in trades:
        ticker = trade.get("ticker", "")

        # Guard 1: too-old filter — skip scoring and price fetch for stale trades
        tx_date = trade.get("transaction_date")
        try:
            tx_as_date = tx_date.date() if hasattr(tx_date, "date") else tx_date
            trade_age_days = (date.today() - tx_as_date).days
        except Exception:
            trade_age_days = 0
        if trade_age_days >= STALENESS_THRESHOLD_DAYS:
            filing_lag = _calc_filing_lag(trade)
            block = _format_signal(trade, None, "too_old", -1, "too_old", filing_lag, 0)
            output_lines.append(block)
            counts["too_old"] += 1
            results.append({**trade, "verdict": "too_old", "score": -1, "reason": "too_old",
                             "price_data": None, "filing_lag": filing_lag, "position_size": 0})
            continue

        # Guard 2: discard ETFs and skip sells before fetching prices
        pre_verdict, _, pre_reason = score_trade(trade, None)
        if pre_verdict in ("discard", "skip"):
            filing_lag = _calc_filing_lag(trade)
            block = _format_signal(trade, None, pre_verdict, 0, pre_reason, filing_lag, 0)
            # print(block)
            output_lines.append(block)
            counts[pre_verdict] += 1
            results.append({**trade, "verdict": pre_verdict, "score": 0, "reason": pre_reason,
                             "price_data": None, "filing_lag": filing_lag, "position_size": 0})
            continue

        # Fetch prices for surviving trades
        price_data = fetch_prices(ticker, trade.get("transaction_date"))

        # Guard 3: no price data — safety block, do not score without price verification
        if price_data is None:
            counts["price_unchecked"] += 1
            filing_lag = _calc_filing_lag(trade)
            block = _format_signal(trade, None, "no_buy", -1, "price_unavailable", filing_lag, 0)
            # print(block)
            output_lines.append(block)
            results.append({**trade, "verdict": "no_buy", "score": -1, "reason": "price_unavailable",
                             "price_data": None, "price_unchecked": True,
                             "filing_lag": filing_lag, "position_size": 0})
            continue

        # Final score with confirmed price data
        verdict, score, reason = score_trade(trade, price_data)
        filing_lag = _calc_filing_lag(trade)
        position_size = _position_size(verdict, score)

        block = _format_signal(trade, price_data, verdict, score, reason, filing_lag, position_size)
        # print(block)
        output_lines.append(block)

        if verdict == "no_buy":
            counts["no_buy"] += 1
        elif verdict == "buy":
            counts["buy_100" if score == 1 else "buy_200"] += 1

        results.append({
            **trade,
            "verdict": verdict,
            "score": score,
            "reason": reason,
            "price_data": price_data,
            "price_unchecked": False,
            "filing_lag": filing_lag,
            "position_size": position_size,
        })

    # ── SUMMARY ───────────────────────────────────────────────────────────────
    total_buy = counts["buy_100"] + counts["buy_200"]
    summary_lines = [
        "",
        "=" * 62,
        "INGESTION SUMMARY",
        f"  Total trades fetched  : {len(trades)}",
        f"  Too old (>= 50 days)  : {counts['too_old']}",
        f"  Discarded (ETF/index) : {counts['discard']}",
        f"  Skipped (Sell)        : {counts['skip']}",
        f"  Price unavailable     : {counts['price_unchecked']}",
        f"  No buy (score <= 0)   : {counts['no_buy']}",
        f"  Buy signals           : {total_buy}",
        f"    -> $100 (score=1)   : {counts['buy_100']}",
        f"    -> $200 (score>=2)  : {counts['buy_200']}",
        "=" * 62,
    ]
    # for line in summary_lines:
    #     print(line)
    output_lines.extend(summary_lines)

    # ── WRITE OUTPUT FILE ─────────────────────────────────────────────────────
    output_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ingestion_output.txt")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(output_lines))
    log.info("Output written to %s", output_path)

    return results


def _calc_filing_lag(trade: dict) -> int:
    """Return days between transaction_date and filing_date. Logs a warning if negative."""
    try:
        lag = (trade["filing_date"] - trade["transaction_date"]).days
        if lag < 0:
            log.warning(
                "Negative filing lag (%d days) for %s / %s — data anomaly.",
                lag, trade.get("politician_name"), trade.get("ticker"),
            )
        return lag
    except Exception:
        return 0


def _position_size(verdict: str, score: int) -> int:
    """Map verdict and score to dollar position size."""
    if verdict != "buy":
        return 0
    return 100 if score == 1 else 200


if __name__ == "__main__":
    run_ingestion()
