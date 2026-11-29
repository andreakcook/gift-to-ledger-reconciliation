"""Behavior of the matcher on small, hand-built inputs: one rule per test."""

from __future__ import annotations

import datetime as dt

import pytest

from recon import rules
from recon.match import Settings, reconcile
from recon.sources import GiftLine, LedgerLine, SoftCredit

OCT = Settings(dt.date(2026, 10, 1), dt.date(2026, 10, 31))


def gift(line_id: str, day: str, cents: int, fund: str = "GEN", batch: str = "", gift_type: str = "Check") -> GiftLine:
    return GiftLine(line_id, line_id.split("-A")[0], "HH-1", "Test Household", fund, dt.date.fromisoformat(day),
                    cents, gift_type, batch)


def entry(line_id: str, day: str, cents: int, fund: str = "GEN", memo: str = "Deposit") -> LedgerLine:
    return LedgerLine(line_id, line_id.split("-L")[0], dt.date.fromisoformat(day), "4010", fund, cents, memo)


def types(result) -> list[str]:
    return [item.rule.code for item in result.items]


def test_batch_of_gifts_matches_one_deposit_line():
    gifts = [gift("G-1-A1", "2026-10-05", 10_000, batch="CK-1"), gift("G-2-A1", "2026-10-06", 25_000, batch="CK-1")]
    result = reconcile(gifts, [entry("JE-1-L1", "2026-10-09", 35_000)], [], OCT)
    assert len(result.matches) == 1 and result.matches[0].method == "Deposit"
    assert result.items == []
    assert result.unexplained() == 0


def test_deposit_after_month_end_is_timing_with_positive_impact():
    result = reconcile([gift("G-1-A1", "2026-10-30", 50_000)], [entry("JE-1-L1", "2026-11-02", 50_000)], [], OCT)
    assert types(result) == ["TIMING"]
    assert result.items[0].impacts == {"GEN": 50_000}
    assert result.development_total() - result.ledger_total() == 50_000
    assert result.unexplained() == 0


def test_september_gift_deposited_in_october_is_timing_with_negative_impact():
    result = reconcile([gift("G-1-A1", "2026-09-29", 7_500)], [entry("JE-1-L1", "2026-10-01", 7_500)], [], OCT)
    assert types(result) == ["TIMING"]
    assert result.items[0].impacts == {"GEN": -7_500}
    assert result.unexplained() == 0


def test_wrong_fund_is_flagged_and_nets_to_zero_overall():
    result = reconcile([gift("G-1-A1", "2026-10-08", 250_000, fund="YTH")],
                       [entry("JE-1-L1", "2026-10-09", 250_000, fund="GEN")], [], OCT)
    assert types(result) == ["FUND_MISMATCH"]
    assert result.items[0].impacts == {"YTH": 250_000, "GEN": -250_000}
    assert result.unexplained("YTH") == 0 and result.unexplained("GEN") == 0


def test_short_deposit_names_the_missing_gift():
    gifts = [gift("G-1-A1", "2026-10-19", 50_000, batch="CK-9"), gift("G-2-A1", "2026-10-20", 15_000, batch="CK-9"),
             gift("G-3-A1", "2026-10-21", 25_000, batch="CK-9")]
    result = reconcile(gifts, [entry("JE-1-L1", "2026-10-23", 75_000)], [], OCT)
    assert types(result) == ["MISSING_IN_LEDGER"]
    assert [g.gift_id for g in result.items[0].gift_lines] == ["G-2"]
    assert "short" in result.items[0].note
    assert result.unexplained() == 0


def test_short_deposit_with_two_possible_gifts_asks_for_a_check():
    gifts = [gift("G-1-A1", "2026-10-19", 10_000, batch="CK-9"), gift("G-2-A1", "2026-10-20", 10_000, batch="CK-9"),
             gift("G-3-A1", "2026-10-21", 40_000, batch="CK-9")]
    result = reconcile(gifts, [entry("JE-1-L1", "2026-10-23", 50_000)], [], OCT)
    assert types(result) == ["MISSING_IN_LEDGER"]
    assert "confirm which gift" in result.items[0].note


def test_gift_with_no_deposit_is_missing_in_ledger():
    result = reconcile([gift("G-1-A1", "2026-10-12", 5_000)], [], [], OCT)
    assert types(result) == ["MISSING_IN_LEDGER"]
    assert result.items[0].impacts == {"GEN": 5_000}


def test_ledger_line_with_no_gift_is_missing_in_salesforce():
    result = reconcile([], [entry("JE-1-L1", "2026-10-14", 500_000, fund="FAM", memo="Grant deposit")], [], OCT)
    assert types(result) == ["MISSING_IN_SALESFORCE"]
    assert result.items[0].impacts == {"FAM": -500_000}


