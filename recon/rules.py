"""Exception types, who owns each one, and the next step.

This is the single source for ownership. The month-end routine (docs/month-end-routine.md)
and the Power BI exceptions page both read from it; a test keeps the doc in step.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExceptionRule:
    code: str
    label: str
    owner: str
    next_step: str
    status: str  # Open, or Watch when it should clear on its own next month


TIMING = ExceptionRule(
    "TIMING", "Timing", "Staff accountant",
    "No entry. Confirm it lands in the next month's deposit; escalate if it is still open then.",
    "Watch")
FUND_MISMATCH = ExceptionRule(
    "FUND_MISMATCH", "Fund mismatch", "Development operations, then staff accountant",
    "Development confirms the donor's designation from the gift record; finance posts the reclass if the ledger is wrong.",
    "Open")
MISSING_IN_LEDGER = ExceptionRule(
    "MISSING_IN_LEDGER", "Missing in ledger", "Staff accountant",
    "Find the deposit on the bank statement and book it. If the gift never reached the bank, development follows up with the donor.",
    "Open")
MISSING_IN_SALESFORCE = ExceptionRule(
    "MISSING_IN_SALESFORCE", "Missing in Salesforce", "Development operations",
    "Enter the gift in Salesforce with its fund and send the acknowledgment.",
    "Open")
PLEDGE_TREATMENT = ExceptionRule(
    "PLEDGE_TREATMENT", "Pledge treatment", "Finance director and development director",
    "Agree how this pledge is recorded (full pledge receivable or cash as received) and apply the same policy on both sides.",
    "Open")
SOFT_CREDIT = ExceptionRule(
    "SOFT_CREDIT", "Soft credit", "Development operations",
    "No ledger entry. Report raised totals on hard credit only so the gift is not counted twice.",
    "Open")

RULES = [TIMING, FUND_MISMATCH, MISSING_IN_LEDGER, MISSING_IN_SALESFORCE, PLEDGE_TREATMENT, SOFT_CREDIT]
BY_CODE = {rule.code: rule for rule in RULES}
