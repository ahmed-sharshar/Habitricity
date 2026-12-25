"""Load profiles of two published simulators for the test homes: RAMP and LoadProfileGenerator (LPG). CPU only.

    python scripts/run_ramp_lpg.py ramp [--workers 32] [--datasets ceew cer]
    python scripts/run_ramp_lpg.py lpg

Both simulate the same dates as every other method, 8 times per date. LPG runs are kept one by one in outputs/lpg/runs,
so an interrupted run continues where it stopped.
"""
import argparse
import os
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.baselines import lpg, ramp  # noqa: E402
from pvs.engine import parts  # noqa: E402
from pvs.evaluation import experiments as E, homes as H, simulate  # noqa: E402
from pvs.paths import OUTPUTS  # noqa: E402

RUNS, WORK = OUTPUTS / "lpg" / "runs", OUTPUTS / "lpg" / "work"
warnings.filterwarnings("ignore", module=r"ramp(\..*)?")          # pandas deprecation notes from inside RAMP


def load(dataset, limit=None):
    households = H.households(dataset)
    return [t for _, _, pair in H.test_homes(dataset)[:limit] for t in pair], households


def ramp_task(job):
    task, household = job
    return task["task_id"], ramp.predict(household, task, simulate.dates_of(task))


def run_ramp(datasets, workers, limit):
    with ProcessPoolExecutor(workers) as pool:
        for dataset in datasets:
            start, (tasks, households) = time.time(), load(dataset, limit)
            E.write_profiles("ramp", dataset, dict(pool.map(ramp_task, [(t, households[t["home"]]) for t in tasks])))
            print(f"ramp {dataset}: {len(tasks)} tasks, {time.time() - start:.0f} s", flush=True)


def run_file(home, day, k):
    return RUNS / home.partition(":")[0] / f"{home.replace(':', '_')}__{day.isoformat()}__{k}.npy"


def lpg_run(job):
    household, day, k = job
    path = run_file(household.id, day, k)
    try:
        minutes = lpg.run_day(household, day, lpg.seed_of(household.id, day, k), WORK / str(os.getpid()))
    except Exception as e:                       # LPG is an external program: report the failed run and go on
        return f"{household.id} {day} {k}: {type(e).__name__}: {e}"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, minutes.reshape(24, 60).sum(axis=1))
    return None


def run_lpg(datasets, workers, limit):
    loaded, jobs = {d: load(d, limit) for d in datasets}, {}
    for tasks, households in loaded.values():
        for t in tasks:
            for day in simulate.dates_of(t):
                for k in range(parts.DAYS_PER_DATE):
                    path = run_file(t["home"], day, k)
                    if not path.exists():
                        jobs[path] = (households[t["home"]], day, k)
    print(f"lpg: {len(jobs)} runs to do", flush=True)
    if jobs:
        WORK.mkdir(parents=True, exist_ok=True)
        lpg.install(WORK)
    failed = []
    with ProcessPoolExecutor(workers) as pool:
        for n, future in enumerate(as_completed([pool.submit(lpg_run, j) for j in jobs.values()]), start=1):
            failed += [future.result()] if future.result() else []
            if n % 500 == 0 or n == len(jobs):
                print(f"  {n}/{len(jobs)} runs, {len(failed)} failed", flush=True)
    for message in failed[:10]:
        print("FAILED", message)
    if failed:
        print("start the script again to repeat the failed runs")
    for dataset, (tasks, _) in loaded.items():
        done = {}
        for t in tasks:
            files = [run_file(t["home"], day, k) for day in simulate.dates_of(t) for k in range(parts.DAYS_PER_DATE)]
            if all(f.exists() for f in files):
                done[t["task_id"]] = np.mean([np.load(f) for f in files], axis=0)
        E.write_profiles("lpg", dataset, done)
        print(f"lpg {dataset}: {len(done)} of {len(tasks)} tasks", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("simulator", choices=("ramp", "lpg"))
    ap.add_argument("--datasets", nargs="+", choices=H.DATASETS, metavar="DATASET", help="default: every prepared dataset")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--limit", type=int, help="only the first homes of each dataset (a dry run)")
    a = ap.parse_args()
    a.datasets = H.prepared(a.datasets)
    (run_ramp if a.simulator == "ramp" else run_lpg)(a.datasets, a.workers, a.limit)
