import copy
import json
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from conftest import BANK, COMPANY, CONFIG, FRIDAY

from invest import value
from invest.core import DataError, Scenario
from invest.ingest import fundamentals

NOW = datetime(2026, 1, 9, 12, tzinfo=UTC)
FLAT = Scenario(
    cost_of_equity=0.10,
    cost_of_capital=0.10,
    growth_cap=0.1,
    terminal_growth=0.0,
    terminal_roe_spread=0.0,
)


def assess(world, symbol, price=10_000.0, day=FRIDAY):
    client = world.client()
    statements = fundamentals.fetch_statements(client, symbol, NOW)
    ratios = fundamentals.fetch_ratios(client, symbol, statements[0]["form"], NOW)
    prices = [{"date": day, "close": price}]
    view = value.view(symbol, prices, statements, ratios, CONFIG.value, NOW)
    return view, json.loads(view["evidence"])


def change(lines, model, **figures):
    lines = copy.deepcopy(lines)
    lines[model] |= {int(item[1:]): figure for item, figure in figures.items()}
    return lines


def test_a_bank_earning_its_cost_of_equity_is_worth_its_book():
    assert value.residual_income(1000, 0.10, FLAT, 0.8, 10) == pytest.approx(1000)


def test_residual_income_by_hand():
    # One year: 20% on 1000 is 100 above cost, a year away. Nothing extra afterwards.
    assert value.residual_income(1000, 0.20, FLAT, 0.8, 1) == pytest.approx(1000 + 100 / 1.1)


def test_profit_without_growth_is_a_perpetuity():
    assert value.cash_flow_value(100, 0.0, 0.2, FLAT, 10) == pytest.approx(1000)


def test_growth_adds_value_only_above_the_cost_of_capital():
    flat = value.cash_flow_value(100, 0.0, 0.10, FLAT, 10)
    assert value.cash_flow_value(100, 0.1, 0.30, FLAT, 10) > flat * 1.1
    assert value.cash_flow_value(100, 0.1, 0.10, FLAT, 10) == pytest.approx(flat, rel=0.05)
    assert value.cash_flow_value(-5, 0.1, 0.30, FLAT, 10) == 0


def test_good_bank_is_judged_by_its_price(world):
    view, evidence = assess(world, "AAA", price=5_000)
    assert view["verdict"] == "positive"
    assert evidence["value_low"] < evidence["value_base"] < evidence["value_high"]
    assert evidence["margin"] == pytest.approx(1 - 5_000 / evidence["value_base"], abs=1e-4)
    assert evidence["price_to_book"] == 0.5 and evidence["price_to_book_median"] == 2
    assert assess(world, "AAA", price=evidence["value_base"])[0]["verdict"] == "neutral"


@pytest.mark.parametrize(
    ("ratio", "figure", "failed"),
    [
        ("BAD_LOANS_RATIO_AQ", 0.021, "bad_debt"),
        ("PROVISION_BAD_LOANS_AQ", 0.9, "bad_debt_coverage"),
    ],
)
def test_bank_ratio_filters(world, ratio, figure, failed):
    world.ratios["AAA"][ratio] = figure
    view, evidence = assess(world, "AAA", price=1)
    assert view["verdict"] == "negative" and evidence["failed"] == [failed]


def test_fast_growing_accrued_interest_only_warns(world):
    client = world.client()
    statements = fundamentals.fetch_statements(client, "AAA", NOW)
    for row in statements:
        if row["item"] == value.ACCRUED_INTEREST and row["period_end"] == date(2025, 9, 30):
            row["value"] *= 1.5
    ratios = fundamentals.fetch_ratios(client, "AAA", "bank", NOW)
    prices = [{"date": FRIDAY, "close": 5_000.0}]
    view = value.view("AAA", prices, statements, ratios, CONFIG.value, NOW)
    evidence = json.loads(view["evidence"])
    assert view["verdict"] == "positive"
    assert evidence["warnings"] == ["accrued_interest"] and evidence["failed"] == []


def test_low_return_on_equity_fails(world):
    world.lines["AAA"] = change(BANK, 102, _23000=140e9)
    assert assess(world, "AAA", price=1)[1]["failed"] == ["roe"]


@pytest.mark.parametrize(
    ("model", "figures", "failed"),
    [
        (1, {"_13110": 1_500e9}, ["return_on_capital", "net_debt"]),
        (2, {"_22510": 61e9}, ["interest_cover"]),
        (3, {"_32000": 150e9}, ["cash_conversion"]),
    ],
)
def test_company_filters(world, model, figures, failed):
    world.lines["BBB"] = change(COMPANY, model, **figures)
    assert assess(world, "BBB", price=1)[1]["failed"] == failed


def test_debt_lowers_and_cash_raises_the_value_of_a_company(world):
    base = assess(world, "BBB")[1]["value_base"]
    world.lines["BBB"] = change(COMPANY, 1, _11100=400e9)
    assert assess(world, "BBB")[1]["value_base"] == pytest.approx(base + 1000, abs=1)


def test_minority_interest_does_not_belong_to_shareholders(world):
    world.lines["AAA"] = change(BANK, 101, _14240=500e9)
    assert assess(world, "AAA", price=5_000)[1]["price_to_book"] == 1


@pytest.mark.parametrize(
    ("prepare", "missing"),
    [
        (lambda w: w.lines.update(AAA={89: BANK[101]}), "valuation method"),
        (lambda w: w.ratios["AAA"].update(OUTSTANDING_SHARES=None), "shares"),
        (lambda w: w.lines.update(AAA={101: BANK[101], 103: BANK[103]}), "income line"),
    ],
)
def test_missing_figures_give_no_verdict(world, prepare, missing):
    prepare(world)
    view, _ = assess(world, "AAA")
    assert view["verdict"] == "no_data" and missing in view["reason"]


def test_old_reports_give_no_verdict(world):
    view, _ = assess(world, "AAA", day=date(2026, 6, 1))
    assert view["verdict"] == "no_data" and "reports after" in view["reason"]


def test_changed_figures_are_kept_as_new_versions(world):
    client = world.client()
    first = fundamentals.fetch_statements(client, "AAA", NOW)
    assert fundamentals.merge(first, first) == first
    world.lines["AAA"] = change(BANK, 102, _23003=201e9)
    both = fundamentals.merge(first, fundamentals.fetch_statements(client, "AAA", NOW))
    assert len(both) == len(first) + 6 + 11  # one line, in every year and quarter
    key = ("annual", date(2024, 12, 31), "income", 23003)
    assert fundamentals.latest(both)[key] == 201e9


def test_refuses_a_balance_sheet_that_does_not_add_up(world):
    world.lines["AAA"] = change(BANK, 101, _13000=1)
    with pytest.raises(DataError, match="does not add up"):
        fundamentals.fetch_statements(world.client(), "AAA", NOW)


def test_scenarios_are_ordered_from_cautious_to_hopeful():
    rule = CONFIG.value
    assert rule.low.cost_of_equity > rule.base.cost_of_equity > rule.high.cost_of_equity
    for scenario in (rule.low, rule.base, rule.high):
        assert scenario.terminal_growth < min(scenario.cost_of_equity, scenario.cost_of_capital)
    assert replace(rule, version=2).filters == rule.filters
