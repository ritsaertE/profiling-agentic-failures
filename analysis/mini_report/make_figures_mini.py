"""Figures and numbers for the SWE-bench Verified Mini run (label diff-mini).

Reads data_runs.csv, data_nodes.csv and data_tasks.csv from this folder (copies of the rows in
analysis/*.csv plus plan facts per task) and writes fig1..fig6 to figures/.
Usage: python make_figures_mini.py [data folder]      Needs: pandas, numpy, matplotlib
"""
import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import ListedColormap
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

HERE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
OUT = HERE / "figures"
OUT.mkdir(exist_ok=True)
plt.rcParams.update({"font.size": 11, "axes.labelsize": 11, "axes.titlesize": 11, "axes.titlelocation": "left",
                     "xtick.labelsize": 9, "ytick.labelsize": 9, "legend.fontsize": 10, "legend.frameon": False,
                     "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 300, "savefig.bbox": "tight"})
TOP = ["sequential", "parallel", "overparallel"]
LAB = ["Sequential", "Parallel", "Overparallel"]
C = {"sequential": "#4C5B6B", "parallel": "#2F7FB8", "overparallel": "#C8611A"}
MK = {"sequential": "o", "parallel": "s", "overparallel": "^"}
PRICE = (0.12, 0.48, 0.0024)          # USD per 1M input / output / cached tokens, Zen, 2026-12-22 (60% off)
rng = np.random.default_rng(1)


def ci(v, stat=np.mean, b=20000):
    """95% bootstrap interval; v holds one value per task, so tasks are resampled, not runs."""
    v = np.asarray(v, float)
    return np.percentile(stat(v[rng.integers(0, len(v), (b, len(v)))], axis=1), [2.5, 97.5])


R = pd.read_csv(HERE / "data_runs.csv")
R = R[R.planner_label == "diff-mini"].copy()
N = pd.read_csv(HERE / "data_nodes.csv")
T = pd.read_csv(HERE / "data_tasks.csv")
R = R.merge(T.drop(columns=["n_nodes"]).rename(columns={"gold_files": "n_gold_files"}), on="task")
R["ok"] = (R.mech_swebench_resolved.astype(str) == "True").astype(int)   # FAIL_TO_PASS and PASS_TO_PASS
R["cost"] = (R.exec_input_tokens * PRICE[0] + R.exec_output_tokens * PRICE[1] + R.exec_cache_read * PRICE[2]) / 1e6
A = R.pivot_table(index="task", columns="topology", values="ok", aggfunc="sum")[TOP]


def save(fig, name):
    fig.savefig(OUT / name)
    plt.close(fig)


# 1 resolve rate -------------------------------------------------------------
fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.3), layout="constrained")
for i, t in enumerate(TOP):
    v = A[t].values / 3 * 100
    m, (lo, hi) = v.mean(), ci(v)
    print(f"resolve {t}: {m:.1f} [{lo:.1f}, {hi:.1f}]")
    a.errorbar(i, m, yerr=[[m - lo], [hi - m]], fmt=MK[t], color=C[t], ms=9, capsize=4, lw=1.6)
    a.annotate(f"{m:.0f}%", (i, m), xytext=(10, -4), textcoords="offset points")
a.set_xticks(range(3), LAB)
a.set(xlim=(-.5, 2.6), ylim=(0, 100), ylabel="Runs resolved (%), 95% interval", title="Resolve rates are nearly the same")
for i, t in enumerate(TOP[1:]):
    v = (A[t] - A.sequential).values / 3 * 100
    m, (lo, hi) = v.mean(), ci(v)
    print(f"difference {t} - sequential: {m:.1f} [{lo:.1f}, {hi:.1f}]")
    b.errorbar(m, 1 - i, xerr=[[m - lo], [hi - m]], fmt=MK[t], color=C[t], ms=9, capsize=4, lw=1.6)
    b.annotate(f"{m:+.1f}".replace("-", "\u2212"), (m, 1 - i), xytext=(0, 10), textcoords="offset points", ha="right")
b.axvline(0, color="#888888", lw=1, ls="--", zorder=0)
b.set_yticks([1, 0], LAB[1:])
b.set(ylim=(-.6, 1.6), xlim=(-12, 6), xlabel="Difference from sequential\n(percentage points, 95% interval)",
      title="Neither differs clearly from sequential")
save(fig, "fig1_resolve_rate.png")

