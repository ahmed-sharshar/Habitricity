"""Write the behaviour models of one plan run (configs/plans.json) with the LLM planner.

    python scripts/plan.py qwen_main                        # every test home, on your own Qwen server
    python scripts/plan.py claude_main --budget 300         # Claude through DeepInfra, stops before 300 USD are spent
    python scripts/plan.py qwen_main --datasets ceew --limit 2
    python scripts/plan.py qwen_main --mock --limit 1       # dry run without any LLM
    python scripts/plan.py --list

Homes that already have a plan are skipped, so an interrupted run is finished by starting it again. The plans are in
outputs/plans/<run>/<dataset>/<home>.json (mock runs: outputs/plans/mock_<run>).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.agents import runs  # noqa: E402
from pvs.evaluation import homes as H  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", help="name of a plan run in configs/plans.json")
    ap.add_argument("--datasets", nargs="+", choices=H.DATASETS, metavar="DATASET", help="default: every prepared dataset")
    ap.add_argument("--limit", type=int, help="only the first homes of each dataset")
    ap.add_argument("--workers", type=int, default=24, help="homes planned at the same time (default 24)")
    ap.add_argument("--budget", type=float, default=0.0, help="most USD that paid calls may cost (default 0: none)")
    ap.add_argument("--mock", action="store_true", help="answer with the survey rules instead of an LLM")
    ap.add_argument("--list", action="store_true", help="list the plan runs")
    a = ap.parse_args()
    if a.list or not a.run:
        for name, spec in runs.definitions().items():
            print(f"{name:28s} {spec['about']}")
        return 0
    if a.run not in runs.definitions():
        ap.error(f"unknown run {a.run!r}; see --list")
    counts = runs.make(a.run, H.prepared(a.datasets), a.limit, a.workers, a.budget, a.mock)
    return 1 if counts.get("not run") else 0


if __name__ == "__main__":
    sys.exit(main())
