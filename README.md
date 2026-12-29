# Monthly Life Insurance Monitoring Pipeline

**All data in this repository is synthetic.** No real policyholder or company data is used.

Work in progress. Stages 1-8 (synthetic data, data quality checks, exposure and A/E, reserves,
Excel report, automatic commentary, web dashboard, tests) are in place:

```
pip install -r requirements.txt
python run_monthly.py --month 2026-12    # one month: output/Monthly_Monitoring_2026-12.xlsx
python run_monthly.py --all              # January to December
python -m http.server 8000 --directory web    # dashboard on http://localhost:8000
pytest
```

The dashboard in `web/` is static: plain HTML, CSS and JavaScript that read the JSON files written by
`src/export_web.py`. It only formats figures; nothing is calculated in the browser. Chart.js is loaded
from a CDN with a fixed version and an integrity hash.

Each step can also be run on its own: `src/generate_data.py`, `src/checks.py`, `src/exposure.py`,
`src/ae.py`, `src/reserves.py` and `src/commentary.py`. In the workbook, A/E, intervals, flags, totals and checks are
live formulas, so every figure can be traced.

Settings, built-in deviations and inserted data errors are all listed in `config/config.yaml`.

## Methodology notes

**Exposure and A/E.** Central exposure (days active / 365). Expected events use the force of
decrement, `-ln(1 - q)` for deaths and `-ln(1 - w)` for lapses. A/E by count has an exact 95%
Poisson (Garwood) interval; A/E by amount has none, because claim sizes vary too.

**Reading the flags**

- Red or green means the interval excludes 100%; grey means fewer than 5 expected events.
- About 30 cells are tested at the 95% level, so one or two false alarms are normal. In this data
  the lapse A/E of Whole Life x Bancassurance is red for the year to June, although the deviation
  only starts in July. A cell therefore counts as a finding only if it is red year to date and was
  red in at least two consecutive months.
- Mortality by product x channel is always grey in a single month (fewer than 4 expected deaths
  per cell), so it is read year to date.
- A total can be red because of one segment. Portfolio mortality is 129% for the year, but 110%
  and not significant once Term Life is excluded. Findings name the segment, not the total.

**Automatic commentary.** At most five sentences, written by fixed rules (no AI). The segment
furthest from 100% is reported first; its policies are then set aside and the rest is tested again.
This keeps the text on the cause: high Bancassurance lapses also turn every product red, and those
are not reported. In 36 simulated years with other seeds, the December commentary named
Bancassurance lapse in 100% and Term Life mortality in 89% of the years, and named a segment
without a built-in deviation once.

**Built-in deviations.** Term Life mortality x2.00 and Bancassurance lapse x1.40, both from July
2026. The original design was 20,000 policies with Term Life mortality x1.25. That expects only
about 16 Term Life deaths a year, so the deviation would have turned red (year to date) in about
6% of simulations. With 100,000 policies and x2.00 it does so in about 99%.

**Reserves.** Net premium reserve per policy at 6% interest, with death benefits paid at the end
of the policy year and level yearly premiums. Between anniversaries it includes the unearned net
premium: `V(t+s) = (1-s) * (V(t) + P) + s * V(t+1)`. Each reserve is rounded to whole rupiah, so
the movement reconciles to exactly zero; an event booked in the wrong month breaks it.

Simplifications: this is not a PSAK 117 liability (no BEL, RA or CSM), and it has no expenses and
no lapse assumption. A lapse only releases the reserve, whereas in practice a surrender value
would usually be paid.

**Mortality table.** Illustrative Gompertz-Makeham, not TMI IV. Rates are looked up by age last
birthday; the age definition of TMI IV must be verified before switching to it.