def test_reversal_in_the_ledger_is_listed_with_a_negative_amount():
    result = reconcile([], [entry("JE-1-L1", "2026-10-20", -10_000, memo="Reverse duplicate deposit")], [], OCT)
    assert types(result) == ["MISSING_IN_SALESFORCE"]
    assert result.items[0].impacts == {"GEN": 10_000}
    assert "reversal or refund" in result.items[0].note
    assert result.unexplained() == 0


def test_pledge_against_a_smaller_payment_is_a_pledge_item():
    result = reconcile([gift("G-1-A1", "2026-10-15", 1_200_000, fund="AQU", gift_type="Pledge")],
                       [entry("JE-1-L1", "2026-10-16", 400_000, fund="AQU")], [], OCT)
    assert types(result) == ["PLEDGE_TREATMENT"]
    assert result.items[0].impacts == {"AQU": 800_000}


def test_pledge_paid_in_full_is_a_match_not_an_item():
    result = reconcile([gift("G-1-A1", "2026-10-15", 300_000, gift_type="Pledge")],
                       [entry("JE-1-L1", "2026-10-16", 300_000)], [], OCT)
    assert result.items == [] and result.matches[0].method == "Pledge paid in full"


def test_pledge_with_nothing_booked_is_still_a_pledge_item():
    result = reconcile([gift("G-1-A1", "2026-10-15", 300_000, gift_type="Pledge")], [], [], OCT)
    assert types(result) == ["PLEDGE_TREATMENT"]
    assert "nothing is booked" in result.items[0].note


def test_soft_credit_is_listed_and_counted_once_in_the_bridge():
    hard = gift("G-1-A1", "2026-10-20", 100_000, fund="YTH")
    soft = SoftCredit("G-1-S1", "G-1", "HH-2", "Recommender Household", "YTH", hard.date, 100_000, "Recommender")
    result = reconcile([hard], [entry("JE-1-L1", "2026-10-23", 100_000, fund="YTH")], [soft], OCT)
    assert types(result) == ["SOFT_CREDIT"]
    assert result.development_total("YTH") == 200_000
    assert result.unexplained("YTH") == 0


def test_unmatched_items_from_other_months_are_left_for_that_month():
    result = reconcile([gift("G-1-A1", "2026-09-27", 5_000)], [entry("JE-1-L1", "2026-11-10", 9_900)], [], OCT)
    assert result.items == []


def test_early_gift_does_not_take_a_later_batch_deposit():
    # The Sept 28 gift's own deposit fell in September. It must not take the Oct 5 deposit
    # that belongs to the Oct 3 gift, even though amount and fund are the same.
    gifts = [gift("G-1-A1", "2026-09-28", 5_000, batch="ON-0928"), gift("G-2-A1", "2026-10-03", 5_000, batch="ON-1003")]
    result = reconcile(gifts, [entry("JE-1-L1", "2026-10-05", 5_000)], [], OCT)
    assert [m.gift_lines[0].gift_id for m in result.matches] == ["G-2"]
    assert result.items == []


def test_batch_named_in_the_memo_wins_a_tie():
    gifts = [gift("G-1-A1", "2026-10-19", 5_000, batch="ON-1019"), gift("G-2-A1", "2026-10-20", 5_000, batch="ON-1020")]
    ledger = [entry("JE-1-L1", "2026-10-21", 5_000, memo="Online giving payout ON-1020"),
              entry("JE-2-L1", "2026-10-22", 5_000, memo="Online giving payout ON-1019")]
    result = reconcile(gifts, ledger, [], OCT)
    pairs = {m.gift_lines[0].gift_id: m.ledger.je_number for m in result.matches}
    assert pairs == {"G-1": "JE-2", "G-2": "JE-1"}


@pytest.mark.parametrize("lag", [0, 7])
def test_deposit_lag_window_is_inclusive(lag):
    day = dt.date(2026, 10, 10)
    result = reconcile([gift("G-1-A1", day.isoformat(), 1_000)],
                       [entry("JE-1-L1", (day + dt.timedelta(days=lag)).isoformat(), 1_000)], [], OCT)
    assert result.items == []


def test_deposit_beyond_the_lag_window_does_not_match():
    result = reconcile([gift("G-1-A1", "2026-10-01", 1_000)], [entry("JE-1-L1", "2026-10-09", 1_000)], [], OCT)
    assert sorted(types(result)) == ["MISSING_IN_LEDGER", "MISSING_IN_SALESFORCE"]


def test_every_exception_type_has_an_owner_and_next_step():
    for rule in rules.RULES:
        assert rule.owner and rule.next_step
