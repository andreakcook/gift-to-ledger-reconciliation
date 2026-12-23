# Decisions

Short records of the choices that shape this solution. Each one names what was given up.

## 1. Match at the deposit, not the gift

Chose to group gifts by deposit batch and fund and pair each group with one ledger line, over
pairing gift by gift, because finance books a deposit, not a gift. A batch of online gifts is one
journal line, and a gift-by-gift pass would find nothing to pair it with. Short-deposit and
single-gift passes (`recon/match.py`) pick up what the batch pass cannot.

Cost we accepted: a deposit booked more than 7 days after its latest gift does not pair and shows
as one item on each side, and the short-deposit pass only looks for one or two missing gifts.

## 2. Pair globally by closest date, with the batch memo as tie-breaker only

Chose to collect every candidate pair and take them in order of (memo names the batch, smallest
date gap) across all groups at once, over matching group by group in date order, because the
sequential version let a late-September gift take an October deposit that belonged to an October
batch. Date, amount and fund do the matching; the batch reference in the memo only breaks ties, so
a missing or mistyped memo does not stop a match. `test_early_gift_does_not_take_a_later_batch_deposit`
and `test_batch_named_in_the_memo_wins_a_tie` keep both behaviors fixed.

Cost we accepted: when two equal gifts compete for one deposit, the closest date wins and the
other is listed, without a flag saying the choice was close.

## 3. Integer cents, and the run fails unless the bridge ties

Chose to hold every amount as integer cents and compute "Unexplained" per fund as development's
total minus finance's total minus every item's signed effect, over float math with a tolerance,
because a month-end bridge is only useful if it ties exactly. A fraction of a cent in an export
fails the input check (`recon/sources.py`), and any nonzero "Unexplained" returns exit code 1 so a
scheduled run cannot pass quietly.

Cost we accepted: a messy export stops the run instead of being rounded through, and someone has to
fix the source file first.

## 4. The tool sorts; people decide and make every correction

Chose a matcher that reads exports and writes only its own CSVs, over one that posts reclasses or
edits gifts, because a fund mismatch says the two records disagree, not which one is right, and
pledge policy belongs to the finance director, the development director and the auditor. Every
item carries an owner and a next step, and the two directors sign off the month.

Cost we accepted: every fix is manual, and item status is recomputed each run rather than stored,
so a real close needs a place to keep status and closing notes.

## 5. One source for ownership, and plain Salesforce objects

Chose to keep each exception type's owner and next step in `recon/rules.py` and have the Power BI
page and `docs/month-end-routine.md` follow it (a test fails if the doc drifts), over writing
ownership in three places. On the Salesforce side, chose a standard Opportunity plus three small
custom objects (`Fund__c`, `Gift_Allocation__c`, `Soft_Credit__c`) over a managed package, so the
metadata deploys to any org and the only org-specific piece is the export query.

Cost we accepted: an organization already on a nonprofit package would need the export query in
`scripts/export_salesforce.py` rewritten for its own objects.
