"""Stage 1 - generate the synthetic policy portfolio and its 2026 events.

Writes to data/raw/:
  policies.csv         one row per policy (plus the inserted errors)
  events.csv           deaths, lapses and maturities
  injected_errors.csv  answer key: which policies were corrupted, and how

Everything is driven by config/config.yaml. The same seed gives identical files.

Conventions (Stage 3 must use the same ones for A/E to centre on 100%):
  * age      = age last birthday at the start of the month (or at issue, if later)
  * duration = policy year at that same date: 1 in the first year, 2 in the second...
  * constant force of decrement: P(event in d days) = 1 - (1 - q) ** (d / 365)
  * deaths are drawn first, then lapses among the survivors
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
DAY = np.timedelta64(1, "D")
POLICY_COLUMNS = ["policy_id", "product", "channel", "sex", "issue_date", "issue_age",
                  "dob", "sum_assured", "annual_premium", "term_years"]
EVENT_COLUMNS = ["policy_id", "event_month", "event_type", "event_date", "claim_amount"]


# ---------- date helpers (vectorised, numpy datetime64[D]) ----------

def add_years(dates, years):
    """Same calendar day `years` later; 29 Feb becomes 1 Mar in non-leap years."""
    month = dates.astype("datetime64[M]")
    day_offset = dates - month.astype("datetime64[D]")
    shift = (np.asarray(years) * 12).astype("timedelta64[M]")
    return (month + shift).astype("datetime64[D]") + day_offset


def full_years(start, end):
    """Completed years from start to end (age last birthday, policy years elapsed)."""
    years = end.astype("datetime64[Y]").astype(int) - start.astype("datetime64[Y]").astype(int)
    return years - (add_years(start, years) > end)


def month_bounds(month):
    first = np.datetime64(month, "M")
    return first.astype("datetime64[D]"), (first + np.timedelta64(1, "M")).astype("datetime64[D]")


# ---------- assumptions ----------

class Assumptions:
    """Annual mortality and lapse rates, looked up by array."""

    def __init__(self, cfg, root=ROOT):
        mort = pd.read_csv(root / cfg["assumptions"]["mortality_file"]).set_index("usia")
        self.q = {"M": mort["q_male"], "F": mort["q_female"]}
        lapse = pd.read_csv(root / cfg["assumptions"]["lapse_file"])
        self.w = lapse.pivot(index="durasi_tahun", columns="kanal", values="lapse_rate")

    def mortality(self, sex, age):
        return np.where(sex == "M", self.q["M"].reindex(age).to_numpy(),
                        self.q["F"].reindex(age).to_numpy())

    def lapse(self, channel, duration):
        """Durations beyond the table use its last row."""
        row = np.minimum(duration, self.w.index.max()) - self.w.index.min()
        return self.w.to_numpy()[row, self.w.columns.get_indexer(channel)]


# ---------- portfolio ----------

def pick(rng, mix, n):
    return rng.choice(np.array(list(mix), dtype=object), size=n, p=list(mix.values()))


def inforce_issue_dates(rng, channel, cfg, assume):
    """Issue dates of policies still in force at the start of 2026.

    Assumes level past sales, so the chance of each issue date is proportional to
    the share of that cohort that has not lapsed yet.
    """
    pf = cfg["portfolio"]
    days = np.arange(np.datetime64(pf["issue_from"]), np.datetime64(pf["issue_to"]) + DAY)
    start = month_bounds(cfg["period"]["start"])[0]
    elapsed = (start - days) / DAY / 365.25
    whole = elapsed.astype(int)
    issue = np.empty(len(channel), dtype="datetime64[D]")
    for ch in pf["channel_mix"]:
        stay = 1 - assume.lapse(np.full(whole.max() + 1, ch, dtype=object),
                                np.arange(1, whole.max() + 2))
        survival = np.concatenate([[1.0], np.cumprod(stay)])[whole] * stay[whole] ** (elapsed - whole)
        mask = channel == ch
        issue[mask] = rng.choice(days, size=mask.sum(), p=survival / survival.sum())
    return issue


def make_policies(rng, n, cfg, issue_dates):
    """Draw n policies. issue_dates is a function of the channel array."""
    pf = cfg["portfolio"]
    channel = pick(rng, pf["channel_mix"], n)
    product = pick(rng, pf["product_mix"], n)
    sex = pick(rng, pf["sex_mix"], n)
    issue = issue_dates(channel)

    a = pf["issue_age"]
    age = a["min"] + np.floor((a["max"] - a["min"] + 1) * rng.beta(a["beta_a"], a["beta_b"], n)).astype(int)
    dob = add_years(issue, -age) - rng.integers(0, 365, n) * DAY
    age = full_years(dob, issue)

    s = pf["sum_assured"]
    sa = np.exp(rng.normal(np.log(s["median"]), s["sigma"], n)).clip(s["min"], s["max"])
    sa = (np.round(sa / s["round_to"]) * s["round_to"]).astype(np.int64)

    term = pf["whole_life_end_age"] - age
    rate = np.zeros(n)
    for name, prem in pf["premium"].items():
        mask = product == name
        if name in pf["term_years"]:
            options = np.array(pf["term_years"][name])
            drawn = rng.choice(options, size=mask.sum())
            room = pf["max_expiry_age"] - age[mask]
            longest = options[np.searchsorted(options, room, side="right") - 1]
            term[mask] = np.minimum(drawn, longest)
        at_35 = prem["rate_at_35"]              # one rate, or one for each term
        if isinstance(at_35, dict):
            at_35 = pd.Series(at_35)[term[mask]].to_numpy()
        rate[mask] = at_35 * np.exp(prem["age_slope"] * (age[mask] - 35))

    return pd.DataFrame({
        "product": product, "channel": channel, "sex": sex, "issue_date": issue,
        "issue_age": age, "dob": dob, "sum_assured": sa,
        "annual_premium": (np.round(sa * rate / 1000) * 1000).astype(np.int64),
        "term_years": term,
    })


def initial_portfolio(rng, cfg, assume):
    """Exactly initial_inforce policies, none of them already matured."""
    target = cfg["portfolio"]["initial_inforce"]
    start = month_bounds(cfg["period"]["start"])[0]
    draw = make_policies(rng, int(target * 1.5), cfg,
                         lambda ch: inforce_issue_dates(rng, ch, cfg, assume))
    maturity = add_years(draw["issue_date"].to_numpy().astype("datetime64[D]"), draw["term_years"].to_numpy())
    alive = draw[maturity > start]
    if len(alive) < target:
        raise RuntimeError("Not enough unmatured policies drawn; raise the oversampling factor.")
    return alive.head(target)


# ---------- monthly simulation ----------

def multiplier(cfg, decrement, month, pol):
    """Product of all configured deviations that apply to each policy this month."""
    out = np.ones(len(pol))
    for dev in cfg["deviations"]:
        if dev["decrement"] == decrement and month >= dev["from_month"]:
            hit = np.ones(len(pol), dtype=bool)
            for column, value in dev["where"].items():
                hit &= (pol[column] == value).to_numpy()
            out[hit] *= dev["multiplier"]
    return out


def simulate_month(rng, month, pol, cfg, assume):
    """Events for one month among `pol`, the policies active at some point in it."""
    first, next_first = month_bounds(month)
    issue = pol["issue_date"].to_numpy().astype("datetime64[D]")
    maturity = add_years(issue, pol["term_years"].to_numpy())
    start = np.maximum(first, issue)
    end = np.minimum(next_first, maturity)          # exclusive
    days = ((end - start) / DAY).astype(int)

    age = full_years(pol["dob"].to_numpy().astype("datetime64[D]"), start)
    duration = full_years(issue, start) + 1
    q = assume.mortality(pol["sex"].to_numpy(), age)
    w = assume.lapse(pol["channel"].to_numpy(), duration)

    # A deviation scales the force of decrement: (1 - q) ** (multiplier * d / 365)
    p_death = 1 - (1 - q) ** (multiplier(cfg, "death", month, pol) * days / 365)
    p_lapse = 1 - (1 - w) ** (multiplier(cfg, "lapse", month, pol) * days / 365)

    died = rng.random(len(pol)) < p_death
    lapsed = ~died & (rng.random(len(pol)) < p_lapse)
    matured = ~died & ~lapsed & (maturity < next_first)
    date = start + np.floor(rng.random(len(pol)) * days).astype(int) * DAY
    date = np.where(matured, maturity, date)

    kind = np.select([died, lapsed, matured], ["death", "lapse", "maturity"], default="")
    events = pd.DataFrame({
        "policy_id": pol["policy_id"].to_numpy(), "event_month": month, "event_type": kind,
        "event_date": date,
        # claim_amount is the death claim only, so C07 can compare it with SA of deaths
        "claim_amount": np.where(died, pol["sum_assured"], 0),
    })
    return events[kind != ""]


def simulate(cfg, assume):
    """Clean policies, clean events and the monthly in-force movement."""
    # Separate random streams, so changing one part does not reshuffle the others
    rng_portfolio, rng_new, rng_events = (np.random.default_rng([cfg["seed"], k]) for k in (1, 2, 3))
    months = [str(m) for m in pd.period_range(cfg["period"]["start"], cfg["period"]["end"], freq="M")]

    active = initial_portfolio(rng_portfolio, cfg, assume)
    active.insert(0, "policy_id", [f"P{i:07d}" for i in range(1, len(active) + 1)])
    policies, events, movement = [active], [], []
    issued = len(active)

    for month in months:
        first, next_first = month_bounds(month)
        low, high = cfg["portfolio"]["new_business_per_month"]
        n_new = int(rng_new.integers(low, high + 1))
        new = make_policies(rng_new, n_new, cfg,
                            lambda ch: rng_new.choice(np.arange(first, next_first), size=len(ch)))
        new = new.sort_values("issue_date", kind="stable")
        new.insert(0, "policy_id", [f"P{i:07d}" for i in range(issued + 1, issued + n_new + 1)])
        issued += n_new

        opening = len(active)
        exposed = pd.concat([active, new], ignore_index=True)
        ev = simulate_month(rng_events, month, exposed, cfg, assume)
        active = exposed[~exposed["policy_id"].isin(ev["policy_id"])]

        count = ev["event_type"].value_counts()
        movement.append({"month": month, "opening": opening, "new": n_new,
                         **{k: int(count.get(k, 0)) for k in ("death", "lapse", "maturity")},
                         "closing": len(active)})
        policies.append(new)
        events.append(ev.sort_values(["event_date", "policy_id"]))

    return (pd.concat(policies, ignore_index=True)[POLICY_COLUMNS],
            pd.concat(events, ignore_index=True)[EVENT_COLUMNS],
            pd.DataFrame(movement))


# ---------- data errors ----------

def inject_errors(cfg, policies, events):
    """Corrupt a few rows, one error per policy, and return the answer key."""
    rng = np.random.default_rng([cfg["seed"], 4])
    n = cfg["data_errors"]
    policies = policies.copy()
    policies["sum_assured"] = policies["sum_assured"].astype("Int64")
    events = events.copy()
    key = []

    def log(ids, code, error):
        key.extend({"policy_id": p, "check": code, "error": error} for p in ids)

    # Policy errors go to policies without events, so each check has one clean cause
    quiet = policies.index[~policies["policy_id"].isin(events["policy_id"])].to_numpy()
    names = ["duplicate_policy", "negative_issue_age", "age_over_100", "missing_sum_assured"]
    chosen = rng.choice(quiet, size=sum(n[k] for k in names), replace=False)
    dup, negative, over, blank = np.split(chosen, np.cumsum([n[k] for k in names])[:-1])

    issue = policies["issue_date"].to_numpy().astype("datetime64[D]")
    for rows, age_at_issue, name in ((negative, -rng.integers(1, 6, len(negative)), "negative_issue_age"),
                                     (over, rng.integers(101, 121, len(over)), "age_over_100")):
        policies.loc[rows, "issue_age"] = age_at_issue
        policies.loc[rows, "dob"] = add_years(issue[rows], -age_at_issue)
        log(policies.loc[rows, "policy_id"], "C02", name)

    policies.loc[blank, "sum_assured"] = pd.NA
    log(policies.loc[blank, "policy_id"], "C04", "missing_sum_assured")

    lapses = events.index[events["event_type"] == "lapse"].to_numpy()
    early = rng.choice(lapses, size=n["event_before_issue"], replace=False)
    issue_of = policies.set_index("policy_id")["issue_date"]
    events.loc[early, "event_date"] = (issue_of.loc[events.loc[early, "policy_id"]].to_numpy().astype("datetime64[D]")
                                       - rng.integers(1, 366, len(early)) * DAY)
    log(events.loc[early, "policy_id"], "C03", "event_before_issue")

    log(policies.loc[dup, "policy_id"], "C01", "duplicate_policy")
    policies = pd.concat([policies, policies.loc[dup]]).sort_index(kind="stable").reset_index(drop=True)
    return policies, events, pd.DataFrame(key).sort_values(["check", "error", "policy_id"])


# ---------- entry points ----------

def load_config(path=ROOT / "config/config.yaml"):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def generate(cfg, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    policies, events, movement = simulate(cfg, Assumptions(cfg))
    policies, events, key = inject_errors(cfg, policies, events)
    for name, table in (("policies", policies), ("events", events), ("injected_errors", key)):
        table.to_csv(out_dir / f"{name}.csv", index=False, date_format="%Y-%m-%d", lineterminator="\n")
    return policies, events, key, movement


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate the synthetic portfolio and events.")
    parser.add_argument("--out", default=ROOT / "data/raw", help="output folder")
    args = parser.parse_args()
    policies, events, key, movement = generate(load_config(), args.out)
    print(f"policies.csv: {len(policies):,} rows | events.csv: {len(events):,} rows | "
          f"inserted errors: {len(key)}\n")
    print(movement.to_string(index=False))
