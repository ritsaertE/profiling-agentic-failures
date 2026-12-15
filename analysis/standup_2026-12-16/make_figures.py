"""Standup figures. Run from anywhere: python analysis/standup_2026-12-16/make_figures.py
Reads analysis/runs.csv and runs/<run>/trace.json (schedules). Only diff-format runs.
Figures 2 and 3 compare each run with the sequential run of the same plan (and rep)."""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent.parent
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
GREY, BLUE, ORANGE = "#8a8a8a", "#257de0", "#f47230"
plt.rcParams.update({"font.size": 12, "text.color": INK, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": INK, "axes.edgecolor": GRID})

d = pd.read_csv(ROOT / "analysis/runs.csv")
d = d[(d.write_format == "diff") & (d.mock != True)].copy()
d["tag"] = d.tag.fillna("")
d["short"] = d.task.str.split("__").str[-1]
d["sched"] = [[sorted(w) for w in json.loads((ROOT / "runs" / r / "trace.json").read_text(encoding="utf-8"))["schedule"]] for r in d.run]
# every prompt token at the full input price, so run order / cache state does not matter
d["nocache"] = ((d.exec_input_tokens + d.exec_cache_read) * 0.30 + d.exec_output_tokens * 1.20) / 1e6
d["conflict"] = (d.stale_reads + d.premature_reads + d.lost_updates) > 0
sets = {k: q.set_index("topology") for k, q in d.groupby(["short", "planner_label", "tag"])}

# ---------- pairs for figures 2 and 3
rows = []
for (task, label, tag), q in sets.items():
    if "sequential" not in q.index:
        continue
    s = q.loc["sequential"]
    for topo in ("parallel", "overparallel"):
        if topo in q.index:
            p = q.loc[topo]
            g = "over" if topo == "overparallel" else ("chain" if p.sched == s.sched else "par")
            rows.append(dict(task=task, label=label, tag=tag, group=g,
                             speedup=s.execute_wall_s / p.execute_wall_s,
                             overlap=p.node_time_sum_s / p.execute_wall_s,
                             cost=p.exec_cost_usd / s.exec_cost_usd,
                             nocache=p.nocache / s.nocache))
P = pd.DataFrame(rows)
P.round(3).to_csv(OUT / "pairs.csv", index=False)
GROUPS = [("chain", "Parallel, but plan is a chain\n(same schedule as sequential)", GREY),
          ("par", "Parallel, planner's graph\nhas nodes side by side", BLUE),
          ("over", "Overparallel\n(dependencies cut)", ORANGE)]


def strip(ax, col, ticks, title, xlabel):
    for i, (g, name, c) in enumerate(GROUPS):
        v = np.sort(P[P.group == g][col].values)
        y, placed = [], []
        for x in v:                      # simple beeswarm on a log axis
            for off in (0, .1, -.1, .2, -.2, .3, -.3, .4):
                if all(abs(np.log(x / a)) > .075 or abs(off - b) > .09 for a, b in placed):
                    break
            placed.append((x, off)); y.append(-i + off)
        ax.scatter(v, y, s=54, color=c, edgecolor="white", linewidth=1.2, zorder=3)
        m = np.median(v)
        ax.plot([m, m], [-i - .42, -i + .42], color=INK, lw=2, zorder=4)
        ax.text(m, -i + .45, f"median {m:.2f}×", ha="center", va="bottom", fontsize=10.5, color=INK, zorder=5,
                bbox=dict(facecolor="white", edgecolor="none", pad=1.5))
    ax.axvline(1, color=MUTED, lw=1, ls=(0, (4, 3)), zorder=1)
    ax.set_xscale("log"); ax.set_ylim(-2.6, .75)
    ax.set_xlim(ticks[0] * .92, ticks[-1] * 1.08)
    ax.xaxis.set_major_locator(FixedLocator(ticks)); ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}×"))
    ax.set_yticks([0, -1, -2], [f"{n}\nn = {(P.group == g).sum()}" for g, n, _ in GROUPS])
    ax.grid(axis="x", color=GRID, lw=.8); ax.set_axisbelow(True); ax.tick_params(length=0)
    for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
    ax.set_title(title, loc="left", fontsize=12.5, color=INK, pad=10); ax.set_xlabel(xlabel)


def two_panel(name, title, sub, a, b):
    f, ax = plt.subplots(1, 2, figsize=(13.3, 6.2), sharey=True)
    f.subplots_adjust(left=.215, right=.98, top=.78, bottom=.12, wspace=.08)
    strip(ax[0], *a); strip(ax[1], *b)
    f.text(.015, .955, title, fontsize=17, weight="bold", va="center")
    f.text(.015, .895, sub, fontsize=11.5, color=MUTED, va="center")
    f.savefig(OUT / name, dpi=170, facecolor="white"); plt.close(f)


aa = P[P.group == "chain"].speedup
two_panel("fig2_time.png", "One-off speedups mostly fall inside the noise",
          f"Each dot is one run. Two runs with the identical schedule already differ by {aa.min():.2f}× to {aa.max():.2f}× (grey, left).",
          ("speedup", [.25, .5, 1, 2, 4, 8], "Measured speedup", "sequential wall time ÷ this run's wall time"),
          ("overlap", [1, 1.5, 2, 3], "Overlap inside the run", "sum of node times ÷ wall time"))
two_panel("fig3_cost.png", "Overparallel looks more expensive, but that is mostly the prompt cache",
          "Each dot is one run. Execution cost only (no planning), relative to the sequential run of the same plan.",
          ("cost", [.5, 1, 2, 4], "Recorded cost", "cost ÷ sequential cost"),
          ("nocache", [.5, 1, 2, 4], "Same tokens, without cache discount", "cost ÷ sequential cost"))

# ---------- figure 1: outcomes
S, A, O = "sequential", "parallel", "overparallel"
# graded results of the 3 archived runs (archive/superseded_runs; grades from commit 5348828)
ARCH = {("django-16256", "diff", S): (6, 9), ("pylint-6528", "diff", A): (0, 4),
        ("sphinx-8593", "diff", A): (2, 2), ("sphinx-8593", "diff", S): (2, 2)}
cols = []
for (task, label, tag), q in sets.items():
    c = {}
    for t in (S, A, O):
        if t in q.index: c[t] = (int(q.loc[t].mech_f2p_pass), int(q.loc[t].mech_f2p_total), bool(q.loc[t].conflict), False) if pd.notna(q.loc[t].mech_f2p_total) else None
        elif (task, label, t) in ARCH: c[t] = (*ARCH[task, label, t], False, True)
    if len(c) == 3 and all(c.values()):
        nm = task + {"rep1": " rep 1", "rep2": " rep 2"}.get(tag, "")
        if task in ("django-16256", "pylint-6528", "sphinx-8593"): nm += " plan 2" if label == "diffrerun" else " plan 1"
        cols.append((nm, c))
differ = lambda c: len({c[t][0] for t in c}) > 1
cols.sort(key=lambda x: (not differ(x[1]), -x[1][S][0] / x[1][S][1], x[0]))
print("sets", len(cols), "differ", [n for n, c in cols if differ(c)])
fl = [(n, c) for n, c in cols if c[O][2]]
print("overparallel with conflict signal", len(fl), "score below sequential", [n for n, c in fl if c[O][0] < c[S][0]],
      "seq had all F2P", sum(c[S][0] == c[S][1] for n, c in fl))
cm = LinearSegmentedColormap.from_list("b", ["#f1f3f6", "#9cc3f3", "#257de0"])
f, ax = plt.subplots(figsize=(13.3, 5.9)); f.subplots_adjust(left=.105, right=.985, top=.85, bottom=.24)
nd = sum(differ(c) for _, c in cols); xs = [i + (.5 if i >= nd else 0) for i in range(len(cols))]
for x, (n, c) in zip(xs, cols):
    for r, t in enumerate((S, A, O)):
        p, tot, conf, arch = c[t]; v = p / tot
        ax.add_patch(plt.Rectangle((x - .47, -r - .44), .94, .88, color=cm(v), lw=0))
        ax.text(x, -r + (.07 if conf else 0), f"{p}/{tot}" + ("*" if arch else ""), ha="center", va="center", fontsize=11.5, color="white" if v > .75 else INK)
        if conf: ax.text(x, -r - .27, "conflict", ha="center", va="center", fontsize=7.6, color="white" if v > .75 else "#444444")
ax.set_xlim(-.6, xs[-1] + .6); ax.set_ylim(-2.55, .95)
ax.set_yticks([0, -1, -2], ["Sequential", "Parallel", "Overparallel"], fontsize=12)
ax.set_xticks(xs, [n for n, _ in cols], rotation=48, ha="right", rotation_mode="anchor", fontsize=10, color=INK)
ax.tick_params(length=0)
for s in ax.spines.values(): s.set_visible(False)
ax.text(-.47, .62, "Score differs", fontsize=11.5, weight="bold"); ax.text(xs[nd] - .47, .62, "Same score in all three topologies", fontsize=11.5, weight="bold")
f.text(.015, .955, f"{len(cols) - nd} of {len(cols)} comparisons score the same in every topology", fontsize=17, weight="bold", va="center")
f.text(.015, .9, "Issue tests passed (FAIL_TO_PASS), one column per plan and repetition. “conflict” = stale read, premature read or lost update recorded.   * archived run", fontsize=11, color=MUTED, va="center")
f.savefig(OUT / "fig1_outcomes.png", dpi=170, facecolor="white"); plt.close(f)
print(P.groupby("group")[["speedup", "overlap", "cost", "nocache"]].agg(["median", "min", "max"]).round(2).T)
print(P.group.value_counts()); print("over outside noise", P[(P.group != "chain") & ((P.speedup > aa.max()) | (P.speedup < aa.min()))])
