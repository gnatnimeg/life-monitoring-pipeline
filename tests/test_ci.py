"""The Garwood interval: published values, the A = 0 case, and actual coverage."""
import numpy as np
import pytest

from ae import ae_table, garwood
from generate_data import Assumptions, load_config, simulate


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


def test_simulation_without_deviations_is_centred_on_100_percent():
    """Full size on purpose: with 5,000 policies a 5% error in the lapse rate goes unnoticed."""
    cfg = load_config()
    cfg["deviations"] = []
    assume = Assumptions(cfg)
    policies, events, _ = simulate(cfg, assume)
    table = ae_table(policies, events, "2026-12", cfg, assume)
    table["covered"] = (table["ci_low"] <= 1) & (1 <= table["ci_high"])

    total = table[(table["slice"] == "total") & (table["basis"] == "ytd") & (table["month"] == "2026-12")]
    assert len(total) == 2 and total["covered"].all()
    # 9 product x channel cells x 12 months: about 95% covered, less simulation noise
    cells = table[(table["slice"] == "product_channel") & (table["basis"] == "month")]
    share = cells.groupby("decrement")["covered"].agg(["size", "mean"])
    assert (share["size"] == 108).all() and (share["mean"] >= 0.90).all()
