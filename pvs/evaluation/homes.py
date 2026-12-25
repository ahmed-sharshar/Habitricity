"""The homes of the experiments: the 358 test homes (configs/test_homes.json) and the development homes."""
import hashlib
import json

from pvs.data import assumed
from pvs.data.schema import read_households
from pvs.evaluation import split, tasks as T
from pvs.paths import CONFIGS, PROCESSED

DATASETS = ("cer", "ideal", "reconsl", "emarc", "precon", "camsl", "minigrid_ke", "minigrid_ng", "ceew", "goiener",
            "ecd_uy", "delm_za")
NAME = {"cer": "CER", "ideal": "IDEAL", "reconsl": "RECON-SL", "emarc": "eMARC", "precon": "PRECON", "camsl": "CAMSL",
        "minigrid_ke": "Mini-grids KE", "minigrid_ng": "Mini-grids NG", "ceew": "CEEW", "goiener": "GoiEner",
        "ecd_uy": "ECD-UY", "delm_za": "DELM"}
COUNTRY = {"cer": "Ireland", "ideal": "UK", "reconsl": "Sri Lanka", "emarc": "India", "precon": "Pakistan",
           "camsl": "Japan", "minigrid_ke": "Kenya", "minigrid_ng": "Nigeria", "ceew": "India", "goiener": "Spain",
           "ecd_uy": "Uruguay", "delm_za": "South Africa"}
DEVELOPMENT_SALT = "pvs-planner-homes-2026-11-27"


def prepared(names=None):
    """The datasets to work on: these, or every one that scripts/prepare_data.py has prepared. Ends the program with a
    message when there is none or when one of these is missing."""
    ready = [d for d in DATASETS if (PROCESSED / d / "tasks.jsonl").exists()]
    missing = [d for d in names or [] if d not in ready]
    if missing or not ready:
        raise SystemExit(f"Not prepared in {PROCESSED}: {', '.join(missing) or 'any dataset'}. Run scripts/download_data.py and "
                         "scripts/prepare_data.py first (docs/DATA.md).")
    return tuple(names or ready)


def households(dataset):
    """{home id: Household} of a prepared dataset."""
    return {h.id: h for h in read_households(PROCESSED / dataset / "households.jsonl")}


def test_homes(dataset):
    """[(home, season, [weekday task, weekend task])] of the test homes, in the order they were selected."""
    registered = json.loads((CONFIGS / "test_homes.json").read_text())["datasets"][dataset]
    held_out = set(split.load(dataset)["test"])
    every = {t["task_id"]: t for t in T.load(dataset).to_dict("records")}
    out = []
    for home, season in registered:
        assert home in held_out, f"{home} is not a test home: was the split of {dataset} rebuilt from other data?"
        out.append((home, season, [every[f"{home}|{season}|{day}"] for day in ("weekday", "weekend")]))
    return out


def development_homes(dataset, n=20):
    """The same for n development homes (or all, if fewer): homes by salted hash, one season each, also by salted hash,
    among the seasons that have both a weekday and a weekend task."""
    rank = lambda key: hashlib.sha256(f"{DEVELOPMENT_SALT}|{key}".encode()).hexdigest()  # noqa: E731
    development, by_season = set(split.load(dataset)["dev"]), {}
    for t in T.load(dataset).to_dict("records"):
        if t["home"] in development:
            by_season.setdefault((t["home"], t["season"]), {})[t["day_type"]] = t
    seasons = {}
    for (home, season), pair in by_season.items():
        if len(pair) == 2:
            seasons.setdefault(home, []).append(season)
    out = []
    for home in sorted(seasons, key=rank)[:n]:
        season = min(seasons[home], key=lambda s: rank(f"{home}|{s}"))
        pair = by_season[(home, season)]
        out.append((home, season, [pair["weekday"], pair["weekend"]]))
    return out


def chosen(dataset, group="test"):
    return test_homes(dataset) if group == "test" else development_homes(dataset)


def with_roster(household):
    """The household every method gets: where the survey records no members, the typical roster of the place."""
    return assumed.complete(household, devices=False)
