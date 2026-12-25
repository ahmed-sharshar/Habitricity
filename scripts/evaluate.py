"""Simulate and score experiments (configs/experiments.json). CPU only, no LLM.

    python scripts/evaluate.py                       # every experiment whose plans or profiles are complete
    python scripts/evaluate.py claude qwen crest     # only these
    python scripts/evaluate.py --list

Writes outputs/scores/<experiment>.json. Experiments with saved scores are scored again only with --again (simulated
profiles are kept in outputs/profiles and made again only when the plans changed).
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.evaluation import experiments as E, homes as H  # noqa: E402


def main():
    found = E.load()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiments", nargs="*")
    ap.add_argument("--workers", type=int, default=E.WORKERS)
    ap.add_argument("--again", action="store_true", help="score experiments again that have saved scores")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for e in found.values():
            print(f"{e.name:32s} {e.label:40s} {' + '.join(e.plans) or e.method}" + (f"  [{e.setting}]" if e.setting != "default" else ""))
        return 0
    unknown = set(a.experiments) - set(found)
    if unknown:
        ap.error(f"unknown: {', '.join(sorted(unknown))}; see --list")
    print(f"datasets: {', '.join(H.prepared())}", flush=True)
    waiting = []
    for name in a.experiments or found:
        if not a.again and not a.experiments and E.scored(name):
            continue
        start = time.time()
        scores = E.evaluate(found[name], workers=a.workers)
        if scores is None:
            waiting.append(name)
            continue
        homes = [h["accuracy"] for d in scores.values() for h in d.values()]
        print(f"{name:32s} accuracy {np.mean(homes):.3f} over {len(homes)} homes  ({time.time() - start:.0f} s)", flush=True)
    if waiting:
        print("not scored, because their plans or profiles are not complete (crest: scripts/download_data.py crest): " + ", ".join(waiting))
    return 0


if __name__ == "__main__":
    sys.exit(main())
