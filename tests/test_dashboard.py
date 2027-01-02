import re
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import CONFIG, FRIDAY, bars

from invest import cli, dashboard
from invest.core import DataError
from invest.dashboard import charts, words
from invest.store import Store

EVENING = datetime(2026, 1, 9, 11, 37, tzinfo=UTC)  # 18:37 in Vietnam


@pytest.fixture
def site(world, tmp_path):
    """Build the pages and read one of them, without the markup."""
    out = tmp_path / "site"

    def read(name, raw=False):
        dashboard.build(world.store, CONFIG, out)
        page = (out / name).read_text()
        return page if raw else " ".join(re.sub(r"<[^>]+>", " ", page).split())

    return read


def test_overview_groups_stocks_by_state(world, site):
    world.market["AAA"] = bars(7, 7, 7, 7)
    world.run(EVENING)
    page = site("index.html")
    assert "Giá ngày 09/01/2026" in page
    assert page.index("Xem kỹ ngay AAA rẻ hơn") < page.index("BBB")
    assert "Mới đổi trạng thái" not in page  # a first state is not a change
    assert 'href="stocks/AAA.html"' in site("index.html", raw=True)


def test_stock_pages_explain_the_state(world, site):
    world.run(EVENING)
    bank, company = site("stocks/AAA.html"), site("stocks/BBB.html")
    assert "✓ Nợ xấu Đạt, cần tối đa 2% 1,0%" in bank
    assert "✓ Số năm ROE từ 15%, trong 5 năm Đạt, cần từ 4 năm 5 năm" in bank
    assert "Xem kỹ khi dưới" in bank
    assert "Q3/2025 1,00% 150% 3,00%" in bank
    assert "Năm Lợi nhuận ROE 2024 200 20,0%" in bank
    assert "✓ Nợ vay ròng / EBITDA Đạt, cần tối đa 3 lần không nợ ròng" in company
    assert "Năm Lợi nhuận Doanh thu ROE 2024 200 2.000 20,0%" in company
    assert "Chất lượng ngân hàng" not in company


def test_a_failed_stock_shows_no_price_to_wait_for(world, site):
    world.ratios["AAA"]["BAD_LOANS_RATIO_AQ"] = 0.05
    world.run(EVENING)
    assert "AAA nợ xấu 10.500" in site("index.html")
    page = site("stocks/AAA.html")
    assert "✕ Nợ xấu Trượt, cần tối đa 2% 5,0%" in page
    assert "Chỉ để tham khảo, vì mã trượt tiêu chí" in page
    assert "Xem kỹ khi dưới" not in page


def test_changes_are_listed_on_both_pages(world, site):
    world.market["AAA"] = bars(12, 12, 12, 12)
    world.run(EVENING)
    monday = FRIDAY + timedelta(days=3)
    world.market["AAA"] = bars(12, 12, 12, 12, 11, 10, 9, last=monday)
    world.run(EVENING + timedelta(days=3))
    assert "Mới đổi trạng thái AAA Theo dõi → Xem kỹ ngay 12/01" in site("index.html")
    history = "Xem kỹ ngay 12/01/2026 9.000 Theo dõi 09/01/2026 12.000"
    assert history in site("stocks/AAA.html")


def test_states_of_an_older_rule_are_left_out(world, site):
    world.run(EVENING)
    old = world.store.views("signal", FRIDAY)[0]
    before = old | {"date": FRIDAY - timedelta(days=1), "verdict": "skip", "rule_version": 1}
    world.store.save_view(before)
    assert "08/01/2026" not in site("stocks/AAA.html").split("Lịch sử trạng thái")[1]


def test_a_stock_that_could_not_be_updated_says_so(world, site):
    world.run(EVENING)
    monday = FRIDAY + timedelta(days=3)
    world.market = {"AAA": None, "BBB": bars(20, 20, 20, 19, 19, 19, 19, last=monday)}
    world.run(EVENING + timedelta(days=3))
    assert "Số liệu của mã này dừng ở ngày 09/01/2026" in site("stocks/AAA.html")
    assert "dừng ở ngày" not in site("stocks/BBB.html")
    assert "giá 09/01/2026" in site("index.html")
    assert "AAA: " in site("data.html") and "HTTP 403" in site("data.html")
    assert "⚠ 09/01/2026" in site("data.html")


