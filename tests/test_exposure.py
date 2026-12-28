"""Central exposure: which days count, and which assumption row applies."""
import numpy as np
import pandas as pd
import pytest

from exposure import force, policy_months, with_exits
from generate_data import Assumptions, load_config


@pytest.fixture(scope="module")
def assume():
    return Assumptions(load_config())


def one_policy(assume, month, issue="2020-05-10", term=20, dob="1980-03-15", event=None):
    policies = pd.DataFrame({
        "policy_id": ["A"], "product": "Term Life", "channel": "Agency", "sex": "M",
        "issue_date": pd.to_datetime([issue]), "dob": pd.to_datetime([dob]),
        "sum_assured": 100, "term_years": term})
    kind, date = event or (None, None)
    events = pd.DataFrame({"policy_id": ["A"], "event_type": [kind], "event_date": pd.to_datetime([date])})
    return policy_months(with_exits(policies, events if event else events[:0]), month, assume)


@pytest.mark.parametrize("case, month, kwargs, days", [
    ("whole month", "2026-03", {}, 31),
    ("whole February", "2026-02", {}, 28),
    ("death on the 10th", "2026-03", {"event": ("death", "2026-03-10")}, 10),
    ("death on the 1st", "2026-03", {"event": ("death", "2026-03-01")}, 1),
    ("lapse on the last day", "2026-03", {"event": ("lapse", "2026-03-31")}, 31),
    ("death next month", "2026-03", {"event": ("death", "2026-04-02")}, 31),
    ("issued on the 22nd", "2026-03", {"issue": "2026-03-22"}, 10),
    ("issued and lapsed", "2026-03", {"issue": "2026-03-05", "event": ("lapse", "2026-03-20")}, 16),
    ("matures on the 10th", "2026-03", {"issue": "2006-03-10", "event": ("maturity", "2026-03-10")}, 9),
])
def test_days_that_count(assume, case, month, kwargs, days):
    table = one_policy(assume, month, **kwargs)
    assert table["days"].tolist() == [days]
    assert table["exposure"].iloc[0] == pytest.approx(days / 365)


@pytest.mark.parametrize("case, month, kwargs", [
    ("died last month", "2026-04", {"event": ("death", "2026-03-31")}),
    ("not issued yet", "2026-02", {"issue": "2026-03-01"}),
    ("matures on the 1st", "2026-03", {"issue": "2006-03-01", "event": ("maturity", "2026-03-01")}),
])
def test_inactive_policies_have_no_row(assume, case, month, kwargs):
    assert one_policy(assume, month, **kwargs).empty


def test_event_is_marked_only_in_its_own_month(assume):
    event = ("death", "2026-04-02")
    assert not one_policy(assume, "2026-03", event=event)["death"].any()
    assert one_policy(assume, "2026-04", event=event)["death"].all()


def test_age_and_policy_year_change_after_the_anniversary_month(assume):
    # Born 15 March 1980, issued 10 May 2020; both are read on the 1st of the month
    march, april = one_policy(assume, "2026-03"), one_policy(assume, "2026-04")
    assert (march["age"].iloc[0], april["age"].iloc[0]) == (45, 46)
    may, june = one_policy(assume, "2026-05"), one_policy(assume, "2026-06")
    assert (may["duration"].iloc[0], june["duration"].iloc[0]) == (6, 7)


def test_force_gives_back_the_annual_probability():
    q = np.array([0.001, 0.05, 0.20])
    assert 1 - np.exp(-force(q)) == pytest.approx(q)
