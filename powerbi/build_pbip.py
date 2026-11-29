#!/usr/bin/env python3
"""Build the Power BI project (.pbip: TMDL semantic model + PBIR report) over data/model.

Follows the powerbi-build-pipeline conventions: a DataFolder parameter, one Csv.Document
partition per CSV, TMDL tables named for the business, measures next to the facts they read.
Two changes from that pipeline: partitions set column types in Power Query (so amounts arrive
as fixed decimal, not text), and CSVs are read with QuoteStyle.Csv because notes contain commas.

Output is deterministic (lineage tags and visual names are derived from names, not random), so
the committed project can be rebuilt and compared byte for byte by the tests.

Usage:
    python3 powerbi/build_pbip.py
    python3 powerbi/build_pbip.py --data-folder "C:\\Users\\you\\gift-to-ledger-reconciliation\\data\\model"
"""

from __future__ import annotations

import argparse
import json
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "GiftToLedger"
DEFAULT_DATA_FOLDER = r"C:\gift-to-ledger-reconciliation\data\model"
NS = uuid.UUID("6f1c1b7e-4c55-4a52-9d1b-2f6a1b2c9e10")
MONEY = r"\$#,0.00;(\$#,0.00);\$#,0.00"

# table name -> (csv file, {column: type}); type is one of text, money, int, date
TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "Fund": ("dim_fund.csv", {"fund_code": "text", "fund_name": "text", "restriction": "text", "gl_class": "text",
                              "fund_sort": "int"}),
    "Exception Type": ("dim_exception_type.csv", {"exception_type": "text", "owner": "text", "next_step": "text",
                                                  "type_sort": "int"}),
    "Gift Line": ("fact_gift_line.csv", {
        "line_id": "text", "gift_id": "text", "donor_name": "text", "fund_code": "text", "gift_date": "date",
        "amount": "money", "gift_type": "text", "deposit_batch": "text", "credit_type": "text", "in_period": "int",
        "recon_status": "text", "match_id": "text", "exception_id": "text"}),
    "Ledger Line": ("fact_ledger_line.csv", {
        "line_id": "text", "je_number": "text", "entry_date": "date", "account_number": "text", "fund_code": "text",
        "amount": "money", "memo": "text", "in_period": "int", "recon_status": "text", "match_id": "text",
        "exception_id": "text"}),
    "Exception": ("fact_exception.csv", {
        "exception_id": "text", "exception_type": "text", "status": "text", "fund_code": "text",
        "development_fund_code": "text", "ledger_fund_code": "text", "donor_name": "text", "gift_ids": "text",
        "je_numbers": "text", "gift_date": "date", "ledger_date": "date", "development_amount": "money",
        "ledger_amount": "money", "difference": "money", "owner": "text", "next_step": "text", "note": "text"}),
    "Bridge": ("fact_bridge.csv", {"fund_code": "text", "step_sort": "int", "step": "text", "amount": "money"}),
    "Budget": ("fact_budget.csv", {"fund_code": "text", "month": "text", "budget": "money"}),
}
SORT_BY = {("Fund", "fund_name"): "fund_sort", ("Exception Type", "exception_type"): "type_sort",
           ("Bridge", "step"): "step_sort"}
RELATIONSHIPS = [("Gift Line", "fund_code", "Fund", "fund_code"), ("Ledger Line", "fund_code", "Fund", "fund_code"),
                 ("Exception", "fund_code", "Fund", "fund_code"), ("Bridge", "fund_code", "Fund", "fund_code"),
                 ("Budget", "fund_code", "Fund", "fund_code"),
                 ("Exception", "exception_type", "Exception Type", "exception_type")]
