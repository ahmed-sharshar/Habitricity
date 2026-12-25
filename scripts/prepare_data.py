"""Turn the raw datasets into households, hourly loads, the development/test split, weather and evaluation tasks.

    python scripts/prepare_data.py                 # every dataset that is in data/raw
    python scripts/prepare_data.py ceew cer

For each dataset, data/processed/<dataset>/ then holds households.jsonl (survey facts), hourly.parquet (measured kWh),
split.json, tasks.jsonl (measured mean day and simulated dates of every task) and summaries. The weather comes from
the Open-Meteo archive (no key needed) once per place, into data/processed/weather/.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pvs.data import weather  # noqa: E402
from pvs.data.schema import read_households  # noqa: E402
from pvs.evaluation import split, tasks  # noqa: E402
from pvs.evaluation.homes import DATASETS  # noqa: E402
from pvs.paths import PROCESSED, RAW  # noqa: E402

LOADER = {"minigrid_ke": "minigrid", "minigrid_ng": "minigrid"}         # one loader writes both


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("datasets", nargs="*", metavar="dataset", help=f"any of: {', '.join(DATASETS)}")
    ap.add_argument("--keep-loaded", action="store_true", help="do not load the raw files of a dataset again")
    a = ap.parse_args()
    if set(a.datasets) - set(DATASETS):
        ap.error(f"unknown dataset: {', '.join(sorted(set(a.datasets) - set(DATASETS)))}")
    chosen = a.datasets or [d for d in DATASETS if (RAW / LOADER.get(d, d)).exists()]
    if not chosen:
        sys.exit(f"no dataset in {RAW}: run scripts/download_data.py first (docs/DATA.md)")
    loaded = set()
    for dataset in chosen:
        loader, ready = LOADER.get(dataset, dataset), (PROCESSED / dataset / "hourly.parquet").exists()
        if loader not in loaded and not (a.keep_loaded and ready):
            print(f"== {dataset}: loading data/raw/{loader}", flush=True)
            subprocess.run([sys.executable, "-m", f"pvs.data.{loader}"], cwd=ROOT, check=True)
        loaded.add(loader)
        print(json.dumps(split.build(dataset)), flush=True)
        places = {weather.name_for(h.latitude, h.longitude) for h in read_households(PROCESSED / dataset / "households.jsonl")}
        for place in sorted(places):
            if not (weather.OUT / f"{place}.parquet").exists():
                print(f"weather of {place}: {weather.fetch(place)['hours']} hours", flush=True)
        summary = tasks.build(dataset)
        print(f"{dataset}: {summary['tasks']} tasks of {summary['homes']} homes", flush=True)


if __name__ == "__main__":
    main()
