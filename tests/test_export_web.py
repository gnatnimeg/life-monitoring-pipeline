"""The web files hold the same figures as the Excel report."""
import json
import re

import openpyxl
import pandas as pd
import pytest

from ae import ae_table
from checks import load_raw, run_checks
from commentary import write_commentary
from export_web import CELL_COLUMNS, FORMULAS, PREVIEW, page_wording, write_month, write_site
from generate_data import Assumptions, generate
from report_excel import METHODOLOGY, write_report
from reserves import MOVEMENT, reserve_movement

MONTH = "2026-08"


@pytest.fixture
def site(small_cfg, tmp_path):
    """The web folder and the Excel report of one month, from a small portfolio."""
    generate(small_cfg, tmp_path)
    assume = Assumptions(small_cfg)
    raw = load_raw(tmp_path)
    policies, events, checks = run_checks(*raw, MONTH)
    ae = ae_table(policies, events, MONTH, small_cfg, assume)
    reserves = reserve_movement(policies, events, MONTH, small_cfg, assume)
    tables = (policies, events, checks, ae, reserves, write_commentary(ae, checks, MONTH, small_cfg["flags"]))
    report = write_report(tmp_path / f"Monthly_Monitoring_{MONTH}.xlsx", MONTH, small_cfg, assume, *tables)
    web = tmp_path / "web"
    write_month(MONTH, report, *tables, web=web)
    write_site(small_cfg, *raw, web=web)
    return web, openpyxl.load_workbook(report, data_only=True), raw


def read(web, name):
    def reject(constant):
        raise AssertionError(f"{constant} is not valid JSON")
    return json.loads((web / f"data/{name}.json").read_text(encoding="utf-8"), parse_constant=reject)


@pytest.mark.parametrize("sheet, study", [("AE_Mortality", "mortality"), ("AE_Lapse", "lapse")])
def test_ae_equals_the_excel_report(site, sheet, study):
    web, book, _ = site
    cells = read(web, MONTH)["cells"]
    names = {"Portfolio": "All", "All products": "All", "All channels": "All"}
    for row in book[sheet].iter_rows(min_row=7, max_row=22, values_only=True):
        product, channel = names.get(row[0], row[0]), names.get(row[1], row[1])
        shown = dict(zip(CELL_COLUMNS, cells[f"{study}|ytd|{product}|{channel}"][-1]))
        assert [shown[c] for c in ("actual", "expected", "ae", "ci_low", "ci_high", "z", "ae_amount")] == pytest.approx(
            [row[3], row[4], row[5], row[6], row[7], row[9], row[13]], rel=1e-8)
        assert shown["flag"].capitalize() == row[8]


def test_reserves_checks_and_commentary_equal_the_excel_report(site):
    web, book, _ = site
    content = read(web, MONTH)
    rows = {r[0]: r for r in book["Reserve_Movement"].iter_rows(min_row=6, values_only=True)}
    for period, name in (("month", MONTH), ("ytd", "Year to date")):
        assert [content["reserves"][period][c] for c in MOVEMENT] == list(rows[name][1:8])
    assert content["reserve_check"] == 0
    for shown, row in zip(content["checks"], book["Data_Checks"].iter_rows(min_row=6, max_row=12, values_only=True)):
        assert (shown["code"], shown["check"], shown["rows_affected"], shown["status"], shown["detail"]) == row[:5]
    in_excel = [book["Summary"][f"A{5 + i}"].value for i in range(len(content["commentary"]))]
    assert [page_wording(sentence) for sentence in in_excel] == content["commentary"]


def test_monthly_mortality_is_only_there_for_the_whole_portfolio(site):
    cells = read(site[0], MONTH)["cells"]
    assert [k for k in cells if k.startswith("mortality|month")] == ["mortality|month|All|All"]


def test_example_data_is_the_raw_input_with_its_events(site):
    web, _, (policies, events) = site
    example = pd.read_csv(web / "downloads/data_example.csv")
    assert len(example) == len(policies)
    assert example["policy_id"].tolist() == policies["policy_id"].tolist()
    assert set(example.loc[example["event_type"].notna(), "policy_id"]) == set(events["policy_id"])
    preview = read(web, "preview")
    assert [c["name"] for c in preview["columns"]] == list(example.columns)
    # The table on the page has policies that ended as well, so its event columns are not all empty
    shown = pd.DataFrame(preview["rows"], columns=example.columns)
    assert shown["event_type"].fillna("in force").value_counts(sort=False).to_dict() == PREVIEW
    in_file = example[example["policy_id"].isin(shown["policy_id"])].set_index("policy_id")
    for column in ("event_date", "claim_amount", "sum_assured"):
        assert shown.set_index("policy_id")[column].dropna().to_dict() == in_file[column].dropna().to_dict()


def test_every_download_and_month_in_the_index_exists(site):
    web, index = site[0], read(site[0], "index")
    assert index["months"] == [MONTH]
    assert set(index["downloads"]) == {"data_example.csv", f"Monthly_Monitoring_{MONTH}.xlsx"}
    for name, size in index["downloads"].items():
        assert (web / "downloads" / name).stat().st_size == size


def test_the_methodology_has_the_words_of_the_excel_report_and_every_formula_in_tex(site):
    web, _, _ = site
    methodology = read(web, "index")["methodology"]
    drawn = [part for _, parts in methodology for part in parts if isinstance(part, dict)]
    words = [part for _, parts in methodology for part in parts if isinstance(part, str)]
    assert [(topic, "".join(p if isinstance(p, str) else p["text"] for p in parts)) for topic, parts in methodology] == METHODOLOGY
    assert sorted(part["text"] for part in drawn) == sorted(words for words, _, _ in FORMULAS)
    assert not [part for part in words if re.search("[√²μν]| = ", part)]      # a formula that is still plain text
