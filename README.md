# Monthly Life Insurance Monitoring Pipeline

One Python command checks the monthly policy data, compares actual deaths and lapses with the
assumptions, reconciles the reserve, and writes an Excel report and a web dashboard.

**[Open the dashboard](https://life-monitoring-pipeline.vercel.app/)**

**All data in this repository is synthetic.** No real policyholder or company data is used.

![Dashboard: opening screen with the four key figures for December 2026](docs/dashboard.jpg)

*Dashboard, opening screen. Each month of 2026 has its own report.*

![Dashboard: mortality A/E by product and channel, year to date December 2026](docs/dashboard-ae.png)

*Dashboard, mortality A/E by product and channel. Term Life is red because its mortality was doubled on purpose.*

![Excel report: Summary sheet for December 2026](docs/excel-summary.png)

*Summary sheet of the [December report](output/Monthly_Monitoring_2026-12.xlsx).*

## Does it find what was put in?

Two deviations were built into the simulated experience from July 2026. The assumption tables were
not changed, so A/E should find them. It does, and the segments that were left alone stay normal:

| Segment | Built in from July | A/E Jan–Jun | A/E Jul–Dec | 95% interval, Jul–Dec |
|---|---|---|---|---|
| Term Life mortality | × 2.00 | 117% | **196%** | 157% to 243% |
| Mortality of the other products | none | 97% | 122% | 97% to 152% |
| Bancassurance lapse | × 1.40 | 103% | **138%** | 133% to 144% |
| Lapse of the other channels | none | 96% | 100% | 97% to 104% |

All 34 data errors that were inserted are found too, by the check that should find them.

## Run it

Tested with Python 3.13 on Windows.

```
pip install -r requirements.txt
python run_monthly.py --all                   # January to December 2026
python run_monthly.py --month 2026-12         # one month
python -m http.server 8000 --directory web    # dashboard on http://localhost:8000
python -m pytest                              # tests
```

All 12 months take about 10 to 25 seconds on a laptop. The random seed is fixed, so a new run gives
the same files; only the run times in `run_log.json` differ.

## Workflow

```mermaid
flowchart LR
    data[Policies and events] --> checks[Data checks]
    checks --> exposure[Exposure]
    exposure --> ae[Actual vs expected]
    checks --> reserve[Reserve movement]
    ae --> commentary[Commentary]
    checks --> commentary
    ae --> excel[Excel report]
    reserve --> excel
    commentary --> excel
    excel --> web[JSON and web dashboard]
```

| Step | Code | Result |
|---|---|---|
| Synthetic data | [`generate_data.py`](src/generate_data.py) | About 100,000 policies, new business and events for 12 months |
| Data checks | [`checks.py`](src/checks.py) | 7 checks. What cannot be used is excluded and reported; a failed check never stops the run |
| Exposure | [`exposure.py`](src/exposure.py) | One row per policy per active month |
| Actual vs expected | [`ae.py`](src/ae.py) | A/E, interval, flag and credibility by product, channel and policy year |
| Reserve | [`reserves.py`](src/reserves.py) | Opening to closing reserve, with a check that must be 0 |
| Commentary | [`commentary.py`](src/commentary.py) | At most five sentences, written by fixed rules |
| Excel report | [`report_excel.py`](src/report_excel.py) | 8 sheets; A/E, intervals, flags, totals and checks are live formulas |
| Web files | [`export_web.py`](src/export_web.py) | JSON for the static page in `web/`, which only formats the figures |

All settings, built-in deviations and inserted errors are in [`config/config.yaml`](config/config.yaml).

The font of the dashboard is Instrument Sans, under the [SIL Open Font License](web/font/OFL.txt).

## Methodology

**Exposure.** Central exposure: days active in the month / 365. Deaths and lapses count up to and
including the event date, maturities up to the day before.

**Expected events.** Exposure × force of decrement, with μ = −ln(1 − q) for deaths and
ν = −ln(1 − w) for lapses. At lapse rates of 10–20%, using w
directly would understate expected lapses by 5–10%.

**Confidence interval.** Exact 95% Poisson (Garwood) interval for A/E by count:
χ²(2.5%; 2A) / 2E to χ²(97.5%; 2A + 2) / 2E. A/E by amount has no interval, because claim sizes vary
too and a Poisson interval would be too narrow.

**Credibility.** Limited fluctuation: Z = min(1, √(A / n₀)) with n₀ = (1.645 / 0.05)² ≈ 1,082 claims.

**Reserve.** Net premium reserve per policy at 6% interest, with death benefits paid at the end of
the policy year and level yearly premiums. Between anniversaries it includes the unearned net
premium: V(t+s) = (1 − s) × (V(t) + P) + s × V(t+1). Reserves are rounded to whole rupiah, so the
movement reconciles to exactly 0. That 0 follows from how the components are defined; what matters is
that the check can fail, and a test shows that an event booked in the wrong month breaks it.

### Reading the flags

- **Red** or **green** means that the whole interval is above or below 100%. **Grey** means fewer than
  5 expected events, too little to conclude.
- About 30 cells per study are tested at the 95% level, so one or two false alarms are normal. For
  example, the lapse A/E of Whole Life × Bancassurance is red for the year to June, although the deviation only
  starts in July. A cell is therefore a finding only if it is red year to date and was red in at least
  two consecutive months.
- Mortality by product × channel has fewer than 4 expected deaths a month in every cell, so it is
  read year to date.
- A total can be red because of one segment. Portfolio mortality is 129% for the year, but 110% and
  not significant without Term Life. The commentary names the segment, not the total: it takes the
  segment furthest from 100%, sets its policies aside and tests the rest again.

In 36 simulated years with other seeds, the December commentary named Bancassurance lapse every time
and Term Life mortality in 89% of the years. It named a segment without a deviation once.

## Data

| Item | Source |
|---|---|
| Policies and events | Simulated from the assumption tables with a fixed seed |
| Mortality | Gompertz-Makeham, **illustrative**. This is not TMI IV, the Indonesian industry table |
| Lapse | Own table by policy year and channel, assumed for illustration |
| Interest | 6% a year, assumed |

**Why the mortality deviation is × 2.00.** The first design had 20,000 policies and Term Life mortality
× 1.25. That expects only about 16 Term Life deaths a year, so the deviation turned red (year to date)
in about 6% of simulations. With 100,000 policies and × 2.00 it does so in about 99%.

**Before switching to TMI IV:** rates are looked up by age last birthday. The age definition of the
official table must be checked first, otherwise expected deaths are biased.

## How the results are checked

| Test | What it shows |
|---|---|
| [`test_exposure`](tests/test_exposure.py) | A policyholder who dies on the 10th gets 10 days of exposure |
| [`test_ae_manual`](tests/test_ae_manual.py) | Three policies worked out by hand give the same A/E as the code |
| [`test_ci`](tests/test_ci.py) | Published Poisson limits, the case A = 0, and coverage in a simulation without deviations |
| [`test_reserves`](tests/test_reserves.py) | Reserves by hand, and prospective = retrospective |
| [`test_reconciliation`](tests/test_reconciliation.py) | In-force and reserves leave a difference of 0 in every month |
| [`test_checks`](tests/test_checks.py) | Every inserted error is found, and nothing else |
| [`test_commentary`](tests/test_commentary.py) | The two built-in deviations are found, and nothing else |
| [`test_report`](tests/test_report.py), [`test_export_web`](tests/test_export_web.py) | Excel and web show the figures that were calculated |
| [`test_reproducible`](tests/test_reproducible.py) | The same seed gives identical files |

The tests were tested as well: 28 mistakes were put into a copy of the code, one at a time, and each
one made at least one test fail.

## Limitations and next steps

- The reserve is not a PSAK 117 liability: no best estimate (BEL), risk adjustment or CSM, no expenses
  and no lapse assumption.
- A lapse only releases the reserve. In practice a surrender value would usually be paid.
- The simulated experience follows the same tables as the assumptions, apart from the two deviations.
  Real experience would not fit this well.
- New business is higher than a portfolio of this size would normally have: about 29,000 new policies in
  2026, against an estimated 12,500 in 2025, so the policies in force grow by 17% in the year. A/E is
  not distorted, because expected events follow each policy's own exposure, age and policy year.
- Out of scope for now: real data, morbidity, unit-linked business, reinsurance, and uploading a CSV
  file on the web page.
