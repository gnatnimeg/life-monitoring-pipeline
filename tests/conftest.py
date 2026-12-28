import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture
def small_cfg():
    """The real settings on a 5,000-policy portfolio, to keep the tests quick."""
    from generate_data import load_config
    cfg = load_config()
    cfg["portfolio"]["initial_inforce"] = 5000
    cfg["portfolio"]["new_business_per_month"] = [75, 150]
    return cfg
