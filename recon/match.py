"""Pair Salesforce gift lines with general ledger lines and classify what does not pair.

The leader's question: does what development says we raised match what finance booked, by
fund, and what do we do about the gaps?

Matching runs in passes, most certain first. A gift line or ledger line is used at most once.

1. Deposit match. Gift lines are grouped by deposit batch and fund (a gift with no batch is its
   own group). A group pairs with one ledger line in the same fund for the same amount, booked
   0 to `deposit_lag_days` after the latest gift in the group. When several lines fit, a ledger
   memo that names the batch wins, then the closest date. Pairs are chosen across all candidates
   at once, so an early gift cannot take a later batch's deposit.
2. Short deposit. A group that is off by one or two gifts pairs with the ledger line it nearly
   equals; the gifts that make up the difference become "Missing in ledger" with a note. When
   more than one set of gifts would explain the gap, the note says so and asks for a check.
3. Single gift. Remaining gift lines pair one to one with a ledger line, same fund and amount.
4. Fund mismatch. Remaining groups, then single lines, pair with a ledger line for the same
   amount in a different fund.
5. Pledge. A pledge pairs with a smaller payment in the same fund; the difference is a
   "Pledge treatment" item for the two directors to settle.
6. Leftovers. Gift lines in the period become "Missing in ledger" (one item per batch and fund);
   ledger lines in the period become "Missing in Salesforce". Soft credits are listed as their
   own item because development totals often include them and the ledger never does.

A pair whose two sides fall in different months is a "Timing" item. Every item carries its
signed impact by fund (positive means development shows more than finance), so the bridge from
development's total to finance's total must tie to the cent; `unexplained` reports anything
that does not.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from . import rules
from .sources import GiftLine, LedgerLine, SoftCredit


@dataclass(frozen=True)
class Settings:
    period_start: dt.date
    period_end: dt.date
    deposit_lag_days: int = 7
    lookback_days: int = 7
    lookahead_days: int = 14

    def in_period(self, day: dt.date) -> bool:
        return self.period_start <= day <= self.period_end


@dataclass
class Match:
    match_id: str
    gift_lines: list[GiftLine]
    ledger: LedgerLine
    method: str


@dataclass
class ReconItem:
    rule: rules.ExceptionRule
    fund: str
    ledger_fund: str
    donor_name: str
    gift_lines: list[GiftLine]
    ledger_lines: list[LedgerLine]
    soft_credits: list[SoftCredit] = field(default_factory=list)
    impacts: dict[str, int] = field(default_factory=dict)  # fund -> cents, development minus finance
    note: str = ""
    match_id: str = ""
    item_id: str = ""

    @property
    def development_cents(self) -> int:
        return sum(g.cents for g in self.gift_lines) + sum(s.cents for s in self.soft_credits)

    @property
    def ledger_cents(self) -> int:
        return sum(line.cents for line in self.ledger_lines)

    @property
    def impact_cents(self) -> int:
        return sum(self.impacts.values())


@dataclass
class Result:
    settings: Settings
    gift_lines: list[GiftLine]
    ledger_lines: list[LedgerLine]
    soft_credits: list[SoftCredit]
    matches: list[Match]
    items: list[ReconItem]

    def development_total(self, fund: str | None = None) -> int:
        lines = [g.cents for g in self.gift_lines if self.settings.in_period(g.date) and fund in (None, g.fund)]
        soft = [s.cents for s in self.soft_credits if self.settings.in_period(s.date) and fund in (None, s.fund)]
        return sum(lines) + sum(soft)

    def ledger_total(self, fund: str | None = None) -> int:
        return sum(line.cents for line in self.ledger_lines
                   if self.settings.in_period(line.date) and fund in (None, line.fund))

    def explained(self, fund: str | None = None) -> int:
        return sum(cents for item in self.items for f, cents in item.impacts.items() if fund in (None, f))

    def unexplained(self, fund: str | None = None) -> int:
        return self.development_total(fund) - self.ledger_total(fund) - self.explained(fund)


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _group_key(line: GiftLine) -> tuple[str, str]:
    return (line.batch or line.gift_id, line.fund)


def reconcile(gift_lines: list[GiftLine], ledger_lines: list[LedgerLine], soft_credits: list[SoftCredit],
              settings: Settings) -> Result:
    first_day = settings.period_start - dt.timedelta(days=settings.lookback_days)
    last_day = settings.period_end + dt.timedelta(days=settings.lookahead_days)
    gifts = [g for g in gift_lines if first_day <= g.date <= settings.period_end]
    ledger = [line for line in ledger_lines if settings.period_start <= line.date <= last_day]
    open_ledger = {line.line_id: line for line in sorted(ledger, key=lambda x: (x.date, x.line_id))}
    matches: list[Match] = []
    items: list[ReconItem] = []

    def lag_ok(gift_day: dt.date, ledger_day: dt.date) -> bool:
        return 0 <= (ledger_day - gift_day).days <= settings.deposit_lag_days

    def best_ledger(fund_rule, cents_rule, latest: dt.date) -> LedgerLine | None:
        candidates = [line for line in open_ledger.values()
                      if fund_rule(line.fund) and cents_rule(line.cents) and lag_ok(latest, line.date)]
        if not candidates:
            return None
        return min(candidates, key=lambda line: ((line.date - latest).days, line.line_id))

    pledges = [g for g in gifts if g.gift_type == "Pledge"]
    groups: dict[tuple[str, str], list[GiftLine]] = defaultdict(list)
    for line in gifts:
        if line.gift_type != "Pledge":
            groups[_group_key(line)].append(line)

    def ordered(group_map: dict) -> list[tuple[tuple[str, str], list[GiftLine]]]:
        return sorted(group_map.items(), key=lambda kv: (max(g.date for g in kv[1]), kv[0]))

    def pair_closest(candidate_groups: dict, same_fund: bool) -> list[tuple]:
        """Pair groups with ledger lines of the same total, across all candidates at once.

        Order of preference: the ledger memo names the group's deposit batch, then the closest
        deposit date. Choosing globally (not group by group in date order) keeps an early gift whose
        own deposit fell before the period from taking a later group's deposit.
        """
        options = []
        for key, lines in candidate_groups.items():
            total, latest = sum(g.cents for g in lines), max(g.date for g in lines)
            for line in open_ledger.values():
                if (line.fund == key[1]) == same_fund and line.cents == total and lag_ok(latest, line.date):
                    named = bool(lines[0].batch) and lines[0].batch in line.memo
                    options.append((not named, (line.date - latest).days, latest, key, line.line_id))
        paired, used_keys = [], set()
        for *_, key, line_id in sorted(options):
            if key in used_keys or line_id not in open_ledger:
                continue
            used_keys.add(key)
            paired.append((key, open_ledger.pop(line_id)))
        return paired

    def record(lines: list[GiftLine], line: LedgerLine, method: str) -> Match:
        open_ledger.pop(line.line_id, None)
        match = Match(f"M-{len(matches) + 1:03d}", lines, line, method)
        matches.append(match)
        return match

    def mismatch_item(lines: list[GiftLine], line: LedgerLine, match: Match) -> ReconItem:
        return ReconItem(rules.FUND_MISMATCH, lines[0].fund, line.fund, lines[0].donor_name, lines, [line],
                         note=f"Development: {lines[0].fund}. Ledger: {line.fund} on {line.je_number}.",
                         match_id=match.match_id)

    # Pass 1: deposit match.
    for key, line in pair_closest(groups, same_fund=True):
        record(groups.pop(key), line, "Deposit")

    # Pass 2: short deposit, off by one or two gifts.
    short_items: list[ReconItem] = []
    for key, lines in ordered(groups):
        if len(lines) < 2:
            continue
        total, latest = sum(g.cents for g in lines), max(g.date for g in lines)
        candidates = sorted((line for line in open_ledger.values()
                             if line.fund == key[1] and 0 < line.cents < total and lag_ok(latest, line.date)),
                            key=lambda line: ((line.date - latest).days, line.line_id))
        for candidate in candidates:
            gap = total - candidate.cents
            solutions = [set(combo) for size in (1, 2) for combo in combinations(lines, size)
                         if sum(g.cents for g in combo) == gap]
            if not solutions:
                continue
            missing = sorted(solutions[0], key=lambda g: g.line_id)
            record([g for g in lines if g not in solutions[0]], candidate, "Short deposit")
            note = (f"Deposit {candidate.je_number} on {candidate.date:%b %d} for this batch came in "
                    f"{_money(gap)} short; this gift is the difference.")
            if len(solutions) > 1:
                note += f" {len(solutions)} combinations of gifts explain the gap, so confirm which gift is missing."
            short_items.append(ReconItem(rules.MISSING_IN_LEDGER, key[1], "", missing[0].donor_name, missing, [],
                                         note=note))
            del groups[key]
            break

    # Pass 3: single gift, one to one.
    singles = {(g.line_id, g.fund): [g] for lines in groups.values() for g in lines}
    for key, line in pair_closest(singles, same_fund=True):
        record(singles.pop(key), line, "Single gift")

    # Pass 4: fund mismatch, whole groups first, then single lines.
    regroup: dict[tuple[str, str], list[GiftLine]] = defaultdict(list)
    for (_, _), (line,) in singles.items():
        regroup[_group_key(line)].append(line)
    for key, line in pair_closest(regroup, same_fund=False):
        lines = regroup.pop(key)
        items.append(mismatch_item(lines, line, record(lines, line, "Fund mismatch")))
    singles = {(g.line_id, g.fund): [g] for lines in regroup.values() for g in lines}
    for key, line in pair_closest(singles, same_fund=False):
        lines = singles.pop(key)
        items.append(mismatch_item(lines, line, record(lines, line, "Fund mismatch")))
    leftovers = [lines[0] for lines in singles.values()]

    # Pass 5: pledges.
    for pledge in sorted(pledges, key=lambda g: (g.date, g.line_id)):
        if not settings.in_period(pledge.date):
            continue
        found = best_ledger(lambda f: f == pledge.fund, lambda c: 0 < c <= pledge.cents, pledge.date)
        if found and found.cents == pledge.cents:
            record([pledge], found, "Pledge paid in full")
        elif found:
            del open_ledger[found.line_id]
            note = (f"Development recorded the full {_money(pledge.cents)} pledge; finance booked the "
                    f"{_money(found.cents)} payment received on {found.je_number}.")
            items.append(ReconItem(rules.PLEDGE_TREATMENT, pledge.fund, found.fund, pledge.donor_name, [pledge],
                                   [found], note=note))
        else:
            items.append(ReconItem(rules.PLEDGE_TREATMENT, pledge.fund, "", pledge.donor_name, [pledge], [],
                                   note=f"Development recorded a {_money(pledge.cents)} pledge; nothing is booked yet."))

    # Pass 6: leftovers, then soft credits.
    items.extend(short_items)
    missing_groups: dict[tuple[str, str], list[GiftLine]] = defaultdict(list)
    for line in leftovers:
        if settings.in_period(line.date):
            missing_groups[_group_key(line)].append(line)
    for key, lines in ordered(missing_groups):
        donors = sorted({g.donor_name for g in lines})
        note = (f"{len(lines)} gifts in batch {key[0]}, {_money(sum(g.cents for g in lines))}; no matching deposit found."
                if len(lines) > 1 else "No matching deposit found.")
        items.append(ReconItem(rules.MISSING_IN_LEDGER, key[1], "", donors[0] if len(donors) == 1 else "Several donors",
                               lines, [], note=note))
    for line in open_ledger.values():
        if settings.in_period(line.date):
            note = f"{line.memo} ({line.je_number})."
            if line.cents < 0:
                note = f"Negative entry, likely a reversal or refund: {note} Check whether the gift was refunded in Salesforce."
            items.append(ReconItem(rules.MISSING_IN_SALESFORCE, "", line.fund, "", [], [line], note=note))
    for credit in sorted(soft_credits, key=lambda s: (s.date, s.soft_credit_id)):
        if settings.in_period(credit.date):
            items.append(ReconItem(rules.SOFT_CREDIT, credit.fund, "", credit.donor_name, [], [], [credit],
                                   note=f"Soft credit ({credit.role}) on gift {credit.gift_id}, which is already "
                                        f"counted once as a hard credit."))

    # Timing: matched pairs whose two sides fall in different months.
    for match in matches:
        if match.method == "Fund mismatch":
            continue
        dev_in = sum(g.cents for g in match.gift_lines if settings.in_period(g.date))
        gl_in = match.ledger.cents if settings.in_period(match.ledger.date) else 0
        if dev_in != gl_in:
            side = "after month end" if gl_in == 0 else "from gifts dated the month before"
            items.append(ReconItem(rules.TIMING, match.ledger.fund, match.ledger.fund,
                                   match.gift_lines[0].donor_name if len(match.gift_lines) == 1 else "Several donors",
                                   match.gift_lines, [match.ledger],
                                   impacts={match.ledger.fund: dev_in - gl_in},
                                   note=f"Deposited {match.ledger.date:%b %d} on {match.ledger.je_number}, {side}.",
                                   match_id=match.match_id))

    for item in items:
        if not item.impacts:
            item.impacts = _impacts(item, settings)

    order = {rule.code: n for n, rule in enumerate(rules.RULES)}
    items.sort(key=lambda item: _sort_key(item, order))
    for number, item in enumerate(items, start=1):
        item.item_id = f"EX-{number:03d}"
    return Result(settings, gift_lines, ledger_lines, soft_credits, matches, items)


def _sort_key(item: ReconItem, order: dict[str, int]) -> tuple:
    dates = [g.date for g in item.gift_lines] + [line.date for line in item.ledger_lines] + [s.date for s in item.soft_credits]
    refs = [g.line_id for g in item.gift_lines] + [line.line_id for line in item.ledger_lines] + [
        s.soft_credit_id for s in item.soft_credits]
    return (order[item.rule.code], item.fund or item.ledger_fund, min(dates), min(refs))


def _impacts(item: ReconItem, settings: Settings) -> dict[str, int]:
    """Signed effect on each fund's gap: development's in-period amount minus finance's."""
    impacts: dict[str, int] = defaultdict(int)
    for g in item.gift_lines:
        if settings.in_period(g.date):
            impacts[g.fund] += g.cents
    for s in item.soft_credits:
        if settings.in_period(s.date):
            impacts[s.fund] += s.cents
    for line in item.ledger_lines:
        if settings.in_period(line.date):
            impacts[line.fund] -= line.cents
    return {fund: cents for fund, cents in impacts.items() if cents}
