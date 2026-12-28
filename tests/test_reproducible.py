"""The same seed must give byte-identical files; another seed must not."""
import copy

from generate_data import generate

FILES = ["policies.csv", "events.csv", "injected_errors.csv"]


def files_for(cfg, folder):
    generate(cfg, folder)
    return [(folder / name).read_bytes() for name in FILES]


def test_same_seed_gives_identical_files(small_cfg, tmp_path):
    assert files_for(small_cfg, tmp_path / "a") == files_for(small_cfg, tmp_path / "b")


def test_other_seed_gives_different_files(small_cfg, tmp_path):
    other = copy.deepcopy(small_cfg)
    other["seed"] += 1
    pairs = zip(files_for(small_cfg, tmp_path / "a"), files_for(other, tmp_path / "b"))
    assert all(a != b for a, b in pairs)
