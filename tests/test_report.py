"""The Excel report: every sheet is there and its figures are those of Stages 2-4."""
import openpyxl
import pytest

from ae import ae_table
from checks import load_raw, run_checks
from commentary import write_commentary
from generate_data import Assumptions, generate
from report_excel import write_report
from reserves import MOVEMENT, reserve_movement

SHEETS = ["Summary", "AE_Mortality", "AE_Lapse", "Trend", "Reserve_Movement", "Data_Checks",
          "Assumptions", "Methodology"]
MONTH = "2026-08"


@pytest.fixture
def run(small_cfg, tmp_path):
    generate(small_cfg, tmp_path)
    assume = Assumptions(small_cfg)
    policies, events, checks = run_checks(*load_raw(tmp_path), MONTH)
    ae = ae_table(policies, events, MONTH, small_cfg, assume)
    reserves = reserve_movement(policies, events, MONTH, small_cfg, assume)
    commentary = write_commentary(ae, checks, MONTH, small_cfg["flags"])
    inputs = (MONTH, small_cfg, assume, policies, events, checks, ae, reserves, commentary)
    path = write_report(tmp_path / "report.xlsx", *inputs)
    return path, inputs


def test_sheets_and_no_error_values(run):
    book = openpyxl.load_workbook(run[0], data_only=True)
    assert book.sheetnames == SHEETS
    for sheet in book:
        for row in sheet.iter_rows(values_only=True):
            assert not any(isinstance(v, str) and v.startswith("#") for v in row), sheet.title


@pytest.mark.parametrize("sheet, decrement", [("AE_Mortality", "mortality"), ("AE_Lapse", "lapse")])
def test_ae_sheet_equals_stage_3(run, sheet, decrement):
    path, inputs = run
    ae = inputs[6]
    ae = ae[(ae["decrement"] == decrement) & (ae["basis"] == "ytd") & (ae["month"] == MONTH)]
    expected = {(r.product, r.channel): r for r in ae[ae["slice"] != "duration"].itertuples()}
    names = {"Portfolio": "All", "All products": "All", "All channels": "All"}

    rows = openpyxl.load_workbook(path, data_only=True)[sheet].iter_rows(min_row=7, max_row=22, values_only=True)
    seen = 0
    for product, channel, *values in rows:
        r = expected[(names.get(product, product), names.get(channel, channel))]
        numbers = [r.exposure, r.actual, r.expected, r.ae, r.ci_low, r.ci_high]
        assert values[:6] == pytest.approx(numbers)
        assert values[6] == r.flag.capitalize()
        assert values[7:9] == pytest.approx([r.z, r.ae_credible])
        assert values[9:12] == pytest.approx([r.actual_amount, r.expected_amount, r.ae_amount])
        seen += 1
    assert seen == len(expected) == 16


def test_reserves_and_checks_equal_stages_2_and_4(run):
    path, inputs = run
    checks, reserves = inputs[5], inputs[7]
    book = openpyxl.load_workbook(path, data_only=True)
    for i, r in enumerate(reserves.to_dict("records")):
        shown = [c.value for c in book["Reserve_Movement"][6 + i]]
        assert shown == [r["month"], *(r[c] for c in MOVEMENT), 0]
    for i, r in enumerate(checks.itertuples()):
        assert [c.value for c in book["Data_Checks"][6 + i]][:4] == [r.code, r.check, r.rows_affected, r.status]


def test_summary_shows_the_commentary(run):
    path, inputs = run
    sheet = openpyxl.load_workbook(path, data_only=True)["Summary"]
    sentences = inputs[8]
    assert [sheet.cell(5 + i, 1).value for i in range(len(sentences))] == sentences


def test_calculated_cells_are_live_formulas(run):
    sheet = openpyxl.load_workbook(run[0])["AE_Mortality"]
    assert "CHISQ.INV" in sheet["G7"].value and sheet["D10"].value == "=SUM(D7:D9)"


def test_same_inputs_give_an_identical_file(run, tmp_path):
    path, inputs = run
    again = write_report(tmp_path / "again.xlsx", *inputs)
    assert again.read_bytes() == path.read_bytes()
