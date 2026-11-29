#!/usr/bin/env python3
"""Load the fictional Riverbend gifts into a Salesforce org that has this repo's metadata deployed.

Every record is upserted by an external ID, so the script can be rerun without creating
duplicates. Load order:
  1. Donor Accounts (households and one donor-advised fund), by Dataset_Id__c. Households are
     the same Accounts the other Riverbend demos load; only the name is set here.
  2. Funds (Fund__c), by Fund_Code__c.
  3. Gifts (Opportunity, stage Closed Won), by Dataset_Id__c.
  4. Gift allocations (Gift_Allocation__c), by Dataset_Id__c.
  5. Soft credits (Soft_Credit__c), by Dataset_Id__c.

Usage:
    python3 scripts/load_salesforce.py --org <alias>
    python3 scripts/load_salesforce.py --org <alias> --data data/salesforce
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sf_rest import SalesforceClient, SalesforceError, quote_list  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def ids_by_key(client: SalesforceClient, sobject: str, key: str, values: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for start in range(0, len(values), 200):
        chunk = values[start:start + 200]
        for rec in client.query(f"SELECT Id, {key} FROM {sobject} WHERE {key} IN ({quote_list(chunk)})"):
            found[rec[key]] = rec["Id"]
    missing = sorted(set(values) - set(found))
    if missing:
        raise SalesforceError(f"{sobject}: {len(missing)} record(s) not found after upsert, e.g. {missing[:5]}")
    return found


def gift_name(gift: dict[str, str]) -> str:
    amount = float(gift["amount"])
    return f"{gift['donor_name']}: ${amount:,.0f} {gift['gift_type'].lower()}, {gift['gift_date']}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--org", required=True, help="sf CLI alias of the demo org")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "salesforce")
    args = parser.parse_args()

    funds, gifts = read(args.data / "funds.csv"), read(args.data / "gifts.csv")
    allocations, soft_credits = read(args.data / "allocations.csv"), read(args.data / "soft_credits.csv")
    client = SalesforceClient(args.org)

    donors = {g["donor_id"]: g["donor_name"] for g in gifts}
    donors.update({s["donor_id"]: s["donor_name"] for s in soft_credits})
    created = client.upsert("Account", [{"Dataset_Id__c": k, "Name": v} for k, v in sorted(donors.items())])
    account_ids = ids_by_key(client, "Account", "Dataset_Id__c", sorted(donors))
    print(f"Accounts: {len(donors)} upserted ({created} new)")

    created = client.upsert("Fund__c", [{"Fund_Code__c": f["fund_code"], "Name": f["fund_name"],
                                         "Restriction__c": f["restriction"], "GL_Class__c": f["gl_class"],
                                         "Active__c": True} for f in funds], external_id="Fund_Code__c")
    fund_ids = ids_by_key(client, "Fund__c", "Fund_Code__c", [f["fund_code"] for f in funds])
    print(f"Funds: {len(funds)} upserted ({created} new)")

    created = client.upsert("Opportunity", [{
        "Dataset_Id__c": g["gift_id"], "Name": gift_name(g)[:120], "AccountId": account_ids[g["donor_id"]],
        "CloseDate": g["gift_date"], "Amount": float(g["amount"]), "StageName": "Closed Won",
        "Gift_Type__c": g["gift_type"], "Deposit_Batch__c": g["deposit_batch"] or None} for g in gifts])
    gift_ids = ids_by_key(client, "Opportunity", "Dataset_Id__c", [g["gift_id"] for g in gifts])
    print(f"Gifts: {len(gifts)} upserted ({created} new)")

    created = client.upsert("Gift_Allocation__c", [{
        "Dataset_Id__c": a["allocation_id"], "Gift__c": gift_ids[a["gift_id"]], "Fund__c": fund_ids[a["fund_code"]],
        "Amount__c": float(a["amount"])} for a in allocations])
    print(f"Gift allocations: {len(allocations)} upserted ({created} new)")

    created = client.upsert("Soft_Credit__c", [{
        "Dataset_Id__c": s["soft_credit_id"], "Gift__c": gift_ids[s["gift_id"]],
        "Household__c": account_ids[s["donor_id"]], "Amount__c": float(s["amount"]), "Role__c": s["role"]}
        for s in soft_credits])
    print(f"Soft credits: {len(soft_credits)} upserted ({created} new)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SalesforceError as exc:
        print(f"Load failed: {exc}", file=sys.stderr)
        sys.exit(1)
