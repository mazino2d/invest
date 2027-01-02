"""Figures and verdicts in words, in Vietnamese."""

from datetime import date, datetime

from invest.core import Config
from invest.notify import FILTERS, STATES, thousands
from invest.store import Row

UNKNOWN = "–"


def decimal(number: float, digits: int = 1) -> str:
    text = f"{number:,.{digits}f}"
    return text.translate(str.maketrans(",.", ".,")).replace("-", "−")


def percent(share: float | None, digits: int = 1) -> str:
    return UNKNOWN if share is None else f"{decimal(share * 100, digits)}%"


def billions(amount: float | None) -> str:
    return UNKNOWN if amount is None else decimal(amount / 1e9, 0)


def price(amount: float | None) -> str:
    return UNKNOWN if amount is None else thousands(amount)


def day(when: date | datetime | None) -> str:
    return UNKNOWN if when is None else f"{when:%d/%m/%Y}"


def quarter(end: date | None) -> str:
    return UNKNOWN if end is None else f"Q{(end.month + 2) // 3}/{end.year}"


def change(share: float) -> str:
    return f"{'+' if share > 0 else ''}{percent(share)}"


def gap(margin: float | None) -> str:
    """The price against the base value."""
    if margin is None:
        return "giá trị không dương"
    return f"{'rẻ' if margin >= 0 else 'đắt'} hơn {percent(abs(margin), 0)}"


# The colour beside a name says the same as the emoji in a message.
NAMES = {state: title.split(" ", 1)[1].split(",")[0] for state, title in STATES.items()}
OUTCOMES = {"pass": ("✓", "Đạt"), "warn": ("!", "Cảnh báo"), "fail": ("✕", "Trượt")}

FORMATS = {
    "percent": percent,
    "billions": billions,
    "price": price,
    "day": day,
    "quarter": quarter,
    "gap": gap,
    "change": change,
    "decimal": decimal,
}


def reason(state: str, value: Row, figures: dict) -> str:
    if state == "no_data":
        if figures["form"] not in ("bank", "company"):
            return "Chưa có cách định giá cho loại hình này (chứng khoán, bảo hiểm)."
        return f"Không đủ số liệu để định giá: {value['reason']}."
    if state == "failed":
        return f"Trượt tiêu chí: {', '.join(FILTERS[name] for name in figures['failed'])}."
    margin = figures["margin"]
    if margin is None:
        return "Đạt mọi tiêu chí, nhưng giá trị ước tính không dương."
    side = f"Đạt mọi tiêu chí. Giá {gap(margin)} so với giá trị cơ sở"
    return {
        "act": f"{side}.",
        "watch": f"{side}, chưa đủ rẻ để xem kỹ.",
        "expensive": f"{side}, cao hơn hoặc sát giá trị ở kịch bản lạc quan.",
    }[state]


def check(result: dict, config: Config) -> dict:
    """One quality filter: what it measures, the figure, the limit and how it went."""
    name, figure, limit = result["name"], result["value"], result["limit"]
    points = 0 if figure is None else figure * 100
    title, shown, wanted = {
        "roe": (
            f"Số năm ROE từ {percent(config.value.filters.roe, 0)}, trong 5 năm",
            lambda: f"{figure:.0f} năm",
            f"từ {limit:.0f} năm",
        ),
        "bad_debt": ("Nợ xấu", lambda: percent(figure), f"tối đa {percent(limit, 0)}"),
        "bad_debt_coverage": (
            "Bao phủ nợ xấu",
            lambda: percent(figure, 0),
            f"từ {percent(limit, 0)}",
        ),
        "interest_margin": (
            "NIM so với trung vị 5 năm",
            lambda: percent(figure, 0),
            f"từ {percent(limit, 0)}",
        ),
        "accrued_interest": (
            "Lãi dự thu tăng nhanh hơn tín dụng",
            lambda: f"{decimal(points, 0)} điểm %",
            f"tối đa {decimal(limit * 100, 0)} điểm %",
        ),
        "return_on_capital": (
            "ROIC trung bình 5 năm",
            lambda: percent(figure),
            f"từ {percent(limit)}",
        ),
        "net_debt": (
            "Nợ vay ròng / EBITDA",
            lambda: "không nợ ròng" if figure < 0 else f"{decimal(figure)} lần",
            f"tối đa {decimal(limit, 0)} lần",
        ),
        "interest_cover": (
            "Khả năng trả lãi vay",
            lambda: f"{decimal(figure)} lần",
            f"từ {decimal(limit, 0)} lần",
        ),
        "cash_conversion": (
            "Dòng tiền kinh doanh / lợi nhuận, 5 năm",
            lambda: percent(figure, 0),
            f"từ {percent(limit, 0)}",
        ),
    }[name]
    nothing = {"interest_cover": "không có lãi vay", "net_debt": "EBITDA không dương"}
    outcome = "pass" if result["ok"] else "warn" if result["warns_only"] else "fail"
    return {
        "title": title,
        "figure": nothing.get(name, "lợi nhuận không dương") if figure is None else shown(),
        "limit": wanted,
        "outcome": outcome,
    }
