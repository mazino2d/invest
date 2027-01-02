# invest

Collects the data of the Vietnamese VN30 stocks in one private place, and sends a Telegram
message when a stock is worth a look. Every trading day each stock gets one state from its
value; its trend is shown for reference.

Deeper analysis happens on a laptop, outside this repo, on a copy of the same data.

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

## Architecture

```mermaid
flowchart LR
  source[VNDIRECT API]
  subgraph run[Daily run on GitHub Actions]
    ingest --> lenses[value, technical] --> signals
  end
  source --> ingest
  run <--> bucket[(Private bucket)]
  signals --> telegram[Telegram messages]
  bucket --> pages[Private pages]
  bucket -- invest pull --> laptop[(DuckDB on a laptop)]
```

The bucket is the only place that remembers anything. It holds Parquet and JSON files, laid
out as described in `src/invest/store.py`.

### A daily run

`.github/workflows/daily.yml` runs after the market closes on weekdays, and on Saturday
mornings to send a summary of every stock:

1. Copy the bucket to the runner.
2. `invest daily`: for each stock, fetch and check the prices, refresh the reports when they
   are a week old, and store what each lens says. Then send the messages.
3. Copy the files back to the bucket, even when some data failed.
4. `invest dashboard`: write the pages, check that the site asks visitors for a login, and
   publish them to Cloudflare Pages. Without the login nothing is published.

A failure in step 4 stops neither the messages nor the data. Any failure, including data that
could not be used, marks the run red.

### Modules

Everything is in `src/invest`. Modules hand each other rows of the same tables, whose layouts
are in `core.py`.

| Module | Job |
| --- | --- |
| `config.toml`, `core.py` | Rules and thresholds, the market clock, table layouts |
| `ingest/` | Fetch from the source, check the data, turn it into tables |
| `store.py` | Read and write the files |
| `value.py`, `technical.py` | The lenses: each gives its own view of a stock |
| `signals.py` | One state for each stock |
| `daily.py` | The daily run: calls everything above in order |
| `notify.py` | Write and send the messages |
| `dashboard/` | Write the pages from the stored data. Decides nothing |
| `warehouse.py` | Copy the bucket to a laptop and build the DuckDB file. Never writes back |
| `probe.py` | Check that the source still has what is needed |

### Decisions

- **Views are never changed.** Every lens writes the same table (`VIEWS` in `core.py`): a
  verdict, the reason, the figures behind it and the version of the rules. It stays known what
  was said on any day, and why.
- **Reports keep every version.** A figure that the source changes gets a new row.
- **Bad data is never used.** The stored prices and the last state stay, and a message says so.
- **Only value sets the state.** On past prices, following the trend earned less than holding
  the same stocks, so the trend is for reference.
- **No language model runs here.** The rules are code, so a state can always be traced to
  the figures and thresholds behind it.
- **The pages are static files** with charts drawn in. They load nothing from elsewhere and
  work on a phone.

The bucket, the login, and the access of GitHub Actions are set up with Terraform in
[everything-as-code](https://github.com/mazino2d/everything-as-code). GitHub Actions signs in
to Google Cloud without a stored key.

### Adding to it

- **A data source:** a client and a module in `ingest/` that checks the data, a table layout in
  `core.py`, a read and a write in `store.py`, and a call in `daily.py`. To have it on the
  laptop, add the table and its description to `warehouse.py`.
- **A lens:** a module with a `view` function that returns a row of `VIEWS`, a section in
  `config.toml`, and a call in `daily.py`. It does not change the state unless `signals.py`
  uses it.

## Rules

Every threshold, rate and scenario is in `src/invest/config.toml`.

- **Stocks** are the members of VN30, read from the source on every run.
- **Value:** a stock must pass every quality filter before its price matters. Fast-growing
  accrued interest at a bank is shown as a warning only. Banks are then
  valued by residual income and companies by discounted cash flow, in three scenarios.
  Brokers and insurers are not valued yet. Results are estimates, not advice.
- **Trend:** the price against its 200-day average. It changes on a close more than 2% beyond
  the average, or after five closes in a row on the other side. It is
  shown in messages but does not change the state. A cheap stock in a downtrend gets a warning.
- **State:** a stock that fails a filter is out. For the others, see the table below. A stock
  stays cheap, or expensive, until its price is 3% past the limit, so a price
  moving around a limit does not change the state every day.
- **Messages** report the stocks whose state changed, and link each one to its page.

| Price of a good stock | State |
| --- | --- |
| At least 30% below its value | `act`: look closely now |
| In between | `watch` for a better price |
| Above its value in the high scenario | `expensive` |

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
