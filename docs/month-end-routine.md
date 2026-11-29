# Month-end routine: gifts to ledger

The matcher does the sorting. People own every number: each item below has a named owner, and
nothing is closed until the person who owns it has looked at the source record.

## When

| Business day | What happens | Who |
| --- | --- | --- |
| 1 | Development closes gift entry for the month: every gift has a fund allocation and a deposit batch. | Development operations |
| 2 | Finance finishes booking the month's deposits. Export the gift data (`scripts/export_salesforce.py`) and the journal entries, then run `python3 -m recon --period YYYY-MM`. | Staff accountant |
| 2 to 4 | Each owner works their items on the **Exceptions to clear** page. | See the table below |
| 5 | Finance director and development director review the **Raised vs booked** page together and sign off on the bridge. Anything still open carries into next month with a note. | Finance director and development director |

## Who owns each exception type

| Exception type | Owner | Next step |
| --- | --- | --- |
| Timing | Staff accountant | No entry. Confirm it lands in the next month's deposit; escalate if it is still open then. |
| Fund mismatch | Development operations, then staff accountant | Development confirms the donor's designation from the gift record; finance posts the reclass if the ledger is wrong. |
| Missing in ledger | Staff accountant | Find the deposit on the bank statement and book it. If the gift never reached the bank, development follows up with the donor. |
| Missing in Salesforce | Development operations | Enter the gift in Salesforce with its fund and send the acknowledgment. |
| Pledge treatment | Finance director and development director | Agree how this pledge is recorded (full pledge receivable or cash as received) and apply the same policy on both sides. |
| Soft credit | Development operations | No ledger entry. Report raised totals on hard credit only so the gift is not counted twice. |

This table mirrors `recon/rules.py`, which feeds the Power BI exceptions page. A test fails if the
two drift apart.

## Things the routine does not decide for you

- **Which side is right.** A fund mismatch means the two records disagree. The gift record and the
  donor's own words decide the designation, and restricted gifts deserve a second look before any
  reclass.
- **Pledge policy.** Accounting standards generally recognize an unconditional pledge when it is
  made, and many development teams count pledges as raised. How your organization records
  multi-year pledges and any discount is a decision for the finance director, the development
  director and your auditor, not for this tool.
- **Whether a gap is acceptable.** The bridge must tie to the cent. If the run reports anything
  unexplained, stop and find it before sign-off; the exit code is 1 so a scheduled run cannot pass
  quietly.

## Carrying items forward

Timing items have status **Watch**: they should clear on their own when the deposit lands next
month. Everything else is **Open** until its owner closes it. A real rollout would keep the status
and a closing note on each item (a Salesforce object or a SharePoint list both work); this demo
recomputes the list each run.
