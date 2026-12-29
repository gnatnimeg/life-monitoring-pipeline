"""Stage 2 - data quality checks, run every month before anything is calculated.

    python src/checks.py --month 2026-12
    python src/checks.py --all

Writes to data/processed/:
  checks_YYYY-MM.csv          one row per check: rows affected, status, examples
  clean_policies_YYYY-MM.csv  what the later stages are allowed to use
  clean_events_YYYY-MM.csv

Scope: C01-C05 look at everything received up to the end of the month, so an
uncorrected error keeps showing. C06 and C07 look at the reporting month only.

Status: PASS = nothing found; WARN = found and handled, or needs a look;
FAIL = the in-force does not reconcile, so the month's figures cannot be trusted.
A failed check is reported; it never stops the program.
"""
import argparse
import re
from pathlib import Path

import pandas as pd

from generate_data import DAY, ROOT, full_years, load_config, month_bounds

REQUIRED = ["sum_assured", "sex", "product", "channel"]
MAX_AGE = 100
EXAMPLES = 5


def load_raw(raw_dir=ROOT / "data/raw"):
    policies = pd.read_csv(Path(raw_dir) / "policies.csv", parse_dates=["issue_date", "dob"])
    events = pd.read_csv(Path(raw_dir) / "events.csv", parse_dates=["event_date"])
    return policies, events


def save_table(name, month, table):
    """Write one result table to data/processed/, always in the same format."""
    path = ROOT / f"data/processed/{name}_{month}.csv"
    table.to_csv(path, index=False, date_format="%Y-%m-%d", float_format="%.10g", lineterminator="\n")
    return path


def inforce_count(policies, events, at):
    """Policies issued before `at` whose terminal event, if any, is not before `at`."""
    exit_date = policies["policy_id"].map(events.set_index("policy_id")["event_date"])
    return int(((policies["issue_date"] < at) & ~(exit_date < at)).sum())


def minus_signs(detail):
    """A detail as printed in the report and on the page. The CSV keeps the hyphen, which every program can read."""
    return re.sub(r"(?<!\S)-(?=[ \d])", "−", detail)


def result(code, check, ids, detail, affected=None, if_found="WARN"):
    """One line of the check table. `ids` are the policy_ids of the affected rows."""
    affected = len(ids) if affected is None else affected
    return {"code": code, "check": check, "rows_affected": int(affected),
            "status": if_found if affected else "PASS", "detail": detail,
            "example_policy_ids": ";".join(ids.drop_duplicates().head(EXAMPLES))}


def clean(policies, events, month_end):
    """C01-C05: remove what cannot be used and record every removal."""
    # C01 - keep the first row of each policy
    repeated = policies["policy_id"].duplicated()
    c01 = result("C01", "Duplicate policy", policies.loc[repeated, "policy_id"],
                 "First row kept, repeats excluded")
    policies = policies[~repeated]

    # C02, C04 - drop the policy together with its events
    age = full_years(policies["dob"].to_numpy().astype("datetime64[D]"), month_end)
    bad_age = (policies["issue_age"] < 0) | (age > MAX_AGE)
    c02 = result("C02", "Implausible age", policies.loc[bad_age, "policy_id"],
                 "Policy and its events excluded")
    blank = policies[REQUIRED].isna()
    has_blank = blank.any(axis=1)
    per_column = ", ".join(f"{n} without {column}" for column, n in blank.sum().items() if n)
    c04 = result("C04", "Missing value", policies.loc[has_blank, "policy_id"],
                 "Policy and its events excluded" + (f" ({per_column})" if per_column else ""))
    dropped = policies.loc[bad_age | has_blank, "policy_id"]
    policies = policies[~(bad_age | has_blank)]
    # Events that match no policy at all are left in, so that C06 and C07 expose them
    events = events[~events["policy_id"].isin(dropped)]

    # C03 - drop the event only; the policy stays in force until the date is corrected
    issue_date = events["policy_id"].map(policies.set_index("policy_id")["issue_date"])
    early = events["event_date"] < issue_date
    c03 = result("C03", "Event before issue date", events.loc[early, "policy_id"],
                 "Event excluded, policy kept in force")
    events = events[~early]

    # C05 - keep the earliest terminal event
    events = events.sort_values("event_date", kind="stable")
    extra = events["policy_id"].duplicated()
    c05 = result("C05", "More than one terminal event", events.loc[extra, "policy_id"],
                 "Earliest event kept")
    events = events[~extra]

    rows = [c01, c02, c03, c04, c05]
    for row in rows:
        if row["status"] == "PASS":
            row["detail"] = "Nothing found"          # so the table does not report an exclusion that never happened
    policies = policies.astype({"sum_assured": "int64"})
    return policies, events, rows


