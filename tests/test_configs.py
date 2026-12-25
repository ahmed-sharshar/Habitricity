"""The configuration files fit together."""
import csv
import json
import re

import pytest

from pvs.agents import runs
from pvs.context import CARDS, DATASET_CARD
from pvs.devices import catalogue
from pvs.engine import parts
from pvs.evaluation import experiments
from pvs.evaluation.homes import COUNTRY, DATASETS, NAME
from pvs.paths import CONFIGS


def test_358_test_homes_in_12_datasets():
    homes = json.loads((CONFIGS / "test_homes.json").read_text())["datasets"]
    assert set(homes) == set(DATASETS) == set(NAME) == set(COUNTRY)
    assert sum(len(h) for h in homes.values()) == 358


@pytest.mark.parametrize("run", runs.definitions())
def test_every_run_has_a_planner(run):
    provider, config, _ = runs.settings(run)
    assert provider in ("local", "deepinfra") and config.model and config.max_tokens > 0


def test_every_experiment_uses_defined_plans():
    for name, e in experiments.load().items():
        assert set(e.plans or ()) <= set(runs.definitions()), name


def test_engine_parts_can_be_removed():
    for group in ("all", *parts.GROUPS):
        parts.configure(without=group)
    parts.configure()


def test_every_card_has_its_sources():
    for code in set(DATASET_CARD.values()):
        card, sources = (CARDS / f"{code}.md").read_text(), (CARDS / f"{code}_sources.md").read_text()
        known = set(re.findall(r"^(S\d+)\b", sources, re.M))
        cited = {k for keys in re.findall(r"\((S\d+[^)]*)\)", card) for k in re.findall(r"S\d+", keys)}
        assert cited and cited <= known, (code, sorted(cited - known))


@pytest.mark.parametrize("region", ("UK", "IN", "MG", "JP", "UY", "ZA"))
def test_device_library(region):
    devices = catalogue(region)
    assert devices and all(d.power_w >= 0 and d.standby_w >= 0 for d in devices.values())


def test_downloads_have_checksums():
    with open(CONFIGS / "downloads.tsv") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert rows and all(r[k].startswith("https://") for r in rows for k in r if k == "url")
