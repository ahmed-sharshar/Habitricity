import numpy as np
import pytest

from pvs.evaluation.metrics import accuracy, score
from pvs.evaluation.statistics import bootstrap, compare, holm

DAY = np.linspace(0.1, 1.0, 24)


def test_accuracy():
    assert accuracy(DAY, DAY) == 1
    assert accuracy(DAY * 1.2, DAY) == pytest.approx(0.8)
    assert accuracy(DAY * 5, DAY) == 0                      # never below 0


def test_scores_of_a_profile_twice_too_high():
    s = score(2 * DAY, DAY)
    assert (s["energy_ratio"], s["level_error"], s["r"], s["shape"]) == pytest.approx((2, 1, 1, 1))


def test_compare_pairs_homes_and_corrects_over_datasets():
    base = {d: {f"{d}{i}": 0.3 + 0.01 * i for i in range(20)} for d in ("a", "b")}
    better = {"a": {h: v + 0.1 + 0.001 * i for i, (h, v) in enumerate(base["a"].items())}, "b": dict(base["b"])}
    c = compare(better, base)
    assert c["all"]["mean"] == pytest.approx(0.05475) and c["all"]["homes"] == 40
    assert c["datasets"]["a"]["p_holm"] < .001 and c["datasets"]["b"]["identical"]


def test_holm():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_bootstrap_is_reproducible_and_brackets_the_mean():
    values = np.random.default_rng(1).normal(0.3, 0.1, 60)
    groups = np.repeat(["a", "b"], 30)
    low, high = np.ravel(bootstrap(values, groups))[-2:]
    assert low < values.mean() < high
    assert np.array_equal(np.ravel(bootstrap(values, groups)), np.ravel(bootstrap(values, groups)))
