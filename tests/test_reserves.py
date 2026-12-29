"""Net premium reserve: one policy by hand, and prospective = retrospective.

By hand: 3-year endowment, q = 0.01, 0.02, 0.03, i = 6%, v = 1/1.06, SA = 1.

  t   A_t = v * (q + (1-q) * A_t+1)               a_t = 1 + v * (1-q) * a_t+1
  3   1                                           0
  2   v * (0.03 + 0.97 * 1)         = 0.9433962   1
  1   v * (0.02 + 0.98 * 0.9433962) = 0.8910644   1 + v * 0.98 * 1         = 1.9245283
  0   v * (0.01 + 0.99 * 0.8910644) = 0.8416545   1 + v * 0.99 * 1.9245283 = 2.7974368

  P   = 0.8416545 / 2.7974368             = 0.3008663
  V_1 = 0.8910644 - 0.3008663 * 1.9245283 = 0.3120387
  V_2 = 0.9433962 - 0.3008663 * 1         = 0.6425299

  243 days after the first anniversary, with the unearned premium:
  V   = 122/365 * (V_1 + P) + 243/365 * V_2
      = 122/365 * 0.6129050 + 243/365 * 0.6425299 = 0.6326279
"""
import numpy as np
import pandas as pd
import pytest

from generate_data import Assumptions, load_config, make_policies
from reserves import PAYS_AT_END, Reserves, reserve_factors

Q = np.array([0.01, 0.02, 0.03])


@pytest.fixture(scope="module")
def assume():
    return Assumptions(load_config())


def test_endowment_by_hand():
    values, net_premium = reserve_factors(Q, 0.06, 1)
    assert values == pytest.approx([0, 0.3120387, 0.6425299, 1], abs=1e-7)
    assert net_premium == pytest.approx(0.3008663, abs=1e-7)


def test_term_by_hand():
    values, net_premium = reserve_factors(Q, 0.06, 0)
    assert values == pytest.approx([0, 0.0096080, 0.0098944, 0], abs=1e-7)
    assert net_premium == pytest.approx(0.0184075, abs=1e-7)


@pytest.mark.parametrize("date, expected", [
    ("2024-07-01", 0),            # start of the issue date: not on the books yet
    ("2025-07-01", 612_905),      # first anniversary, premium just received: V_1 + P
    ("2026-03-01", 632_628),      # 243 of 365 days later
    ("2026-06-30", 642_449),      # the day before the second anniversary: almost V_2
    ("2026-07-01", 943_396),      # second anniversary: V_2 + P
    ("2027-07-01", 1_000_000),    # maturity: the sum assured, and no more premium
])
def test_reserve_between_anniversaries(assume, monkeypatch, date, expected):
    monkeypatch.setitem(assume.q, "M", pd.Series(Q, index=[40, 41, 42]))
    policy = pd.DataFrame({"product": ["Endowment"], "sex": "M", "issue_age": 40, "term_years": 3,
                           "issue_date": pd.to_datetime(["2024-07-01"]), "sum_assured": 1_000_000})
    assert Reserves(policy, assume, 0.06).at(np.datetime64(date))[0] == expected


@pytest.mark.parametrize("product, age, term", [
    ("Term Life", 25, 10), ("Term Life", 50, 30), ("Endowment", 35, 20), ("Whole Life", 40, 60)])
def test_prospective_equals_retrospective(assume, product, age, term):
    """Roll forward from 0: (V_t + P)(1 + i) = q * SA + (1 - q) * V_t+1."""
    q, i, end = assume.q["F"].loc[age:age + term - 1].to_numpy(), 0.06, PAYS_AT_END[product]
    prospective, net_premium = reserve_factors(q, i, end)
    # Net premium from first principles: value of benefits / value of premiums at issue
    alive, v = np.concatenate([[1], np.cumprod(1 - q)]), 1 / (1 + i)
    years = np.arange(term)
    benefits = (alive[:-1] * q * v ** (years + 1)).sum() + end * alive[-1] * v ** term
    premium = benefits / (alive[:-1] * v ** years).sum()

    rolled = [0.0]
    for t in range(term):
        rolled.append(((rolled[-1] + premium) * (1 + i) - q[t]) / (1 - q[t]))
    assert net_premium == pytest.approx(premium)
    assert prospective == pytest.approx(rolled, abs=1e-9)
    assert prospective[0] == pytest.approx(0, abs=1e-12) and prospective[-1] == end
    assert prospective.min() > -1e-12


def test_every_yearly_premium_is_above_the_net_premium(assume):
    """No result uses the premium in the data, but it must be enough to pay the benefits."""
    cfg = load_config()
    policies = make_policies(np.random.default_rng(1), 20_000, cfg,
                             lambda channel: np.full(len(channel), np.datetime64("2026-01-01")))
    policies["ratio"] = policies["annual_premium"] / policies["sum_assured"]
    lowest = policies.groupby(["product", "sex", "issue_age", "term_years"], as_index=False)["ratio"].min()
    assert set(lowest["product"]) == set(PAYS_AT_END)
    for p in lowest.itertuples():
        q = assume.q[p.sex].loc[p.issue_age:p.issue_age + p.term_years - 1].to_numpy()
        net_premium = reserve_factors(q, cfg["assumptions"]["valuation_interest"], PAYS_AT_END[p.product])[1]
        assert p.ratio > net_premium, p