MEASURES: dict[str, list[tuple[str, str, str]]] = {  # table -> (name, DAX, format)
    "Gift Line": [
        ("Development Reported", "CALCULATE(SUM('Gift Line'[Amount]), 'Gift Line'[In Period] = 1)", MONEY),
        ("Development Hard Credit",
         "CALCULATE(SUM('Gift Line'[Amount]), 'Gift Line'[In Period] = 1, 'Gift Line'[Credit Type] = \"Hard\")", MONEY),
    ],
    "Ledger Line": [
        ("Finance Booked", "CALCULATE(SUM('Ledger Line'[Amount]), 'Ledger Line'[In Period] = 1)", MONEY),
        ("Booked and Matched Share",
         "DIVIDE(CALCULATE(SUM('Ledger Line'[Amount]), 'Ledger Line'[In Period] = 1, "
         "'Ledger Line'[Recon Status] = \"Matched\"), [Finance Booked])", "0.0%"),
    ],
    "Bridge": [
        ("Gap", "[Development Reported] - [Finance Booked]", MONEY),
        ("Bridge Amount", "SUM(Bridge[Amount])", MONEY),
        ("Explained by Items",
         "-CALCULATE(SUM(Bridge[Amount]), NOT (Bridge[Step] IN {\"Development reported\", \"Finance booked\", "
         "\"Unexplained\"}))", MONEY),
        ("Unexplained", "[Gap] - [Explained by Items]", MONEY),
    ],
    "Exception": [
        ("Open Items", "CALCULATE(COUNTROWS(Exception), Exception[Status] = \"Open\")", "0"),
        ("Watch Items", "CALCULATE(COUNTROWS(Exception), Exception[Status] = \"Watch\")", "0"),
        ("Open Item Amount", "CALCULATE(SUM(Exception[Difference]), Exception[Status] = \"Open\")", MONEY),
    ],
    "Budget": [
        ("Budget Amount", "SUM(Budget[Budget])", MONEY),
        ("Raised vs Budget", "[Development Hard Credit] - [Budget Amount]", MONEY),
        ("Booked vs Budget", "[Finance Booked] - [Budget Amount]", MONEY),
    ],
}
M_TYPE = {"text": "type text", "money": "Currency.Type", "int": "Int64.Type", "date": "type date"}
TMDL_TYPE = {"text": "string", "money": "decimal", "int": "int64", "date": "dateTime"}


LABEL_OVERRIDES = {"gift_ids": "Gift IDs", "je_numbers": "JE Numbers", "je_number": "JE Number", "line_id": "Line ID",
                   "gift_id": "Gift ID", "match_id": "Match ID", "exception_id": "Exception ID",
                   "gl_class": "GL Class", "in_period": "In Period"}


def label(source_column: str) -> str:
    """Business name shown in Power BI for a CSV column: fund_name -> Fund Name."""
    return LABEL_OVERRIDES.get(source_column, source_column.replace("_", " ").title())


def guid(*parts: str) -> str:
    return str(uuid.uuid5(NS, "/".join(parts)))


def q(name: str) -> str:
    """Quote a TMDL object name when it has a space."""
    return f"'{name}'" if " " in name else name


# ─── Semantic model (TMDL) ────────────────────────────────────────────────────

def table_tmdl(table: str) -> str:
    file, columns = TABLES[table]
    lines = [f"table {q(table)}", f"\tlineageTag: {guid('table', table)}", ""]
    for name, dax, fmt in MEASURES.get(table, []):
        lines += [f"\tmeasure '{name}' = {dax}", f"\t\tformatString: {fmt}",
                  f"\t\tlineageTag: {guid('measure', table, name)}", ""]
    for column, kind in columns.items():
        lines += [f"\tcolumn {q(label(column))}", f"\t\tdataType: {TMDL_TYPE[kind]}"]
        if kind == "money":
            lines.append(f"\t\tformatString: {MONEY}")
        if kind == "date":
            lines.append("\t\tformatString: yyyy-mm-dd")
        lines += [f"\t\tlineageTag: {guid('column', table, column)}",
                  f"\t\tsummarizeBy: {'sum' if kind == 'money' else 'none'}", f"\t\tsourceColumn: {column}"]
        if (table, column) in SORT_BY:
            lines.append(f"\t\tsortByColumn: {q(label(SORT_BY[(table, column)]))}")
        lines.append("")
    types = ", ".join(f'{{"{c}", {M_TYPE[k]}}}' for c, k in columns.items())
    lines += [f"\tpartition {q(table)} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
              f'\t\t\t\t    Source = Csv.Document(File.Contents(DataFolder & "\\{file}"), '
              '[Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
              '\t\t\t\t    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),',
              f'\t\t\t\t    Typed = Table.TransformColumnTypes(Promoted, {{{types}}}, "en-US")',
              "\t\t\t\tin", "\t\t\t\t    Typed", ""]
    return "\n".join(lines)


