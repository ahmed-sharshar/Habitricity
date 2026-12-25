"""Experiments: which plans or baseline, on which homes, simulated how. Defined in configs/experiments.json.

evaluate() writes the simulated load profiles of an experiment and its scores:

    outputs/profiles/<setting>/<method or plan run>/<dataset>.json     {task: 24 hourly kWh}
    outputs/scores/<experiment>.json                                   scores of every home

A plan run is simulated once per setting and shared by every experiment that uses it. With several plan runs the
profile of a task is the mean over the usable plans of its home; a home without any usable plan is simulated with the
survey rules, so failures of the planner count against our method.
"""
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np

from pvs.agents import runs
from pvs.baselines import crest
from pvs.behaviour.model import BehaviourModel
from pvs.engine import parts
from pvs.evaluation import homes as H, metrics, simulate
from pvs.paths import CONFIGS, OUTPUTS, save

PROFILES, SCORES = OUTPUTS / "profiles", OUTPUTS / "scores"
OWN_SIMULATOR = ("ramp", "lpg", "wattcouncil", "buildocc")      # profiles written by their own scripts
WORKERS = 16


@dataclass(frozen=True)
class Experiment:
    name: str
    label: str
    plans: tuple = ()               # plan runs (configs/plans.json) whose profiles are averaged
    method: str = ""                # or a baseline
    homes: str = "test"             # "test" or "development"
    no_survey: bool = False         # the engine does not get the survey answers either
    without: str = ""               # parts of the engine that are switched off (pvs/engine/parts.py)
    days_per_date: int = parts.DEFAULT_DAYS
    dates_per_task: int = simulate.DATES_PER_TASK

    @property
    def setting(self):
        """The folder of its profiles: everything but the default setting is named."""
        names = [f"without-{self.without}" if self.without else "",
                 f"{self.days_per_date}-days" if self.days_per_date != parts.DEFAULT_DAYS else "",
                 f"{self.dates_per_task}-dates" if self.dates_per_task != simulate.DATES_PER_TASK else "",
                 "no-survey" if self.no_survey else "", "development" if self.homes == "development" else ""]
        return "+".join(n for n in names if n) or "default"


def load():
    """{name: Experiment} of configs/experiments.json. Every test of an engine part exists for both planners, with the
    planner in its name: "claude_no_repair", "qwen_no_repair"."""
    book = json.loads((CONFIGS / "experiments.json").read_text())
    make = lambda name, spec: Experiment(name, **{**spec, "plans": tuple(spec.get("plans", ()))})  # noqa: E731
    found = {n: make(n, s if "plans" in s else {**s, "method": n}) for n, s in book["methods"].items()}
    for group in book["inputs"].values():
        found |= {n: make(n, s) for n, s in group.items()}
    for group in book["parts"].values():
        for n, spec in group.items():
            for p in spec.get("planners", ("claude", "qwen")):
                names = [x.format(planner=p) for x in spec.get("plans", ["{planner}_main"])]
                found[f"{p}_{n}"] = make(f"{p}_{n}", {**{k: v for k, v in spec.items() if k != "planners"}, "plans": names})
    return found | {n: make(n, s) for n, s in book["development"].items()}


# ---------------------------------------------------------------- profiles
def _profile(job):
    household, method, task, n_dates, model = job
    model = BehaviourModel.model_validate(model) if model else None
    return simulate.mean_day(household, method, task, simulate.dates_of(task, n_dates), model).tolist()


def _simulated(experiment, name, method, dataset, tasks, households, pool, models=None):
    """The profiles of these tasks: read from their file; the ones that are missing, or that were made from other plans
    than these, are simulated and added to it."""
    path = PROFILES / experiment.setting / name / f"{dataset}.json"
    key = hashlib.sha256(json.dumps(models, sort_keys=True).encode()).hexdigest()[:16] if models else ""
    saved = json.loads(path.read_text()) if path.exists() else {}
    known = saved["tasks"] if saved.get("key") == key else {}
    todo = [t for t in tasks if t["task_id"] not in known]
    if todo:
        jobs = [(households[t["home"]], method, t, experiment.dates_per_task, (models or {}).get(t["home"])) for t in todo]
        known |= dict(zip([t["task_id"] for t in todo], pool.map(_profile, jobs)))
        save(path, json.dumps({"key": key, "tasks": known}))
    return {t["task_id"]: known[t["task_id"]] for t in tasks}


