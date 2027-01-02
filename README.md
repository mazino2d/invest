# invest

Investment analysis as code, starting with the Vietnamese VN30 stocks. Value decides what
to look at, technicals decide when.

Status: follows the trend of three stocks (VCB, FPT, HPG) every trading day. Valuation
comes next.

## This repo is public, the data is not

Only code lives here. Market data, results and notes stay in private storage. GitHub
Actions logs are public too, so commands print counts and field names, never prices,
figures or signals. Tests use made-up numbers.

## Data source

Prices, financial statements and bank ratios come from the public API behind VNDIRECT's
web pages. It needs no account or key. It is also undocumented: it may change or close
without notice, and no terms of use were found for it. Keep requests few and the data
private.

## Setup

Needs Python 3.12.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Commands

| Command | What it does |
| --- | --- |
| `invest daily` | Update prices and trends, and send a Telegram message when a trend changed or data failed |
| `invest daily --weekly` | The same, but report every stock |
| `invest daily --print` | Print the messages instead of sending them. Refused in CI, where logs are public |
| `invest probe` | Check that the source has the prices and reports the analysis needs |
| `invest probe --save DIR` | Also save the raw responses to `DIR` |

`daily` keeps its data in `~/.local/share/invest/data` unless `--data DIR` says otherwise.
Data directories inside a git repo are refused. Commands exit with 1 when something failed.

To send messages from this machine, put `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=` in
`~/.config/invest/telegram.env`.

## How it works

```text
ingest → store → technical → daily → Telegram
```

- **Rules** live in `src/invest/config.toml`: the stocks to follow and every threshold.
- **Trend:** the price against its 200-day average. It changes on a close more than 2% beyond
  the average, or after five closes in a row on the other side.
- **Views:** every kind of analysis writes the same table (`VIEWS` in `src/invest/core.py`):
  a verdict, the reason and the figures behind it. A stored view is never changed.
- **Bad data** is never used: the stored prices and the last trend stay, and a message says so.

`.github/workflows/daily.yml` runs after the market closes on weekdays and sends a summary
on Saturday mornings. It copies the data from a private bucket and back.

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
