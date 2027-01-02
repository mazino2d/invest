"""Telegram messages, in Vietnamese because their only reader is."""

import json
import os
from pathlib import Path

import httpx

from invest.store import Row

CONFIG_FILE = Path.home() / ".config" / "invest" / "telegram.env"
TOKEN, CHAT = "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"

TREND = {
    "positive": "🟢 Xu hướng ổn",
    "negative": "🔴 Xu hướng gãy",
    "neutral": "🟡 Trung tính",
    "no_data": "⚪ Chưa đủ dữ liệu",
}


class NotifyError(Exception):
    """A message could not be sent."""


class Telegram:
    def __init__(
        self,
        token: str,
        chat: str,
        transport: httpx.BaseTransport | None = None,
    ):
        self._token = token
        self._chat = chat
        self._http = httpx.Client(timeout=30, transport=transport)

    @classmethod
    def from_config(cls, path: Path = CONFIG_FILE) -> "Telegram":
        values = _read_env_file(path)
        token = os.environ.get(TOKEN) or values.get(TOKEN)
        chat = os.environ.get(CHAT) or values.get(CHAT)
        if not token or not chat:
            raise NotifyError(f"set {TOKEN} and {CHAT}, in the environment or in {path}")
        return cls(token, chat)

    def send(self, text: str) -> None:
        # The URL holds the token and httpx puts URLs in its errors, so none may escape.
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        try:
            response = self._http.post(url, json={"chat_id": self._chat, "text": text})
        except httpx.HTTPError as error:
            raise NotifyError(f"Telegram: {type(error).__name__}") from None
        if response.status_code != 200:
            raise NotifyError(f"Telegram: {_refusal(response)}")


def describe(view: Row) -> str:
    """One line, such as: FPT: 🟢 Xu hướng ổn. Giá 1.000, MA200 900 (+11,1%)"""
    evidence = json.loads(view["evidence"])
    line = f"{view['symbol']}: {TREND[view['verdict']]}"
    if "average" not in evidence:
        return line
    distance = f"{evidence['distance'] * 100:+.1f}".replace(".", ",")
    return (
        f"{line}. Giá {_thousands(evidence['adj_close'])}, "
        f"MA{evidence['average_days']} {_thousands(evidence['average'])} ({distance}%)"
    )


def _refusal(response: httpx.Response) -> str:
    """Telegram's own explanation, such as "Bad Request: chat not found"."""
    try:
        return str(response.json()["description"])
    except (ValueError, KeyError, TypeError):
        return f"HTTP {response.status_code}"


def _thousands(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.strip().removeprefix("export ").partition("=") for line in _lines(path))
    return {name.strip(): value.strip().strip("\"'") for name, _, value in pairs}


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if "=" in line]
