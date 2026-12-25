"""The statistics of the paper. The home is the unit: its score is the mean over its weekday and its weekend task."""
import numpy as np
from scipy import stats


def bootstrap(values, groups=None, n=5000):
    """(mean, low, high): the mean and its 95% interval from n samples of homes. With groups (the dataset of each home),
    homes are drawn within each dataset, so every sample keeps the size of every dataset."""
    rng = np.random.default_rng(0)
    values = np.asarray(values, float)
    parts = [values] if groups is None else [values[np.asarray(groups) == g] for g in np.unique(groups)]
    means = np.concatenate([rng.choice(p, (n, len(p))) for p in parts], axis=1).mean(axis=1)
    return float(values.mean()), float(np.quantile(means, .025)), float(np.quantile(means, .975))


def holm(p_values):
    """Holm's step-down adjustment."""
    p_values, adjusted, running = np.asarray(p_values, float), np.empty(len(p_values)), 0.0
    for rank, i in enumerate(np.argsort(p_values)):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def random_effects(means, errors):
    """DerSimonian-Laird mean of the dataset means, with its 95% interval and p value."""
    means, weights = np.asarray(means, float), 1 / np.asarray(errors, float) ** 2
    common = (weights * means).sum() / weights.sum()
    q = (weights * (means - common) ** 2).sum()
    between = max(0.0, (q - (len(means) - 1)) / (weights.sum() - (weights ** 2).sum() / weights.sum()))
    weights = 1 / (1 / weights + between)
    mean, error = (weights * means).sum() / weights.sum(), np.sqrt(1 / weights.sum())
    return {"mean": float(mean), "low": float(mean - 1.96 * error), "high": float(mean + 1.96 * error),
            "p": float(2 * stats.norm.sf(abs(mean / error)))}


def compare(a, b):
    """a - b, paired by home. a, b: {dataset: {home: score}}. Returns {"datasets": {dataset: ...}, "all": ...,
    "random_effects": ...}, with a paired t-test per dataset, Holm-adjusted over the datasets."""
    difference = {d: np.array([a[d][home] - b[d][home] for home in b[d]]) for d in b}
    rows = {}
    for dataset, x in difference.items():
        mean, low, high = bootstrap(x)
        varies = len(x) > 1 and x.std() > 0
        rows[dataset] = {"mean": mean, "low": low, "high": high, "homes": len(x), "better": int((x > 0).sum()),
                         "error": float(x.std(ddof=1) / np.sqrt(len(x))) if varies else 0.0,
                         "p": float(stats.ttest_1samp(x, 0).pvalue) if varies else 1.0,
                         "identical": bool(np.abs(x).max() < 1e-9)}
    for dataset, p in zip(rows, holm([r["p"] for r in rows.values()])):
        rows[dataset]["p_holm"] = float(p)
    groups = np.concatenate([[d] * len(x) for d, x in difference.items()])
    mean, low, high = bootstrap(np.concatenate(list(difference.values())), groups)
    usable = [r for r in rows.values() if r["error"] > 0]
    return {"datasets": rows, "all": {"mean": mean, "low": low, "high": high, "homes": len(groups)},
            "random_effects": random_effects([r["mean"] for r in usable], [r["error"] for r in usable]) if len(usable) > 1 else None}
