"""Credentials, read from the environment or from a file outside the repo."""

import os
from pathlib import Path

KEY_NAME = "FINHAY_API_KEY"
KEY_FILE = Path.home() / ".config" / "invest" / "finhay.env"


class ConfigError(Exception):
    """A setting is missing or unusable."""


def finhay_api_key(path: Path = KEY_FILE) -> str:
    key = os.environ.get(KEY_NAME, "").strip()
    if not key and path.exists():
        for line in path.read_text().splitlines():
            name, _, value = line.strip().removeprefix("export ").partition("=")
            if name.strip() == KEY_NAME:
                key = value.strip().strip("\"'")
    if not key:
        raise ConfigError(f"{KEY_NAME} is not set and was not found in {path}")
    return key
