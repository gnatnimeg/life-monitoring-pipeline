"""The Garwood interval: published values, the A = 0 case, and actual coverage."""
import numpy as np
import pytest

from ae import ae_table, garwood
from generate_data import Assumptions, simulate


@pytest.mark.parametrize("count, low, high", [   # exact 95% Poisson limits, standard tables
    (0, 0.000, 3.689), (1, 0.025, 5.572), (10, 4.795, 18.390), (100, 81.364, 121.627)])
def test_matches_published_poisson_limits(count, low, high):
    assert garwood(count, 1.0) == (pytest.approx(low, abs=5e-4), pytest.approx(high, abs=1.5e-3))


def test_zero_deaths_gives_a_zero_lower_limit():
    low, high = garwood(0, 7.5)
    assert low == 0 and high == pytest.approx(3.6889 / 7.5, rel=1e-4)


@pytest.mark.parametrize("expected", [2, 8, 50, 400])
def test_covers_the_truth_at_least_95_percent_of_the_time(expected):
    counts = np.random.default_rng(1).poisson(expected, 40_000)
    low, high = garwood(counts, expected)
    assert ((low <= 1) & (1 <= high)).mean() >= 0.947      # 95% less simulation noise


def test_simulation_without_deviations_is_centred_on_100_percent(small_cfg):
    small_cfg["deviations"] = []
    assume = Assumptions(small_cfg)
    policies, events, _ = simulate(small_cfg, assume)
    table = ae_table(policies, events, "2026-12", small_cfg, assume)
    total = table[(table["slice"] == "total") & (table["basis"] == "ytd") & (table["month"] == "2026-12")]
    assert len(total) == 2
    assert ((total["ci_low"] <= 1) & (1 <= total["ci_high"])).all()
