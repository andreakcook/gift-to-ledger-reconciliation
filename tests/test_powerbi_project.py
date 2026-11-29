"""Static checks on the Power BI project. These run without Power BI Desktop (Windows only), so they
prove the files agree with each other and with the data, not that Desktop renders the pages."""

from __future__ import annotations

import csv
import filecmp
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "powerbi"))
import build_pbip  # noqa: E402

PROJECT = ROOT / "powerbi"
MODEL = PROJECT / f"{build_pbip.NAME}.SemanticModel" / "definition"
REPORT = PROJECT / f"{build_pbip.NAME}.Report" / "definition"


def parse_tables() -> dict[str, dict]:
    """Read each table's columns (name -> sourceColumn), measures (name -> DAX) and partition file."""
    tables = {}
    for path in sorted((MODEL / "tables").glob("*.tmdl")):
        text = path.read_text(encoding="utf-8")
        name = re.match(r"table '?([^'\n]+)'?", text).group(1)
        columns = dict(re.findall(r"\tcolumn '?([^'\n]+?)'?\n(?:\t\t.*\n)*?\t\tsourceColumn: (\w+)", text))
        measures = dict(re.findall(r"\tmeasure '([^']+)' = (.+)", text))
        file = re.search(r'DataFolder & "\\([^"]+)"', text).group(1)
        tables[name] = {"columns": columns, "measures": measures, "file": file}
    return tables


TABLES = parse_tables()


def all_visuals() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(REPORT.glob("pages/*/visuals/*/visual.json"))]


def test_committed_project_matches_a_fresh_build(tmp_path):
    build_pbip.build(tmp_path)
    committed = sorted(p.relative_to(PROJECT) for p in PROJECT.rglob("*") if p.is_file() and p.suffix != ".py"
                       and "__pycache__" not in p.parts)
    fresh = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert committed == fresh
    for rel in fresh:
        assert filecmp.cmp(PROJECT / rel, tmp_path / rel, shallow=False), f"{rel} is stale; run powerbi/build_pbip.py"


def test_every_table_reads_an_existing_csv_with_the_same_columns():
    assert set(TABLES) == set(build_pbip.TABLES)
    for name, table in TABLES.items():
        with (ROOT / "data" / "model" / table["file"]).open(newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh))
        assert list(table["columns"].values()) == header, name


def test_every_visual_field_exists_in_the_model():
    visuals = all_visuals()
    assert len(visuals) == 14
    for v in visuals:
        for role in v["visual"]["query"]["queryState"].values():
            for projection in role["projections"]:
                (kind, ref), = projection["field"].items()
                table, prop = ref["Expression"]["SourceRef"]["Entity"], ref["Property"]
                pool = TABLES[table]["columns"] if kind == "Column" else TABLES[table]["measures"]
                assert prop in pool, f"{v['name']}: {table}[{prop}] not found"


def test_every_dax_reference_resolves():
    measures = {m for t in TABLES.values() for m in t["measures"]}
    for table in TABLES.values():
        for name, dax in table["measures"].items():
            for quoted, bare_table, ref_col in re.findall(r"(?:'([^']+)'|\b(\w+))\[([^\]]+)\]", dax):
                ref_table = quoted or bare_table
                assert ref_col in TABLES[ref_table]["columns"], f"{name}: {ref_table}[{ref_col}]"
            for bare in re.findall(r"(?<![\w'\]])\[([^\]]+)\]", dax):
                assert bare in measures, f"{name}: [{bare}] is not a measure"


def test_no_measure_shares_a_name_with_any_column_or_other_measure():
    names = [m.lower() for t in TABLES.values() for m in t["measures"]]
    columns = {c.lower() for t in TABLES.values() for c in t["columns"]}
    assert len(names) == len(set(names))
    assert not set(names) & columns


def test_relationships_point_at_real_columns():
    text = (MODEL / "relationships.tmdl").read_text(encoding="utf-8")
    pairs = re.findall(r"(?:from|to)Column: '?([^'.]+)'?\.'?([^'\n]+)'?", text)
    assert len(pairs) == 2 * len(build_pbip.RELATIONSHIPS)
    for table, col in pairs:
        assert col in TABLES[table]["columns"], f"{table}.{col}"


@pytest.mark.parametrize("page", ["raised_vs_booked", "exceptions_to_clear", "budget_vs_raised"])
def test_pages_are_listed_and_visuals_fit_on_the_page(page):
    order = json.loads((REPORT / "pages" / "pages.json").read_text())["pageOrder"]
    assert page in order
    meta = json.loads((REPORT / "pages" / page / "page.json").read_text())
    for path in (REPORT / "pages" / page / "visuals").glob("*/visual.json"):
        pos = json.loads(path.read_text())["position"]
        assert pos["x"] + pos["width"] <= meta["width"] and pos["y"] + pos["height"] <= meta["height"]
