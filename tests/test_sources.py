"""Input checks fail loudly with the file and row, before any matching runs."""

from __future__ import annotations

from pathlib import Path

import pytest

from recon.sources import SourceError, read_funds, read_ledger, read_salesforce, to_cents

FUNDS = "fund_code,fund_name,restriction,gl_class\nGEN,Annual Campaign,Unrestricted,Unrestricted\n"
GIFTS_HEADER = "gift_id,donor_id,donor_name,gift_date,amount,gift_type,deposit_batch\n"
ALLOC_HEADER = "allocation_id,gift_id,fund_code,amount\n"
LEDGER_HEADER = "je_number,date,account_number,account_name,class,memo,debit,credit\n"


def write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def funds(tmp_path):
    return read_funds(write(tmp_path, "funds.csv", FUNDS))


def test_amounts_become_exact_cents():
    assert to_cents("1,250.10", "x") == 125_010
    assert to_cents("", "x") == 0


@pytest.mark.parametrize("bad", ["12.345", "ten"])
def test_unreadable_amounts_fail(bad):
    with pytest.raises(SourceError):
        to_cents(bad, "gifts.csv row 2")


def test_allocations_must_add_up_to_the_gift(tmp_path, funds):
    write(tmp_path, "gifts.csv", GIFTS_HEADER + "G-1,HH-1,Test,2026-10-01,100.00,Check,CK-1\n")
    write(tmp_path, "allocations.csv", ALLOC_HEADER + "G-1-A1,G-1,GEN,60.00\n")
    with pytest.raises(SourceError, match="does not equal its allocations"):
        read_salesforce(tmp_path, funds)


def test_allocation_to_an_unknown_fund_fails(tmp_path, funds):
    write(tmp_path, "gifts.csv", GIFTS_HEADER + "G-1,HH-1,Test,2026-10-01,100.00,Check,CK-1\n")
    write(tmp_path, "allocations.csv", ALLOC_HEADER + "G-1-A1,G-1,XYZ,100.00\n")
    with pytest.raises(SourceError, match="fund XYZ"):
        read_salesforce(tmp_path, funds)


def test_missing_column_fails(tmp_path, funds):
    write(tmp_path, "gifts.csv", "gift_id,amount\nG-1,5\n")
    write(tmp_path, "allocations.csv", ALLOC_HEADER)
    with pytest.raises(SourceError, match="missing column"):
        read_salesforce(tmp_path, funds)


def test_ledger_keeps_contribution_accounts_and_nets_debits(tmp_path, funds):
    path = write(tmp_path, "je.csv", LEDGER_HEADER
                 + "JE-1,2026-10-02,1010,Checking,,Deposit,100.00,\n"
                 + "JE-1,2026-10-02,4010,Contributions,Unrestricted,Deposit,,100.00\n"
                 + "JE-2,2026-10-03,4010,Contributions,Unrestricted,Reverse,25.00,\n")
    lines = read_ledger(path, funds, ["4010"])
    assert [(line.line_id, line.cents) for line in lines] == [("JE-1-L1", 10_000), ("JE-2-L1", -2_500)]


def test_unmapped_class_on_a_contribution_account_fails(tmp_path, funds):
    path = write(tmp_path, "je.csv", LEDGER_HEADER + "JE-1,2026-10-02,4010,Contributions,Mystery,Deposit,,5.00\n")
    with pytest.raises(SourceError, match="does not map to a fund"):
        read_ledger(path, funds, ["4010"])
