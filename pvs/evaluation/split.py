"""Development / test split of each dataset's homes, fixed before any result is seen.

Homes are ranked by sha256("pvs-split-2026-11-27:<dataset>:<source id>"); the first N_DEV are development homes and
every other home is a test home. The ranking depends only on ids, never on data values. Where homes share a metering
unit (UNIT: DELM, whose recorders meter several homes and the same homes again in later study cycles under new profile
ids), units are ranked by sha256("<salt>:<dataset>:unit:<unit>") and the cut falls between units: development homes are
every home of the first units, until there are at least N_DEV of them. The method was built and tuned on development
homes; the main results are on test homes. scripts/prepare_data.py writes the split of a dataset.
"""
import hashlib
import json

from pvs.data.schema import read_households
from pvs.paths import PROCESSED

SALT = "pvs-split-2026-11-27"
N_DEV = {"cer": 300, "ideal": 50, "emarc": 30, "goiener": 500, "reconsl": 150, "ceew": 30, "precon": 14,
         "minigrid_ke": 300, "minigrid_ng": 300, "camsl": 300, "ecd_uy": 300, "delm_za": 300}
UNIT = {"delm_za": lambda h: h.meta["recorder"]}


def rank(dataset, source_ids):
    return sorted(source_ids, key=lambda i: hashlib.sha256(f"{SALT}:{dataset}:{i}".encode()).hexdigest())


def build(dataset):
    households = read_households(PROCESSED / dataset / "households.jsonl")
    homes, n = [h.id for h in households], N_DEV[dataset]
    if dataset in UNIT:
        units = {}
        for h in households:
            units.setdefault(UNIT[dataset](h), []).append(h.id)
        dev = []
        for unit in sorted(units, key=lambda u: hashlib.sha256(f"{SALT}:{dataset}:unit:{u}".encode()).hexdigest()):
            if len(dev) >= n:
                break
            dev += rank(dataset, units[unit])
        chosen = set(dev)
        test = rank(dataset, [h for h in homes if h not in chosen])
        rule = f"homes grouped by metering unit; units by sha256 rank until {n} homes are development, the rest test"
    else:
        ordered = rank(dataset, homes)
        dev, test = ordered[:n], ordered[n:]
        rule = f"first {n} homes by sha256 rank are development, the rest test"
    split = {"salt": SALT, "rule": rule, "dev": dev, "test": test}
    (PROCESSED / dataset / "split.json").write_text(json.dumps(split, indent=1) + "\n")
    return {"dataset": dataset, "dev": len(dev), "test": len(test)}


def load(dataset):
    return json.loads((PROCESSED / dataset / "split.json").read_text())

