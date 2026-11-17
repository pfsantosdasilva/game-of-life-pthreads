#!/usr/bin/env python3
# plot.py - Draws the benchmark charts from a bench.py CSV with matplotlib.
#
# Usage: plot.py bench.csv [--out DIR] [--lang en|pt] [--prefix NAME]
# (default DIR: plots/ next to the CSV; default language: en)
#
# --lang pt switches every title, label and legend entry to Portuguese and
# uses a decimal comma on numeric tick labels. --prefix is prepended to the
# file names (for example "A_" gives A_speedup.pdf) so that the figures of
# several environments can share one directory.
#
# Writes PDF (for LaTeX) and PNG versions of four charts: speedup.* (speedup
# vs threads per grid size, with the ideal line up to the physical core count,
# a vertical line at the physical core count and a shaded, labelled region
# beyond it), efficiency.* (speedup / threads), time.* (loop time vs threads,
# log y, with the sequential time as the leftmost "seq" point of each line)
# and cache.* (nanoseconds per cell-generation vs working-set size, log x, for
# the sequential program and for threads = physical cores, with vertical lines
# at the L1d, L2 and L3 sizes). Each grid size has its own colour, marker and
# line style, points of different sizes are shifted very slightly along the
# thread axis so that lines with equal values stay visible, and the legend is
# placed below the plot so it never covers the data. The physical core count and the
# cache sizes are read from the CSV columns written by bench.py. Needs
# matplotlib; without it prints how to install it and exits with status 1.

import argparse
import csv
import os
import sys

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker
except ImportError:
    sys.stderr.write("error: matplotlib is required for plotting; install it "
                     "with: pip install --user matplotlib\n")
    sys.exit(1)

CACHE_COLORS = {"L1d": "tab:green", "L2": "tab:purple", "L3": "tab:red"}

TEXT = {
    "en": {
        "physical": "physical cores (%d)",
        "beyond": "beyond physical cores (SMT / oversubscription)",
        "threads": "threads",
        "ideal": "ideal",
        "speedup_y": "speedup = T_seq / T_par",
        "speedup_t": "Speedup vs threads",
        "eff_y": "efficiency = speedup / threads",
        "eff_t": "Parallel efficiency vs threads",
        "time_y": "generation-loop time (s)",
        "seq_tick": "seq",
        "time_t": "Execution time vs threads",
        "ws_x": "working set 2*L*C bytes (two grids)",
        "ns_y": "ns per cell-generation",
        "cache_t": "Cache effects: time per cell-generation vs working set",
        "seq": "sequential",
        "par": "parallel, %d threads",
        "par_phys": " (= physical cores)",
    },
    "pt": {
        "physical": "Núcleos físicos (%d)",
        "beyond": "Além dos núcleos físicos (SMT)",
        "threads": "Threads",
        "ideal": "Ideal",
        "speedup_y": "Speedup em relação ao sequencial",
        "speedup_t": "Speedup em função do número de threads",
        "eff_y": "Eficiência (speedup / threads)",
        "eff_t": "Eficiência paralela em função do número de threads",
        "time_y": "Tempo do laço de gerações (s)",
        "seq_tick": "seq.",
        "time_t": "Tempo de execução em função do número de threads",
        "ws_x": "Conjunto de trabalho (2·L·C bytes)",
        "ns_y": "ns por célula-geração",
        "cache_t": "Efeitos de cache: tempo por célula-geração",
        "seq": "Sequencial",
        "par": "Paralelo, %d threads",
        "par_phys": " (= núcleos físicos)",
    },
}

LANG = "en"
PREFIX = ""


def tr(key):
    return TEXT[LANG][key]


def comma(text):
    return text.replace(".", ",") if LANG == "pt" else text


def decimal_axis(axis):
    if LANG == "pt":
        axis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda v, _pos: comma("%g" % v)))
        axis.set_minor_formatter(matplotlib.ticker.NullFormatter())


def load(path):
    rows = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append(r)
    if not rows:
        sys.exit("error: %s has no data rows" % path)
    return rows


def num(r, key):
    return float(r[key]) if r.get(key, "") != "" else None