def write_model(root: Path, data_folder: str) -> None:
    model = root / f"{NAME}.SemanticModel"
    definition = model / "definition"
    (definition / "tables").mkdir(parents=True)
    write_json(model / "definition.pbism", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "settings": {}})
    write_json(model / ".platform", platform("SemanticModel"))
    (definition / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1567\n", encoding="utf-8")
    refs = "\n".join(f"ref table {q(t)}" for t in TABLES)
    (definition / "model.tmdl").write_text(
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n\tsourceQueryCulture: en-US\n"
        "\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
        f"{refs}\n\nref cultureInfo en-US\n", encoding="utf-8")
    escaped = data_folder.replace('"', '""')
    (definition / "expressions.tmdl").write_text(
        f'expression DataFolder = "{escaped}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {guid('expression', 'DataFolder')}\n\n"
        "\tannotation PBI_ResultType = Text\n", encoding="utf-8")
    (definition / "cultures").mkdir()
    (definition / "cultures" / "en-US.tmdl").write_text("cultureInfo en-US\n", encoding="utf-8")
    for table in TABLES:
        (definition / "tables" / f"{table}.tmdl").write_text(table_tmdl(table), encoding="utf-8")
    blocks = []
    for from_table, from_col, to_table, to_col in RELATIONSHIPS:
        blocks.append(f"relationship {guid('rel', from_table, from_col, to_table)}\n"
                      f"\tfromColumn: {q(from_table)}.{q(label(from_col))}\n\ttoColumn: {q(to_table)}.{q(label(to_col))}\n")
    (definition / "relationships.tmdl").write_text("\n".join(blocks), encoding="utf-8")


# ─── Report (PBIR) ────────────────────────────────────────────────────────────

def column(table: str, source_column: str) -> dict:
    name = label(source_column)
    return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def measure(table: str, name: str) -> dict:
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def visual(page: str, key: str, kind: str, box: tuple[int, int, int, int], title: str, roles: dict) -> dict:
    x, y, w, h = box
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/1.3.0/schema.json",
        "name": guid("visual", page, key).replace("-", "")[:20],
        "position": {"x": x, "y": y, "z": 0, "width": w, "height": h},
        "visual": {
            "visualType": kind,
            "query": {"queryState": {role: {"projections": fields} for role, fields in roles.items()}},
            "visualContainerObjects": {"title": [{"properties": {
                "show": {"expr": {"Literal": {"Value": "true"}}},
                "text": {"expr": {"Literal": {"Value": "'" + title.replace("'", "''") + "'"}}}}}]},
            "drillFilterOtherVisuals": True,
        },
    }