def inforce_movement(policies, events, month):
    """Number of policies: opening + new - deaths - lapses - maturities against closing.

    Opening and closing are counted from policy and event DATES, while the movement
    comes from event_month, so the two sides are independent of each other.
    """
    first, next_first = month_bounds(month)
    moved = events.loc[events["event_month"] == month, "event_type"].value_counts()
    out = {"opening": inforce_count(policies, events, first),
           "new": int((policies["issue_date"] >= first).sum()),
           **{k: int(moved.get(k, 0)) for k in ("death", "lapse", "maturity")},
           "closing": inforce_count(policies, events, next_first)}
    out["difference"] = (out["opening"] + out["new"] - out["death"] - out["lapse"]
                         - out["maturity"] - out["closing"])
    return out


def reconcile_inforce(policies, events, month):
    """C06: the in-force movement must leave no difference."""
    m = inforce_movement(policies, events, month)
    difference = m["difference"]
    detail = (f"{m['opening']:,} opening + {m['new']:,} new - {m['death']:,} deaths - {m['lapse']:,} lapses "
              f"- {m['maturity']:,} maturities - {m['closing']:,} closing = {difference:,}")
    return result("C06", "In-force reconciliation", pd.Series(dtype=str), detail,
                  affected=abs(difference), if_found="FAIL")


def reconcile_claims(policies, events, month):
    """C07: claims paid = sum assured of the policies that died, checked row by row."""
    rows = events[events["event_month"] == month]
    sum_assured = rows["policy_id"].map(policies.set_index("policy_id")["sum_assured"]).fillna(0)
    due = sum_assured.where(rows["event_type"] == "death", 0)
    wrong = rows["claim_amount"] != due
    paid = rows["claim_amount"].sum()
    detail = f"Claims {paid:,.0f} - sum assured of deaths {due.sum():,.0f} = {paid - due.sum():,.0f}"
    return result("C07", "Claim reconciliation", rows.loc[wrong, "policy_id"], detail)


def run_checks(policies, events, month):
    """Return (clean policies, clean events, check table) as at the end of `month`."""
    _, next_first = month_bounds(month)
    policies = policies[policies["issue_date"] < next_first]
    events = events[events["event_month"] <= month]
    policies, events, rows = clean(policies, events, next_first - DAY)
    rows += [reconcile_inforce(policies, events, month), reconcile_claims(policies, events, month)]
    return policies, events, pd.DataFrame(rows)


def months_from_command_line(description):
    """Read --month YYYY-MM or --all, and return the list of reporting months."""
    parser = argparse.ArgumentParser(description=description)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--month", help="reporting month, e.g. 2026-12")
    which.add_argument("--all", action="store_true", help="every month in config.yaml")
    args = parser.parse_args()
    period = load_config()["period"]
    months = [str(m) for m in pd.period_range(period["start"], period["end"], freq="M")]
    if args.all:
        return months
    if args.month not in months:
        parser.error(f"--month must be between {months[0]} and {months[-1]}")
    return [args.month]


def main():
    months = months_from_command_line("Run the data quality checks.")
    raw_policies, raw_events = load_raw()
    for month in months:
        policies, events, table = run_checks(raw_policies, raw_events, month)
        for name, frame in (("checks", table), ("clean_policies", policies), ("clean_events", events)):
            save_table(name, month, frame)
        print(f"\n{month}: {len(policies):,} usable policies, {len(events):,} usable events")
        print(table[["code", "check", "rows_affected", "status", "detail"]].to_string(index=False))


if __name__ == "__main__":
    main()
