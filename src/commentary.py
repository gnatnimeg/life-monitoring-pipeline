"""Stage 6 - rule-based commentary (no AI): at most five sentences for the Summary.

    python src/commentary.py --month 2026-12

What counts as a finding
  A product or a channel is reported only if its A/E is red (or green) year to date AND was
  the same colour in at least `finding_consecutive_months` months in a row. Grey cells can
  never qualify.

Finding the source instead of the symptom
  One bad segment also colours every total and every cell that contains part of it: high
  Bancassurance lapses make each product look high. So the segment furthest from 100% is
  taken first, its policies are set aside, and the rest is tested again, until nothing
  qualifies. What is only red because of an earlier finding drops out by itself.

Findings are sorted by the difference between actual and expected amount (sum assured).
"""
import pandas as pd

from ae import SUMS, ae_table, measure
from checks import load_raw, months_from_command_line, run_checks, save_table
from generate_data import Assumptions, load_config

MAX_SENTENCES = 5
STUDIES = ["mortality", "lapse"]
SIDE = {"red": "above", "green": "below"}


# ---------- finding the segments ----------

def longest_run(flags_by_month, colour):
    """The longest series of consecutive months with this colour (the latest one if tied)."""
    best, run = [], []
    for month, value in flags_by_month.items():
        run = [*run, month] if value == colour else []
        if run and len(run) >= len(best):
            best = run
    return best


def year_to_date(cells, flags):
    return measure(cells[SUMS].sum().to_frame().T, flags).iloc[0]


def assess(cells, flags):
    """Finding for a group of monthly cells, or None if it does not meet the rule."""
    total = year_to_date(cells, flags)
    if total["flag"] not in SIDE:
        return None
    by_month = measure(cells.groupby("month")[SUMS].sum(), flags)
    run = longest_run(by_month["flag"], total["flag"])
    if len(run) < flags["finding_consecutive_months"]:
        return None
    distance = total["ci_low"] - 1 if total["flag"] == "red" else 1 - total["ci_high"]
    return {**total, "run": run, "distance": distance}


def find_sources(cells, flags):
    """Return (findings, remaining cells) for the monthly product x channel cells of one study."""
    found = []
    while True:
        candidates = []
        for dimension in ("product", "channel"):
            for name, part in cells.groupby(dimension):
                finding = assess(part, flags)
                if finding:
                    outside = [f["name"] for f in found if f["dimension"] != dimension]
                    candidates.append({**finding, "dimension": dimension, "name": name, "outside": outside})
        if not candidates:
            return found, cells
        source = max(candidates, key=lambda f: f["distance"])
        found.append(source)
        cells = cells[cells[source["dimension"]] != source["name"]]


# ---------- writing the sentences ----------

def month_name(month, year=False):
    return pd.Timestamp(month).strftime("%B %Y" if year else "%B")


def interval(r):
    return f"95% CI {r['ci_low']:.0%} to {r['ci_high']:.0%}"


def join(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def finding_sentence(study, f):
    segment = f"{f['name']} {study}" + (f" outside {join(f['outside'])}" if f["outside"] else "")
    gap = f["actual_amount"] - f["expected_amount"]
    amount = "claims" if study == "mortality" else "lapsed sum assured"
    return (f"{segment} is significantly {SIDE[f['flag']]} the assumption year to date: A/E {f['ae']:.0%} "
            f"({interval(f)}), Rp {abs(gap) / 1e9:,.1f} billion {'more' if gap > 0 else 'less'} {amount} than "
            f"expected, significant {len(f['run'])} months in a row "
            f"({month_name(f['run'][0])} to {month_name(f['run'][-1])}).")


def total_sentence(study, cells, rest, found, flags):
    """Explain a coloured portfolio total by what is left without the findings."""
    total = year_to_date(cells, flags)
    if total["flag"] not in SIDE or not found or rest.empty:
        return None
    left = year_to_date(rest, flags)
    names = join([f["name"] for f in found])
    verdict = {"normal": f"which includes 100%, so the total is {SIDE[total['flag']]} the assumption because of {names}",
               "grey": "with too little data to conclude",
               "red": "still above the assumption", "green": "still below the assumption"}[left["flag"]]
    return (f"Portfolio {study} is {total['ae']:.0%} of expected; without {names} it is {left['ae']:.0%} "
            f"({interval(left)}), {verdict}.")


def data_sentence(checks):
    problems = checks[(checks["status"] != "PASS") & (checks["code"] != "C06")]
    if problems.empty:
        return "All data checks passed."
    rows = problems["rows_affected"].sum()
    return (f"The data checks found {rows:,} {'row' if rows == 1 else 'rows'} with a problem "
            f"({join(problems['code'].tolist())}); see the Data_Checks sheet.")


def write_commentary(ae, checks, month, flags):
    """At most five sentences on the reporting month, the most important first."""
    warning, findings, totals = [], [], []
    if (checks["status"] == "FAIL").any():
        warning = [f"The policies in force do not reconcile for {month_name(month, year=True)} (check C06), "
                   "so the figures below should not be used until this is resolved."]
    monthly = ae[(ae["basis"] == "month") & (ae["slice"] == "product_channel") & (ae["month"] <= month)]
    for study in STUDIES:
        cells = monthly[monthly["decrement"] == study]
        found, rest = find_sources(cells, flags)
        findings += [(abs(f["actual_amount"] - f["expected_amount"]), finding_sentence(study, f)) for f in found]
        totals.append(total_sentence(study, cells, rest, found, flags))

    if findings:
        findings.sort(key=lambda f: f[0], reverse=True)
        body = [text for _, text in findings] + [t for t in totals if t]
    else:
        body = ["No product or channel meets the rule for a finding: significant year to date and in at least "
                f"{flags['finding_consecutive_months']} consecutive months."]
    room = MAX_SENTENCES - len(warning) - 1             # one place is kept for the data checks
    return warning + body[:room] + [data_sentence(checks)]


def main():
    cfg = load_config()
    assume = Assumptions(cfg)
    raw = load_raw()
    for month in months_from_command_line("Write the automatic commentary."):
        policies, events, checks = run_checks(*raw, month)
        ae = ae_table(policies, events, month, cfg, assume)
        sentences = write_commentary(ae, checks, month, cfg["flags"])
        save_table("commentary", month, pd.DataFrame({"commentary": sentences}))
        print(f"\n{month}")
        for sentence in sentences:
            print(" -", sentence)


if __name__ == "__main__":
    main()