# 2 task map -----------------------------------------------------------------
fig, ax = plt.subplots(2, 1, figsize=(7.2, 4.2), layout="constrained")
cm = ListedColormap(["#C9CED4", "#F3C78B", "#8FBBD9", "#1F5F8F"])
for q, pj, nm in zip(ax, ["django", "sphinx"], ["Django (25 tasks)", "Sphinx (25 tasks)"]):
    M = A[A.index.str.startswith(pj)].copy()
    M["s"] = M.sum(axis=1)
    M = M.sort_values(["s", "sequential", "overparallel"], ascending=False)[TOP]
    q.imshow(M.T.values, cmap=cm, vmin=-.5, vmax=3.5, aspect="auto")
    for (j, i), v in np.ndenumerate(M.values):
        q.text(j, i, v, ha="center", va="center", fontsize=9, color="white" if v == 3 else "black")
    q.set_xticks(range(len(M)), [s.split("-")[-1] for s in M.index], rotation=90)
    q.set_yticks(range(3), LAB)
    q.set_title(nm)
    q.spines[:].set_visible(False)
    q.set_xticks(np.arange(-.5, len(M)), minor=True)
    q.set_yticks(np.arange(-.5, 3), minor=True)
    q.grid(which="minor", color="white", lw=2)
    q.tick_params(which="both", length=0)
fig.supxlabel("SWE-bench task number  \u00b7  cell = repetitions resolved out of 3", fontsize=10)
save(fig, "fig2_task_map.png")

# 3 conflicts ----------------------------------------------------------------
fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.5), layout="constrained", width_ratios=[1, 1.1])
lab = ["Overparallel schedule\ndiffers from sequential", "Parallel schedule\ndiffers from sequential",
       "Any topology gives a\ndifferent result", "Two nodes plan to\nwrite the same file"]
val = [int((T.schedule_over != T.schedule_seq).sum()), int((~T.same_schedule).sum()),
       int((A.max(axis=1) != A.min(axis=1)).sum()), int((T.n_multi_writer_files > 0).sum())]
print("tasks:", dict(zip([x.replace("\n", " ") for x in lab], val)))
a.barh(range(4), val, color=["#A9B2BB"] * 3 + ["#C8611A"], height=.62)
a.invert_yaxis()
a.set_yticks(range(4), lab)
a.set(xlim=(0, 58), xlabel="Tasks (of 50)", title="Little room for conflicts")
for i, v in enumerate(val):
    a.text(v + 1, i, v, va="center", fontsize=10)
sg = [("premature_reads", "Read before\nupstream finished"), ("stale_reads", "Read an\nold file"), ("lost_updates", "Lost\nupdate")]
for k, t in enumerate(TOP):
    n = [int((R[R.topology == t][s] > 0).sum()) for s, _ in sg]
    print("runs with signal", t, n)
    x = np.arange(3) + (k - 1) * .27
    b.bar(x, np.array(n) / 1.5, .25, color=C[t], label=LAB[k], hatch=["", "//", ""][k], edgecolor="white", lw=0)
    for xx, y in zip(x, np.array(n) / 1.5):
        b.text(xx, y + 2, f"{y:.0f}" if y == 0 or y >= 1 else f"{y:.1f}", ha="center", fontsize=9)
b.set_xticks(range(3), [s for _, s in sg])
b.set(ylim=(0, 138), ylabel="Runs with the signal (%)", title="Lost updates are rare")
b.legend(loc="upper right")
save(fig, "fig3_conflicts.png")

# 4 time, tokens, cost -------------------------------------------------------
fig, ax = plt.subplots(1, 3, figsize=(7.2, 3.5), layout="constrained", sharey=True)
for q, (c, nm) in zip(ax, [("execute_wall_s", "Execution time"), ("exec_output_tokens", "Output tokens"), ("cost", "Token cost")]):
    M = R.pivot_table(index="task", columns="topology", values=c, aggfunc="median")
    for k, t in enumerate(TOP[1:]):
        r = np.sort((M[t] / M.sequential).values)
        q.plot(k - .18 + np.tile([-.12, -.04, .04, .12], 13)[:len(r)], r, MK[t], ms=3.2, color=C[t], alpha=.45, mec="none")
        m, (lo, hi) = np.exp(np.median(np.log(r))), np.exp(ci(np.log(r), np.median))
        print(f"{nm}, {t} / sequential: {m:.2f} [{lo:.2f}, {hi:.2f}]")
        q.errorbar(k + .2, m, yerr=[[m - lo], [hi - m]], fmt=MK[t], ms=8, color=C[t], capsize=4, lw=1.6)
        q.text(k + .2, .17, f"{m:.2f}\u00d7", ha="center", fontsize=10)
    q.axhline(1, color="#888888", lw=1, ls="--", zorder=0)
    q.set_yscale("log")
    q.set_title(nm)
    q.set_xticks([0, 1], ["Parallel", "Over-\nparallel"])
    q.set_xlim(-.5, 1.5)
