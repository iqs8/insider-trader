# Revisit Log

Items to come back to after the current phase. Not blocking — faster to proceed and fix later.

---

## Phase 1 — Data Ingestion

### Reconsider blanket ETF discard rule
`src/ingestion.py` — `KNOWN_ETFS` set and `is_etf_or_index()`

Currently all ETFs are discarded. Broad market funds (VOO, SPY, QQQ) are rightfully excluded — no signal edge. But sector/thematic ETFs may carry real congressional signal worth trading, e.g.:
- Commodity plays: GLD, SLV, USO
- Defense/aerospace: XAR, ITA
- Other focused sector bets

Consider splitting the discard logic: always discard broad market/bond ETFs, but allow (or score separately) sector ETFs that plausibly reflect insider-adjacent positioning.

### Sell transactions are not tracked
`src/ingestion.py` — `score_trade()`

UNCONSIDERED ELEMENTS

- Sells are currently skipped entirely (we're not doing anything with them). The main spec notes tracking them as future work — could be useful for exit signals (e.g. a politician selling a position you hold). Worth revisiting once buy-side flow is stable.

POTENTIAL CHANGES TO EXISTING IMPLEMENTATION

- in injesttion.py, we're getting trades from quiver. 
  Are we getting a time as well? Or just the trade date. 
  If we are getting a time, can we get the stock price at that time?

  - May want to increase the limit of how much something can go up before buying (right now we don't buy if up more than 7%, could change that to 8 or even 10)

