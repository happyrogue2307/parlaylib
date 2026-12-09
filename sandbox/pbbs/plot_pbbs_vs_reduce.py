#!/usr/bin/env python3
"""Summarise and plot PBBS non-greediness against reduce at the same input size.

Usage: plot_pbbs_vs_reduce.py RESULTS_DIR

RESULTS_DIR is an output directory of run_nongreedy.py, holding pbbs_runs.csv,
inputs.csv, reduce/runs.csv and meta.json. Writes summary.csv (one row per
benchmark, input and P; the table view of every figure) and plots/ with, for
each metric:
  grid_<metric>.png          one panel per benchmark: non-greediness vs P,
                             PBBS (mean over inputs, bar = range over inputs)
                             and reduce at the same input sizes
  ratio_bars_<metric>.png    PBBS / reduce for every benchmark and P
  ratio_heatmap_<metric>.png the same ratio as a benchmark x P table

A metric value is a sum over 400 ns samples divided by the number of samples,
i.e. the average number of non-greedy workers (0..P). The ratio for a benchmark
is (mean over its inputs) / (mean of reduce over the same input sizes); it is
undefined where reduce is 0 (always the case at P = 1).
"""

import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

# Reference palette (dataviz skill), light mode. Validated: PBBS blue vs reduce
# orange pass every categorical check (orange is sub-3:1, so reduce is also
# dashed, legend-labelled, and listed in summary.csv); the P ramp is blue steps
# 250..650 and passes the ordinal checks.
SURFACE = "#ffffff"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
PBBS_COLOR = "#257de0"
REDUCE_COLOR = "#f47230"
OVERSUB_FILL = "#f2f2f2"
P_RAMP = ["#84b9f3", "#519ced", "#2370cd", "#0f4a96"]
BLUE_FULL = ["#b6d5f8", "#84b9f3", "#519ced", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]
# Diverging blue <-> red with a gray midpoint, on log2(ratio): blue = less
# non-greedy than reduce, red = more.
DIVERGING = ["#1757ac", "#519ced", "#b6d5f8", "#efefef", "#f6b9b9", "#ec4647", "#b3292a"]
NA_FILL = "#fafafa"

METRICS = [
    ("min_steal_ready", "min(S, ready)"),
    ("steal_while_ready", "S·[ready > 0]"),
]
Y_LABEL = "avg non-greedy workers"


# ----------------------------------------------------------------------------
# Loading and aggregation

def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def rel(row, metric):
    cols = int(row["columns"])
    return int(row[metric]) / cols if cols > 0 else 0.0


def mean_std(values):
    if not values:
        return math.nan, math.nan
    return statistics.fmean(values), (statistics.stdev(values) if len(values) > 1 else 0.0)


def safe_ratio(a, b):
    return a / b if b and b > 0 and not math.isnan(a) and not math.isnan(b) else math.nan


def aggregate(results_dir, procs=None):
    """procs: the run's -scale; rows at any other p (none are expected) are ignored."""
    runs = read_csv(os.path.join(results_dir, "pbbs_runs.csv"))
    if procs:
        runs = [r for r in runs if int(r["p"]) in procs]
    inputs = read_csv(os.path.join(results_dir, "inputs.csv"))
    reduce_rows = read_csv(os.path.join(results_dir, "reduce", "runs.csv"))
    if not runs:
        sys.exit("no rows in %s/pbbs_runs.csv" % results_dir)

    n_of = {(r["bench"], r["input"]): int(r["n"]) for r in inputs if r["n"]}

    by_input = defaultdict(list)
    for r in runs:
        by_input[(r["bench"], r["input"], int(r["p"]))].append(r)

    # Keep only the last run of each (p, n, run) in case the driver was re-run.
    latest = {}
    for r in reduce_rows:
        if r["algo"] == "reduce":
            latest[(int(r["p"]), int(r["n"]), r["run"])] = r
    by_reduce = defaultdict(list)
    for (p, n, _), r in latest.items():
        by_reduce[(n, p)].append(r)

    summary = []
    for (bench, inp, p), rows in sorted(by_input.items()):
        n = n_of.get((bench, inp))
        out = {"bench": bench, "input": inp, "n": "" if n is None else n, "p": p, "rounds": len(rows),
               "mean_time_s": statistics.fmean(float(r["time_s"]) for r in rows)}
        for metric, _ in METRICS:
            m, s = mean_std([rel(r, metric) for r in rows])
            rm, rs = mean_std([rel(r, metric) for r in by_reduce.get((n, p), [])])
            out["mean_" + metric], out["std_" + metric] = m, s
            out["reduce_mean_" + metric], out["reduce_std_" + metric] = rm, rs
            out["ratio_" + metric] = safe_ratio(m, rm)
        summary.append(out)
    return summary


def write_summary(summary, path):
    fields = ["bench", "input", "n", "p", "rounds", "mean_time_s"]
    for metric, _ in METRICS:
        fields += ["mean_" + metric, "std_" + metric, "reduce_mean_" + metric, "reduce_std_" + metric,
                   "ratio_" + metric]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for row in summary:
            w.writerow({k: (("%.6g" % v) if isinstance(v, float) else v) for k, v in row.items()})


def per_bench(summary, metric):
    """{bench: {p: (mean, lo, hi, reduce_mean, ratio)}} over a benchmark's inputs."""
    groups = defaultdict(list)
    for r in summary:
        groups[(r["bench"], r["p"])].append(r)
    out = defaultdict(dict)
    for (bench, p), rows in groups.items():
        vals = [r["mean_" + metric] for r in rows]
        reds = [r["reduce_mean_" + metric] for r in rows if not math.isnan(r["reduce_mean_" + metric])]
        m = statistics.fmean(vals)
        rm = statistics.fmean(reds) if reds else math.nan
        out[bench][p] = (m, min(vals), max(vals), rm, safe_ratio(m, rm))
    return out


# ----------------------------------------------------------------------------
# Plotting

def style_axes(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(True, axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=7.5)


def short(bench):
    return bench.replace("/", "/\n", 1) if len(bench) > 26 else bench


def p_label(p, cpus):
    return "%d*" % p if cpus and p > cpus else str(p)


def oversub_note(procs, cpus):
    if cpus and any(p > cpus for p in procs):
        return "* P above the %d hardware threads of this machine (oversubscribed)" % cpus
    return ""


def times_label(v, _pos=None):
    return ("%.3g×" % v) if v < 10 else ("%.0f×" % v)


def add_note(ax, note, offset_pt=-38):
    """Footnote under an axes; included in the saved (tight) bounding box."""
    if note:
        ax.annotate(note, xy=(0, 0), xycoords="axes fraction", xytext=(0, offset_pt), textcoords="offset points",
                    color=TEXT_SECONDARY, fontsize=7.5, va="top", ha="left")


def save(fig, path):
    fig.savefig(path, dpi=150, facecolor=SURFACE, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def plot_grid(data, procs, metric, label, cpus, path):
    benches = sorted(data)
    ncols = min(5, len(benches))
    nrows = math.ceil(len(benches) / ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(max(2.9 * ncols, 6.5), 2.3 * nrows + 0.9), squeeze=False,
                             sharex=True, sharey=True, facecolor=SURFACE, layout="constrained")
    for ax in axes.flat[len(benches):]:
        ax.set_visible(False)
    for ax, bench in zip(axes.flat, benches):
        style_axes(ax)
        pts = [(p, *data[bench][p]) for p in procs if p in data[bench]]
        if cpus and procs[-1] > cpus:
            ax.axvspan(cpus, procs[-1] * 1.5, color=OVERSUB_FILL, linewidth=0, zorder=0)
        xs = [t[0] for t in pts]
        means = [t[1] for t in pts]
        lo = [t[1] - t[2] for t in pts]
        hi = [t[3] - t[1] for t in pts]
        ax.errorbar(xs, means, yerr=[lo, hi], color=PBBS_COLOR, linewidth=2, marker="o", markersize=5,
                    markeredgecolor=SURFACE, markeredgewidth=1.2, elinewidth=1, capsize=0, zorder=3)
        red = [(t[0], t[4]) for t in pts if not math.isnan(t[4])]
        if red:
            ax.plot([t[0] for t in red], [t[1] for t in red], color=REDUCE_COLOR, linewidth=2, linestyle=(0, (4, 2)),
                    marker="s", markersize=4.5, markeredgecolor=SURFACE, markeredgewidth=1.2, zorder=2)
        ax.set_title(short(bench), color=TEXT_PRIMARY, fontsize=8.5, loc="left")
        ax.set_xscale("log", base=2)
        ax.set_xticks(procs, [p_label(p, cpus) for p in procs])
        ax.minorticks_off()
        ax.set_xlim(procs[0] / 1.3, procs[-1] * 1.3)
        ax.set_ylim(bottom=0)
    for ax in axes[:, 0]:
        ax.set_ylabel(Y_LABEL, color=TEXT_SECONDARY, fontsize=8)
    for ax in axes[-1, :]:
        ax.set_xlabel("P (workers)", color=TEXT_SECONDARY, fontsize=8)

    has_reduce = any(not math.isnan(t[3]) for b in benches for t in data[b].values())
    handles = [plt.Line2D([], [], color=PBBS_COLOR, linewidth=2, marker="o", markersize=5,
                          markeredgecolor=SURFACE, label="PBBS benchmark (mean over inputs; bar = input range)")]
    if has_reduce:
        handles.append(plt.Line2D([], [], color=REDUCE_COLOR, linewidth=2, linestyle=(0, (4, 2)), marker="s",
                                  markersize=4.5, markeredgecolor=SURFACE, label="reduce at the same input sizes"))
    if cpus and procs[-1] > cpus:
        handles.append(plt.Rectangle((0, 0), 1, 1, color=OVERSUB_FILL, label="P > %d hardware threads" % cpus))
    # per-benchmark tuples are (mean, lo, hi, reduce_mean, ratio)
    ymax = max([t[2] for b in benches for t in data[b].values()] +
               [t[3] for b in benches for t in data[b].values() if not math.isnan(t[3])] + [1e-3])
    for ax in axes.flat[:len(benches)]:
        ax.set_ylim(0, ymax * 1.12)
    # The chart title rides on the legend so the two stack instead of colliding.
    leg = fig.legend(handles=handles, loc="outside upper left", ncol=len(handles) if ncols >= 4 else 1,
                     frameon=False, fontsize=8.5, labelcolor=TEXT_PRIMARY, alignment="left",
                     title="Non-greediness of PBBS%s: %s per 400 ns sample" % (" vs reduce" if has_reduce else "", label), title_fontsize=12)
    leg.get_title().set_color(TEXT_PRIMARY)
    save(fig, path)


def ratio_procs(data, procs):
    return [p for p in procs if any(not math.isnan(data[b].get(p, (0, 0, 0, 0, math.nan))[4]) for b in data)]


def ordered_benches(data, procs):
    last = procs[-1]
    return sorted(data, key=lambda b: -(data[b].get(last, (0, 0, 0, 0, math.nan))[4]
                                        if not math.isnan(data[b].get(last, (0, 0, 0, 0, math.nan))[4]) else -1))


def plot_ratio_bars(data, procs, metric, label, cpus, path):
    procs = ratio_procs(data, procs)
    if not procs:
        return False
    benches = ordered_benches(data, procs)
    colors = P_RAMP if len(procs) == 4 else [BLUE_FULL[round(i * (len(BLUE_FULL) - 1) / max(len(procs) - 1, 1))]
                                             for i in range(len(procs))] if len(procs) > 1 else [PBBS_COLOR]
    bar_h = 0.8 / len(procs)
    fig, ax = plt.subplots(figsize=(8.5, 0.3 * len(benches) * max(len(procs), 2) / 2 + 1.4), facecolor=SURFACE,
                           layout="constrained")
    style_axes(ax)
    ax.grid(True, axis="x", color=GRID, linewidth=0.6)
    ax.grid(False, axis="y")
    finite = [data[b][p][4] for b in benches for p in procs if p in data[b] and data[b][p][4] > 0]
    # Bars grow from the reduce line at 1x: right = more non-greedy than reduce, left = less.
    for i, p in enumerate(procs):
        ys, ratios = [], []
        for j, b in enumerate(benches):
            r = data[b].get(p, (0, 0, 0, 0, math.nan))[4]
            if not math.isnan(r) and r > 0:
                ys.append(j + (i - (len(procs) - 1) / 2) * bar_h)
                ratios.append(r)
        ax.barh(ys, [r - 1.0 for r in ratios], left=1.0, height=bar_h * 0.85, color=colors[i],
                label="P = %s" % p_label(p, cpus), zorder=2)
    ax.axvline(1.0, color=TEXT_PRIMARY, linewidth=1, zorder=3)
    ax.set_xscale("log")
    ax.set_xlim(min(finite + [1.0]) / 1.6, max(finite + [1.0]) * 1.6)
    ax.xaxis.set_major_locator(matplotlib.ticker.LogLocator(base=2))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(times_label))
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.set_yticks(range(len(benches)), benches)
    ax.set_ylim(len(benches) - 0.4, -0.6)
    ax.tick_params(axis="y", length=0, labelcolor=TEXT_PRIMARY)
    ax.set_xlabel("PBBS / reduce, %s  (log scale; 1× = reduce at the same input size)" % label,
                  color=TEXT_SECONDARY, fontsize=8.5)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.01), ncol=len(procs),
              frameon=False, fontsize=8.5, labelcolor=TEXT_PRIMARY, borderaxespad=0)
    ax.set_title("Non-greediness relative to reduce: right of 1× is less greedy than reduce",
                 color=TEXT_PRIMARY, fontsize=11.5, loc="left", pad=30)
    add_note(ax, oversub_note(procs, cpus))
    save(fig, path)
    return True


