"""Command line. Output may end up in public CI logs: print no prices, figures or signals."""

import argparse
import sys
from datetime import date
from pathlib import Path

from invest import probe
from invest.ingest.vndirect import VndirectClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invest")
    commands = parser.add_subparsers(dest="command", required=True)
    probe_parser = commands.add_parser("probe", help="check that the source has the data we need")
    probe_parser.add_argument("--save", type=Path, metavar="DIR", help="save raw responses to DIR")
    args = parser.parse_args(argv)

    if args.save and _in_git_repo(args.save):
        parser.error("--save must point outside a git repo: this data is private")
    with VndirectClient() as client:
        checks = probe.run(client, date.today(), args.save)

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
