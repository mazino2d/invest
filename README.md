# invest

Investment analysis as code, starting with the Vietnamese VN30 stocks. Value decides what
to look at, technicals decide when.

Status: checking whether the data source is good enough. There are no signals yet.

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
| `invest probe` | Check that VCB (a bank), FPT and HPG have the prices and reports the analysis needs |
| `invest probe --save DIR` | Also save the raw responses to `DIR`, which must be outside a git repo |

`probe` exits with 1 when a check fails.

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
