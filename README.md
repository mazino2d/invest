# invest

A data platform for investment analysis. It collects prices and the data around them, keeps
them in one private place, and serves whatever is built on top: dashboards, monitoring,
alerts, deep-dive analysis.

It starts with the stocks of the Vietnamese VN30 index. Sources, kinds of data and uses are
meant to grow separately.

## Architecture

```mermaid
flowchart LR
  subgraph sources[Sources]
    prices[Prices]
    related[Related data]
  end
  subgraph platform[This repo]
    collect[Collect and check] --> store[(Private store)]
    store <--> derive[Derive views]
  end
  subgraph uses[Downstream]
    dashboard[Dashboard]
    alerts[Monitoring and alerts]
    analysis[Deep-dive analysis]
    more[...]
  end
  prices --> collect
  related --> collect
  store --> dashboard
  store --> alerts
  store --> analysis
  store --> more
```

| Layer | Job | Today |
| --- | --- | --- |
| Collect | Fetch from a source, check, turn into tables | Daily prices, financial reports, ratios, index members |
| Store | Keep the data and its history | Parquet and JSON files in a private bucket |
| Derive | Turn data into views, by written rules | Value, trend, and [one state for each stock](docs/signals.md) |
| Serve | Give each use the data in the form it needs | Private web pages, Telegram messages, a DuckDB file |

### Principles

- **The store is the center.** Collecting knows nothing about the uses, and a use depends on the
  stored tables, not on a source. Either side can change without the other.
- **Bad data is never stored.** Data is checked on the way in. What fails is reported, and the
  last good data stays.
- **History is kept.** A reported figure that changes becomes a new version, and a view is never
  rewritten, so it stays known what was known on any day.
- **Views can be explained.** Each one holds its reason, the figures behind it and the version
  of its rules.
- **Exploring happens outside.** Deep-dive analysis works on a copy and cannot change the store.

### Modules

Everything is in `src/invest`.

| Layer | Modules |
| --- | --- |
| Shared | `core.py`: table layouts, rules, market clock. `config.toml`: every threshold |
| Collect | `ingest/`: one client for each source, one module for each kind of data. `probe.py`: does the source still have what is needed? |
| Store | `store.py` |
| Derive | `value.py`, `technical.py`, `signals.py` |
| Serve | `dashboard/`: web pages. `notify.py`: messages. `warehouse.py`: the DuckDB file |
| Run | `daily.py`: one run, from collecting to alerts. `cli.py`: the commands |

`.github/workflows/daily.yml` runs all of it every trading day, and once more on Saturday for a
weekly summary. The alerts go out in the same run, from the rows it has just stored; the other
uses read the store afterwards. A failure in one use does not stop the others, and marks the
run red. The bucket, logins and permissions are set up in
[everything-as-code](https://github.com/mazino2d/everything-as-code).

### Extending

- **A source or a kind of data:** fetch and check it in `ingest/`, give it a layout in
  `core.py`, store it in `store.py`, and call it from `daily.py`.
- **A view:** a module with a `view` function that returns a row of `VIEWS`, its thresholds in
  `config.toml`, and a call in `daily.py`.
- **A use:** read from the store. For analysis, describe the table in `warehouse.py` and it is in
  the DuckDB file.

## This repo is public, the data is not

Only code lives here. Market data, results and notes stay in private storage. GitHub
Actions logs are public too, so commands print counts and field names, never prices,
figures or signals. Tests use made-up numbers. The web pages are published only behind a
login, which is checked before every release.

## Sources

| Source | Data | Notes |
| --- | --- | --- |
| VNDIRECT | Prices, financial reports, ratios, index members | The public API behind its web pages. No account or key, but undocumented: it may change or close without notice, and no terms of use were found. Keep requests few and the data private |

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

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