def write_profiles(method, dataset, profiles):
    """Save profiles ({task: 24 hourly kWh}) of a method with its own simulator, beside the tasks saved before."""
    path = PROFILES / "default" / method / f"{dataset}.json"
    known = json.loads(path.read_text())["tasks"] if path.exists() else {}
    known |= {task: np.asarray(kwh, float).tolist() for task, kwh in profiles.items()}
    save(path, json.dumps({"key": "", "tasks": known}))


def _of_plans(experiment, run, dataset, tasks, households, pool):
    """({task: profile} of the homes with a usable plan, {home: status}) of one plan run."""
    records = {}
    for home in dict.fromkeys(t["home"] for t in tasks):
        path = runs.plan_file(run, dataset, home)
        records[home] = json.loads(path.read_text()) if path.exists() else {"status": "not run"}
    models = {home: r["model"] for home, r in records.items() if r["status"] in runs.USABLE}
    mine = [t for t in tasks if t["home"] in models]
    return (_simulated(experiment, run, "ours", dataset, mine, households, pool, models),
            {home: r["status"] for home, r in records.items()})


def _profiles(experiment, dataset, items, households, pool):
    """({task: profile}, {home: status}) of an experiment, or None while a plan run or a baseline is not complete."""
    tasks = [t for _, _, pair in items for t in pair]
    if experiment.method in OWN_SIMULATOR:
        path = PROFILES / "default" / experiment.method / f"{dataset}.json"
        saved = json.loads(path.read_text())["tasks"] if path.exists() else {}
        return (saved, {}) if all(t["task_id"] in saved for t in tasks) else None
    if experiment.method == "crest" and not crest.WORKBOOK.exists():
        return None
    if experiment.method:
        return _simulated(experiment, experiment.method, experiment.method, dataset, tasks, households, pool), {}
    if experiment.no_survey:
        households = {home: runs.seen_by_planner(h, no_facts=True) for home, h in households.items()}
    members = []
    for run in experiment.plans:
        if not all(runs.plan_file(run, dataset, home).exists() for home in households):
            return None
        members.append(_of_plans(experiment, run, dataset, tasks, households, pool))
    without_plan = [t for t in tasks if not any(t["task_id"] in p for p, _ in members)]
    out = _simulated(experiment, "survey", "survey", dataset, without_plan, households, pool) if without_plan else {}
    for t in tasks:
        found = [p[t["task_id"]] for p, _ in members if t["task_id"] in p]
        if found:
            out[t["task_id"]] = np.mean(found, axis=0).tolist()
    order = (*runs.USABLE, "rejected", "failed")
    return out, {home: min((s[home] for _, s in members), key=order.index) for home in households}


# ---------------------------------------------------------------- scores
def scored(name):
    """True when an experiment has saved scores for every prepared dataset."""
    path = SCORES / f"{name}.json"
    return path.exists() and set(H.prepared()) <= set(json.loads(path.read_text())["homes"])


def evaluate(experiment, workers=WORKERS):
    """Simulate and score one experiment on every prepared dataset, and save its scores. Returns None when a run is not complete."""
    parts.configure(experiment.without, experiment.days_per_date)
    scores = {}
    with ProcessPoolExecutor(workers, initializer=parts.configure, initargs=(experiment.without, experiment.days_per_date)) as pool:
        for dataset in H.prepared():
            items, households = H.chosen(dataset, experiment.homes), H.households(dataset)
            households = {home: households[home] for home, _, _ in items}
            found = _profiles(experiment, dataset, items, households, pool)
            if found is None:
                return None
            simulated, status = found
            scores[dataset] = {}
            for home, season, pair in items:
                each = {t["day_type"]: metrics.score(simulated[t["task_id"]], t["measured"]) for t in pair}
                scores[dataset][home] = {"season": season, **({"status": status[home]} if status else {}),
                                         **{k: float(np.mean([s[k] for s in each.values()])) for k in metrics.KEYS},
                                         "accuracy_weekday": each["weekday"]["accuracy"], "accuracy_weekend": each["weekend"]["accuracy"]}
    save(SCORES / f"{experiment.name}.json", json.dumps({"experiment": experiment.name, "label": experiment.label,
         "plans": experiment.plans, "setting": experiment.setting, "homes": scores}, indent=1))
    return scores
