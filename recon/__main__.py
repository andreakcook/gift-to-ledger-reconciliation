"""Run the month-end gift-to-ledger reconciliation.

Usage:
    python3 -m recon                                  # October 2026 sample data, writes data/model/
    python3 -m recon --period 2026-10 --data data --out data/model
    python3 -m recon --salesforce exports/2026-10     # a fresh export from scripts/export_salesforce.py

Exit code 0 when the bridge ties to the cent, 1 when anything is unexplained, 2 on bad input.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import json
import sys
from pathlib import Path

from .match import Settings, reconcile
from .model import write_model
from .sources import SourceError, read_funds, read_ledger, read_salesforce

ROOT = Path(__file__).resolve().parents[1]


def parse_period(value: str) -> tuple[dt.date, dt.date]:
    try:
        year, month = (int(part) for part in value.split("-"))
        return dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"period must be YYYY-MM, got '{value}'") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m recon", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--period", type=parse_period, default=parse_period("2026-10"))
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--salesforce", type=Path, help="folder with the Salesforce export (default: DATA/salesforce)")
    parser.add_argument("--ledger", type=Path, help="journal entry CSV (default: DATA/ledger/journal_entries.csv)")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "recon.json")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "model")
    args = parser.parse_args(argv)

    config = json.loads(args.config.read_text(encoding="utf-8"))
    salesforce = args.salesforce or args.data / "salesforce"
    ledger_path = args.ledger or args.data / "ledger" / "journal_entries.csv"
    try:
        funds = read_funds(salesforce / "funds.csv")
        gift_lines, soft_credits = read_salesforce(salesforce, funds)
        ledger_lines = read_ledger(ledger_path, funds, config["contribution_accounts"])
    except SourceError as exc:
        print(f"Input problem: {exc}", file=sys.stderr)
        return 2

    settings = Settings(args.period[0], args.period[1], config["deposit_lag_days"], config["lookback_days"],
                        config["lookahead_days"])
    result = reconcile(gift_lines, ledger_lines, soft_credits, settings)
    budget_path = args.data / "budget.csv"
    budget = list(csv.DictReader(budget_path.open(encoding="utf-8"))) if budget_path.exists() else []
    summary = write_model(result, funds, budget, args.out)

    print(f"Period {summary['period']}: development reported ${float(summary['development_reported']):,.2f}, "
          f"finance booked ${float(summary['finance_booked']):,.2f}, "
          f"difference ${float(summary['difference']):,.2f}.")
    print(f"{summary['matches']} matched deposits and gifts. Items to work:")
    for label, count in summary["exceptions"].items():
        print(f"  {label}: {count}")
    print(f"Unexplained: ${float(summary['unexplained']):,.2f}. Model written to {args.out}")
    return 0 if result.unexplained() == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
