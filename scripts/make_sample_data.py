#!/usr/bin/env python3
"""Build the fictional Riverbend gift and ledger files for the October 2026 close.

Writes, with a fixed seed so every run is identical:
  data/salesforce/funds.csv          the five funds and their accounting class
  data/salesforce/gifts.csv          gifts (Opportunity) as Salesforce exports them
  data/salesforce/allocations.csv    fund allocations per gift (Gift_Allocation__c)
  data/salesforce/soft_credits.csv   soft credits (Soft_Credit__c)
  data/ledger/journal_entries.csv    the general ledger journal export, debits and credits by class
  data/budget.csv                    the October contribution budget by fund

Routine gifts are random. The story beats (listed in the README) are planted on purpose so the
matcher has something real to find. Donors are the households in data/households.csv, a copy
of the IDs and names from the shared fictional riverbend-demo-data set, so gifts link to the same
household Accounts the other Riverbend demos load.

Usage:
    python3 scripts/make_sample_data.py
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261031
PERIOD_START = dt.date(2026, 10, 1)
PERIOD_END = dt.date(2026, 10, 31)
FIRST_GIFT_DAY = dt.date(2026, 9, 28)  # late-September gifts land in the October ledger

FUNDS = [
    # fund_code, fund_name, restriction, gl_class, gl_account, october_budget
    ("GEN", "Annual Campaign", "Unrestricted", "Unrestricted", "4010", 9000),
    ("EVT", "Fall Gala", "Unrestricted", "Special Events", "4110", 30000),
    ("YTH", "Youth Scholarship Fund", "Restricted", "Youth Scholarship", "4020", 6000),
    ("FAM", "Family Assistance Fund", "Restricted", "Family Assistance", "4020", 4000),
    ("AQU", "Lakeside Pool Renewal", "Restricted", "Pool Renewal", "4020", 15000),
]
ACCOUNT_NAMES = {
    "1010": "Operating Checking",
    "4010": "Contributions - Unrestricted",
    "4020": "Contributions - Restricted",
    "4110": "Special Event Revenue",
    "4510": "Program Fees",
    "6150": "Payment Processing Fees",
}
DAF_DONOR = ("ORG-DAF-01", "Riverbend Giving Fund (donor-advised)")


@dataclass
class Gift:
    gift_id: str
    donor_id: str
    donor_name: str
    gift_date: dt.date
    gift_type: str
    deposit_batch: str
    allocations: list[tuple[str, int]]  # (fund_code, cents)
    soft_credit: tuple[str, str, str] | None = None  # (donor_id, donor_name, role)

    @property
    def cents(self) -> int:
        return sum(c for _, c in self.allocations)


@dataclass
class JournalEntry:
    je_number: str
    date: dt.date
    memo: str
    lines: list[tuple[str, str, int, int, str]] = field(default_factory=list)  # account, class, debit, credit, line memo


def load_donors(households: Path) -> list[tuple[str, str]]:
    with households.open(newline="", encoding="utf-8") as fh:
        return [(r["household_id"], r["household_name"]) for r in csv.DictReader(fh)]


def next_business_day(day: dt.date) -> dt.date:
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def payout_date(gift_date: dt.date) -> dt.date:
    """Card gifts pay out two days later, on a business day."""
    return next_business_day(gift_date + dt.timedelta(days=2))


def check_deposit_date(gift_date: dt.date) -> dt.date:
    """Checks are deposited on the Friday of the week they arrive.

    Story beat: the week of the gala close-out (Oct 26 to 30) was deposited Monday Nov 2.
    """
    friday = gift_date + dt.timedelta(days=(4 - gift_date.weekday()) % 7)
    if friday == dt.date(2026, 10, 30):
        return dt.date(2026, 11, 2)
    return friday


def build_gifts(rng: random.Random, donors: list[tuple[str, str]]) -> list[Gift]:
    gifts: list[Gift] = []
    counter = iter(range(1, 10_000))

    def new_id() -> str:
        return f"G-{next(counter):04d}"

    def donor() -> tuple[str, str]:
        return rng.choice(donors)

    routine_funds = ["GEN"] * 12 + ["YTH"] * 3 + ["FAM"] * 3 + ["AQU"] * 2
    day = FIRST_GIFT_DAY
    while day <= PERIOD_END:
        # Online card gifts, every day of the week.
        for _ in range(rng.randint(1, 4)):
            donor_id, donor_name = donor()
            fund = rng.choice(routine_funds)
            cents = rng.choice([25, 50, 50, 100, 100, 150, 250]) * 100
            gifts.append(Gift(new_id(), donor_id, donor_name, day, "Card",
                              f"ON-{day:%Y%m%d}", [(fund, cents)]))
        # Mailed checks, business days only.
        if day.weekday() < 5:
            for _ in range(rng.randint(0, 2)):
                donor_id, donor_name = donor()
                fund = rng.choice(routine_funds)
                cents = rng.choice([100, 250, 250, 500, 1000]) * 100
                if rng.random() < 0.2:  # split between the campaign and scholarships
                    allocations = [("GEN", cents // 2), ("YTH", cents - cents // 2)]
                else:
                    allocations = [(fund, cents)]
                gifts.append(Gift(new_id(), donor_id, donor_name, day, "Check",
                                  f"CK-{check_deposit_date(day):%Y%m%d}", allocations))
            # Gala sponsorships and tickets, Oct 19 to 30.
            if dt.date(2026, 10, 19) <= day <= dt.date(2026, 10, 30):
                for _ in range(rng.randint(1, 2)):
                    donor_id, donor_name = donor()
                    cents = rng.choice([500, 1000, 1000, 2500]) * 100
                    gifts.append(Gift(new_id(), donor_id, donor_name, day, "Check",
                                      f"CK-{check_deposit_date(day):%Y%m%d}", [("EVT", cents)]))
        day += dt.timedelta(days=1)

    # Story beat: a $2,500 scholarship check, deposited on its own the next day.
    gifts.append(Gift("G-9001", *donors[7], dt.date(2026, 10, 8), "Check", "CK-20261009-MAJOR",
                      [("YTH", 250_000)]))
    # Story beat: a three-year pledge to the pool renewal; the first payment arrives the next day.
    gifts.append(Gift("G-9002", *donors[11], dt.date(2026, 10, 15), "Pledge", "",
                      [("AQU", 1_200_000)]))
    # Story beat: a donor-advised fund gift, soft-credited to the household that recommended it.
    gifts.append(Gift("G-9003", *DAF_DONOR, dt.date(2026, 10, 20), "Check", "CK-20261023",
                      [("YTH", 100_000)], soft_credit=(*donors[15], "Donor-advised fund recommender")))
    # Story beat: a $150 scholarship check that never made it onto the Oct 23 deposit.
    gifts.append(Gift("G-9004", *donors[19], dt.date(2026, 10, 21), "Check", "CK-20261023",
                      [("YTH", 15_000)]))
    # Story beat: the Oct 22 online payout was never booked, so these gifts have no deposit.
    gifts.append(Gift("G-9005", *donors[23], dt.date(2026, 10, 22), "Card", "ON-20261022",
                      [("FAM", 25_000)]))
    gifts.append(Gift("G-9006", *donors[27], dt.date(2026, 10, 22), "Card", "ON-20261022",
                      [("GEN", 10_000)]))
    gifts.sort(key=lambda g: (g.gift_date, g.gift_id))
    return gifts


def build_ledger(gifts: list[Gift]) -> list[JournalEntry]:
    fund_class = {f[0]: f[3] for f in FUNDS}
    fund_account = {f[0]: f[4] for f in FUNDS}
    deposits: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    deposit_day: dict[str, dt.date] = {}
    fees: dict[str, int] = defaultdict(int)
    for gift in gifts:
        if gift.gift_type == "Pledge":
            continue
        batch = gift.deposit_batch
        deposit_day[batch] = payout_date(gift.gift_date) if batch.startswith("ON-") else check_deposit_date(gift.gift_date)
        if batch == "CK-20261009-MAJOR":
            deposit_day[batch] = dt.date(2026, 10, 9)
        if gift.gift_id == "G-9004":
            continue  # story beat: left off the deposit
        for fund, cents in gift.allocations:
            deposits[batch][fund] += cents
        if batch.startswith("ON-"):
            fees[batch] += round(gift.cents * 0.022) + 30

    entries: list[JournalEntry] = []
    for batch in sorted(deposits, key=lambda b: (deposit_day[b], b)):
        day = deposit_day[batch]
        if batch == "ON-20261022":
            continue  # story beat: the Oct 22 online payout was never booked
        if not PERIOD_START <= day <= dt.date(2026, 11, 13):
            continue
        kind = "Online giving payout" if batch.startswith("ON-") else "Check deposit"
        je = JournalEntry("", day, f"{kind} {batch}")
        total = sum(deposits[batch].values())
        fee = fees.get(batch, 0)
        je.lines.append(("1010", "", total - fee, 0, f"{kind} {batch}"))
        if fee:
            je.lines.append(("6150", "Unrestricted", fee, 0, "Processor fees"))
        for fund in sorted(deposits[batch]):
            account, klass = fund_account[fund], fund_class[fund]
            if batch == "CK-20261009-MAJOR":
                account, klass = "4010", "Unrestricted"  # story beat: coded to the wrong fund
            je.lines.append((account, klass, 0, deposits[batch][fund], f"{kind} {batch}"))
        entries.append(je)

    # Story beat: a grant booked by finance that development has not entered yet.
    entries.append(JournalEntry("", dt.date(2026, 10, 14), "Grant deposit, Riverbend Valley Foundation", [
        ("1010", "", 500_000, 0, "Grant deposit"),
        ("4020", "Family Assistance", 0, 500_000, "Riverbend Valley Foundation grant, family assistance"),
    ]))
    # Story beat: first pledge payment. Finance booked the cash received, not the full pledge.
    entries.append(JournalEntry("", dt.date(2026, 10, 16), "Pledge payment 1 of 3, pool renewal", [
        ("1010", "", 400_000, 0, "Pledge payment"),
        ("4020", "Pool Renewal", 0, 400_000, "Pool renewal pledge, payment 1 of 3"),
    ]))
    # Out of scope for the match: program fees land in revenue too.
    for day in (dt.date(2026, 10, 5), dt.date(2026, 10, 19)):
        entries.append(JournalEntry("", day, "Program fee deposit", [
            ("1010", "", 312_500, 0, "Program fees"),
            ("4510", "Unrestricted", 0, 312_500, "Swim lesson and camp fees"),
        ]))
    entries.sort(key=lambda e: (e.date, e.memo))
    for number, entry in enumerate(entries, start=1):
        entry.je_number = f"JE-{entry.date:%Y%m}-{number:03d}"
    return entries


def money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--households", type=Path, default=ROOT / "data" / "households.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "data")
    args = parser.parse_args()

    rng = random.Random(SEED)
    gifts = build_gifts(rng, load_donors(args.households))
    entries = build_ledger(gifts)
    sf = args.out / "salesforce"

    write_csv(sf / "funds.csv", ["fund_code", "fund_name", "restriction", "gl_class"],
              [[f[0], f[1], f[2], f[3]] for f in FUNDS])
    write_csv(sf / "gifts.csv", ["gift_id", "donor_id", "donor_name", "gift_date", "amount", "gift_type", "deposit_batch"],
              [[g.gift_id, g.donor_id, g.donor_name, g.gift_date.isoformat(), money(g.cents), g.gift_type, g.deposit_batch]
               for g in gifts])
    allocation_rows = []
    for g in gifts:
        for index, (fund, cents) in enumerate(g.allocations, start=1):
            allocation_rows.append([f"{g.gift_id}-A{index}", g.gift_id, fund, money(cents)])
    write_csv(sf / "allocations.csv", ["allocation_id", "gift_id", "fund_code", "amount"], allocation_rows)
    write_csv(sf / "soft_credits.csv", ["soft_credit_id", "gift_id", "donor_id", "donor_name", "amount", "role"],
              [[f"{g.gift_id}-S1", g.gift_id, g.soft_credit[0], g.soft_credit[1], money(g.cents), g.soft_credit[2]]
               for g in gifts if g.soft_credit])
    ledger_rows = []
    for entry in entries:
        for account, klass, debit, credit, memo in entry.lines:
            ledger_rows.append([entry.je_number, entry.date.isoformat(), account, ACCOUNT_NAMES[account], klass, memo,
                                money(debit) if debit else "", money(credit) if credit else ""])
    write_csv(args.out / "ledger" / "journal_entries.csv",
              ["je_number", "date", "account_number", "account_name", "class", "memo", "debit", "credit"], ledger_rows)
    write_csv(args.out / "budget.csv", ["fund_code", "month", "budget"],
              [[f[0], "2026-10", money(f[5] * 100)] for f in FUNDS])
    print(f"Wrote {len(gifts)} gifts, {len(allocation_rows)} allocations, {len(entries)} journal entries to {args.out}")


if __name__ == "__main__":
    main()
