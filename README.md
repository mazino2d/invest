# invest

Investment analysis as code, starting with the Vietnamese VN30 stocks. Value decides what
to look at, the trend is shown for reference.

Status: gives every VN30 stock one state each trading day, from its value, and shows its trend.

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
| `invest daily` | Update the data and the views, and send a Telegram message when something changed or data failed |
| `invest daily --weekly` | The same, but report every stock |
| `invest daily --print` | Print the messages instead of sending them. Refused in CI, where logs are public |
| `invest dashboard` | Write the private pages from the stored data |
| `invest pull` | Copy the stored data to this machine as a DuckDB file, for analysis |
| `invest probe` | Check that the source has the prices and reports the analysis needs |
| `invest probe --save DIR` | Also save the raw responses to `DIR` |

`daily` keeps its data in `~/.local/share/invest/data` unless `--data DIR` says otherwise.
`dashboard` reads it and writes to `~/.local/share/invest/site`, or `--out DIR`.
Data directories inside a git repo are refused. Commands exit with 1 when something failed.

To send messages from this machine, put `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=` in
`~/.config/invest/telegram.env`. Add `DASHBOARD_URL=` to link each stock to its page.

### Analysis on a laptop

```bash
.venv/bin/pip install -e ".[warehouse]"
.venv/bin/invest pull
```

`pull` copies the bucket one way to `~/.local/share/invest/warehouse`, or `--out DIR`, and
builds `invest.duckdb` there. `TABLES.md` beside it describes every table and column. It needs
`gcloud`, signed in to an account that can read the bucket, and `~/.config/invest/warehouse.env`
with `DATA_BUCKET=` and, if it is not gcloud's default account, `GCLOUD_ACCOUNT=`.

Each run builds the database again, so keep notes and your own tables in another file.

## How it works

```text
ingest → store → value → signals → daily → Telegram
                                        ↘ dashboard
```

- **Rules** live in `src/invest/config.toml`: every threshold, rate and scenario.
- **Stocks** are the members of VN30, read from the source on every run.
- **Value:** a stock must pass every quality filter before its price matters. Fast-growing
  accrued interest at a bank is shown as a warning only. Banks are then
  valued by residual income and companies by discounted cash flow, in three scenarios.
  Brokers and insurers are not valued yet. Results are estimates, not advice.
- **Trend:** the price against its 200-day average. It changes on a close more than 2% beyond
  the average, or after five closes in a row on the other side. It is
  shown in messages but does not change the state. A cheap stock in a downtrend gets a warning.
- **Reports** are refreshed once a week. A figure that changes is stored as a new version.
- **State:** a stock that fails a filter is out. For the others, see the table below. A stock
  stays cheap, or expensive, until its price is 3% past the limit, so a price
  moving around a limit does not change the state every day.
- **Messages** report the stocks whose state changed, and link each one to its page.
- **Views:** every kind of analysis writes the same table (`VIEWS` in `src/invest/core.py`):
  a verdict, the reason and the figures behind it. A stored view is never changed.
- **Pages:** an overview, a page for each stock and the health of the data, in Vietnamese. They
  are static files with charts drawn in, load nothing from elsewhere and work on a phone.
  They hold private data, so they may only be published behind a login.
- **Bad data** is never used: the stored prices and the last trend stay, and a message says so.

| Price of a good stock | State |
| --- | --- |
| At least 30% below its value | `act`: look closely now |
| In between | `watch` for a better price |
| Above its value in the high scenario | `expensive` |

`.github/workflows/daily.yml` runs after the market closes on weekdays and sends a summary
on Saturday mornings. It copies the data from a private bucket and back, then publishes the
pages. Before publishing it checks that the site asks visitors for a login, and stops if not.

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
