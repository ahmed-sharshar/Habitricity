"""WattCouncil on the test homes: one council of paid LLMs (DeepInfra) per home and simulated date.

    python scripts/run_wattcouncil.py run --budget 150 [--datasets ceew] [--limit 2] [--workers 36]
    python scripts/run_wattcouncil.py run --mock --limit 1      # dry run without any LLM
    python scripts/run_wattcouncil.py profiles                  # the load profiles for scripts/evaluate.py

run       Writes outputs/wattcouncil/<dataset>/profiles/<task>__<date>.json. Profiles that exist are skipped, so a run
          that stopped continues where it was. The budget is a hard limit in USD over all runs together. A profile that
          the council rejected three times is a result and is not made again.
profiles  The mean of a task's dates. A rejected date uses the council's last reply that passes the output contract; a
          date without one is simulated with the survey rules, as for our own planner.
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.agents.llm import LLM, BillingError, BudgetExceeded, MockLLM, ServedModelMismatch  # noqa: E402
from pvs.baselines import wattcouncil as W  # noqa: E402
from pvs.evaluation import experiments as E, homes as H, simulate, tasks as T  # noqa: E402
from pvs.paths import OUTPUTS, save  # noqa: E402

STOP = (BudgetExceeded, BillingError, ServedModelMismatch)


class Recorder(W.Council):
    """The council, unchanged; it also keeps the replies that hold a profile, to find the last valid one."""

    def profile(self, variables, family, seed):
        self.replies = []
        return super().profile(variables, family, seed)

    def _call(self, role, system, user, seed=None):
        text = super()._call(role, system, user, seed)
        if role in ("generator", "editor"):
            self.replies.append(text)
        return text


def mock_council():
    """Offline stand-in for every role: 0.1 kWh per member and hour, always accepted."""
    def respond(messages):
        system, user = messages[0]["content"], messages[1]["content"]
        if "energy consumption modeling" in system:
            family = json.loads(user.split("**Family Information:**")[1].split("```json")[1].split("```")[0])
            hours = lambda kwh: [{"hour": h, "action": "Sleeping", "consumption_kwh": kwh} for h in range(24)]  # noqa: E731
            return json.dumps({"household_id": family["household_id"], "country": family["country"],
                               "season": user.split(" during **")[1].split("**")[0],
                               "day_type": user.split(" on a **")[1].split("**")[0],
                               "members": [{"member_id": m["member_id"], "hourly_activities": hours(0.1)} for m in family["members"]],
                               "hvac": {"heating": hours(0.0), "cooling": hours(0.0)}})
        if "CEO" in system:
            return json.dumps({"decision": "ACCEPT", "reason": "mock"})
        return json.dumps({"issues_found": False, "violations_found": False, "severity": "LOW"})
    return MockLLM(respond)


def load(dataset, limit=None):
    return [t for _, _, pair in H.test_homes(dataset)[:limit] for t in pair], H.households(dataset)


def file_of(folder, dataset, task, day):
    return folder / dataset / "profiles" / f"{task['task_id'].replace(':', '_').replace('|', '__')}__{day.isoformat()}.json"


def last_valid(replies, contract):
    """The household kWh of the last reply that passes the output contract, or None."""
    for text in reversed(replies):
        try:
            data = json.loads(W.extract_json(text))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and not contract.validate(data):
            return W.household_kwh(data).tolist()
    return None


def run(a, folder):
    per_dataset, households = [], {}
    for dataset in a.datasets:
        tasks, households[dataset] = load(dataset, a.limit)
        (folder / dataset / "profiles").mkdir(parents=True, exist_ok=True)
        per_dataset.append([(dataset, t, day) for t in tasks for day in simulate.dates_of(t)])
    jobs = [j for group in zip_longest(*per_dataset) for j in group if j and not file_of(folder, *j).exists()]
    ledger = folder / "spent.json"                                   # what earlier runs spent, against the same budget
    before = json.loads(ledger.read_text())["usd"] if ledger.exists() else 0.0
    llm = mock_council() if a.mock else LLM(provider="deepinfra", budget_usd=max(0.0, a.budget - before))
    print(f"{len(jobs)} profiles to make; spent before {before:.2f} of {a.budget:.2f} USD", flush=True)
    lock, stop, count = threading.Lock(), threading.Event(), {"accepted": 0, "rejected": 0, "failed": 0}

    def one(job):
        if stop.is_set():
            return
        dataset, task, day = job
        household = H.with_roster(households[dataset][task["home"]])
        family = W.family(household)
        variables = W.variables(household, task, day, family)
        seasons = list(dict.fromkeys(T.SEASONS[T.SEASON_TABLE[dataset]].values()))
        council, start = Recorder(llm, seasons, folder / dataset / "knowledge_base.txt"), time.time()
        try:
            data, trace = council.profile(variables, family, W.seed(task["task_id"], day.isoformat()))
        except STOP as e:
            stop.set()
            print(f"stopped: {type(e).__name__}: {e}", flush=True)
            return
        except Exception as e:                   # a call without an answer: no file, so the next run makes it again
            outcome = "failed"
            print(f"{task['task_id']} {day}: {type(e).__name__}: {str(e)[:200]}", flush=True)
        else:
            outcome = "accepted" if data is not None else "rejected"
            kwh = W.household_kwh(data).tolist() if data is not None else last_valid(council.replies, W.Contract(variables, family))
            save(file_of(folder, *job), json.dumps(
                {"task_id": task["task_id"], "date": day.isoformat(), "accepted": data is not None, "kwh": kwh, "data": data,
                 "trace": trace, "cost_usd": round(sum(c.get("cost_usd", 0) for c in trace), 5), "seconds": round(time.time() - start, 1)}))
        with lock:
            count[outcome] += 1
            save(ledger, json.dumps({"usd": before + llm.spent_usd}))
            print(f"[{sum(count.values())}/{len(jobs)}] {task['task_id']} {day}: {outcome}, {before + llm.spent_usd:.2f} USD", flush=True)

    with ThreadPoolExecutor(a.workers) as pool:
        list(pool.map(one, jobs))
    print(count, flush=True)
    return 1 if stop.is_set() or count["failed"] else 0


def profiles(a, folder):
    missing_anywhere = 0
    for dataset in a.datasets:
        tasks, households = load(dataset)
        done, missing, rules = {}, 0, 0
        for t in tasks:
            days = simulate.dates_of(t)
            files = [file_of(folder, dataset, t, day) for day in days]
            if not all(f.exists() for f in files):
                missing += 1
                continue
            kwh = [json.loads(f.read_text())["kwh"] for f in files]
            rules += sum(k is None for k in kwh)
            done[t["task_id"]] = np.mean([simulate.mean_day(households[t["home"]], "survey", t, [day]) if k is None else k
                                          for k, day in zip(kwh, days)], axis=0)
        E.write_profiles("wattcouncil", dataset, done)
        missing_anywhere += missing
        print(f"{dataset}: {len(done)} of {len(tasks)} tasks, {rules} dates with the survey rules", flush=True)
    return 1 if missing_anywhere else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("run", "profiles"))
    ap.add_argument("--datasets", nargs="+", choices=H.DATASETS, metavar="DATASET", help="default: every prepared dataset")
    ap.add_argument("--budget", type=float, default=0.0, help="hard limit in USD for the whole baseline")
    ap.add_argument("--workers", type=int, default=36)
    ap.add_argument("--limit", type=int, help="only the first homes of each dataset")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    a.datasets = H.prepared(a.datasets)
    if a.mock and a.step == "profiles":
        ap.error("the answers of a mock run are not results")
    sys.exit((run if a.step == "run" else profiles)(a, OUTPUTS / ("mock_wattcouncil" if a.mock else "wattcouncil")))
