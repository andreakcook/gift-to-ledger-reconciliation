"""The committed October 2026 sample: every story beat lands, the bridge ties, and the files are current."""

from __future__ import annotations

import csv
import filecmp
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "data" / "model"


def rows(name: str) -> list[dict[str, str]]:
    with (MODEL / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def exceptions(label: str) -> list[dict[str, str]]:
    return [r for r in rows("fact_exception.csv") if r["exception_type"] == label]


@pytest.fixture(scope="module", autouse=True)
def fresh_model(tmp_path_factory):
    """Rebuild the model into a temp folder and require it to equal the committed copy."""
    out = tmp_path_factory.mktemp("model")
    run = subprocess.run([sys.executable, "-m", "recon", "--out", str(out)], cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    committed = sorted(p.name for p in MODEL.iterdir())
    assert committed == sorted(p.name for p in out.iterdir())
    match, mismatch, errors = filecmp.cmpfiles(MODEL, out, committed, shallow=False)
    assert not mismatch and not errors, f"data/model is stale; rerun python3 -m recon ({mismatch})"


def test_generator_reproduces_the_committed_inputs(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_sample_data.py"), "--out", str(tmp_path)],
                   cwd=ROOT, check=True, capture_output=True)
    for name in ["salesforce/funds.csv", "salesforce/gifts.csv", "salesforce/allocations.csv",
                 "salesforce/soft_credits.csv", "ledger/journal_entries.csv", "budget.csv"]:
        assert filecmp.cmp(ROOT / "data" / name, tmp_path / name, shallow=False), f"{name} differs; regenerate"


def test_bridge_ties_to_the_cent_for_every_fund():
    summary = json.loads((MODEL / "run_summary.json").read_text())
    assert summary["unexplained"] == "0.00"
    by_fund: dict[str, list[dict[str, str]]] = {}
    for r in rows("fact_bridge.csv"):
        by_fund.setdefault(r["fund_code"], []).append(r)
    assert set(by_fund) == {"GEN", "EVT", "YTH", "FAM", "AQU"}
    for fund, steps in by_fund.items():
        steps.sort(key=lambda r: int(r["step_sort"]))
        assert steps[-1]["step"] == "Finance booked"
        running = sum(round(float(s["amount"]) * 100) for s in steps[:-1])
        assert running == round(float(steps[-1]["amount"]) * 100), fund
        assert next(s for s in steps if s["step"] == "Unexplained")["amount"] in ("0.00", "-0.00")


def test_fund_mismatch_scholarship_check_booked_unrestricted():
    [item] = exceptions("Fund mismatch")
    assert (item["gift_ids"], item["fund_code"], item["ledger_fund_code"]) == ("G-9001", "YTH", "GEN")


def test_short_check_deposit_names_the_150_dollar_gift():
    item = next(r for r in exceptions("Missing in ledger") if r["gift_ids"] == "G-9004")
    assert item["development_amount"] == "150.00" and "short" in item["note"]


def test_unbooked_october_22_payout_is_missing_in_ledger_for_both_funds():
    payout = [r for r in exceptions("Missing in ledger") if "G-9005" in r["gift_ids"] or "G-9006" in r["gift_ids"]]
    assert {r["fund_code"] for r in payout} == {"FAM", "GEN"}


def test_grant_booked_by_finance_is_missing_in_salesforce():
    [item] = exceptions("Missing in Salesforce")
    assert item["ledger_amount"] == "5000.00" and item["ledger_fund_code"] == "FAM"


def test_pool_pledge_gap_is_the_unbooked_balance():
    [item] = exceptions("Pledge treatment")
    assert (item["development_amount"], item["ledger_amount"], item["difference"]) == ("12000.00", "4000.00", "8000.00")


def test_donor_advised_gift_soft_credit_is_flagged():
    [item] = exceptions("Soft credit")
    assert item["gift_ids"] == "G-9003" and item["difference"] == "1000.00"


def test_timing_runs_both_directions_and_is_watch_status():
    timing = exceptions("Timing")
    assert any(float(r["difference"]) > 0 for r in timing), "gifts deposited after month end"
    assert any(float(r["difference"]) < 0 for r in timing), "September gifts deposited in October"
    assert {r["status"] for r in timing} == {"Watch"}


def test_every_in_period_line_is_accounted_for():
    for name in ["fact_gift_line.csv", "fact_ledger_line.csv"]:
        for r in rows(name):
            if r["in_period"] == "1":
                assert r["recon_status"] != "Other month, not matched", (name, r["line_id"])
                assert r["match_id"] or r["exception_id"], (name, r["line_id"])


def test_month_end_routine_lists_every_exception_type_and_owner():
    from recon import rules
    doc = (ROOT / "docs" / "month-end-routine.md").read_text(encoding="utf-8")
    for rule in rules.RULES:
        assert rule.label in doc and rule.owner in doc, rule.label
