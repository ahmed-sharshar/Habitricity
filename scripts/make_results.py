"""Write the tables (CSV and Markdown) and figures (PDF) of the results from the saved scores.

    python scripts/make_results.py                 # into outputs/results/
    python scripts/make_results.py --out folder    # somewhere else

Run scripts/evaluate.py first. Baselines and tests that have no scores yet are left out, and so are datasets that are not
prepared. The figures are drawn only when all twelve datasets are there.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.paths import OUTPUTS  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=OUTPUTS / "results")
    a = ap.parse_args()
    from pvs.evaluation import homes as H
    from pvs.results import METHODS, available, figures, tables
    if not any(available(m) for m in METHODS):
        sys.exit("no scores yet: run scripts/evaluate.py")
    tables.make(a.out)
    missing = [m for m in ("claude", "qwen", "qwen_one_plan", "crest") if not available(m)]
    if missing or len(H.prepared()) < len(H.DATASETS):
        print("no figures: they need all twelve datasets and the scores of claude, qwen, qwen_one_plan and crest")
    else:
        figures.make(a.out)
    print(f"written to {a.out}")


if __name__ == "__main__":
    main()
