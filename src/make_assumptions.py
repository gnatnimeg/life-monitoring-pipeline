"""Build the ILLUSTRATIVE mortality table from the Gompertz-Makeham law.

mu(x) = A + B * c**x, so with t from 0 to 1
q(x)  = 1 - exp(-(A + B * c**x * (c - 1) / ln(c)))

This is not TMI IV. Replace it with the official table through config.yaml.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def makeham_q(age, A, B, c):
    return 1 - np.exp(-(A + B * c**age * (c - 1) / np.log(c)))


def main():
    cfg = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    par = cfg["assumptions"]["illustrative_mortality"]
    age = np.arange(par["max_age"] + 1)
    table = pd.DataFrame({
        "usia": age,
        "q_male": makeham_q(age, **par["male"]),
        "q_female": makeham_q(age, **par["female"]),
    })
    path = ROOT / "assumptions/mortality_illustrative.csv"
    table.to_csv(path, index=False, float_format="%.8f", lineterminator="\n")
    print(f"Wrote {path.relative_to(ROOT)} ({len(table)} ages)")


if __name__ == "__main__":
    main()
