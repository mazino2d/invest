"""Telegram messages, in Vietnamese because their only reader is."""

import json
import os
from pathlib import Path

import httpx

from invest.store import Row

CONFIG_FILE = Path.home() / ".config" / "invest" / "telegram.env"
TOKEN, CHAT = "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"

MAX_LENGTH = 4000  # Telegram refuses messages over 4096 characters

FILTERS = {
    "roe": "ROE",
    "bad_debt": "nợ xấu",
    "bad_debt_coverage": "bao phủ nợ xấu",
    "interest_margin": "NIM",
    "accrued_interest": "lãi dự thu",
    "return_on_capital": "ROIC",
    "net_debt": "nợ vay",
    "interest_cover": "trả lãi vay",
    "cash_conversion": "dòng tiền",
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
        for part in split(text):
            self._send(part)

    def _send(self, text: str) -> None:
        # The URL holds the token and httpx puts URLs in its errors, so none may escape.
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        try:
            response = self._http.post(url, json={"chat_id": self._chat, "text": text})
        except httpx.HTTPError as error:
            raise NotifyError(f"Telegram: {type(error).__name__}") from None
        if response.status_code != 200:
            raise NotifyError(f"Telegram: {_refusal(response)}")


def split(text: str) -> list[str]:
    """Whole lines, in parts that Telegram accepts."""
    parts = [""]
    for line in text.splitlines():
        if len(parts[-1]) + len(line) + 1 > MAX_LENGTH:
            parts.append("")
        parts[-1] += line + "\n"
    return [part.rstrip("\n") for part in parts]


def describe(views: dict[str, Row]) -> str:
    """One line for one stock, from its value and technical views."""
    view = views["value"]
    evidence = json.loads(view["evidence"])
    start = f"{view['symbol']} {_thousands(evidence['price'])}"
    trend = _trend(views["technical"])
    warnings = ", ".join(FILTERS[name] for name in evidence.get("warnings", []))
    warned = f". ⚠️ {warnings}" if warnings else ""
    match view["verdict"]:
        case "positive":
            return f"🟢 {start}: tốt và rẻ, {_value(evidence)}. {trend}{warned}"
        case "neutral":
            return f"🟡 {start}: tốt, chưa đủ rẻ, {_value(evidence)}. {trend}{warned}"
        case "negative":
            failed = ", ".join(FILTERS[name] for name in evidence["failed"])
            return f"🔴 {start}: trượt {failed}{warned}"
        case _:
            return f"⚪ {start}: chưa định giá được. {trend}"


def _value(evidence: dict) -> str:
    low, base, high = (_thousands(evidence[f"value_{name}"]) for name in ("low", "base", "high"))
    margin = evidence["margin"]
    if margin is None:
        return "giá trị không dương"
    side = "rẻ" if margin >= 0 else "đắt"
    return f"giá trị {base} ({low}–{high}), {side} hơn {abs(margin):.0%}"


def _trend(view: Row) -> str:
    evidence = json.loads(view["evidence"])
    if "average" not in evidence:
        return "Chưa đủ giá để xét xu hướng"
    name = "Xu hướng ổn" if view["verdict"] == "positive" else "Xu hướng gãy"
    distance = f"{evidence['distance'] * 100:+.0f}%"
    return f"{name}, {distance} so với MA{evidence['average_days']}"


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
