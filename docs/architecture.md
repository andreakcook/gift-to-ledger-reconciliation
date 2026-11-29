# Architecture

Two systems keep their own numbers. This repo reads from both, never writes back to either, and
hands people a list to work and a bridge to sign.

```mermaid
flowchart LR
    subgraph inputs["Inputs (read only)"]
        SF[("Salesforce org<br/>Opportunity gifts, Gift_Allocation__c,<br/>Soft_Credit__c, Fund__c")]
        EXP["scripts/export_salesforce.py<br/>SOQL queries only"]
        SFCSV["data/salesforce/<br/>funds, gifts, allocations,<br/>soft_credits CSV"]
        GL[("General ledger")]
        GLCSV["data/ledger/journal_entries.csv<br/>journal report export"]
        CFG["config/recon.json<br/>contribution accounts, date windows"]
        BUD["data/budget.csv"]
        SF --> EXP --> SFCSV
        GL -->|"CSV export"| GLCSV
    end

    subgraph matcher["Matcher: python3 -m recon"]
        SRC["recon/sources.py<br/>read, validate, integer cents"]
        MATCH["recon/match.py<br/>group by deposit batch and fund,<br/>pair with a ledger line,<br/>then short deposit, single gift,<br/>fund mismatch, pledge passes"]
        RULES["recon/rules.py<br/>six types, each with owner and next step:<br/>Timing: staff accountant<br/>Fund mismatch: development ops, then staff accountant<br/>Missing in ledger: staff accountant<br/>Missing in Salesforce: development ops<br/>Pledge treatment: both directors<br/>Soft credit: development ops"]
        TIE{"Bridge ties to the cent<br/>for every fund?"}
        MODEL["recon/model.py"]
        SRC --> MATCH
        RULES --> MATCH
        MATCH --> TIE
        MATCH --> MODEL
    end

    SFCSV --> SRC
    GLCSV --> SRC
    CFG --> SRC
    BUD --> MODEL
    TIE -->|"no: exit 1, Unexplained shown"| STOP["Stop and find the gap<br/>before sign-off"]
    TIE -->|"yes: exit 0"| SIGN

    OUT["data/model/<br/>fact_bridge, fact_exception,<br/>gift and ledger lines, dims,<br/>run_summary.json"]
    MODEL --> OUT

    subgraph pbi["Power BI: powerbi/GiftToLedger.pbip"]
        P1["Raised vs booked<br/>bridge by fund"]
        P2["Exceptions to clear<br/>list by owner"]
        P3["Budget vs raised"]
    end
    OUT --> P1
    OUT --> P2
    OUT --> P3

    OWN["Each owner works their items<br/>in the source system"]
    SIGN["Finance director and<br/>development director<br/>sign off the month"]
    P2 --> OWN
    P1 --> SIGN
    OWN --> SIGN
```

The Power BI project is generated and passes static checks, but it has not been opened in Power BI
Desktop yet, so page layout is unverified. Any correction (a reclass, a missing gift) is made by a
person in Salesforce or the ledger, not by this tool.

## Components

| Component | Path | What it does |
| --- | --- | --- |
| Salesforce export | `scripts/export_salesforce.py`, `scripts/sf_rest.py` | Runs SOQL queries through the `sf` CLI and writes four CSVs for gifts dated from a week before the month through month end. Query only. |
| Ledger export | `data/ledger/journal_entries.csv` | Journal entries in a journal-report shape. Only the contribution accounts in `config/recon.json` are read. |
| Settings | `config/recon.json` | Contribution accounts, deposit lag (7 days), lookback and lookahead windows |
| Input checks | `recon/sources.py` | Converts amounts to integer cents, checks allocations add up to the gift, rejects unknown funds, missing columns and unmapped classes (exit 2) |
| Matcher | `recon/match.py` | Pairs gift groups (deposit batch and fund) with ledger lines in passes, most certain first, then classifies what is left and computes each item's signed effect by fund |
| Ownership | `recon/rules.py` | The six exception types, each with owner, next step and status (Watch for timing, Open for the rest). Single source for the Power BI page and `docs/month-end-routine.md` |
| Power BI tables | `recon/model.py` -> `data/model/` | Star schema CSVs plus `run_summary.json` |
| Power BI project | `powerbi/build_pbip.py` -> `powerbi/GiftToLedger.pbip` | Three pages: Raised vs booked, Exceptions to clear, Budget vs raised |
| Salesforce metadata | `force-app/main/default/` | Fund, Gift Allocation and Soft Credit objects, gift fields on Opportunity, app, gift page, report type and three reports, permission set |
| Demo loader | `scripts/load_salesforce.py` | Seeds a Developer Edition org with the fictional sample data. Setup only; not part of the month-end run. |
| Month-end routine | `docs/month-end-routine.md` | Who does what on business days 1 to 5, ending with the two directors signing off the bridge |
