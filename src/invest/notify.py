"""Telegram messages, in Vietnamese because their only reader is."""

import json
import os
import re
from pathlib import Path

import httpx

from invest.store import Row

CONFIG_FILE = Path.home() / ".config" / "invest" / "telegram.env"
TOKEN, CHAT = "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"
SITE = "DASHBOARD_URL"  # optional: without it, messages have no links

MAX_LENGTH = 4000  # Telegram refuses messages over 4096 characters

# In the order a message shows them.
STATES = {
    "act": "🟢 Xem kỹ ngay",
    "watch": "🟡 Theo dõi",
    "expensive": "🟠 Đã đắt",
    "failed": "🔴 Bỏ qua, trượt tiêu chí",
    "no_data": "⚪ Chưa đủ dữ liệu",
}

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
        site: str | None = None,
    ):
        self._token = token
        self._chat = chat
        self._site = site
        self._http = httpx.Client(timeout=30, transport=transport)

    @classmethod
    def from_config(cls, path: Path = CONFIG_FILE) -> "Telegram":
        values = _read_env_file(path)
        token = os.environ.get(TOKEN) or values.get(TOKEN)
        chat = os.environ.get(CHAT) or values.get(CHAT)
        if not token or not chat:
            raise NotifyError(f"set {TOKEN} and {CHAT}, in the environment or in {path}")
        return cls(token, chat, site=os.environ.get(SITE) or values.get(SITE))

    def send(self, text: str) -> None:
        for part in split(text):
            self._send(part)

    def _send(self, text: str) -> None:
        # The URL holds the token and httpx puts URLs in its errors, so none may escape.
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        message = {
            "chat_id": self._chat,
            "text": text,
            "entities": links(text, self._site) if self._site else [],
            "link_preview_options": {"is_disabled": True},
        }
        try:
            response = self._http.post(url, json=message)
        except httpx.HTTPError as error:
            raise NotifyError(f"Telegram: {type(error).__name__}") from None
        if response.status_code != 200:
            raise NotifyError(f"Telegram: {_refusal(response)}")


def links(text: str, site: str) -> list[dict]:
    """Telegram's markup that opens a stock's page from its name in a `describe` line.

    Sent beside the text, so the text needs no escaping.
    """
    return [
        {
            "type": "text_link",
            "offset": _utf16_length(text[: name.start(1)]),
            "length": _utf16_length(name[1]),
            "url": f"{site.rstrip('/')}/stocks/{name[1]}",
        }
        for name in re.finditer(r"^• (\w+) ", text, re.MULTILINE)
    ]


def _utf16_length(text: str) -> int:
    """Telegram counts in UTF-16 units, where most emoji take two."""
    return len(text.encode("utf-16-le")) // 2


def split(text: str) -> list[str]:
    """Whole lines, in parts that Telegram accepts."""
    parts = [""]
    for line in text.splitlines():
        if len(parts[-1]) + len(line) + 1 > MAX_LENGTH:
            parts.append("")
        parts[-1] += line + "\n"
    return [part.rstrip("\n") for part in parts]


def report(stocks: list[dict[str, Row]]) -> str:
    """Every stock under its state: the cheapest first, or by name where no price is shown."""
    groups = []
    for state, title in STATES.items():
        members = [views for views in stocks if views["signal"]["verdict"] == state]
        if members:
            members.sort(key=_dearness)
            groups.append("\n".join([title, *map(describe, members)]))
    return "\n\n".join(groups)


def describe(views: dict[str, Row]) -> str:
    """One line for one stock, from its views."""
    view, signal = views["value"], views["signal"]
    evidence = json.loads(view["evidence"])
    match view["verdict"]:
        case "positive" | "neutral":
            details = f"{_value(evidence)}. {trend(views['technical'])}"
        case "negative":
            details = "trượt " + ", ".join(FILTERS[name] for name in evidence["failed"])
        case _:
            details = f"chưa định giá được. {trend(views['technical'])}"
    names = ", ".join(warnings(views))
    warned = f". ⚠️ {names}" if names else ""
    previous = json.loads(signal["evidence"])["previous"]
    # A state from before a rule change may no longer have a name.
    known = previous in STATES and previous != signal["verdict"]
    moved = f" (trước: {_name(previous)})" if known else ""
    return f"• {view['symbol']} {thousands(evidence['price'])}{moved}: {details}{warned}"


def warnings(views: dict[str, Row]) -> list[str]:
    """What to look at first, although it does not change the state."""
    evidence = json.loads(views["value"]["evidence"])
    names = [FILTERS[name] for name in evidence.get("warnings", [])]
    if views["signal"]["verdict"] == "act" and views["technical"]["verdict"] == "negative":
        names.append("giá đang trong xu hướng giảm")
    return names


def _name(state: str) -> str:
    return STATES[state].split(" ", 1)[1].lower()


def _dearness(views: dict[str, Row]) -> tuple[float, str]:
    signal = views["signal"]
    margin = json.loads(signal["evidence"])["margin"]
    if margin is None or signal["verdict"] == "failed":
        margin = float("-inf")
    return -margin, signal["symbol"]


def _value(evidence: dict) -> str:
    low, base, high = (thousands(evidence[f"value_{name}"]) for name in ("low", "base", "high"))
    margin = evidence["margin"]
    if margin is None:
        return "giá trị không dương"
    side = "rẻ" if margin >= 0 else "đắt"
    return f"giá trị {base} ({low}–{high}), {side} hơn {abs(margin):.0%}"


def trend(view: Row) -> str:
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


def thousands(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.strip().removeprefix("export ").partition("=") for line in _lines(path))
    return {name.strip(): value.strip().strip("\"'") for name, _, value in pairs}


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if "=" in line]
