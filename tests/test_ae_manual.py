"""Three policies in March 2026, small enough to check with a calculator.

Annual rates used here (not the project tables): q = 0.002, 0.004, 0.001.

  policy  days active               q      mu = -ln(1-q)  E = days/365 * mu   SA    E * SA
  A       31  (whole month)         0.002  0.0020020027   0.0001700331        100   0.0170033
  B       10  (dies 10 March)       0.004  0.0040080214   0.0001098088        200   0.0219618
  C       10  (issued 22 March)     0.001  0.0010005003   0.0000274110        300   0.0082233
  total                                                   0.0003072529              0.0471884

  Actual: 1 death (B), amount 200.
"""
import numpy as np
import pandas as pd
import pytest

from ae import ae_table, credibility, flag, garwood
from generate_data import Assumptions, load_config


@pytest.fixture
def result(tmp_path):
    ages = pd.DataFrame({"usia": range(111), "q_male": 0.002, "q_female": 0.004})
    ages.loc[ages["usia"] == 30, "q_male"] = 0.001
    ages.to_csv(tmp_path / "mortality.csv", index=False)
    pd.DataFrame({"durasi_tahun": [1, 2], "Agency": 0.10, "Digital": 0.20}).melt(
        "durasi_tahun", var_name="kanal", value_name="lapse_rate").to_csv(tmp_path / "lapse.csv", index=False)
    cfg = load_config()
    cfg["assumptions"].update(mortality_file="mortality.csv", lapse_file="lapse.csv")

    policies = pd.DataFrame({
        "policy_id": list("ABC"), "product": ["Term Life", "Term Life", "Endowment"],
        "channel": ["Agency", "Agency", "Digital"], "sex": ["M", "F", "M"],
        "issue_date": pd.to_datetime(["2023-06-01", "2025-08-01", "2026-03-22"]),
        "dob": pd.to_datetime(["1985-07-01", "1975-07-01", "1995-07-01"]),
        "sum_assured": [100, 200, 300], "term_years": 20})
    events = pd.DataFrame({"policy_id": ["B"], "event_type": ["death"],
                           "event_date": pd.to_datetime(["2026-03-10"])})
    return ae_table(policies, events, "2026-03", cfg, Assumptions(cfg, root=tmp_path))


def pick(table, decrement, basis, **where):
    table = table[(table["decrement"] == decrement) & (table["basis"] == basis) & (table["month"] == "2026-03")]
    for column, value in {"slice": "total", **where}.items():
        table = table[table[column] == value]
    assert len(table) == 1
    return table.iloc[0]


def test_three_policies_by_hand(result):
    row = pick(result, "mortality", "month")
    assert row["exposure"] == pytest.approx((31 + 10 + 10) / 365)
    assert row["actual"] == 1
    assert row["expected"] == pytest.approx(0.0003072529, abs=1e-10)
    assert row["ae"] == pytest.approx(1 / 0.0003072529, rel=1e-6)
    assert row["actual_amount"] == 200
    assert row["expected_amount"] == pytest.approx(0.0471884, abs=1e-7)
    assert row["flag"] == "grey"


def test_lapse_uses_the_force_not_the_annual_rate(result):
    row = pick(result, "lapse", "month")
    by_hand = (41 * -np.log(0.9) + 10 * -np.log(0.8)) / 365
    assert (row["actual"], row["expected"]) == (0, pytest.approx(by_hand))


def test_products_add_up_to_the_total(result):
    parts = [pick(result, "mortality", "month", slice="product", product=p)["expected"]
             for p in ("Term Life", "Endowment")]
    assert sum(parts) == pytest.approx(pick(result, "mortality", "month")["expected"])


def test_year_to_date_adds_up_the_months(result):
    months = result[(result["decrement"] == "mortality") & (result["basis"] == "month")
                    & (result["slice"] == "total")]
    assert len(months) == 3
    assert pick(result, "mortality", "ytd")["expected"] == pytest.approx(months["expected"].sum())


def test_a_cell_with_nobody_exposed_is_grey_and_has_no_ratio(result):
    row = result[(result["slice"] == "product") & (result["product"] == "Endowment")
                 & (result["month"] == "2026-01") & (result["basis"] == "month")
                 & (result["decrement"] == "mortality")].iloc[0]
    assert row["expected"] == 0 and pd.isna(row["ae"]) and pd.isna(row["ci_high"])
    assert row["flag"] == "grey" and pd.isna(row["ae_credible"])


def test_flags():
    # expected, actual: too little data / clearly high / clearly low / in between
    expected, actual = np.array([4.9, 20, 20, 20]), np.array([30, 40, 5, 22])
    low, high = garwood(actual, expected)
    assert flag(expected, low, high, 5).tolist() == ["grey", "red", "green", "normal"]


def test_credibility():
    # n0 = (1.645 / 0.05)^2 = 1,082.41 claims for full credibility
    assert credibility([0, 1082.41 / 4, 1082.41, 5000], 1.645, 0.05) == pytest.approx([0, 0.5, 1, 1], abs=1e-6)
