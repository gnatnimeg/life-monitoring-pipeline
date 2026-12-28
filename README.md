# Monthly Life Insurance Monitoring Pipeline

**All data in this repository is synthetic.** No real policyholder or company data is used.

Work in progress. Stages 1-3 (synthetic data, data quality checks, exposure and A/E) are in place:

```
pip install -r requirements.txt
python src/make_assumptions.py   # builds the illustrative mortality table
python src/generate_data.py      # writes data/raw/policies.csv and events.csv
python src/checks.py --all        # writes data/processed/checks_YYYY-MM.csv
python src/ae.py --all            # writes data/processed/ae_YYYY-MM.csv
pytest
```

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

**Built-in deviations.** Term Life mortality x2.00 and Bancassurance lapse x1.40, both from July
2026. The original design was 20,000 policies with Term Life mortality x1.25. That expects only
about 16 Term Life deaths a year, so the deviation would have turned red (year to date) in about
6% of simulations. With 100,000 policies and x2.00 it does so in about 99%.

**Mortality table.** Illustrative Gompertz-Makeham, not TMI IV. Rates are looked up by age last
birthday; the age definition of TMI IV must be verified before switching to it.