def pages() -> list[tuple[str, str, list[dict]]]:
    summary = "raised_vs_booked"
    cards = [("Development Reported", "Gift Line"), ("Finance Booked", "Ledger Line"), ("Gap", "Bridge"),
             ("Unexplained", "Bridge")]
    summary_visuals = [visual(summary, f"card{n}", "card", (24 + n * 312, 24, 296, 112), name,
                              {"Values": [measure(table, name)]}) for n, (name, table) in enumerate(cards)]
    summary_visuals += [
        visual(summary, "byfund", "tableEx", (24, 152, 1232, 220), "Raised vs booked by fund",
               {"Values": [column("Fund", "fund_name"), column("Fund", "restriction"),
                           measure("Gift Line", "Development Reported"), measure("Ledger Line", "Finance Booked"),
                           measure("Bridge", "Gap"), measure("Bridge", "Explained by Items"),
                           measure("Bridge", "Unexplained")]}),
        visual(summary, "bridge", "pivotTable", (24, 388, 1232, 308),
               "From development's total to finance's total: each reconciling item by fund",
               {"Rows": [column("Bridge", "step")], "Columns": [column("Fund", "fund_name")],
                "Values": [measure("Bridge", "Bridge Amount")]}),
    ]
    work = "exceptions_to_clear"
    work_visuals = [
        visual(work, "owner", "slicer", (24, 24, 296, 160), "Owner", {"Values": [column("Exception Type", "owner")]}),
        visual(work, "status", "slicer", (24, 200, 296, 96), "Status", {"Values": [column("Exception", "status")]}),
        visual(work, "open", "card", (24, 312, 144, 96), "Open Items", {"Values": [measure("Exception", "Open Items")]}),
        visual(work, "watch", "card", (176, 312, 144, 96), "Watch Items",
               {"Values": [measure("Exception", "Watch Items")]}),
        visual(work, "bytype", "clusteredBarChart", (24, 424, 296, 272), "Open item amount by type",
               {"Category": [column("Exception Type", "exception_type")],
                "Y": [measure("Exception", "Open Item Amount")]}),
        visual(work, "list", "tableEx", (336, 24, 920, 672), "Exceptions to clear, with owner and next step",
               {"Values": [column("Exception", "exception_id"), column("Exception", "exception_type"),
                           column("Exception", "status"), column("Fund", "fund_name"),
                           column("Exception", "donor_name"), column("Exception", "difference"),
                           column("Exception", "owner"), column("Exception", "next_step"),
                           column("Exception", "note"), column("Exception", "gift_ids"),
                           column("Exception", "je_numbers")]}),
    ]
    budget = "budget_vs_raised"
    budget_visuals = [
        visual(budget, "chart", "clusteredColumnChart", (24, 24, 1232, 400), "October budget, raised and booked by fund",
               {"Category": [column("Fund", "fund_name")],
                "Y": [measure("Budget", "Budget Amount"), measure("Gift Line", "Development Hard Credit"),
                      measure("Ledger Line", "Finance Booked")]}),
        visual(budget, "table", "tableEx", (24, 440, 1232, 256), "Budget vs raised (hard credit) and booked",
               {"Values": [column("Fund", "fund_name"), measure("Budget", "Budget Amount"),
                           measure("Gift Line", "Development Hard Credit"), measure("Budget", "Raised vs Budget"),
                           measure("Ledger Line", "Finance Booked"), measure("Budget", "Booked vs Budget")]}),
    ]
    return [(summary, "Raised vs booked", summary_visuals), (work, "Exceptions to clear", work_visuals),
            (budget, "Budget vs raised", budget_visuals)]


def write_report(root: Path) -> None:
    report = root / f"{NAME}.Report"
    definition = report / "definition"
    write_json(report / "definition.pbir", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    write_json(report / ".platform", platform("Report"))
    write_json(definition / "version.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"})
    write_json(definition / "report.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/1.0.0/schema.json",
        "themeCollection": {"baseTheme": {"name": "CY24SU10", "reportVersionAtImport": "5.55",
                                          "type": "SharedResources"}},
        "layoutOptimization": "None"})
    page_list = pages()
    write_json(definition / "pages" / "pages.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": [p[0] for p in page_list], "activePageName": page_list[0][0]})
    for name, display, visuals in page_list:
        folder = definition / "pages" / name
        write_json(folder / "page.json", {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/1.3.0/schema.json",
            "name": name, "displayName": display, "displayOption": "FitToPage", "height": 720, "width": 1280})
        for v in visuals:
            write_json(folder / "visuals" / v["name"] / "visual.json", v)


def platform(kind: str) -> dict:
    return {"$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {"type": kind, "displayName": NAME},
            "config": {"version": "2.0", "logicalId": guid("platform", kind)}}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def build(out: Path, data_folder: str = DEFAULT_DATA_FOLDER) -> None:
    for item in (out / f"{NAME}.SemanticModel", out / f"{NAME}.Report"):
        if item.exists():
            shutil.rmtree(item)
    write_json(out / f"{NAME}.pbip", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}})
    write_model(out, data_folder)
    write_report(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "powerbi")
    parser.add_argument("--data-folder", default=DEFAULT_DATA_FOLDER,
                        help="absolute Windows path to data/model on the machine that opens the project")
    args = parser.parse_args()
    build(args.out, args.data_folder)
    print(f"Wrote {args.out / (NAME + '.pbip')}")


if __name__ == "__main__":
    main()
