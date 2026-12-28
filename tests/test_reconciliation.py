"""In-force and reserves reconcile to exactly zero, and the check can really fail."""
import numpy as np
import pandas as pd
import pytest

from checks import load_raw, run_checks
from generate_data import Assumptions, generate, load_config
from reserves import Reserves, reserve_movement


@pytest.fixture
def one_of_each():
    """Six endowments: stays, new, new but lapsed, dies, lapses, matures - all in March 2026."""
    policies = pd.DataFrame({
        "policy_id": list("ABCDEF"), "product": "Endowment", "channel": "Agency", "sex": "M",
        "issue_date": pd.to_datetime(["2020-05-10", "2026-03-05", "2026-03-06",
                                      "2019-01-20", "2021-08-01", "2016-03-15"]),
        "issue_age": 40, "sum_assured": 100_000_000, "term_years": 10})
    events = pd.DataFrame({
        "policy_id": list("CDEF"), "event_month": "2026-03",
        "event_type": ["lapse", "death", "lapse", "maturity"],
        "event_date": pd.to_datetime(["2026-03-20", "2026-03-10", "2026-03-31", "2026-03-15"])})
    return policies, events


def test_every_component_by_policy(one_of_each):
    cfg = load_config()
    policies, events = one_of_each
    assume = Assumptions(cfg)
    row = reserve_movement(policies, events, "2026-03", cfg, assume).set_index("month").loc["2026-03"]
    reserves = Reserves(policies, assume, 0.06)
    start = dict(zip("ABCDEF", reserves.at(np.datetime64("2026-03-01"))))
    end = dict(zip("ABCDEF", reserves.at(np.datetime64("2026-04-01"))))

    assert row["opening"] == start["A"] + start["D"] + start["E"] + start["F"]
    assert row["new_business"] == end["B"]                    # C came and went within the month
    assert row["in_force_change"] == end["A"] - start["A"]
    assert (row["death"], row["lapse"], row["maturity"]) == (-start["D"], -start["E"], -start["F"])
    assert row["closing"] == end["A"] + end["B"]
    assert row["check"] == 0


def test_an_event_booked_in_the_wrong_month_breaks_the_reserve_check(one_of_each):
    policies, events = one_of_each
    events.loc[1, "event_month"] = "2026-02"
    cfg = load_config()
    table = reserve_movement(policies, events, "2026-03", cfg, Assumptions(cfg)).set_index("month")
    assert table.loc["2026-03", "check"] != 0


def test_inforce_and_reserves_reconcile_every_month(small_cfg, tmp_path):
    generate(small_cfg, tmp_path)
    policies, events, _ = run_checks(*load_raw(tmp_path), "2026-12")
    table = reserve_movement(policies, events, "2026-12", small_cfg, Assumptions(small_cfg))
    assert len(table) == 12
    assert (table["check"] == 0).all()
    assert (table["closing"].to_numpy()[:-1] == table["opening"].to_numpy()[1:]).all()
    for month in table["month"]:
        checks = run_checks(*load_raw(tmp_path), month)[2].set_index("code")
        assert checks.loc["C06", "status"] == "PASS"
