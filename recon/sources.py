"""Read the Salesforce export and the general ledger export into typed lines.

Money is held as integer cents so totals tie exactly. Any row that cannot be read fails loudly
with the file and row number; nothing is skipped silently.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path


class SourceError(ValueError):
    """Raised when an input file is missing a column or holds a value that cannot be read."""


@dataclass(frozen=True)
class Fund:
    code: str
    name: str
    restriction: str
    gl_class: str


@dataclass(frozen=True)
class GiftLine:
    """One fund allocation of one gift: the grain development reports on."""
    line_id: str
    gift_id: str
    donor_id: str
    donor_name: str
    fund: str
    date: dt.date
    cents: int
    gift_type: str
    batch: str


@dataclass(frozen=True)
class SoftCredit:
    soft_credit_id: str
    gift_id: str
    donor_id: str
    donor_name: str
    fund: str
    date: dt.date
    cents: int
    role: str


@dataclass(frozen=True)
class LedgerLine:
    """One contribution revenue line of a journal entry, by fund."""
    line_id: str
    je_number: str
    date: dt.date
    account: str
    fund: str
    cents: int  # credit minus debit, so revenue is positive and a reversal is negative
    memo: str


def to_cents(raw: str, where: str) -> int:
    if raw is None or raw.strip() == "":
        return 0
    try:
        value = Decimal(raw.strip().replace(",", ""))
    except InvalidOperation as exc:
        raise SourceError(f"{where}: '{raw}' is not an amount") from exc
    cents = value * 100
    if cents != cents.to_integral_value():
        raise SourceError(f"{where}: '{raw}' has fractions of a cent")
    return int(cents)


def to_date(raw: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(raw.strip())
    except (AttributeError, ValueError) as exc:
        raise SourceError(f"{where}: '{raw}' is not a YYYY-MM-DD date") from exc


def read_rows(path: Path, required: list[str]) -> list[tuple[str, dict[str, str]]]:
    if not path.exists():
        raise SourceError(f"{path}: file not found")
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise SourceError(f"{path}: missing column(s) {', '.join(missing)}")
        return [(f"{path.name} row {n}", row) for n, row in enumerate(reader, start=2)]


def read_funds(path: Path) -> dict[str, Fund]:
    funds = {}
    for _, row in read_rows(path, ["fund_code", "fund_name", "restriction", "gl_class"]):
        funds[row["fund_code"]] = Fund(row["fund_code"], row["fund_name"], row["restriction"], row["gl_class"])
    return funds


def read_salesforce(folder: Path, funds: dict[str, Fund]) -> tuple[list[GiftLine], list[SoftCredit]]:
    gifts = {row["gift_id"]: (where, row) for where, row in read_rows(
        folder / "gifts.csv", ["gift_id", "donor_id", "donor_name", "gift_date", "amount", "gift_type", "deposit_batch"])}
    lines: list[GiftLine] = []
    allocated: dict[str, int] = {}
    gift_fund: dict[str, str] = {}
    for where, row in read_rows(folder / "allocations.csv", ["allocation_id", "gift_id", "fund_code", "amount"]):
        if row["gift_id"] not in gifts:
            raise SourceError(f"{where}: gift {row['gift_id']} is not in gifts.csv")
        if row["fund_code"] not in funds:
            raise SourceError(f"{where}: fund {row['fund_code']} is not in funds.csv")
        gift_where, gift = gifts[row["gift_id"]]
        cents = to_cents(row["amount"], where)
        allocated[row["gift_id"]] = allocated.get(row["gift_id"], 0) + cents
        gift_fund.setdefault(row["gift_id"], row["fund_code"])
        lines.append(GiftLine(row["allocation_id"], row["gift_id"], gift["donor_id"], gift["donor_name"],
                              row["fund_code"], to_date(gift["gift_date"], gift_where), cents,
                              gift["gift_type"], gift["deposit_batch"].strip()))
    for gift_id, (where, gift) in gifts.items():
        if allocated.get(gift_id, 0) != to_cents(gift["amount"], where):
            raise SourceError(f"{where}: gift {gift_id} amount {gift['amount']} does not equal its allocations "
                              f"({allocated.get(gift_id, 0) / 100:.2f}). Fix the allocation in Salesforce first.")

    soft_credits: list[SoftCredit] = []
    soft_path = folder / "soft_credits.csv"
    if soft_path.exists():
        for where, row in read_rows(soft_path, ["soft_credit_id", "gift_id", "donor_id", "donor_name", "amount", "role"]):
            if row["gift_id"] not in gifts:
                raise SourceError(f"{where}: gift {row['gift_id']} is not in gifts.csv")
            gift_where, gift = gifts[row["gift_id"]]
            soft_credits.append(SoftCredit(row["soft_credit_id"], row["gift_id"], row["donor_id"], row["donor_name"],
                                           gift_fund[row["gift_id"]], to_date(gift["gift_date"], gift_where),
                                           to_cents(row["amount"], where), row["role"]))
    return lines, soft_credits


def read_ledger(path: Path, funds: dict[str, Fund], revenue_accounts: list[str]) -> list[LedgerLine]:
    class_to_fund = {fund.gl_class: fund.code for fund in funds.values()}
    lines: list[LedgerLine] = []
    seen: dict[str, int] = {}
    for where, row in read_rows(path, ["je_number", "date", "account_number", "class", "memo", "debit", "credit"]):
        if row["account_number"] not in revenue_accounts:
            continue
        if row["class"] not in class_to_fund:
            raise SourceError(f"{where}: class '{row['class']}' on a contribution account does not map to a fund")
        seen[row["je_number"]] = seen.get(row["je_number"], 0) + 1
        cents = to_cents(row["credit"], where) - to_cents(row["debit"], where)
        lines.append(LedgerLine(f"{row['je_number']}-L{seen[row['je_number']]}", row["je_number"],
                                to_date(row["date"], where), row["account_number"],
                                class_to_fund[row["class"]], cents, row["memo"]))
    return lines
