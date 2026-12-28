"""Stage 3b - Actual vs Expected for mortality and lapse.

    python src/ae.py --month 2026-12           # writes ae_2026-12.csv
    python src/ae.py --all

The file holds every month from January to the reporting month, for the month alone and
year to date (ytd), by total, product, channel, product x channel and policy year.

  E  = sum(exposure * force)            A  = number of events
  E$ = sum(exposure * force * SA)       A$ = sum(SA of the events)

The confidence interval and the flag are for A/E by COUNT only. Garwood assumes a Poisson
count; A$ also varies with the size of each claim, so the same interval would be too narrow.

A flag is a signal, not a finding. About 30 cells are tested at the 95% level every month, so
one or two flags by chance alone are normal. See "Reading the flags" in README.md.
"""
import numpy as np
import pandas as pd
from scipy.stats import chi2

from checks import load_raw, months_from_command_line, run_checks
from exposure import policy_months, with_exits
from generate_data import ROOT, Assumptions, load_config

SLICES = {
    "total": [],
    "product": ["product"],
    "channel": ["channel"],
    "product_channel": ["product", "channel"],
    "duration": ["duration"],
}
# name of the study, event marker, force of decrement
DECREMENTS = [("mortality", "death", "mu"), ("lapse", "lapse", "nu")]
SUMS = ["exposure", "actual", "expected", "actual_amount", "expected_amount"]


# ---------- the formulas ----------

def garwood(actual, expected, level=0.95):
    """Exact Poisson interval for A/E: chi2(a/2; 2A) / 2E to chi2(1 - a/2; 2A + 2) / 2E."""
    actual, expected = np.asarray(actual, dtype=float), np.asarray(expected, dtype=float)
    expected = np.where(expected > 0, expected, np.nan)     # nobody exposed: no interval
    tail = (1 - level) / 2
    # With no events the lower limit is 0; chi2 with 0 degrees of freedom is undefined
    low = np.where(actual > 0, chi2.ppf(tail, 2 * np.maximum(actual, 1)), 0) / (2 * expected)
    high = chi2.ppf(1 - tail, 2 * actual + 2) / (2 * expected)
    return low, high


def flag(expected, low, high, min_expected):
    """grey: too little data; red: significantly above 100%; green: significantly below."""
    return np.select([expected < min_expected, low > 1, high < 1],
                     ["grey", "red", "green"], default="normal")


def credibility(actual, z, k):
    """Limited fluctuation: Z = sqrt(A / n0), at most 1, with n0 = (z / k)^2."""
    return np.minimum(1, np.sqrt(np.asarray(actual) / (z / k) ** 2))


# ---------- aggregation ----------

def monthly_cells(policies, events, months, assume):
    """Actual and expected per decrement x month x product x channel x policy year."""
    df = with_exits(policies, events).astype({"product": "category", "channel": "category"})
    keys = ["month", "product", "channel", "duration"]
    parts = []
    for month in months:
        table = policy_months(df, month, assume)
        table["duration"] = np.minimum(table["duration"], assume.w.index.max())
        for decrement, event, rate in DECREMENTS:
            actual, expected = table[event].astype(int), table["exposure"] * table[rate]
            table[f"actual_{decrement}"] = actual
            table[f"expected_{decrement}"] = expected
            table[f"actual_amount_{decrement}"] = actual * table["sum_assured"]
            table[f"expected_amount_{decrement}"] = expected * table["sum_assured"]
        cells = table.groupby(keys, observed=True).sum(numeric_only=True).reset_index()
        for decrement, _, _ in DECREMENTS:
            own = cells.rename(columns={f"{s}_{decrement}": s for s in SUMS[1:]})
            parts.append(own[keys + SUMS].assign(decrement=decrement))
    return pd.concat(parts, ignore_index=True).astype({"product": "str", "channel": "str"})


def measure(df, flags):
    """Add A/E, interval, flag and credibility to a table that has the SUMS columns."""
    df = df.copy()
    df["ae"] = df["actual"] / df["expected"].where(df["expected"] > 0)
    df["ci_low"], df["ci_high"] = garwood(df["actual"], df["expected"], flags["confidence_level"])
    df["flag"] = flag(df["expected"], df["ci_low"], df["ci_high"], flags["min_expected"])
    df["ae_amount"] = df["actual_amount"] / df["expected_amount"].where(df["expected_amount"] > 0)
    df["z"] = credibility(df["actual"], flags["credibility_z"], flags["credibility_k"])
    df["ae_credible"] = df["z"] * df["ae"] + (1 - df["z"])      # NaN when nobody is exposed
    return df


def ae_table(policies, events, month, cfg, assume):
    """All A/E results from the first month in config.yaml up to `month`."""
    months = [str(m) for m in pd.period_range(cfg["period"]["start"], month, freq="M")]
    cells = monthly_cells(policies, events, months, assume)
    parts = []
    for name, keys in SLICES.items():
        by_month = cells.groupby(["decrement", *keys, "month"], as_index=False)[SUMS].sum()
        # A cell can be empty in one month; it must still carry its year-to-date total
        full = by_month.pivot(index=["decrement", *keys], columns="month", values=SUMS).fillna(0)
        by_month = full.stack("month", future_stack=True)[SUMS].reset_index()
        ytd = by_month.copy()
        ytd[SUMS] = by_month.groupby(["decrement", *keys])[SUMS].cumsum()
        for basis, table in (("month", by_month), ("ytd", ytd)):
            parts.append(table.assign(basis=basis, slice=name))
    out = pd.concat(parts, ignore_index=True)
    for column in ("product", "channel"):
        out[column] = out[column].fillna("All")
    last = assume.w.index.max()
    out["duration"] = out["duration"].map(
        lambda d: "All" if pd.isna(d) else f"{int(d)}+" if d == last else str(int(d)))
    out = measure(out, cfg["flags"])
    order = ["decrement", "basis", "slice", "month", "product", "channel", "duration"]
    return out[order + [c for c in out.columns if c not in order]]


def main():
    cfg = load_config()
    assume = Assumptions(cfg)
    raw = load_raw()
    for month in months_from_command_line("Calculate A/E for mortality and lapse."):
        policies, events, _ = run_checks(*raw, month)
        table = ae_table(policies, events, month, cfg, assume)
        table.to_csv(ROOT / f"data/processed/ae_{month}.csv", index=False,
                     float_format="%.10g", lineterminator="\n")
        now = table[(table["month"] == month) & table["slice"].isin(["total", "product", "channel"])]
        print(f"\n{month}")
        print(now[["decrement", "basis", "product", "channel", "actual", "expected", "ae",
                   "ci_low", "ci_high", "flag", "ae_amount", "z"]].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
