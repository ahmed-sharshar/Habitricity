"""Scores of a simulated 24-hour profile p against the measured one m (both kWh per hour, local clock).

accuracy      1 - sum|p - m| / sum m, not below 0. 1 is a perfect profile; 0 is an error as large as the home's whole
              consumption. Consumption differs a hundredfold between a mini-grid home and a home in Lahore, so errors in
              kWh cannot be compared across datasets. The main score.
energy_ratio  simulated / measured daily energy.
level_error   |log2(energy_ratio)|: 0 is the right daily energy, 1 is a factor of two off either way.
r             Pearson correlation of the 24 hourly values: timing alone, whatever the energy level.
shape         the accuracy after the simulated profile is scaled to the measured daily energy.
"""
import numpy as np

KEYS = ("accuracy", "energy_ratio", "level_error", "r", "shape")


def accuracy(simulated, measured):
    p, m = np.asarray(simulated, float), np.asarray(measured, float)
    return max(0.0, 1 - float(np.abs(p - m).sum() / m.sum()))


def score(simulated, measured):
    p, m = np.asarray(simulated, float), np.asarray(measured, float)
    assert m.sum() > 0, "a task without measured consumption cannot be scored"
    has_energy = p.sum() > 0
    return {"accuracy": accuracy(p, m),
            "energy_ratio": float(p.sum() / m.sum()),
            "level_error": float(abs(np.log2(p.sum() / m.sum()))) if has_energy else float("nan"),
            # a flat simulated profile carries no timing: r = 0
            "r": (float(np.corrcoef(p, m)[0, 1]) if p.std() > 0 else 0.0) if m.std() > 0 else float("nan"),
            "shape": accuracy(p * m.sum() / p.sum(), m) if has_energy else float("nan")}
