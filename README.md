![Gift-to-Ledger Reconciliation: does what development raised match what finance booked, by fund?](docs/images/banner.png)

![CI](https://github.com/andreakcook/gift-to-ledger-reconciliation/actions/workflows/ci.yml/badge.svg) ![License: All rights reserved](https://img.shields.io/badge/license-all%20rights%20reserved-lightgrey.svg)

**Does what development says we raised match what finance booked, by fund, and what do we do about the gaps?**

<!-- portfolio:glance -->
**At a glance**

**Stack:** Salesforce · Power BI · Python  
**Tests:** 48 passing  
**More builds:** [andreakcook.github.io](https://andreakcook.github.io)
<!-- /portfolio:glance -->

## The problem and how we found it

**The pain.** Development and finance each keep honest numbers, and every month someone spends days explaining why the two totals differ.

**The discovery question that surfaces it.** "Right now, when the board asks how much was raised, whose number do you give, and how do you square it with the other?"

**The answer, in one line.** Gifts are matched to ledger entries by fund, every difference gets a type and an owner, and the two totals are proven to bridge to the cent.

The longer version:

At most nonprofits, two good teams keep two honest sets of numbers. Development records gifts in Salesforce by donor and fund; finance books deposits in the general ledger by account and class. At month end the totals rarely agree, and both teams are usually right: a check arrived on the 30th and was deposited on the 2nd, a pledge counts in one place and the payment in the other, a gift was designated to scholarships and booked to the annual fund. Sorting that out by hand takes days each close, and the leadership question (are we on track, by fund?) waits until it is done.

This repo answers the question for one fictional month. It matches Salesforce gifts to ledger journal entries by fund, amount and date, sorts every difference into a type with a named owner and a next step, and proves the two totals bridge to the cent. Fictional organization: Riverbend Community Association. All data is synthetic.

**Where else this fits.** Anywhere one team records revenue and another books it: membership dues, event revenue, grant draws, or a growing business where sales and accounting each keep their own totals.

## How it works

![How it works: export, match, classify, work the list, sign off](docs/images/loop.png)

1. **Export.** Gifts and their fund allocations come from Salesforce (`scripts/export_salesforce.py`, read only). Journal entries come from the ledger as a CSV export.
2. **Match.** Gifts are grouped the way finance deposits them (by deposit batch and fund) and paired with a ledger line in the same fund for the same amount, booked within seven days. A ledger memo that names the batch breaks ties.
3. **Classify.** Whatever does not pair cleanly becomes one of six item types: timing, fund mismatch, missing in ledger, missing in Salesforce, pledge treatment or soft credit.
4. **Work the list.** Each type has an owner and a next step (`recon/rules.py`, mirrored in [the month-end routine](docs/month-end-routine.md)). Power BI shows the list by owner.
5. **Sign off.** Development's total, plus or minus each item, must equal finance's total for every fund. If anything is unexplained the run exits 1 and says so.

## What the October sample shows

Development reported **$52,500** for October 2026. Finance booked **$42,100**. Every dollar of the **$10,400** gap is explained:

| Step | Annual Campaign | Fall Gala | Youth Scholarship | Family Assistance | Pool Renewal |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development reported | 10,500 | 16,000 | 10,025 | 2,425 | 13,550 |
| Timing | -650 | -4,000 | -1,250 | +50 | 0 |
| Fund mismatch | +2,500 | 0 | -2,500 | 0 | 0 |
| Missing in ledger | -150 | 0 | -150 | -250 | 0 |
| Missing in Salesforce | 0 | 0 | 0 | +5,000 | 0 |
| Pledge treatment | 0 | 0 | 0 | 0 | -8,000 |
| Soft credit | 0 | 0 | -1,000 | 0 | 0 |
| Unexplained | 0 | 0 | 0 | 0 | 0 |
| **Finance booked** | **12,200** | **12,000** | **5,125** | **7,225** | **5,550** |

The story beats planted in the data, so the matcher has something real to find:

| Item | What happened | Owner |
| --- | --- | --- |
| EX-015 Fund mismatch | A $2,500 check from the Singh household, designated to the Youth Scholarship Fund, was booked to Unrestricted (JE-202610-012) | Development operations, then staff accountant |
| EX-016, EX-017 Missing in ledger | The Oct 22 online giving payout ($400, two funds) was never booked | Staff accountant |
| EX-018 Missing in ledger | The Oct 23 check deposit came in $150 short; the Larsen household's scholarship gift is the difference | Staff accountant |
| EX-019 Missing in Salesforce | A $5,000 foundation grant for family assistance was booked by finance but not yet entered as a gift | Development operations |
| EX-020 Pledge treatment | A $12,000 three-year pledge to the pool renewal: development counted the full pledge, finance booked the $4,000 first payment | Finance director and development director |
| EX-021 Soft credit | A $1,000 donor-advised fund gift is also soft-credited to the recommending household, so development's total counts it twice | Development operations |
| 14 Timing items | Gala checks received Oct 26 to 30 were deposited Nov 2; late-September gifts landed in October deposits | Staff accountant (status Watch) |

### Click path (3 minutes)

1. **Run the match.** `python3 -m recon`. It prints development's total, finance's total, the item count by type and "Unexplained: $0.00", and writes the Power BI tables to `data/model/`.
2. **What development sees.** In the Salesforce org: App Launcher > **Gift Reconciliation** > **Reports** > folder **Gift Reconciliation** > **Raised by Fund: October 2026**. Five funds, $51,500 on hard credit (the $1,000 soft credit is not in a hard-credit report, which is the point of EX-021).
3. **One gift, both sides.** **Opportunities** tab, search **Singh**, open **Singh Household: $2,500 check, 2026-10-08**. The **Gift Allocations** list on the right says **Youth Scholarship Fund**. Now open `data/model/fact_exception.csv` (or the Power BI **Exceptions to clear** page) and find EX-015: the ledger booked it to Unrestricted, and the next step says who confirms the designation before anyone posts a reclass.
4. **The list a finance director works.** In Power BI Desktop, open `powerbi/GiftToLedger.pbip` (set the **DataFolder** parameter first, see Try it yourself). Page **Exceptions to clear**, slicer **Owner** = Staff accountant: the missing payout, the short deposit and the timing items, each with its next step.

## Status

| Piece | Status |
| --- | --- |
| Matcher (`recon/`) | Works. 48 tests pass: one per matching rule, every story beat, the bridge ties to the cent for each fund, inputs fail loudly on bad rows, and the committed outputs match a fresh run. |
| Salesforce metadata (`force-app/`) | Deployed with the Salesforce CLI to a free Developer Edition org (36 components), sample data loaded, and checked in the browser: the gift page with its allocations and the Raised by Fund report. |
| Salesforce round trip | Works. Exporting from the org and running the matcher on the export gives the same exception list and totals as the committed sample. |
| Power BI project (`powerbi/`) | Generated as `.pbip` (TMDL model, PBIR report, three pages). Static checks pass: every visual field, DAX reference and relationship resolves, and table columns match the CSVs. **It has not been opened in Power BI Desktop yet** (Windows only), so page layout and rendering are unverified. |
| Budget vs raised | A third Power BI page compares the October budget with hard-credit gifts and bookings by fund. One month only. |
| QuickBooks sandbox read | Not built. The ledger is a CSV in a journal-report shape. The read-only accounting connector pattern in [audited-mcp-connector](https://github.com/andreakcook/audited-mcp-connector) is the next step. |
| Screenshots and walkthrough GIF | Not captured yet. |
| CI | Workflow written (tests, metadata XML check, rebuild check). It runs once the repo is on GitHub. |

## Design decisions

The data flow is drawn in [docs/architecture.md](docs/architecture.md), and the main trade-offs are written up in [docs/decisions.md](docs/decisions.md).

- **Match at the grain finance books.** Finance books a deposit, not a gift, so gifts are grouped by deposit batch and fund before matching. A single-gift pass and a short-deposit pass (off by one or two gifts) catch what the batch pass cannot.
- **Closest date wins across all candidates at once.** Matching group by group in date order let a late-September gift take an October deposit that belonged to an October batch. Pairing globally by smallest date gap fixed it; a test keeps it fixed.
- **Date, amount and fund do the matching; the batch reference only breaks ties.** Many online gifts are $50 to the annual fund. When several deposits fit, the one whose memo names the batch wins.
- **Money in integer cents.** Totals tie exactly, and a fraction of a cent in an export is an error, not a rounding.
- **The bridge must tie, or the run fails.** Every item carries its signed effect by fund. "Unexplained" is computed, not assumed, and a nonzero value gives exit code 1.
- **The tool sorts; people decide.** It never posts an entry. The month-end run only reads exports from Salesforce and the ledger and writes its own files, and the finance director and development director sign off the month. A fund mismatch says the records disagree, not which one is right, and pledge policy is a decision for the two directors and the auditor.
- **One source for ownership.** `recon/rules.py` holds each type's owner and next step; the Power BI page reads it and a test keeps the month-end routine doc in step.
- **Standard Opportunity plus three small custom objects.** The gift is a standard Opportunity; `Fund__c`, `Gift_Allocation__c` (one row per fund a gift is designated to) and `Soft_Credit__c` carry the rest. No managed package is needed, so it deploys to any org, and the only org-specific piece is the export query in `scripts/export_salesforce.py`.
- **The gift page is scoped to this app.** The record page with allocations and soft credits is assigned inside the Gift Reconciliation app only, so the org's default Opportunity page is untouched.

## Try it yourself

Python 3.10 or later and pytest for the matcher. The Salesforce CLI (`sf`) and a free Developer Edition org for the Salesforce side. Power BI Desktop (Windows) to open the report.

```bash
python3 -m recon
python3 -m pytest
```

Salesforce side:

```bash
sf org login web --alias <your-org-alias>
sf project deploy start -o <your-org-alias>
sf org assign permset -n Gift_Reconciliation -o <your-org-alias>
python3 scripts/load_salesforce.py --org <your-org-alias>
python3 scripts/export_salesforce.py --org <your-org-alias> --period 2026-10 --out exports/2026-10
python3 -m recon --salesforce exports/2026-10 --out exports/model
```

The loader upserts by external ID, so reruns create nothing new. The export reads gifts from a week before the month (so late gifts from the month before can be recognized as timing) through month end.

Power BI: on a Windows machine, rebuild the project with your local path, then open `powerbi/GiftToLedger.pbip` and refresh.

```bash
python powerbi/build_pbip.py --data-folder "C:\path\to\gift-to-ledger-reconciliation\data\model"
```

To change the sample: `python3 scripts/make_sample_data.py` (fixed seed, identical output every run), then `python3 -m recon` and `python3 powerbi/build_pbip.py`.

## Taking it to production

Sample data modeled on how real membership and finance operations run. Simplified for the sample build:

- One month, one ledger export file, three contribution accounts (`config/recon.json`).
- Item status is recomputed each run. A real close needs each item's status and closing note to persist (a Salesforce object or a SharePoint list).
- Refunds, chargebacks, in-kind gifts, matching gifts and pledge write-offs are not modeled. A negative ledger line is listed as "Missing in Salesforce" with a note to check for a refund.
- A deposit booked more than 7 days after its gifts does not pair, and shows as one item on each side. When two gifts with the same fund and amount compete for one deposit, the closest date wins and the other is listed; the tool does not flag that the choice was close.
- The Salesforce reports use a fixed October 2026 date range so the demo stays put; a live org would use Last Month.

A rollout would add:

- A read-only connection to the accounting system in place of the CSV export
- The organization's own gift entry batches and fund list, and its pledge policy written into the rules
- Persistent item status with sign-off history
- Sharing so each owner sees their items, and finance-only access to ledger detail
- Scheduling, error alerts and a privacy review for donor data

## What's in this repo

| Path | What it holds |
| --- | --- |
| `recon/` | The matcher: `sources.py` (read and validate), `match.py` (pair and classify), `rules.py` (owners and next steps), `model.py` (Power BI tables) |
| `config/recon.json` | Contribution accounts in scope and the date windows |
| `data/salesforce/`, `data/ledger/`, `data/budget.csv` | The October 2026 sample inputs |
| `data/model/` | The matcher's output, the tables Power BI reads |
| `force-app/main/default/` | Salesforce metadata: Fund, Gift Allocation and Soft Credit objects, gift fields on Opportunity, the Gift Reconciliation app and gift page, report type and three reports, permission set |
| `scripts/` | Sample data generator, Salesforce loader and read-only exporter |
| `powerbi/` | `build_pbip.py` and the generated `GiftToLedger.pbip` project |
| `docs/month-end-routine.md` | Who does what, when, for each item type |
| `tests/` | Matcher rules, story beats, input checks, Power BI project checks |

---

Built by Andrea K. Cook. All rights reserved, see [LICENSE](LICENSE).