def plot_ratio_heatmap(data, procs, metric, label, cpus, path):
    procs = ratio_procs(data, procs)
    if not procs:
        return False
    benches = ordered_benches(data, procs)
    grid = [[data[b].get(p, (0, 0, 0, 0, math.nan))[4] for p in procs] for b in benches]
    logs = [math.log2(v) for row in grid for v in row if not math.isnan(v) and v > 0]
    lim = max([abs(v) for v in logs] + [1.0])
    cmap = LinearSegmentedColormap.from_list("diverging", DIVERGING)
    cmap.set_bad(NA_FILL)
    shown = [[math.log2(v) if not math.isnan(v) and v > 0 else math.nan for v in row] for row in grid]
    fig, ax = plt.subplots(figsize=(0.9 * len(procs) + 4.6, 0.34 * len(benches) + 1.8), facecolor=SURFACE,
                           layout="constrained")
    im = ax.imshow(shown, cmap=cmap, vmin=-lim, vmax=lim, aspect="auto")
    for i, row in enumerate(grid):
        for j, v in enumerate(row):
            if math.isnan(v):
                text, ink = "–", TEXT_SECONDARY
            else:
                text = "%.2g×" % v if v < 10 else "%.0f×" % v
                ink = "#ffffff" if v > 0 and abs(math.log2(v)) > 0.6 * lim else TEXT_PRIMARY
            ax.text(j, i, text, ha="center", va="center", fontsize=7.5, color=ink)
    ax.set_xticks(range(len(procs)), [p_label(p, cpus) for p in procs])
    ax.set_yticks(range(len(benches)), benches)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=7.5, length=0)
    ax.tick_params(axis="y", labelcolor=TEXT_PRIMARY)
    ax.xaxis.tick_top()
    ax.xaxis.set_label_position("top")
    ax.set_xlabel("P (workers)", color=TEXT_SECONDARY, fontsize=8.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    cbar = fig.colorbar(im, ax=ax, fraction=0.08, pad=0.03)
    step = 1 if lim <= 4 else 2
    ticks = [t for t in range(-math.ceil(lim), math.ceil(lim) + 1) if abs(t) <= lim and t % step == 0]
    cbar.set_ticks(ticks, labels=[times_label(2.0 ** t) for t in ticks])
    cbar.outline.set_visible(False)
    cbar.ax.tick_params(colors=TEXT_SECONDARY, labelsize=7)
    cbar.set_label("PBBS / reduce", color=TEXT_SECONDARY, fontsize=7.5)
    ax.set_title("PBBS / reduce non-greediness, %s\nblue: greedier than reduce · red: less greedy · –: undefined"
                 % label, color=TEXT_PRIMARY, fontsize=10, loc="left")
    add_note(ax, oversub_note(procs, cpus), offset_pt=-8)
    save(fig, path)
    return True


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    results_dir = sys.argv[1]
    cpus, scale = None, None
    meta_path = os.path.join(results_dir, "meta.json")
    if os.path.exists(meta_path):
        with open(meta_path) as f:
            meta = json.load(f)
        cpus, scale = meta.get("cpus"), meta.get("procs")

    summary = aggregate(results_dir, scale)
    for name in ("inputs.csv", os.path.join("reduce", "runs.csv")):
        if not os.path.exists(os.path.join(results_dir, name)):
            print("warning: %s has no %s, so reduce is not plotted (copy the whole results directory, "
                  "or run run_nongreedy.py -analyze-only -out %s on the machine that ran PBBS)"
                  % (results_dir, name, results_dir), file=sys.stderr)
    unmatched = sorted({(r["bench"], r["input"]) for r in summary if math.isnan(r["reduce_mean_" + METRICS[0][0]])})
    if unmatched and len(unmatched) < len({(r["bench"], r["input"]) for r in summary}):
        print("warning: no reduce data at the same (n, p) for %d input(s), e.g. %s %s"
              % (len(unmatched), *unmatched[0]), file=sys.stderr)
    write_summary(summary, os.path.join(results_dir, "summary.csv"))
    procs = sorted({r["p"] for r in summary})
    plots_dir = os.path.join(results_dir, "plots")
    os.makedirs(plots_dir, exist_ok=True)

    written = [os.path.join(results_dir, "summary.csv")]
    for metric, label in METRICS:
        data = per_bench(summary, metric)
        path = os.path.join(plots_dir, "grid_%s.png" % metric)
        plot_grid(data, procs, metric, label, cpus, path)
        written.append(path)
        for fn, name in ((plot_ratio_bars, "ratio_bars"), (plot_ratio_heatmap, "ratio_heatmap")):
            path = os.path.join(plots_dir, "%s_%s.png" % (name, metric))
            if fn(data, procs, metric, label, cpus, path):
                written.append(path)
    print("wrote:\n  " + "\n  ".join(written))


if __name__ == "__main__":
    main()
