"""Command line. Output may end up in public CI logs: print no prices, figures or signals."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from invest import probe
from invest.config import ConfigError, finhay_api_key
from invest.ingest.finhay import FinhayClient, FinhayError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invest")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping", help="check that the API can be reached; needs no key")
    probe_parser = commands.add_parser("probe", help="check that the source has the data we need")
    probe_parser.add_argument("--save", type=Path, metavar="DIR", help="save raw responses to DIR")
    args = parser.parse_args(argv)

    try:
        if args.command == "ping":
            with FinhayClient(None) as client:
                client.ping()
            print("Finhay API is reachable")
            return 0
        if args.save and _in_git_repo(args.save):
            raise ConfigError("--save must point outside a git repo: this data is private")
        with FinhayClient(finhay_api_key()) as client:
            checks = probe.run(client, datetime.now(UTC), args.save)
    except (ConfigError, FinhayError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    for check in checks:
        print(f"{'ok  ' if check.ok else 'MISS'}  {check.symbol}  {check.name}: {check.detail}")
    missing = sum(not check.ok for check in checks)
    print(f"\n{len(checks) - missing} of {len(checks)} checks passed")
    return 1 if missing else 0


def _in_git_repo(path: Path) -> bool:
    path = path.expanduser().resolve()
    return any((parent / ".git").exists() for parent in (path, *path.parents))


if __name__ == "__main__":
    sys.exit(main())