def test_a_stock_without_any_data_still_has_a_page(world, site):
    world.market["AAA"] = None
    world.run(EVENING)
    assert "Chưa có nhận định 1 mã AAA" in site("index.html")
    assert "Chưa có nhận định theo quy tắc hiện tại" in site("stocks/AAA.html")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda w: w.lines.update(AAA={401: {12700: 1.0}}), "Chưa có cách định giá"),
        (lambda w: w.ratios["AAA"].pop("OUTSTANDING_SHARES"), "missing shares"),
    ],
)
def test_stocks_without_a_value_say_why(world, site, change, reason):
    change(world)
    world.run(EVENING)
    assert reason in site("stocks/AAA.html")


def test_a_stock_that_left_the_index_loses_its_page(world, site, tmp_path):
    world.run(EVENING)
    site("index.html")
    world.members = ["BBB", "CCC"]
    world.market["CCC"], world.lines["CCC"] = world.market["AAA"], world.lines["AAA"]
    world.ratios["CCC"] = world.ratios["AAA"]
    world.run(EVENING)
    site("index.html")
    assert {path.stem for path in (tmp_path / "site" / "stocks").iterdir()} == {"BBB", "CCC"}


def test_text_from_the_source_cannot_become_markup(world, site):
    world.run(EVENING)
    world.store.save_run(EVENING, ["<script>alert(1)</script>"])
    assert "<script>alert" not in site("data.html", raw=True)


def test_pages_load_nothing_from_elsewhere(world, site, tmp_path):
    world.run(EVENING)
    site("index.html")
    for path in (tmp_path / "site").rglob("*.*"):
        assert "//" not in re.sub(r"(?m)^\s*//.*$|; //.*$", "", path.read_text()), path.name


def test_charts_cover_their_span_and_end_on_the_last_day():
    last = date(2026, 1, 9)
    rows = [{"date": last - timedelta(days=i), "adj_close": 10_000.0 + i} for i in range(3000)][
        ::-1
    ]
    year, years = charts.prices(rows, 200)
    assert (year["title"], year["low"], year["high"]) == ("1 năm", 10_000, 10_365)
    assert years["high"] == 10_000 + 5 * 365
    for chart in (year, years):
        assert '"09/01/2026", "10.000", "10.100"]]' in chart["readout"]
        for place in re.findall(r"[\d.]+,([\d.]+)", chart["price"] + " " + chart["average"]):
            assert charts.TOP <= float(place) <= charts.HEIGHT - charts.BOTTOM


def test_stocks_on_the_overview_share_one_scale():
    cheap = ({"value_low": 90, "value_base": 100, "value_high": 120, "price": 50}, 70)
    dear = ({"value_low": 900, "value_base": 1000, "value_high": 1100, "price": 2000}, 700)
    ends = charts.scale_ends([cheap, dear])
    first, second = (charts.value_scale(*stock, ends) for stock in (cheap, dear))
    assert first["base"] == second["base"] and first["buy_below"] == second["buy_below"]
    assert 0 < first["price"] < first["low"] < second["high"] < second["price"] < charts.WIDTH


def test_a_spark_skips_unknown_quarters():
    assert charts.spark([None, 1.0]) is None
    assert charts.spark([2.0, None, 1.0]) == {"line": "4.0,4.0 96.0,28.0", "end": (96.0, 28.0)}


def test_a_short_or_flat_history_can_be_drawn():
    flat = [{"date": FRIDAY - timedelta(days=i), "adj_close": 10_000.0} for i in (1, 0)]
    chart = charts.prices(flat, 200)[0]
    assert chart["average"] == "" and "–" in chart["readout"]
    assert charts.prices(flat[:1], 200) == []


def test_a_negative_price_change_reads_as_expensive():
    assert words.gap(-0.5) == "đắt hơn 50%" and words.gap(None) == "giá trị không dương"
    assert words.decimal(-1234.5) == "−1.234,5"


def test_command_refuses_a_public_place_and_an_empty_store(tmp_path, capsys):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(SystemExit):
        cli.main(["dashboard", "--data", str(tmp_path), "--out", str(tmp_path / "repo" / "site")])
    assert cli.main(["dashboard", "--data", str(tmp_path), "--out", str(tmp_path / "site")]) == 1
    with pytest.raises(DataError):
        dashboard.build(Store(tmp_path), CONFIG, tmp_path / "site")
