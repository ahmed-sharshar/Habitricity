"""The tables and figures of the results, from the saved scores and profiles (scripts/make_results.py)."""
import json
from functools import lru_cache

import numpy as np

from pvs.evaluation import experiments as E, homes as H, metrics

DATASETS = H.prepared()
METHODS = tuple(json.loads((E.CONFIGS / "experiments.json").read_text())["methods"])


def available(name):
    return E.scored(name)


@lru_cache(maxsize=None)
def record(name):
    return json.loads((E.SCORES / f"{name}.json").read_text())


def scores(name, key="accuracy"):
    """{dataset: {home: value}} of one experiment."""
    return {d: {home: h[key] for home, h in homes.items()} for d, homes in record(name)["homes"].items() if d in DATASETS}


def values(by_dataset):
    """Every home's value, over all datasets, in one array."""
    return np.array([v for homes in by_dataset.values() for v in homes.values()], float)


@lru_cache(maxsize=None)
def measured(dataset):
    """[(task, measured hourly kWh)] of the test homes of a dataset."""
    return [(t, np.array(t["measured"], float)) for _, _, pair in H.test_homes(dataset) for t in pair]


def simulated(name, dataset):
    """[24 hourly kWh] of an experiment at the default setting, in the order of measured(dataset)."""
    experiment = E.load()[name]
    parts = [json.loads((E.PROFILES / "default" / p / f"{dataset}.json").read_text())["tasks"]
             for p in experiment.plans or [experiment.method]]
    rules = E.PROFILES / "default" / "survey" / f"{dataset}.json"
    out = []
    for task, _ in measured(dataset):
        found = [p[task["task_id"]] for p in parts if task["task_id"] in p] or [json.loads(rules.read_text())["tasks"][task["task_id"]]]
        out.append(np.mean(found, axis=0))
    return out


@lru_cache(maxsize=None)
def other_homes(statistic):
    """Two references that read the other homes' meters: a home is given the mean or the median profile of the other
    test homes of its dataset, for the same type of day. {dataset: {home: scores}}"""
    out = {}
    for dataset in DATASETS:
        homes = {}
        for task, load in measured(dataset):
            others = [m for t, m in measured(dataset) if t["home"] != task["home"] and t["day_type"] == task["day_type"]]
            homes.setdefault(task["home"], []).append(metrics.score(getattr(np, statistic)(others, axis=0), load))
        out[dataset] = {home: {k: float(np.mean([s[k] for s in both])) for k in metrics.KEYS} for home, both in homes.items()}
    return out
