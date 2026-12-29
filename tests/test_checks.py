"""Stage 2: every inserted error is found, nothing else is, and the books balance."""
import pandas as pd
import pytest

from checks import load_raw, minus_signs, run_checks
from generate_data import generate, month_bounds

MONTHS = [f"2026-{m:02d}" for m in range(1, 13)]


def row(table, code):
    return table.set_index("code").loc[code]


def test_minus_signs_change_subtractions_and_negative_results_only():
    assert minus_signs("3 opening - 1 deaths - 5 closing = -3") == "3 opening − 1 deaths − 5 closing = −3"
    assert minus_signs("In-force on 2026-12-31 (8 without sum_assured)") == "In-force on 2026-12-31 (8 without sum_assured)"


# ---------- generated data against the answer key ----------

def test_inserted_errors_are_all_found_every_month(small_cfg, tmp_path):
    _, raw_events, key, _ = generate(small_cfg, tmp_path)
    policies, events = load_raw(tmp_path)
    issued = policies.drop_duplicates("policy_id").set_index("policy_id")["issue_date"]
    reported = raw_events.set_index("policy_id")["event_month"]

    for month in MONTHS:
        # An error can only be found once its policy (C03: its event) has arrived
        arrived = key["policy_id"].map(issued) < month_bounds(month)[1]
        is_event = key["check"] == "C03"
        arrived[is_event] = key.loc[is_event, "policy_id"].map(reported) <= month
        expected = key[arrived]["check"].value_counts()

        clean_policies, clean_events, table = run_checks(policies, events, month)
        for code in ("C01", "C02", "C03", "C04", "C05"):
            assert row(table, code)["rows_affected"] == expected.get(code, 0), (month, code)
            assert (row(table, code)["detail"] == "Nothing found") == (row(table, code)["rows_affected"] == 0)
        assert row(table, "C06")["status"] == "PASS", month
        assert row(table, "C07")["status"] == "PASS", month

    # By December everything has arrived: the counts are those in config.yaml
    n = small_cfg["data_errors"]
    assert row(table, "C01")["rows_affected"] == n["duplicate_policy"]
    assert row(table, "C02")["rows_affected"] == n["negative_issue_age"] + n["age_over_100"]
    assert row(table, "C03")["rows_affected"] == n["event_before_issue"]
    assert row(table, "C04")["rows_affected"] == n["missing_sum_assured"]
    # ...and exactly the right policies and events were removed
    removed = set(key.loc[key["check"].isin(["C02", "C04"]), "policy_id"])
    assert set(policies["policy_id"]) - set(clean_policies["policy_id"]) == removed
    assert clean_policies["policy_id"].is_unique
    early = set(key.loc[key["check"] == "C03", "policy_id"])
    assert set(events["policy_id"]) - set(clean_events["policy_id"]) == early


# ---------- small hand-made cases, including errors the generator never makes ----------

@pytest.fixture
def tiny():
    """Four healthy policies; A dies and B lapses in March 2026."""
    policies = pd.DataFrame({
        "policy_id": list("ABCD"), "product": "Term Life", "channel": "Agency", "sex": "M",
        "issue_date": pd.to_datetime(["2020-05-10", "2021-01-01", "2022-07-15", "2026-03-05"]),
        "issue_age": 40, "dob": pd.to_datetime(["1980-01-01", "1980-12-01", "1982-01-01", "1986-01-01"]),
        "sum_assured": [100.0, 200.0, 300.0, 400.0], "annual_premium": 1, "term_years": 20,
    })
    events = pd.DataFrame({
        "policy_id": ["A", "B"], "event_month": "2026-03", "event_type": ["death", "lapse"],
        "event_date": pd.to_datetime(["2026-03-10", "2026-03-20"]), "claim_amount": [100, 0],
    })
    return policies, events


def test_healthy_data_passes_everything(tiny):
    policies, events, table = run_checks(*tiny, "2026-03")
    assert (table["status"] == "PASS").all()
    assert row(table, "C06")["detail"].startswith("3 opening + 1 new - 1 deaths - 1 lapses - 0 maturities - 2")


def test_c05_keeps_the_earliest_event(tiny):
    policies, events = tiny
    later = events.iloc[[0]].assign(event_type="lapse", event_date=pd.Timestamp("2026-03-25"), claim_amount=0)
    _, kept, table = run_checks(policies, pd.concat([later, events]), "2026-03")
    assert row(table, "C05")[["rows_affected", "status"]].tolist() == [1, "WARN"]
    assert kept.set_index("policy_id").loc["A", "event_type"] == "death"
    assert row(table, "C06")["status"] == "PASS"


@pytest.mark.parametrize("column", ["sum_assured", "sex", "product", "channel"])
def test_c04_finds_a_blank_in_every_required_column(tiny, column):
    policies, events = tiny
    policies.loc[2, column] = None
    _, _, table = run_checks(policies, events, "2026-03")
    assert row(table, "C04")["rows_affected"] == 1
    assert row(table, "C04")["example_policy_ids"] == "C"


def test_c06_fails_when_an_event_has_no_policy(tiny):
    policies, events = tiny
    events.loc[1, "policy_id"] = "UNKNOWN"
    _, _, table = run_checks(policies, events, "2026-03")
    assert row(table, "C06")["status"] == "FAIL"


def test_c06_fails_when_an_event_is_booked_in_the_wrong_month(tiny):
    policies, events = tiny
    events.loc[1, "event_date"] = pd.Timestamp("2026-02-20")
    _, _, table = run_checks(policies, events, "2026-03")
    assert row(table, "C06")["status"] == "FAIL"


@pytest.mark.parametrize("case, policy, amount", [
    ("death underpaid", "A", 90), ("death overpaid", "A", 110), ("claim paid on a lapse", "B", 50)])
def test_c07_flags_a_wrong_claim_amount(tiny, case, policy, amount):
    policies, events = tiny
    events.loc[events["policy_id"] == policy, "claim_amount"] = amount
    _, _, table = run_checks(policies, events, "2026-03")
    assert row(table, "C07")[["rows_affected", "status", "example_policy_ids"]].tolist() == [1, "WARN", policy]
