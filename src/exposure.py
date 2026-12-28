"""Stage 3a - the policy-month table: one row per policy per month it was active.

    python src/exposure.py --month 2026-12     # writes policy_months_2026-12.csv

Method: CENTRAL exposure, in policy-years.
  exposure = days active in the month / 365
  * a policy counts from its issue date, or from the 1st if it was issued earlier
  * a death or lapse counts up to and including the event date
  * a maturity counts up to the day before the maturity date (cover has ended)

Because exposure stops at the event, expected events use the FORCE of decrement:
  mu = -ln(1 - q)   for deaths
  nu = -ln(1 - w)   for lapses
Using q or w directly would understate the expected number. For mortality the gap is
negligible, but at lapse rates of 10-20% it is worth 5-10%.

Age (last birthday) and policy year are taken once a month, at the first active day.
"""
import numpy as np
import pandas as pd

from checks import load_raw, months_from_command_line, run_checks
from generate_data import DAY, ROOT, Assumptions, add_years, full_years, load_config, month_bounds

DAYS_PER_YEAR = 365


def force(annual_rate):
    """Constant force of decrement equivalent to an annual probability."""
    return -np.log(1 - annual_rate)


def active_days(issue, maturity, event_date, first, next_first):
    """Days active in the month. `event_date` is the death or lapse date, or NaT."""
    start = np.maximum(issue, first)
    end = np.minimum(maturity, next_first)          # first day that does NOT count
    end = np.fmin(end, event_date + DAY)            # fmin ignores NaT (no event)
    return start, ((end - start) / DAY).astype(int)


def with_exits(policies, events):
    """One row per policy, with its terminal event (if any) alongside."""
    return policies.merge(events[["policy_id", "event_type", "event_date"]], on="policy_id", how="left")


def policy_months(df, month, assume):
    """Exposure, forces and event markers for every policy active in `month`.

    `df` comes from with_exits().
    """
    first, next_first = month_bounds(month)
    issue = df["issue_date"].to_numpy().astype("datetime64[D]")
    maturity = add_years(issue, df["term_years"].to_numpy())
    kind = df["event_type"].to_numpy()
    exits = df["event_date"].where((kind == "death") | (kind == "lapse")).to_numpy().astype("datetime64[D]")
    start, days = active_days(issue, maturity, exits, first, next_first)
    this_month = (exits >= first) & (exits < next_first)

    active = days > 0
    out = df.loc[active, ["policy_id", "product", "channel", "sex", "sum_assured"]].reset_index(drop=True)
    start, days = start[active], days[active]
    out["month"] = month
    out["age"] = full_years(df["dob"].to_numpy().astype("datetime64[D]")[active], start)
    out["duration"] = full_years(issue[active], start) + 1
    out["days"] = days
    out["exposure"] = days / DAYS_PER_YEAR
    out["mu"] = force(assume.mortality(out["sex"].to_numpy(), out["age"].to_numpy()))
    out["nu"] = force(assume.lapse(out["channel"].to_numpy(), out["duration"].to_numpy()))
    out["death"] = (this_month & (kind == "death"))[active]
    out["lapse"] = (this_month & (kind == "lapse"))[active]
    return out


def main():
    assume = Assumptions(load_config())
    raw = load_raw()
    for month in months_from_command_line("Build the policy-month table."):
        policies, events, _ = run_checks(*raw, month)
        table = policy_months(with_exits(policies, events), month, assume)
        path = ROOT / f"data/processed/policy_months_{month}.csv"
        table.to_csv(path, index=False, float_format="%.10g", lineterminator="\n")
        print(f"{month}: {len(table):,} policies, {table['exposure'].sum():,.1f} policy-years, "
              f"{table['death'].sum()} deaths, {table['lapse'].sum()} lapses -> {path.name}")


if __name__ == "__main__":
    main()