def human(n):
    for unit, size in (("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10)):
        if n >= size:
            return comma("%g %s" % (n / size, unit))
    return "%d B" % n


def save(fig, out, name):
    name = PREFIX + name
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(out, "%s.%s" % (name, ext)), dpi=150,
                    bbox_inches="tight")
    plt.close(fig)
    print("wrote %s.pdf and %s.png" % (os.path.join(out, name),
                                        os.path.join(out, name)))


STYLES = [("o", "-"), ("s", "--"), ("^", "-."), ("D", ":"), ("v", "-"),
          ("P", "--"), ("X", "-."), ("*", ":")]


def style(k):
    marker, line = STYLES[k % len(STYLES)]
    return {"marker": marker, "linestyle": line, "markersize": 6,
            "linewidth": 1.6, "color": "C%d" % (k % 10)}


def dodge(xs, k, n):
    shift = 2 ** ((k - (n - 1) / 2.0) * 0.02)
    return [x * shift for x in xs]


def legend_below(ax, ncol=3):
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=ncol,
              fontsize=8, frameon=False, handlelength=3)


def log_axis(axis):
    axis.set_major_locator(matplotlib.ticker.LogLocator(subs=(1.0, 2.0, 3.0, 5.0, 7.0)))
    axis.set_minor_locator(matplotlib.ticker.NullLocator())
    axis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _pos: comma("%g" % v)))


def thread_axis(ax, threads, physical, extra=None):
    ax.set_xscale("log", base=2)
    ticks = ([extra[0]] if extra else []) + list(threads)
    labels = ([extra[1]] if extra else []) + [str(t) for t in threads]
    ax.set_xticks(ticks)
    ax.set_xticklabels(labels)
    ax.minorticks_off()
    lo = min(ticks)
    hi = max(max(threads), physical)
    ax.set_xlim(lo / 1.25, hi * 1.25)
    ax.axvline(physical, color="black", linestyle="--", linewidth=1,
               label=tr("physical") % physical)
    if hi > physical:
        ax.axvspan(physical * 1.05, hi * 1.25, color="grey", alpha=0.18,
                   label=tr("beyond"))
    ax.set_xlabel(tr("threads"))
    ax.grid(True, which="major", alpha=0.3)


def per_size(rows):
    sizes = sorted(set(int(r["rows"]) for r in rows if r["program"] == "par"))
    return sizes


def series(rows, size, key):
    pts = sorted((int(r["threads"]), num(r, key)) for r in rows
                 if r["program"] == "par" and int(r["rows"]) == size
                 and num(r, key) is not None)
    return [p[0] for p in pts], [p[1] for p in pts]


def label(rows, size):
    r = next(x for x in rows if int(x["rows"]) == size)
    return "%dx%d (%s, %s)" % (size, int(r["cols"]),
                               human(int(r["working_set_bytes"])),
                               r["cache_level"])


def new_figure():
    return plt.subplots(figsize=(7.5, 4.8))


def chart_speedup(rows, sizes, threads, physical, out):
    fig, ax = new_figure()
    ideal = [t for t in threads if t <= physical]
    ax.plot(ideal, ideal, color="black", linestyle=":", linewidth=1.2,
            label=tr("ideal"))
    for k, size in enumerate(sizes):
        x, y = series(rows, size, "speedup")
        ax.plot(dodge(x, k, len(sizes)), y, label=label(rows, size), **style(k))
    thread_axis(ax, threads, physical)
    ax.set_ylim(bottom=0)
    ax.set_ylabel(tr("speedup_y"))
    ax.set_title(tr("speedup_t"))
    decimal_axis(ax.yaxis)
    legend_below(ax)
    save(fig, out, "speedup")


def chart_efficiency(rows, sizes, threads, physical, out):
    fig, ax = new_figure()
    ax.axhline(1.0, color="black", linestyle=":", linewidth=1.2,
               label=tr("ideal"))
    for k, size in enumerate(sizes):
        x, y = series(rows, size, "efficiency")
        ax.plot(dodge(x, k, len(sizes)), y, label=label(rows, size), **style(k))
    thread_axis(ax, threads, physical)
    ax.set_ylabel(tr("eff_y"))
    ax.set_ylim(0, 1.1)
    ax.set_title(tr("eff_t"))
    decimal_axis(ax.yaxis)
    legend_below(ax)
    save(fig, out, "efficiency")


