#!/usr/bin/env python3
"""Export gifts, fund allocations and soft credits from Salesforce in the shape the matcher reads.

Read only: this script only runs SOQL queries. It writes funds.csv, gifts.csv, allocations.csv and
soft_credits.csv for gifts dated from a week before the period through its last day (the matcher
needs the late gifts from the month before to spot timing items).

Usage:
    python3 scripts/export_salesforce.py --org <alias> --period 2026-10 --out exports/2026-10
    python3 -m recon --period 2026-10 --salesforce exports/2026-10
"""

from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sf_rest import SalesforceClient, SalesforceError  # noqa: E402

LOOKBACK_DAYS = 7  # keep in step with lookback_days in config/recon.json


def write(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def money(value: float | None) -> str:
    return f"{(value or 0):.2f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--org", required=True, help="sf CLI alias")
    parser.add_argument("--period", required=True, help="YYYY-MM")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    year, month = (int(part) for part in args.period.split("-"))
    start = dt.date(year, month, 1) - dt.timedelta(days=LOOKBACK_DAYS)
    end = dt.date(year, month, calendar.monthrange(year, month)[1])

    def gifts_in_window(prefix: str = "") -> str:
        """Won gifts with a gift type (other Opportunities in the org are not gifts) in the date window."""
        return (f"{prefix}IsWon = true AND {prefix}Gift_Type__c != null AND {prefix}CloseDate >= {start.isoformat()} "
                f"AND {prefix}CloseDate <= {end.isoformat()}")

    client = SalesforceClient(args.org)
    args.out.mkdir(parents=True, exist_ok=True)

    funds = client.query("SELECT Fund_Code__c, Name, Restriction__c, GL_Class__c FROM Fund__c ORDER BY Fund_Code__c")
    write(args.out / "funds.csv", ["fund_code", "fund_name", "restriction", "gl_class"],
          [[f["Fund_Code__c"], f["Name"], f["Restriction__c"], f["GL_Class__c"]] for f in funds])

    gifts = client.query(
        "SELECT Id, Dataset_Id__c, AccountId, Account.Dataset_Id__c, Account.Name, CloseDate, Amount, "
        f"Gift_Type__c, Deposit_Batch__c FROM Opportunity WHERE {gifts_in_window()} ORDER BY CloseDate, Id")
    key = {g["Id"]: g["Dataset_Id__c"] or g["Id"] for g in gifts}

    def donor_id(account: dict | None, fallback: str | None) -> str:
        return (account or {}).get("Dataset_Id__c") or fallback or ""

    write(args.out / "gifts.csv",
          ["gift_id", "donor_id", "donor_name", "gift_date", "amount", "gift_type", "deposit_batch"],
          [[key[g["Id"]], donor_id(g["Account"], g["AccountId"]), (g["Account"] or {}).get("Name", ""),
            g["CloseDate"], money(g["Amount"]), g["Gift_Type__c"] or "", g["Deposit_Batch__c"] or ""] for g in gifts])

    allocations = client.query(
        "SELECT Id, Dataset_Id__c, Gift__c, Fund__r.Fund_Code__c, Amount__c FROM Gift_Allocation__c "
        f"WHERE {gifts_in_window('Gift__r.')} ORDER BY Gift__c, Name")
    write(args.out / "allocations.csv", ["allocation_id", "gift_id", "fund_code", "amount"],
          [[a["Dataset_Id__c"] or a["Id"], key[a["Gift__c"]], a["Fund__r"]["Fund_Code__c"], money(a["Amount__c"])]
           for a in allocations])

    soft = client.query(
        "SELECT Id, Dataset_Id__c, Gift__c, Household__c, Household__r.Dataset_Id__c, Household__r.Name, Amount__c, "
        f"Role__c FROM Soft_Credit__c WHERE {gifts_in_window('Gift__r.')}"
        " ORDER BY Gift__c, Name")
    write(args.out / "soft_credits.csv", ["soft_credit_id", "gift_id", "donor_id", "donor_name", "amount", "role"],
          [[s["Dataset_Id__c"] or s["Id"], key[s["Gift__c"]], donor_id(s["Household__r"], s["Household__c"]),
            (s["Household__r"] or {}).get("Name", ""), money(s["Amount__c"]), s["Role__c"] or ""] for s in soft])

    print(f"Exported {len(funds)} funds, {len(gifts)} gifts, {len(allocations)} allocations, "
          f"{len(soft)} soft credits for {start} to {end} into {args.out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SalesforceError as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        sys.exit(1)