ax[0].set_ylim(.14, 4.5)
ax[0].yaxis.set_major_locator(FixedLocator([.25, .5, 1, 2, 4]))
ax[0].yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}\u00d7"))
ax[0].yaxis.set_minor_locator(FixedLocator([]))
ax[0].yaxis.set_minor_formatter(NullFormatter())
ax[0].set_ylabel("Relative to sequential (= 1\u00d7)")
save(fig, "fig4_time_cost.png")

# 5 failures -----------------------------------------------------------------
unusable = {r for r, g in N[N.status != "success"].groupby("run")
            if any(not p.startswith("tests/") for w in g.planned_writes.dropna() for p in str(w).split())}
R["reason"] = np.select([R.ok == 1, R.gold_missing_from_plan.notna(), R.run.isin(unusable)], ["resolved", "plan", "diff"], "tests")
ct = pd.crosstab(R.reason, R.topology)[TOP]
print(ct)
fig, q = plt.subplots(figsize=(7.2, 3.1), layout="constrained")
left = np.zeros(3)
for k, l, col, h in [("plan", "Plan leaves out a file the reference fix changes", "#4C5B6B", ""),
                     ("diff", "A worker's code diff was missing or did not apply", "#9DB7CC", "//"),
                     ("tests", "Patch made, but tests fail", "#E3B37D", "")]:
    v = ct.loc[k].values
    q.barh(range(3), v, left=left, color=col, label=l, height=.6, hatch=h, edgecolor="white", lw=0)
    for i, x in enumerate(v):
        q.text(left[i] + x / 2, i, x, ha="center", va="center", color="white" if k == "plan" else "black", bbox=dict(fc=col, ec="none", pad=1.5))
    left += v
for i, x in enumerate(left):
    q.text(x + .8, i, int(x), va="center")
q.set_yticks(range(3), LAB)
q.invert_yaxis()
q.set(xlim=(0, 60), xlabel="Unresolved runs (of 150)", title="In over half of the failed runs, the plan leaves out a file")
fig.legend(loc="outside lower left", ncols=1)
save(fig, "fig5_failures.png")

# 6 subgroups ----------------------------------------------------------------
miss, dj = R.gold_missing_from_plan.notna(), R.task.str.startswith("django")
G = [("Plan covers all reference files", ~miss), ("Plan misses a reference file", miss), None,
     ("Under 15 minutes", R.difficulty == "<15 min fix"), ("15 minutes to 1 hour", R.difficulty == "15 min - 1 hour"),
     ("Over 1 hour", R.difficulty.isin(["1-4 hours", ">4 hours"])), None,
     ("Reference fix: 1 file", R.n_gold_files == 1), ("Reference fix: 2 or 3 files", R.n_gold_files > 1), None,
     ("Django", dj), ("Sphinx", ~dj)]
fig, q = plt.subplots(figsize=(7.2, 5.4), layout="constrained")
y, yt, yl = 0, [], []
for g in G:
    if g is None:
        y += .45
        continue
    for k, t in enumerate(TOP):
        v = R[g[1] & (R.topology == t)].groupby("task").ok.mean().values * 100
        m, (lo, hi) = v.mean(), ci(v)
        q.errorbar(m, y + (k - 1) * .24, xerr=[[m - lo], [hi - m]], fmt=MK[t], color=C[t], ms=6, lw=1.3, capsize=2.5, label=None if yt else LAB[k])
    yt.append(y)
    yl.append(f"{g[0]} (n={len(v)})")
    y += 1
q.set_yticks(yt, yl)
q.invert_yaxis()
q.grid(axis="x", color="#E6E6E6", lw=.8)
q.set_axisbelow(True)
q.set(xlim=(-3, 103), xlabel="Runs resolved (%), 95% interval over tasks", title="Results vary far more by plan and task than by topology")
fig.legend(loc="outside lower center", ncols=3)
save(fig, "fig6_subgroups.png")
