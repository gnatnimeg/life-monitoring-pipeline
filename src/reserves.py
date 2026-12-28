"""Stage 4 - net premium reserve and its monthly movement.

    python src/reserves.py --month 2026-12     # writes reserves_2026-12.csv
    python src/reserves.py --all

This is a simple NET PREMIUM RESERVE, not a PSAK 117 / IFRS 17 liability: no risk
adjustment, no CSM, no expenses, no lapses in the basis, and the valuation assumptions
are the same tables that are used for A/E.

Per 1 of sum assured, for a policy issued at age x for n years, at policy anniversary t:

  V_t = A_t - P * a_t        P = A_0 / a_0        (so V_0 = 0)

  A_t = expected present value of the benefits still to come
  a_t = expected present value of 1 a year still to be received, paid in advance

Benefits: death pays SA at the end of the policy year. Endowment also pays SA at the end of
the term, and so does Whole Life at age 100. Term Life pays nothing on expiry. The net
premium is level, yearly, and paid for the whole term.

Between two anniversaries, with s the share of the policy year gone (0 <= s < 1):

  V_t+s = (1 - s) * (V_t + P) + s * V_t+1

At s = 0 the yearly premium has just been received, so the reserve is V_t + P; the part
(1 - s) * P is the unearned net premium. After the last premium, P = 0.

A lapse simply releases the reserve. In practice a surrender value would usually be paid.
"""
import numpy as np
import pandas as pd

from checks import load_raw, months_from_command_line, run_checks
from generate_data import ROOT, Assumptions, add_years, full_years, load_config, month_bounds

PAYS_AT_END = {"Term Life": 0, "Endowment": 1, "Whole Life": 1}
PROFILE = ["product", "sex", "issue_age", "term_years"]
MOVEMENT = ["opening", "new_business", "in_force_change", "death", "lapse", "maturity", "closing"]


# ---------- the formula ----------

def reserve_factors(q, interest, pays_at_end):
    """(V_0 ... V_n, P) per 1 of sum assured. q holds the mortality rate of each policy year."""
    n = len(q)
    v = 1 / (1 + interest)
    benefit = np.zeros(n + 1)
    annuity = np.zeros(n + 1)
    benefit[n] = pays_at_end
    for t in range(n - 1, -1, -1):          # work backwards from the end of the term
        benefit[t] = v * (q[t] + (1 - q[t]) * benefit[t + 1])
        annuity[t] = 1 + v * (1 - q[t]) * annuity[t + 1]
    net_premium = benefit[0] / annuity[0]
    return benefit - net_premium * annuity, net_premium


# ---------- applying it to the portfolio ----------

class Reserves:
    """Reserve of each policy in `policies`, in whole rupiah, at any date."""

    def __init__(self, policies, assume, interest):
        self.issue = policies["issue_date"].to_numpy().astype("datetime64[D]")
        self.sum_assured = policies["sum_assured"].to_numpy()
        # Policies with the same product, sex, age and term share one row of factors
        self.row = policies.groupby(PROFILE, sort=False).ngroup().to_numpy()
        profiles = policies[PROFILE].drop_duplicates()
        shape = len(profiles), int(profiles["term_years"].max()) + 2
        self.before_premium = np.zeros(shape)       # V_t
        self.after_premium = np.zeros(shape)        # V_t + P while premiums are payable
        for i, p in enumerate(profiles.itertuples(index=False)):
            q = assume.q[p.sex].loc[p.issue_age:p.issue_age + p.term_years - 1].to_numpy()
            values, net_premium = reserve_factors(q, interest, PAYS_AT_END[p.product])
            self.before_premium[i, :len(values)] = values
            self.before_premium[i, len(values):] = values[-1]
            self.after_premium[i] = self.before_premium[i]
            self.after_premium[i, :p.term_years] += net_premium

    def at(self, date):
        """0 for policies not issued yet. Rounding to rupiah makes every sum exact."""
        t = np.maximum(full_years(self.issue, date), 0)
        last, following = add_years(self.issue, t), add_years(self.issue, t + 1)
        s = (date - last) / (following - last)              # share of the policy year gone
        factor = (1 - s) * self.after_premium[self.row, t] + s * self.before_premium[self.row, t + 1]
        return np.where(self.issue < date, np.round(factor * self.sum_assured), 0).astype(np.int64)


def reserve_movement(policies, events, month, cfg, assume):
    """One row per month, January to `month`: opening + components - closing = check.

    Who is in force comes from the policy and event DATES; who left, and why, comes from
    event_month and event_type. An event booked in the wrong month, or with an unknown type,
    therefore leaves a non-zero check.
    """
    reserves = Reserves(policies, assume, cfg["assumptions"]["valuation_interest"])
    exits = policies[["policy_id"]].merge(events, on="policy_id", how="left")
    exit_date = exits["event_date"].to_numpy().astype("datetime64[D]")
    exit_type, exit_month = exits["event_type"].to_numpy(), exits["event_month"].to_numpy()

    rows = []
    for m in pd.period_range(cfg["period"]["start"], month, freq="M").astype(str):
        first, next_first = month_bounds(m)
        at_start = (reserves.issue < first) & ~(exit_date < first)
        at_end = (reserves.issue < next_first) & ~(exit_date < next_first)
        v_start, v_end = reserves.at(first), reserves.at(next_first)
        row = {
            "month": m,
            "opening": v_start[at_start].sum(),
            "new_business": v_end[at_end & (reserves.issue >= first)].sum(),
            "in_force_change": (v_end - v_start)[at_start & at_end].sum(),
        }
        for cause in ("death", "lapse", "maturity"):
            left = at_start & (exit_month == m) & (exit_type == cause)
            row[cause] = -v_start[left].sum()
        row["closing"] = v_end[at_end].sum()
        row["check"] = sum(row[c] for c in MOVEMENT[:-1]) - row["closing"]
        rows.append(row)
    return pd.DataFrame(rows)


def main():
    cfg = load_config()
    assume = Assumptions(cfg)
    raw = load_raw()
    for month in months_from_command_line("Calculate the reserve movement."):
        policies, events, _ = run_checks(*raw, month)
        table = reserve_movement(policies, events, month, cfg, assume)
        table.to_csv(ROOT / f"data/processed/reserves_{month}.csv", index=False, lineterminator="\n")
        print(f"\n{month}, Rp billion (check in Rp)")
        shown = table.set_index("month")
        shown[MOVEMENT] = (shown[MOVEMENT] / 1e9).round(1)
        print(shown.to_string())


if __name__ == "__main__":
    main()
