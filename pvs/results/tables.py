"""The results tables as CSV (full precision) and Markdown (as printed in the paper)."""
import csv
import json

import numpy as np

from pvs.agents import runs
from pvs.evaluation.homes import COUNTRY, NAME
from pvs.evaluation.statistics import compare
from pvs.paths import CONFIGS
from pvs.results import DATASETS, METHODS, available, other_homes, record, scores, values

BOOK = json.loads((CONFIGS / "experiments.json").read_text())
HEADS = [f"{NAME[d]} ({COUNTRY[d]})" if not NAME[d].startswith("Mini") else NAME[d] for d in DATASETS]


def save(folder, name, title, header, rows, text):
    """rows: values for the CSV; text: the same rows as printed."""
    with open(folder / f"{name}.csv", "w", newline="") as handle:
        csv.writer(handle).writerows([header, *rows])
    lines = [f"# {title}", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    (folder / f"{name}.md").write_text("\n".join(lines + ["| " + " | ".join(r) + " |" for r in text]) + "\n")


def signed(value, digits=3):
    text = f"{value:+.{digits}f}"
    return text[1:] if float(text) == 0 else text


def interval(x):
    return f"{signed(x['mean'])} [{signed(x['low'])}, {signed(x['high'])}]"


def main_results(folder):
    """Accuracy of every method on every dataset, and the scores over all homes."""
    def row(get):
        accuracy = get("accuracy")
        return [float(np.mean(list(accuracy[d].values()))) for d in DATASETS] + [
            float(values(accuracy).mean()), float(np.nanmean(values(get("level_error")))),
            float(100 * np.mean(np.abs(values(get("energy_ratio")) - 1) <= 0.3)),
            float(np.nanmean(values(get("r")))), float(np.nanmean(values(get("shape"))))]

    rows = [[record(m)["label"], *row(lambda k, m=m: scores(m, k))] for m in METHODS if available(m)]
    for statistic in ("mean", "median"):
        found = other_homes(statistic)
        rows.append([f"Reference: {statistic} of the other homes",
                     *row(lambda k: {d: {home: s[k] for home, s in homes.items()} for d, homes in found.items()})])
    header = ["Method", *HEADS, "Accuracy", "Level error", "Within 30%", "r", "Shape"]
    form = ["{}"] + ["{:.2f}"] * len(DATASETS) + ["{:.3f}", "{:.2f}", "{:.0f}", "{:.2f}", "{:.2f}"]
    save(folder, "main_results", f"Accuracy by dataset, and all scores over the {sum(map(len, found.values()))} test homes", header, rows,
         [[f.format(v) for f, v in zip(form, r)] for r in rows])


def leads(folder):
    """Our method minus each baseline, paired by home."""
    rows, text = [], []
    for ours in ("claude", "qwen", "qwen_one_plan"):
        for baseline in ("crest", "ramp", "survey", "fixed", "buildocc", "lpg", "wattcouncil"):
            if not (available(ours) and available(baseline)):
                continue
            c = compare(scores(ours), scores(baseline))
            better = sum(r["mean"] > 0 for r in c["datasets"].values())
            significant = sum(r["mean"] > 0 and r["p_holm"] < .05 for r in c["datasets"].values())
            pooled = c["random_effects"] or dict.fromkeys(("mean", "low", "high", "p"), float("nan"))      # one dataset
            names = [record(ours)["label"], record(baseline)["label"]]
            rows.append([*names, c["all"]["mean"], c["all"]["low"], c["all"]["high"], pooled["mean"], pooled["low"], pooled["high"],
                         pooled["p"], better, significant])
            text.append([*names, interval(c["all"]), interval(pooled), f"{pooled['p']:.2g}", f"{better}/{len(DATASETS)}", str(significant)])
    header = ["Method", "Baseline", "Lead over all homes", "low", "high", "Random effects", "low", "high", "p", "Datasets ahead", "significant (Holm)"]
    with open(folder / "leads.csv", "w", newline="") as handle:
        csv.writer(handle).writerows([header, *rows])
    head = ["Method", "Baseline", "All homes [95% interval]", "Random effects [95% interval]", "p", "Datasets ahead", "of these significant (Holm)"]
    lines = ["# Lead in accuracy over every baseline", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    (folder / "leads.md").write_text("\n".join(lines + ["| " + " | ".join(r) + " |" for r in text]) + "\n")


def inputs(folder):
    """What the planner needs: each test minus the Qwen planner with one plan."""
    if not available("qwen_one_plan"):
        return
    rows, text, base = [], [], scores("qwen_one_plan")
    for group in BOOK["inputs"].values():
        for name, spec in group.items():
            if not available(name):
                continue
            c = compare(scores(name), base)
            total = float(values(scores(name)).mean())
            each = [c["datasets"][d] for d in DATASETS]
            rows.append([spec["label"], *[r["mean"] for r in each], c["all"]["mean"], c["all"]["low"], c["all"]["high"], total])
            text.append([spec["label"], *["=" if r["identical"] else signed(r["mean"], 2) + ("*" if r["p_holm"] < .05 else "") for r in each],
                         *[signed(c["all"][k]) for k in ("mean", "low", "high")], f"{total:.3f}"])
    save(folder, "inputs", "Change in accuracy against one Qwen plan with card and survey facts (* p < 0.05 after Holm; = same plans)",
         ["Change", *HEADS, "All homes", "low", "high", "Accuracy"], rows, text)


def pass_rate(run):
    """Share of the homes, in %, whose plan passed every check of the verifier."""
    found = [json.loads(f.read_text())["status"] for f in (runs.PLANS / run).glob("*/*.json")]
    return 100 * found.count("accepted") / len(found) if found else float("nan")


def parts(folder):
    """Verifier, sampler and engine: each test minus the same planner with one plan."""
    rows, text = [], []
    base = {"claude": "claude", "qwen": "qwen_one_plan"}
    for group in BOOK["parts"].values():
        for name, spec in group.items():
            row, line = [spec["label"]], [spec["label"]]
            for planner, reference in base.items():
                if not (available(f"{planner}_{name}") and available(reference)):
                    row, line = row + [""] * 3, line + ["not run"]
                    continue
                c = compare(scores(f"{planner}_{name}"), scores(reference))["all"]
                row, line = row + [c["mean"], c["low"], c["high"]], line + [interval(c)]
            rows.append(row)
            text.append(line)
    header = ["Test", "Claude: change", "low", "high", "Qwen: change", "low", "high"]
    with open(folder / "parts.csv", "w", newline="") as handle:
        csv.writer(handle).writerows([header, *rows])
    lines = ["# Change in accuracy without a part of the method, or with another evaluation setting", "",
             "| Test | Claude [95% interval] | Qwen [95% interval] |", "|---|---|---|"] + ["| " + " | ".join(r) + " |" for r in text]
    lines += ["", "| Plans that pass every check, in % | Claude | Qwen |", "|---|---|---|"]
    for label, suffix in (("First reply", "no_repair"), ("After repair", "main")):
        lines.append(f"| {label} | {pass_rate(f'claude_{suffix}'):.1f} | {pass_rate(f'qwen_{suffix}'):.1f} |")
    (folder / "parts.md").write_text("\n".join(lines) + "\n")


def development(folder):
    """The second plan on the development homes, which had no part in the choice to add it."""
    if not all(available(n) for n in BOOK["development"]):
        return
    rows, text = [], []
    for a, b in (("dev_two_plans", "dev_one_plan"), ("dev_no_facts", "dev_one_plan"), ("dev_one_plan", "dev_crest"), ("dev_two_plans", "dev_crest")):
        c = compare(scores(a), scores(b))["all"]
        names = [record(a)["label"], record(b)["label"]]
        rows.append([*names, c["mean"], c["low"], c["high"], c["homes"]])
        text.append([*names, *[signed(c[k]) for k in ("mean", "low", "high")], str(c["homes"])])
    save(folder, "development", "Differences in accuracy on the development homes", ["Method", "Against", "Difference", "low", "high", "Homes"], rows, text)


def make(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for table in (main_results, leads, inputs, parts, development):
        table(folder)
        print(f"table {table.__name__}", flush=True)
