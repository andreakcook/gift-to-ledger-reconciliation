"""Write the reconciliation as a small star schema for Power BI.

Tables (all CSV, one folder):
  dim_fund.csv             one row per fund
  dim_exception_type.csv   each exception type with its owner and next step
  fact_gift_line.csv       every Salesforce gift line and soft credit in scope, with its reconciliation status
  fact_ledger_line.csv     every contribution ledger line in scope, with its reconciliation status
  fact_exception.csv       one row per item a person needs to look at; fund_code is the development
                           fund, or the ledger fund when Salesforce has no gift
  fact_bridge.csv          per fund: development's total, each reconciling item type, finance's total
  fact_budget.csv          the month's contribution budget by fund (optional view)
  run_summary.json         totals and counts for the run, for a quick check without Power BI
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from . import rules
from .match import Result
from .sources import Fund

STATUS_MATCHED = "Matched"
STATUS_OUT_OF_PERIOD = "Other month, not matched"


def _money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_model(result: Result, funds: dict[str, Fund], budget_rows: list[dict[str, str]], out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    settings = result.settings
    period = f"{settings.period_start:%Y-%m}"

    gift_status: dict[str, tuple[str, str, str]] = {}
    ledger_status: dict[str, tuple[str, str, str]] = {}
    for match in result.matches:
        for g in match.gift_lines:
            gift_status[g.line_id] = (STATUS_MATCHED, match.match_id, "")
        ledger_status[match.ledger.line_id] = (STATUS_MATCHED, match.match_id, "")
    for item in result.items:
        for g in item.gift_lines:
            gift_status[g.line_id] = (item.rule.label, gift_status.get(g.line_id, ("", "", ""))[1], item.item_id)
        for s in item.soft_credits:
            gift_status[s.soft_credit_id] = (item.rule.label, "", item.item_id)
        for line in item.ledger_lines:
            ledger_status[line.line_id] = (item.rule.label, ledger_status.get(line.line_id, ("", "", ""))[1],
                                           item.item_id)

    _write(out / "dim_fund.csv", ["fund_code", "fund_name", "restriction", "gl_class", "fund_sort"],
           [[f.code, f.name, f.restriction, f.gl_class, n] for n, f in enumerate(funds.values(), start=1)])
    _write(out / "dim_exception_type.csv", ["exception_type", "owner", "next_step", "type_sort"],
           [[r.label, r.owner, r.next_step, n] for n, r in enumerate(rules.RULES, start=1)])

    first_day = settings.period_start
    gift_rows = []
    for g in result.gift_lines:
        if g.line_id not in gift_status and not (first_day <= g.date <= settings.period_end):
            continue
        status, match_id, item_id = gift_status.get(g.line_id, (STATUS_OUT_OF_PERIOD, "", ""))
        gift_rows.append([g.line_id, g.gift_id, g.donor_name, g.fund, g.date.isoformat(), _money(g.cents),
                          g.gift_type, g.batch, "Hard", int(settings.in_period(g.date)), status, match_id, item_id])
    for s in result.soft_credits:
        if not settings.in_period(s.date):
            continue
        status, match_id, item_id = gift_status.get(s.soft_credit_id, (STATUS_OUT_OF_PERIOD, "", ""))
        gift_rows.append([s.soft_credit_id, s.gift_id, s.donor_name, s.fund, s.date.isoformat(), _money(s.cents),
                          "Soft credit", "", "Soft", 1, status, match_id, item_id])
    _write(out / "fact_gift_line.csv",
           ["line_id", "gift_id", "donor_name", "fund_code", "gift_date", "amount", "gift_type", "deposit_batch",
            "credit_type", "in_period", "recon_status", "match_id", "exception_id"], gift_rows)

    ledger_rows = []
    for line in result.ledger_lines:
        if line.line_id not in ledger_status and not settings.in_period(line.date):
            continue
        status, match_id, item_id = ledger_status.get(line.line_id, (STATUS_OUT_OF_PERIOD, "", ""))
        ledger_rows.append([line.line_id, line.je_number, line.date.isoformat(), line.account, line.fund,
                            _money(line.cents), line.memo, int(settings.in_period(line.date)), status, match_id,
                            item_id])
    _write(out / "fact_ledger_line.csv",
           ["line_id", "je_number", "entry_date", "account_number", "fund_code", "amount", "memo", "in_period",
            "recon_status", "match_id", "exception_id"], ledger_rows)

    exception_rows = []
    for item in result.items:
        gift_ids = sorted({g.gift_id for g in item.gift_lines} | {s.gift_id for s in item.soft_credits})
        gift_dates = [g.date for g in item.gift_lines] + [s.date for s in item.soft_credits]
        exception_rows.append([
            item.item_id, item.rule.label, item.rule.status, item.fund or item.ledger_fund, item.fund, item.ledger_fund,
            item.donor_name,
            " ".join(gift_ids), " ".join(line.je_number for line in item.ledger_lines),
            min(gift_dates).isoformat() if gift_dates else "",
            min(line.date for line in item.ledger_lines).isoformat() if item.ledger_lines else "",
            _money(item.development_cents), _money(item.ledger_cents), _money(item.impact_cents),
            item.rule.owner, item.rule.next_step, item.note])
    _write(out / "fact_exception.csv",
           ["exception_id", "exception_type", "status", "fund_code", "development_fund_code", "ledger_fund_code",
            "donor_name", "gift_ids",
            "je_numbers", "gift_date", "ledger_date", "development_amount", "ledger_amount", "difference", "owner",
            "next_step", "note"], exception_rows)

    bridge_rows = []
    for fund in funds:
        bridge_rows.append([fund, 1, "Development reported", _money(result.development_total(fund))])
        for n, rule in enumerate(rules.RULES, start=2):
            cents = sum(item.impacts.get(fund, 0) for item in result.items if item.rule is rule)
            bridge_rows.append([fund, n, rule.label, _money(-cents)])
        bridge_rows.append([fund, len(rules.RULES) + 2, "Unexplained", _money(-result.unexplained(fund))])
        bridge_rows.append([fund, len(rules.RULES) + 3, "Finance booked", _money(result.ledger_total(fund))])
    _write(out / "fact_bridge.csv", ["fund_code", "step_sort", "step", "amount"], bridge_rows)

    _write(out / "fact_budget.csv", ["fund_code", "month", "budget"],
           [[r["fund_code"], r["month"], r["budget"]] for r in budget_rows if r["month"] == period])

    summary = {
        "period": period,
        "development_reported": _money(result.development_total()),
        "finance_booked": _money(result.ledger_total()),
        "difference": _money(result.development_total() - result.ledger_total()),
        "explained": _money(result.explained()),
        "unexplained": _money(result.unexplained()),
        "matches": len(result.matches),
        "exceptions": {rule.label: sum(1 for i in result.items if i.rule is rule) for rule in rules.RULES},
    }
    (out / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary
