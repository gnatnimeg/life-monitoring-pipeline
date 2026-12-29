"""Stage 7 - the files read by the static dashboard in web/.

    web/data/YYYY-MM.json     all figures of one reporting month
    web/data/index.json       months, assumptions, deviations, methodology
    web/data/preview.json     20 rows of the example data and the data dictionary
    web/data/run_log.json     when the pipeline last ran, and for how long (from run_monthly.py)
    web/downloads/            data_example.csv and the Excel reports

Called by run_monthly.py with the same tables as the Excel report, so both show the same figures.
"""
import json
import math
import re
import shutil

import pandas as pd

from checks import inforce_movement, minus_signs
from generate_data import ROOT
from report_excel import FOUND_BY, METHODOLOGY

WEB = ROOT / "web"
# Rows on the page: the first of each kind. The first 20 rows of the file are all in force,
# which would leave every event column empty.
PREVIEW = {"death": 2, "lapse": 2, "maturity": 2, "in force": 14}
CELL_COLUMNS = ["exposure", "actual", "expected", "ae", "ci_low", "ci_high", "flag", "z", "ae_amount"]
DICTIONARY = {
    "policy_id": "Unique policy number",
    "product": "Term Life, Whole Life or Endowment",
    "channel": "Sales channel: Agency, Bancassurance or Digital",
    "sex": "M or F",
    "issue_date": "Date the policy started",
    "issue_age": "Age last birthday at the issue date",
    "dob": "Date of birth",
    "sum_assured": "Amount paid on death, in rupiah",
    "annual_premium": "Yearly premium, in rupiah (illustrative)",
    "term_years": "Length of the cover in years",
    "event_month": "Month in which the event was booked; empty if the policy is still in force",
    "event_type": "death, lapse or maturity",
    "event_date": "Date of the event",
    "claim_amount": "Claim paid on death, in rupiah; 0 for other events",
}

# The methodology is the same text as in the Excel report, where a formula can only be plain text. On the page KaTeX draws
# it. For each formula: the plain text (with the punctuation that a line of its own does not need), TeX, own line or not.
# On a phone a formula wraps after an operator, but not inside braces.
FORMULAS = [
    ("days active in the month / 365.", r"\frac{\text{days active in the month}}{365}", True),
    ("sum of exposure × μ, with μ = −ln(1 − q).",
     r"\sum \text{exposure} \times \mu \quad\allowbreak\text{with}\quad {\mu = -\ln(1 - q)}", True),
    ("sum of exposure × ν, with ν = −ln(1 − w).",
     r"\sum \text{exposure} \times \nu \quad\allowbreak\text{with}\quad {\nu = -\ln(1 - w)}", True),
    ("χ²(2.5%; 2A) / 2E to χ²(97.5%; 2A + 2) / 2E.",
     r"\frac{\chi^2_{2.5\%;\,2A}}{2E} \ \text{ to }\ \frac{\chi^2_{97.5\%;\,2A + 2}}{2E}", True),
    ("n0 = (z / k)²", r"n_0 = (z / k)^2", False),
    ("Z = min(1, √(A / n0)).", r"Z = \min\left(1, \sqrt{\frac{A}{n_0}}\right)", True),
    ("Credible A/E = Z × A/E + (1 − Z) × 100%.",
     r"\text{Credible A/E} = Z \times \text{A/E} + {(1 - Z) \times 100\%}", True),
    ("V(t + s) = (1 − s) × (V(t) + P) + s × V(t + 1),",
     r"V(t + s) = {(1 - s) \times \bigl(V(t) + P\bigr)} + {s \times V(t + 1)}", True),
]


def with_formulas(text):
    """The text in parts: strings, and formulas as {"text", "tex", "own_line"}."""
    formulas = {words: {"text": words, "tex": tex, "own_line": own_line} for words, tex, own_line in FORMULAS}
    parts = re.split("(" + "|".join(map(re.escape, formulas)) + ")", text)
    return [formulas.get(part, part) for part in parts if part]


def plain(value):
    """A value that JSON can hold: whole numbers as integers, missing values as null."""
    if isinstance(value, str) or value is None:
        return value
    value = float(value)
    if math.isnan(value):
        return None
    return int(value) if value.is_integer() else float(f"{value:.10g}")


def write_json(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8", newline="\n")


def ae_cells(ae):
    """{"mortality|ytd|Term Life|All": one row per month}, with the columns of CELL_COLUMNS.

    Monthly mortality is kept for the whole portfolio only: a single product has too few
    deaths in one month to say anything.
    """
    table = ae[ae["slice"] != "duration"]
    table = table[(table["decrement"] == "lapse") | (table["basis"] == "ytd") | (table["slice"] == "total")]
    keys = ["decrement", "basis", "product", "channel"]
    return {"|".join(key): [[plain(v) for v in row] for row in part.sort_values("month")[CELL_COLUMNS].to_numpy()]
            for key, part in table.groupby(keys, sort=False)}


def page_wording(sentence):
    """The commentary of the Excel report, with the names used on the page and no line break between Rp and its amount."""
    for in_excel, on_page in (("see the Data_Checks sheet", "see Data quality below"), ("95% CI", "95% interval"),
                              ("Rp ", "Rp\u00a0")):
        sentence = sentence.replace(in_excel, on_page)
    return sentence


def month_content(month, policies, events, checks, ae, reserves, commentary):
    """Everything the page shows for one reporting month."""
    movement = reserves.drop(columns=["month", "check"])
    year_to_date = movement.sum()
    year_to_date["opening"], year_to_date["closing"] = movement["opening"].iloc[0], movement["closing"].iloc[-1]
    return {
        "month": month,
        "months": sorted(ae["month"].unique()),
        "inforce": inforce_movement(policies, events, month),
        "cell_columns": CELL_COLUMNS,
        "cells": ae_cells(ae),
        "checks": [{**row, "rows_affected": int(row["rows_affected"]), "detail": minus_signs(row["detail"]),
                    "example_policy_ids": [i for i in row["example_policy_ids"].split(";") if i]}
                   for row in checks.to_dict("records")],
        "reserves": {"month": {k: int(v) for k, v in movement.iloc[-1].items()},
                     "ytd": {k: int(v) for k, v in year_to_date.items()}},
        "reserve_check": int(reserves["check"].abs().sum()),
        "commentary": [page_wording(s) for s in commentary],
    }


def write_month(month, report, policies, events, checks, ae, reserves, commentary, web=WEB):
    """The JSON of one month, and a copy of its Excel report for download."""
    write_json(web / f"data/{month}.json",
               month_content(month, policies, events, checks, ae, reserves, commentary))
    (web / "downloads").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(report, web / "downloads" / report.name)


def example_data(raw_policies, raw_events):
    """One row per policy row received, with its event (if any) in the last columns."""
    table = raw_policies.merge(raw_events, on="policy_id", how="left")
    whole_numbers = ["sum_assured", "annual_premium", "claim_amount"]
    table[whole_numbers] = table[whole_numbers].astype("Int64")
    return table[list(DICTIONARY)]


def write_site(cfg, raw_policies, raw_events, web=WEB):
    """The files that do not depend on the reporting month."""
    downloads = web / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    example = example_data(raw_policies, raw_events)
    example.to_csv(downloads / "data_example.csv", index=False, date_format="%Y-%m-%d", lineterminator="\n")

    kind = example["event_type"].fillna("in force")
    shown = pd.concat([example[kind == name].head(rows) for name, rows in PREVIEW.items()])
    for name in ("issue_date", "dob", "event_date"):
        shown = shown.assign(**{name: pd.to_datetime(shown[name]).dt.strftime("%Y-%m-%d")})
    write_json(web / "data/preview.json", {
        "columns": [{"name": k, "meaning": v} for k, v in DICTIONARY.items()],
        "rows": [[None if pd.isna(v) else plain(v) for v in row] for row in shown.itertuples(index=False)],
        "policies": int(raw_policies["policy_id"].nunique()),
        "rows_total": len(example),
    })

    assumptions = cfg["assumptions"]
    months = sorted(p.stem for p in (web / "data").glob("20??-??.json"))
    write_json(web / "data/index.json", {
        "months": months,
        "author": cfg["web"]["author"],
        "repository": cfg["web"]["repository"],
        "assumptions": {"Mortality": assumptions["mortality_label"], "Lapse": assumptions["lapse_label"],
                        "Valuation interest": f"{assumptions['valuation_interest']:.1%} a year"},
        "deviations": [{"study": "mortality" if d["decrement"] == "death" else d["decrement"],
                        "segment": ", ".join(d["where"].values()), "multiplier": d["multiplier"],
                        "from_month": d["from_month"]} for d in cfg["deviations"]],
        "data_errors": [{"error": name.replace("_", " "), "rows": rows, "found_by": FOUND_BY[name]}
                        for name, rows in cfg["data_errors"].items()],
        "methodology": [[topic, with_formulas(text)] for topic, text in METHODOLOGY],
        "downloads": {p.name: p.stat().st_size for p in sorted(downloads.iterdir())},
    })
