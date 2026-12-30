# invest

Investment analysis as code, starting with the Vietnamese VN30 stocks. Value decides what
to look at, technicals decide when.

Status: checking whether the data source is good enough. There are no signals yet.

## This repo is public, the data is not

Only code lives here. Market data, results and notes stay in private storage. GitHub
Actions logs are public too, so commands print counts and field names, never prices,
figures or signals. Tests use made-up numbers.

## Setup

Needs Python 3.12 and a [Finhay API key](https://invest.fhsc.com.vn/quan-ly-api). A key
lasts 30 days. Only the API key is needed: do not store the API secret, which signs
account and order requests.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

mkdir -p ~/.config/invest
echo 'FINHAY_API_KEY=your-key' > ~/.config/invest/finhay.env
chmod 600 ~/.config/invest/finhay.env
```

The `FINHAY_API_KEY` environment variable takes precedence over the file.

## Commands

| Command | What it does |
| --- | --- |
| `invest ping` | Check that the API can be reached from this machine. No key needed |
| `invest probe` | Check that VCB (a bank), FPT and HPG have the prices and reports the analysis needs |
| `invest probe --save DIR` | Also save the raw responses to `DIR`, which must be outside the repo |

`probe` exits with 1 when a required item is missing.

## Checks

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
```