def chart_time(rows, sizes, threads, physical, out):
    fig, ax = new_figure()
    seq_x = min(threads) / 2.0
    for k, size in enumerate(sizes):
        x, y = series(rows, size, "time_s")
        seq = [num(r, "time_s") for r in rows
               if r["program"] == "seq" and int(r["rows"]) == size]
        if seq:
            x, y = [seq_x] + x, seq[:1] + y
        ax.plot(dodge(x, k, len(sizes)), y, label=label(rows, size), **style(k))
    thread_axis(ax, threads, physical, extra=(seq_x, tr("seq_tick")))
    ax.set_yscale("log")
    log_axis(ax.yaxis)
    ax.set_ylabel(tr("time_y"))
    ax.set_title(tr("time_t"))
    legend_below(ax)
    save(fig, out, "time")


def chart_cache(rows, physical, out):
    fig, ax = new_figure()
    seq = sorted((int(r["working_set_bytes"]), num(r, "ns_per_cell_gen"))
                 for r in rows if r["program"] == "seq")
    par_threads = sorted(set(int(r["threads"]) for r in rows
                             if r["program"] == "par"))
    pick = physical if physical in par_threads else max(
        (t for t in par_threads if t <= physical), default=None)
    ax.plot([p[0] for p in seq], [p[1] for p in seq], label=tr("seq"),
            **style(0))
    if pick is not None:
        par = sorted((int(r["working_set_bytes"]), num(r, "ns_per_cell_gen"))
                     for r in rows if r["program"] == "par"
                     and int(r["threads"]) == pick)
        ax.plot([p[0] for p in par], [p[1] for p in par],
                label=tr("par") % pick + (
                    tr("par_phys") if pick == physical else ""), **style(1))
    first = rows[0]
    for name, key in (("L1d", "l1d_bytes"), ("L2", "l2_bytes"),
                      ("L3", "l3_bytes")):
        size = int(first[key])
        if size > 0:
            ax.axvline(size, color=CACHE_COLORS[name], linestyle="--",
                       linewidth=1.2, label="%s = %s" % (name, human(size)))
    ax.set_xscale("log", base=2)
    xs = [p[0] for p in seq]
    ax.set_xticks(xs)
    ax.set_xticklabels([human(x) for x in xs], fontsize=8)
    ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.set_yscale("log")
    log_axis(ax.yaxis)
    ax.set_xlabel(tr("ws_x"))
    ax.set_ylabel(tr("ns_y"))
    ax.set_title(tr("cache_t"))
    ax.grid(True, which="major", alpha=0.3)
    legend_below(ax, ncol=3)
    save(fig, out, "cache")


def main():
    p = argparse.ArgumentParser(
        description="Plot speedup, efficiency, time and cache charts from a "
        "bench.py CSV.")
    p.add_argument("csv", help="bench.csv written by bench.py")
    p.add_argument("--out", help="output directory (default: plots/ next to "
                   "the CSV)")
    p.add_argument("--lang", choices=sorted(TEXT), default="en",
                   help="language of titles, labels and legends")
    p.add_argument("--prefix", default="", help="prefix for the output file "
                   "names")
    args = p.parse_args()
    global LANG, PREFIX
    LANG = args.lang
    PREFIX = args.prefix
    rows = load(args.csv)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.csv)),
                                   "plots")
    os.makedirs(out, exist_ok=True)
    physical = int(rows[0]["physical_cores"])
    threads = sorted(set(int(r["threads"]) for r in rows
                         if r["program"] == "par"))
    sizes = per_size(rows)
    chart_speedup(rows, sizes, threads, physical, out)
    chart_efficiency(rows, sizes, threads, physical, out)
    chart_time(rows, sizes, threads, physical, out)
    chart_cache(rows, physical, out)


if __name__ == "__main__":
    main()
