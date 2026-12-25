"""The results figures of the paper, as PDF files."""
import math

import numpy as np

from pvs.data import assumed
from pvs.evaluation import homes as H
from pvs.evaluation.homes import COUNTRY, DATASETS, NAME
from pvs.evaluation.metrics import accuracy
from pvs.evaluation.statistics import bootstrap, compare
from pvs.results import available, measured, other_homes, scores, simulated, values
from pvs.results.style import (CLAUDE, COLOR, CREST, DASHED, DOTTED, HAIR, INK, INK_SOFT, OTHER, QWEN, QWEN_LIGHT, RAMP,
                               REFERENCE, SCALE, Canvas, plt)

LABEL = {d: COUNTRY[d] + {"emarc": " (eMARC)", "ceew": " (CEEW)"}.get(d, "") for d in DATASETS}
METHODS = {"claude": "Ours, Claude Opus 5.5", "qwen": "Ours, Qwen3.8-27B", "qwen_one_plan": "Ours, Qwen, one plan",
           "crest": "CREST", "ramp": "RAMP", "survey": "Survey rules", "fixed": "Fixed timetable",
           "buildocc": "BuildOcc", "lpg": "LoadProfileGenerator", "wattcouncil": "WattCouncil"}
OURS = (("claude", "Ours, Claude Opus 5.5", CLAUDE), ("qwen", "Ours, Qwen3.8-27B", QWEN))


def groups_of(by_dataset):
    return np.concatenate([[d] * len(homes) for d, homes in by_dataset.items()])


def signed(value, digits):
    return "0" if value == 0 else f"{value:+.{digits}f}".replace("-", "\N{MINUS SIGN}")


def radar(path):
    """Accuracy by dataset."""
    cv = Canvas(3.33, 2.22)
    x0, y0, radius, top = 1.42, 1.03, .77, .6
    angles = [-np.pi / 2 + 2 * np.pi * i / 12 for i in range(12)]
    at = lambda value, angle: (x0 + value / top * radius * np.cos(angle), y0 + value / top * radius * np.sin(angle))  # noqa: E731
    for value, color in ((.6, "#f6f8fc"), (.4, "#eef1f8"), (.2, "#e6eaf4")):
        cv.axes.add_patch(plt.Polygon([at(value, a) for a in angles], fc=color, ec="white", lw=.9, zorder=1))
        cv.text(x0 + .025, y0 - value / top * radius * .985 + (.055 if value == top else 0), f"{value:.1f}", 5.9, INK_SOFT,
                order=7, bbox=dict(fc="white", ec="none", alpha=.7, pad=.5))
    for a in angles:
        cv.line([x0, at(top, a)[0]], [y0, at(top, a)[1]], "white", .8, 1.5)
    series = (("ramp", "RAMP", RAMP, DOTTED, 1.2), ("crest", "CREST", CREST, (0, (3.2, 1.4)), 1.1),
              ("qwen", "Qwen", QWEN, "-", 1.5), ("claude", "Claude", CLAUDE, "-", 1.7))
    for i, (name, label, color, dashes, width) in enumerate(s for s in series if available(s[0])):
        points = [at(np.mean(list(scores(name)[d].values())), a) for d, a in zip(DATASETS, angles)]
        xs, ys = zip(*points, points[0])
        if name == "claude":
            cv.axes.fill(xs, ys, color=color, alpha=.13, lw=0, zorder=2)
        cv.line(xs, ys, color, width, 4, ls=dashes, solid_joinstyle="round")
        if name in ("claude", "qwen"):
            for x, y in points:
                cv.dot(x, y, color, 3.1, edge_width=.4)
        y = .1 + (len(series) - 1 - i) * .13
        cv.line([2.72, 2.94], [y, y], color, width, ls=dashes)
        cv.text(2.99, y, label, 7)
    x = .1
    for first, last, color, label, step in ((0, 4, "#8b6fe8", "Household survey", 1.22), (5, 6, "#2f9e62", "Residents only", 1.12),
                                            (7, 11, "#b98a2a", "Place only", .9)):
        arc = np.linspace(angles[first] - .2, angles[last] + .2, 60)
        cv.line(x0 + (radius + .09) * np.cos(arc), y0 + (radius + .09) * np.sin(arc), color, 2.2, solid_capstyle="round")
        cv.line([x, x + .15], [2.14, 2.14], color, 2.2, solid_capstyle="round")
        cv.text(x + .2, 2.143, label, 6.9, INK_SOFT)
        x += step
    for d, a in zip(DATASETS, angles):
        x, y = x0 + (radius + .19) * np.cos(a), y0 + (radius + .17) * np.sin(a)
        side = "center" if abs(np.cos(a)) < .2 else "left" if np.cos(a) > 0 else "right"
        cv.text(x, y, COUNTRY[d], ha=side)
        if d in ("emarc", "ceew"):
            cv.text(x, y + .115, NAME[d], 6, INK_SOFT, side)
    cv.save(path)


def bars(path):
    """Accuracy over all homes, with two references that read the other homes' meters."""
    cv, rows = Canvas(3.33, 2.0), [(m, label) for m, label in METHODS.items() if available(m)]
    left, width, top, y0 = 1.13, 1.92, .45, .3
    pitch = 1.4 / len(rows)
    end = y0 + pitch * len(rows)
    X = lambda v: left + v / top * width  # noqa: E731
    for v in (0, .1, .2, .3, .4):
        cv.line([X(v)] * 2, [y0 - .02, end], HAIR if v else "#8a93a6", .6, 1)
        cv.text(X(v), end + .08, f"{v:.1f}", 6.6, INK_SOFT, "center")
    for statistic, side, shift in (("mean", "right", .04), ("median", "left", -.04)):
        v = np.mean([s["accuracy"] for homes in other_homes(statistic).values() for s in homes.values()])
        cv.line([X(v)] * 2, [y0 - .06, end], REFERENCE, .9, 4, ls=(0, (3, 1.6)))
        cv.text(X(v) + shift, y0 - .115, f"{statistic} {v:.2f}", 6.6, REFERENCE, side)
    cv.text(3.31, y0 - .235, "Profile of the other homes (uses their meters)", 6.6, REFERENCE, "right")
    for i, (method, label) in enumerate(rows):
        y, by_dataset, color = y0 + (i + .5) * pitch, scores(method), COLOR.get(method, OTHER)
        mean, low, high = bootstrap(values(by_dataset), groups_of(by_dataset))
        inside = mean > .2
        cv.box(left, y - pitch * .34, X(mean) - left, pitch * .68, color, .035)
        cv.line([X(low), X(high)], [y, y], INK, .9, 5)
        cv.text(left - .07, y, label, 7.4, ha="right", bold=i < 2)
        cv.text(left + .07 if inside else X(high) + .05, y, f"{mean:.3f}", bold=True,
                color="white" if inside and color not in (QWEN_LIGHT, OTHER) else INK)
    cv.text(X(.2), end + .2, "Accuracy (1 is perfect), with 95% confidence interval", 6.8, INK_SOFT, "center")
    cv.save(path)


def home_groups():
    """[(label, {home: True}) or None]: groups of homes for the leads figure, from recorded facts and measured energy."""
    size, recorded, energy = {}, {}, {}
    for d in DATASETS:
        households, use = H.households(d), {}
        for task, load in measured(d):
            use.setdefault(task["home"], []).append(load.sum())
        for rank, home in enumerate(sorted(use, key=lambda h: (np.mean(use[h]), h))):
            h = households[home]
            recorded[home] = not assumed.assumed(h)
            size[home] = (h.n_people or len(h.members)) if h.members else None
            energy[home] = min(2, 3 * rank // len(use))              # thirds within the dataset
    pick = lambda test: {home for home in recorded if test(home)}  # noqa: E731
    return [("Residents recorded", pick(lambda h: recorded[h])), ("Residents assumed", pick(lambda h: not recorded[h])), None,
            ("1\N{EN DASH}2 residents", pick(lambda h: size[h] and size[h] <= 2)),
            ("3\N{EN DASH}4 residents", pick(lambda h: size[h] and 3 <= size[h] <= 4)),
            ("5 or more residents", pick(lambda h: size[h] and size[h] >= 5)), None,
            ("Low use", pick(lambda h: energy[h] == 0)), ("Medium use", pick(lambda h: energy[h] == 1)),
            ("High use", pick(lambda h: energy[h] == 2))]


def leads(path):
    """Lead of our method over CREST: by dataset, sorted, and by group of homes."""
    cv, y0, height = Canvas(7.05, 2.76), .27, .15
    results = {name: compare(scores(name), scores("crest")) for name, _, _ in OURS}

    def panel(letter, title, x_title, left, width, low, high, ticks, rows):
        """rows: (label, [one result per planner], bold), or None for a gap."""
        X = lambda v: left + (v - low) / (high - low) * width  # noqa: E731
        end = y0 + sum(.07 if r is None else height for r in rows)
        cv.title(x_title, .1, letter, title)
        for v in ticks:
            cv.line([X(v)] * 2, [y0 - .02, end + .02], HAIR if v else "#7b8499", .6 if v else .8, 1)
            cv.text(X(v), end + .1, signed(v, 1 if low < -.1 else 2), 6.6, INK_SOFT, "center")
        y = y0
        for i, row in enumerate(rows):
            if row is None:
                y += .07
                continue
            label, found, bold = row
            if i % 2 == 0:
                cv.box(x_title, y, left + width - x_title, height, "#f7f8fc", .03, 0)
            cv.text(left - .07, y + height / 2, label, 7.3, ha="right", bold=bold)
            for (_, _, color), x, shift in zip(OURS, found, (-.032, .032)):
                middle = y + height / 2 + shift
                cv.box(X(0), middle - .028, X(x["mean"]) - X(0), .056, color, .02, 3)
                cv.line([X(x["low"]), X(x["high"])], [middle] * 2, INK, .6, 4)
                if x.get("p_holm", 1) < .05:
                    cv.text(X(x["high"]) + .03, middle + .02, "*", 8, color, bold=True)
            y += height
        cv.text(X((low + high) / 2), end + .22, "Lead in accuracy over CREST", 6.8, INK_SOFT, "center")

    def lead_of(name, homes=None, key="accuracy"):
        ours, crest = scores(name, key), scores("crest", key)
        kept = {d: {h: v - crest[d][h] for h, v in ours[d].items() if homes is None or h in homes} for d in DATASETS}
        kept = {d: x for d, x in kept.items() if x}
        return dict(zip(("mean", "low", "high"), bootstrap(values(kept), groups_of(kept))))

    names = [name for name, _, _ in OURS]
    order = sorted(DATASETS, key=lambda d: -results["claude"]["datasets"][d]["mean"])
    panel("a", "By dataset, sorted", .02, 1.02, 2.62, -.17, .235, (-.1, 0, .1, .2),
          [(LABEL[d], [results[n]["datasets"][d] for n in names], False) for d in order]
          + [None, ("All homes", [results[n]["all"] for n in names], True),
             ("Random effects", [results[n]["random_effects"] for n in names], True)])
    panel("b", "By group of homes", 3.86, 4.95, 2.02, -.07, .155, (-.05, 0, .05, .1, .15),
          [g if g is None else (g[0], [lead_of(n, g[1]) for n in names], False) for g in home_groups()] + [None]
          + [(label, [lead_of(n, key=f"accuracy_{day}") for n in names], False)
             for label, day in (("Weekdays", "weekday"), ("Weekends", "weekend"))])
    for x, (_, label, color) in zip((3.95, 5.45), OURS):
        cv.box(x, 2.44, .16, .09, color, .02)
        cv.text(x + .22, 2.487, label, 7.4)
    cv.save(path)


def errors(path):
    """Where the errors come from: the energy of single homes, the hours of the day, and one home against a group."""
    cv, y0, height = Canvas(7.05, 2.56), .46, 1.5
    short = {**METHODS, "claude": "Ours, Claude", "qwen": "Ours, Qwen", "lpg": "LoadProfileGen."}
    methods = [m for m in METHODS if m != "qwen_one_plan" and available(m)]
    pitch = height / len(methods)

    # (a) simulated / measured energy of single homes
    cv.title(.02, .1, "a", "Energy of a home")
    left, width = .95, 1.72
    cv.text(left, .31, "% of homes, by predicted / measured energy", 6.6, INK_SOFT)
    classes = (("under half", -1, .5, "#1c7f86", "white"), ("half to 70%", .5, .7, "#93cfd0", INK),
               ("within 30%", .7, 1.3 + 1e-12, "#e9ebf1", INK), ("up to double", 1.3 + 1e-12, 2, "#f0b8a6", INK),
               ("over double", 2, math.inf, "#c4502f", "white"))
    for i, method in enumerate(methods):
        x, y, ratio = left, y0 + (i + .5) * pitch, values(scores(method, "energy_ratio"))
        cv.text(left - .07, y, short[method], ha="right", bold=i < 2)
        for _, low, high, color, ink in classes:
            share = np.mean((ratio >= low) & (ratio < high))
            cv.box(x + .006, y - pitch * .37, max(share * width - .012, .002), pitch * .74, color, .025)
            if share >= .08:
                cv.text(x + share * width / 2, y, f"{100 * share:.0f}", 6.6, ink, "center", bold=low == .7)
            x += share * width
    for j, (label, _, _, color, _) in enumerate(classes):
        x, y = .06 + (j % 3) * .93, 2.11 + (j // 3) * .13
        cv.box(x, y - .045, .1, .09, color, .02)
        cv.text(x + .14, y, label, 6.5, INK_SOFT)

    # (b) simulated / measured load by hour
    cv.title(2.92, .1, "b", "Load by hour of day")
    left, width, bottom = 3.22, 1.62, y0 + height
    cv.text(left - .02, .31, "simulated / measured, median dataset", 6.6, INK_SOFT)
    X, Y = (lambda hour: left + hour / 24 * width), (lambda ratio: y0 + (1 - math.log2(ratio)) / 3 * height)
    cv.box(left, y0, width / 4, height, "#eceefb", 0, 0)
    cv.text(left + width / 8, y0 + .09, "night", 6.6, "#5a68b0", "center")
    for ratio, label in ((2, "2×"), (1, "1×"), (.5, "½"), (.25, "¼")):
        cv.line([left, left + width], [Y(ratio)] * 2, INK if ratio == 1 else HAIR, .8 if ratio == 1 else .6, 1)
        cv.text(left - .05, Y(ratio), label, 6.8, INK_SOFT, "right")
    load = {d: np.mean([m for _, m in measured(d)], axis=0) for d in DATASETS}
    hours = np.arange(24) + .5
    for x, method, label, color, dashes, thick in ((4.28, "crest", "CREST", CREST, DASHED, 1.1), (3.78, "qwen", "Qwen", QWEN, "-", 1.4),
                                                   (3.22, "claude", "Claude", CLAUDE, "-", 1.6)):
        ratio = np.array([np.mean(simulated(method, d), axis=0) / load[d] for d in DATASETS])
        if method == "claude":
            low, high = np.clip(np.percentile(ratio, [25, 75], axis=0), .25, 2)
            cv.axes.fill_between([X(h) for h in hours], [Y(v) for v in low], [Y(v) for v in high], color=color, alpha=.13, lw=0, zorder=2)
        cv.line([X(h) for h in hours], [Y(v) for v in np.median(ratio, axis=0)], color, thick, 4, ls=dashes)
        cv.line([x, x + .17], [2.34] * 2, color, 1.6, ls=dashes)
        cv.text(x + .21, 2.34, label, 6.6)
    for hour in (0, 6, 12, 18, 24):
        cv.text(X(hour), bottom + .09, str(hour), 6.6, INK_SOFT, "center")
    cv.text(X(12), bottom + .2, "Hour of day", 6.6, INK_SOFT, "center")
    cv.box(3.22, 2.445, .17, .08, CLAUDE, .015, alpha=.18)
    cv.text(3.43, 2.488, "middle half of datasets, Claude", 6.6, INK_SOFT)

    # (c) accuracy for one home and for the mean day of the homes of a dataset
    cv.title(5.02, .1, "c", "One home, or a group?")
    cv.text(5.02, .31, "accuracy for single homes and their mean day", 6.6, INK_SOFT)
    left, width = 5.62, 1.35
    X = lambda v: left + v / .85 * width  # noqa: E731
    for v in (0, .2, .4, .6):
        cv.line([X(v)] * 2, [y0 - .02, bottom], HAIR, .6, 1)
        cv.text(X(v), bottom + .09, f"{v:.1f}" if v else "0", 6.6, INK_SOFT, "center")
    short |= {"claude": "Claude", "qwen": "Qwen", "survey": "Survey", "fixed": "Fixed", "lpg": "LPG"}
    for i, method in enumerate(methods):
        y, color = y0 + (i + .5) * pitch, COLOR.get(method, "#8d95a5")
        one = values(scores(method)).mean()
        group = np.mean([accuracy(np.mean(simulated(method, d), axis=0), load[d]) for d in DATASETS])
        cv.text(left - .08, y, short[method], ha="right", bold=i < 2)
        cv.box(X(one), y - .028, X(group) - X(one), .056, color, 0, 2, alpha=.3)
        cv.dot(X(one), y, "white", 4.4, color, 1.1)
        cv.dot(X(group), y, color, 5.4)
        cv.text(X(group) + .07, y, f"{group:.2f}", 6.8, bold=i < 3)
    cv.dot(5.32, 2.29, "white", 4.4, INK_SOFT, 1.1)
    cv.text(5.4, 2.293, "one home", 6.6, INK_SOFT)
    cv.dot(6.03, 2.29, INK_SOFT, 5.4)
    cv.text(6.11, 2.293, "28\N{EN DASH}30 homes", 6.6, INK_SOFT)
    cv.save(path)


def profiles(path):
    """Mean day of the test homes of each dataset, measured and simulated."""
    figure, panels = plt.subplots(3, 4, figsize=(7.05, 3.4))
    figure.subplots_adjust(left=.052, right=.985, top=.875, bottom=.105, wspace=.25, hspace=.62)
    lines = (("crest", CREST, DASHED, 1.0), ("qwen", QWEN, "-", 1.4), ("claude", CLAUDE, "-", 1.5))
    hours = np.arange(24) + .5
    for ax, d in zip(panels.flat, DATASETS):
        load = 1000 * np.mean([m for _, m in measured(d)], axis=0)
        days = {method: 1000 * np.mean(simulated(method, d), axis=0) for method, *_ in lines}
        top = max(load.max(), *(day.max() for day in days.values()))
        ax.axvspan(0, 6, color="#eceefb", lw=0, zorder=0)
        ax.fill_between(hours, load, color="#cfd6e4", alpha=.75, lw=0, zorder=1)
        ax.plot(hours, load, color="#8490a8", lw=.9, zorder=2)
        for order, (method, color, dashes, width) in enumerate(lines, start=3):
            ax.plot(hours, days[method], color=color, lw=width, ls=dashes, zorder=order)
        ax.set(xlim=(0, 24), ylim=(0, top * 1.22), xticks=[0, 6, 12, 18, 24])
        ax.yaxis.set_major_locator(plt.MaxNLocator(3, integer=True))
        ax.tick_params(labelsize=6.8 * SCALE, pad=1.5)
        ax.tick_params(axis="y", colors=INK_SOFT)
        ax.grid(axis="y", color="#eceff5", lw=.6)
        ax.set_axisbelow(True)
        ax.spines["left"].set_visible(False)
        title = ax.text(0, 1.075, COUNTRY[d], transform=ax.transAxes, fontsize=8 * SCALE, fontweight="bold")
        figure.canvas.draw()
        end = title.get_window_extent().transformed(ax.transAxes.inverted()).x1
        ax.text(end + .02, 1.082, "mini-grids" if d.startswith("minigrid") else NAME[d], transform=ax.transAxes, fontsize=6.3 * SCALE, color=INK_SOFT)
        for i, method in enumerate(("claude", "qwen", "crest")):
            ax.text(.775 + .1125 * i, 1.08, f"{accuracy(days[method], load):.2f}"[1:], transform=ax.transAxes, fontsize=7 * SCALE,
                    color=COLOR[method], ha="right", fontweight="bold")
    panels[0, 0].text(3, panels[0, 0].get_ylim()[1] * .926, "night", fontsize=6.6 * SCALE, color="#5a68b0", ha="center")
    for ax in panels[:, 0]:
        ax.set_ylabel("Load per home (W)", fontsize=7 * SCALE, labelpad=2, color=INK_SOFT)
    for ax in panels[2]:
        ax.set_xlabel("Hour of day", fontsize=7 * SCALE, labelpad=1, color=INK_SOFT)
    handles = [plt.Rectangle((0, 0), 1, 1, fc="#cfd6e4", ec="#8490a8", lw=.8)]
    handles += [plt.Line2D([], [], color=color, lw=1.6, ls=dashes) for _, color, dashes, _ in reversed(lines)]
    figure.legend(handles, ["Measured", METHODS["claude"], METHODS["qwen"], "CREST"], loc="upper center", ncol=4, frameon=False,
                  fontsize=7.8 * SCALE, bbox_to_anchor=(.5, 1.012), handlelength=1.9, columnspacing=2.2)
    figure.savefig(path)
    plt.close(figure)


def make(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for figure in (radar, bars, leads, errors, profiles):
        figure(folder / f"{figure.__name__}.pdf")
        print(f"figure {figure.__name__}", flush=True)
