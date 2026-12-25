"""BuildOcc on the test homes. Three steps, because BuildOcc needs its own Python environment (requirements-buildocc.txt):

    python scripts/run_buildocc.py export                       # 1. one input file per home
    <buildocc env>/bin/python scripts/buildocc_agents.py        # 2. the agents, on your Qwen server
    python scripts/run_buildocc.py profiles                     # 3. their actions through our device and physics engine

See pvs/baselines/buildocc.py for what each side computes.
"""
import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.baselines import buildocc as B  # noqa: E402
from pvs.evaluation import experiments as E, homes as H, simulate  # noqa: E402


def predict(job):
    dataset, task, household = job
    log, days = B.load_log(dataset, task["home"]), simulate.dates_of(task)
    if log is None or any(d.isoformat() not in log["dates"] for d in days):
        return task["task_id"], None
    return task["task_id"], B.predict(household, task, days, log)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("export", "profiles"))
    ap.add_argument("--datasets", nargs="+", choices=H.DATASETS, metavar="DATASET", help="default: every prepared dataset")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--limit", type=int, help="only the first homes of each dataset")
    a = ap.parse_args()
    a.datasets = H.prepared(a.datasets)
    missing = 0
    with ProcessPoolExecutor(a.workers) as pool:
        for dataset in a.datasets:
            households = H.households(dataset)
            tasks = [t for _, _, pair in H.test_homes(dataset)[: a.limit] for t in pair]
            if a.step == "export":
                print(f"{dataset}: {B.export(dataset, tasks, households, simulate.dates_of)} homes, {len(tasks)} tasks", flush=True)
                continue
            done = {i: p for i, p in pool.map(predict, [(dataset, t, households[t["home"]]) for t in tasks]) if p is not None}
            E.write_profiles("buildocc", dataset, done)
            missing += len(tasks) - len(done)
            print(f"{dataset}: {len(done)} of {len(tasks)} tasks", flush=True)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
