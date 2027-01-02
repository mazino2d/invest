"""Command line. Output may end up in public CI logs: print no prices, figures or signals."""

import argparse
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from invest import daily, dashboard, probe, warehouse
from invest.core import DataError, load_config
from invest.ingest.vndirect import VndirectClient
from invest.notify import NotifyError, Telegram
from invest.store import Store

DATA_DIR = Path.home() / ".local" / "share" / "invest" / "data"
SITE_DIR = DATA_DIR.with_name("site")
WAREHOUSE_DIR = DATA_DIR.with_name("warehouse")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invest")
    commands = parser.add_subparsers(dest="command", required=True)

    command = commands.add_parser("daily", help="update prices and views, and report changes")
    command.add_argument("--data", type=Path, default=DATA_DIR, metavar="DIR")
    command.add_argument("--weekly", action="store_true", help="report every asset")
    command.add_argument(
        "--print", action="store_true", help="print messages instead of sending them"
    )

    command = commands.add_parser("dashboard", help="write the private pages from the stored data")
    command.add_argument("--data", type=Path, default=DATA_DIR, metavar="DIR")
    command.add_argument("--out", type=Path, default=SITE_DIR, metavar="DIR")

    command = commands.add_parser("pull", help="copy the stored data here, as a DuckDB file")
    command.add_argument("--out", type=Path, default=WAREHOUSE_DIR, metavar="DIR")

    command = commands.add_parser("probe", help="check that the source has the data we need")
    command.add_argument("--save", type=Path, metavar="DIR", help="save raw responses to DIR")

    args = parser.parse_args(argv)
    for name in ("data", "out", "save"):
        private = getattr(args, name, None)
        if private and _in_git_repo(private):
            parser.error(f"{private} is inside a git repo, and this data is private")
    if args.command == "probe":
        return _probe(args.save)
    if args.command == "dashboard":
        return _dashboard(args.data, args.out)
    if args.command == "pull":
        return _pull(args.out)
    if args.print and os.environ.get("CI"):
        parser.error("--print would put private messages in the CI log")
    return _daily(args.data, args.weekly, args.print)


def _daily(data: Path, weekly: bool, print_only: bool) -> int:
    try:
        send = print if print_only else Telegram.from_config().send
        with VndirectClient() as client:
            result = daily.run(client, Store(data), load_config(), send, datetime.now(UTC), weekly)
    except (DataError, NotifyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for symbol, day in result.updated.items():
        print(f"ok    {symbol}  prices to {day}")
    for problem in result.problems:
        print(f"FAIL  {problem}")
    return 1 if result.problems else 0


def _dashboard(data: Path, out: Path) -> int:
    try:
        pages = dashboard.build(Store(data), load_config(), out)
    except DataError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"ok    {pages} pages in {out}")
    return 0


def _pull(out: Path) -> int:
    try:
        with VndirectClient() as client:
            tables = warehouse.pull(client, load_config(), out)
    except DataError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for table, rows in tables.items():
        print(f"ok    {table}: {rows} rows")
    print(f"\nOpen {out / warehouse.DATABASE}, described in {out / warehouse.GUIDE}")
    return 0


def _probe(save_to: Path | None) -> int:
    with VndirectClient() as client:
        checks = probe.run(client, date.today(), save_to)
    for check in checks:
        print(f"{'ok  ' if check.ok else 'FAIL'}  {check.symbol}  {check.name}: {check.detail}")
    failed = sum(not check.ok for check in checks)
    print(f"\n{len(checks) - failed} of {len(checks)} checks passed")
    return 1 if failed else 0


def _in_git_repo(path: Path) -> bool:
    path = path.expanduser().resolve()
    return any((parent / ".git").exists() for parent in (path, *path.parents))


if __name__ == "__main__":
    sys.exit(main())
