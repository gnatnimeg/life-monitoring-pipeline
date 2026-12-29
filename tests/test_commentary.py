"""The commentary names the segment that deviates, and only that one."""
import pandas as pd
import pytest

from ae import ae_table
from commentary import MAX_SENTENCES, find_sources, write_commentary
from generate_data import Assumptions, load_config, simulate

FLAGS = {"confidence_level": 0.95, "min_expected": 5, "credibility_z": 1.645, "credibility_k": 0.05,
         "finding_consecutive_months": 2}
PRODUCTS = ["Term Life", "Whole Life", "Endowment"]
CHANNELS = ["Agency", "Bancassurance", "Digital"]
MONTHS = [f"2026-{m:02d}" for m in range(1, 7)]
CHECKS = pd.DataFrame({"code": ["C01", "C06"], "status": ["PASS", "PASS"], "rows_affected": [0, 0]})


def cells(multiplier, expected=200, decrement="lapse"):
    """Monthly product x channel cells; `multiplier(month, product, channel)` gives A/E."""
    rows = []
    for month in MONTHS:
        for product in PRODUCTS:
            for channel in CHANNELS:
                actual = round(expected * multiplier(month, product, channel))
                rows.append({"decrement": decrement, "basis": "month", "slice": "product_channel", "month": month,
                             "product": product, "channel": channel, "exposure": 1000.0, "actual": actual,
                             "expected": expected, "actual_amount": actual * 1e8, "expected_amount": expected * 1e8})
    return pd.DataFrame(rows)


def names(ae, flags=FLAGS):
    return [f["name"] for f in find_sources(ae, flags)[0]]


def test_only_the_source_is_named_not_what_it_colours():
    ae = cells(lambda m, p, c: 1.4 if c == "Bancassurance" else 1.0)
    assert names(ae) == ["Bancassurance"]
    text = " ".join(write_commentary(ae, CHECKS, MONTHS[-1], FLAGS))
    assert "Bancassurance lapse is significantly above" in text
    assert not any(other in text for other in ["Agency", "Digital", *PRODUCTS])


def test_two_separate_sources_are_both_found():
    ae = cells(lambda m, p, c: 1.5 if c == "Bancassurance" else 1.3 if p == "Term Life" else 1.0)
    assert names(ae) == ["Bancassurance", "Term Life"]


def test_low_experience_is_reported_as_below():
    text = write_commentary(cells(lambda m, p, c: 0.6 if c == "Digital" else 1.0), CHECKS, MONTHS[-1], FLAGS)[0]
    assert text.startswith("Digital lapse is significantly below") and "less lapsed sum assured" in text


def test_one_red_month_is_not_a_finding():
    ae = cells(lambda m, p, c: 3.0 if c == "Bancassurance" and m == MONTHS[-1] else 1.0)
    assert names(ae) == []
    assert write_commentary(ae, CHECKS, MONTHS[-1], FLAGS)[0].startswith("No product or channel meets the rule")


def test_grey_cells_are_never_a_finding():
    # 0.5 expected per cell: 1.5 a month and 9 a year per channel, so every month is grey
    assert names(cells(lambda m, p, c: 6.0 if c == "Bancassurance" else 0.0, expected=0.5)) == []


def test_later_months_are_not_used():
    ae = cells(lambda m, p, c: 1.4 if c == "Bancassurance" and m >= "2026-04" else 1.0)
    assert "No product or channel" in write_commentary(ae, CHECKS, "2026-04", FLAGS)[0]
    assert "April to May" in write_commentary(ae, CHECKS, "2026-05", FLAGS)[0]


def test_findings_are_sorted_by_amount_and_limited_to_five_sentences():
    small = cells(lambda m, p, c: 3.0 if p == "Term Life" else 1.0, expected=10, decrement="mortality")
    large = cells(lambda m, p, c: 1.5 if c == "Bancassurance" else 1.3 if p == "Endowment" else 1.0)
    failed = CHECKS.assign(status=["WARN", "FAIL"], rows_affected=[3, 1])
    text = write_commentary(pd.concat([small, large]), failed, MONTHS[-1], FLAGS)
    assert len(text) == MAX_SENTENCES
    assert "do not reconcile" in text[0]
    assert [t.split(" is significantly")[0] for t in text[1:4]] == [
        "Bancassurance lapse", "Endowment lapse outside Bancassurance", "Term Life mortality"]
    assert "3 rows with a problem (C01)" in text[-1]


@pytest.mark.parametrize("checks, expected", [
    (CHECKS, "All data checks passed."),
    (CHECKS.assign(status=["WARN", "PASS"], rows_affected=[12, 0]),
     "The data checks found 12 rows with a problem (C01); see the Data_Checks sheet."),
    (CHECKS.assign(status=["WARN", "PASS"], rows_affected=[1, 0]),
     "The data checks found 1 row with a problem (C01); see the Data_Checks sheet.")])
def test_data_sentence(checks, expected):
    assert write_commentary(cells(lambda m, p, c: 1.0), checks, MONTHS[-1], FLAGS)[-1] == expected


def test_the_built_in_deviations_are_found_and_nothing_else():
    """The whole chain on the real settings: simulate, measure A/E, name the source."""
    cfg = load_config()
    assume = Assumptions(cfg)
    policies, events, _ = simulate(cfg, assume)
    ae = ae_table(policies, events, "2026-12", cfg, assume)
    ae = ae[(ae["basis"] == "month") & (ae["slice"] == "product_channel")]

    def found(study, until):
        return names(ae[(ae["decrement"] == study) & (ae["month"] <= until)], cfg["flags"])

    assert (found("mortality", "2026-06"), found("lapse", "2026-06")) == ([], [])      # both start in July
    assert (found("mortality", "2026-12"), found("lapse", "2026-12")) == (["Term Life"], ["Bancassurance"])
