"""Figures for the overnight runs of 2026-12-15/16 (fig4_repetitions, fig5_causes).
Run from anywhere: python analysis/standup_2026-12-16/make_figures_night.py
Scores come from analysis/runs.csv. Two things are entered by hand below: which runs
failed because of a lost update (each overwritten file version was tested separately),
and the failure cause per task (read from test errors, plans and patches)."""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import Rectangle

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent.parent
INK, MUTED, GRID, ORANGE, BLUE = "#191919", "#666666", "#e4e4e4", "#d9541a", "#257de0"
STEPS = {"high": ("#257de0", "white"), "mid": ("#9cc3f3", INK), "low": ("#e9edf3", INK)}
plt.rcParams.update({"font.size": 12, "text.color": INK})
TOPO = ["sequential", "parallel", "overparallel"]

d = pd.read_csv(ROOT / "analysis/runs.csv")
d = d[(d.planner_label == "diff") & (d.write_format == "diff") & d.tag.fillna("").str.startswith("rep")]
get = lambda task, t, n: d[(d.task == task) & (d.topology == t) & (d.tag == f"rep{n}")].iloc[0]
LOST = {("django__django-16256", "overparallel", n) for n in (1, 3, 4, 5)} | {("django__django-15503", "overparallel", 4)}


def cell(task, t, n):
    r = get(task, t, n)
    if task.endswith("16256"):
        p = int(r.mech_f2p_pass)
        return f"{p}/9", "", "high" if p == 6 else "mid" if p == 3 else "low"
    if r.mech_outcome == "resolved":
        return "fixed", "", "high"
    if r.mech_outcome == "f2p_ok_p2p_broken":
        return "breaks 6", "", "mid"
    return "no edit", "", "low"


f, ax = plt.subplots(1, 2, figsize=(13.3, 5.4))
f.subplots_adjust(left=.1, right=.985, top=.7, bottom=.1, wspace=.06)
heads = {"django__django-16256": ("django-16256: conflict lowers the score", "issue tests passed, out of 9"),
         "django__django-15503": ("django-15503: mostly worker mistakes", "issue fixed, or 6 existing tests broken")}
for a, (task, (h, sub)) in zip(ax, heads.items()):
    for i, t in enumerate(TOPO):
        for n in range(1, 6):
            txt, _, lvl = cell(task, t, n); col, ink = STEPS[lvl]; lost = (task, t, n) in LOST
            a.add_patch(Rectangle((n - .46, -i - .42), .92, .84, facecolor=col, lw=3 if lost else 0, edgecolor=ORANGE if lost else "none", joinstyle="miter"))
            a.text(n, -i + (.1 if lost else 0), txt, ha="center", va="center", fontsize=13, color=ink)
            if lost: a.text(n, -i - .22, "lost update", ha="center", va="center", fontsize=9, color=ink)
    a.set_xlim(.45, 5.55); a.set_ylim(-2.5, .5)
    a.set_xticks(range(1, 6), [f"rep {n}" for n in range(1, 6)]); a.tick_params(length=0, colors=MUTED)
    a.set_yticks([0, -1, -2], [t.capitalize() for t in TOPO] if a is ax[0] else [""] * 3)
    for l in a.get_yticklabels(): l.set_color(INK)
    for s in a.spines.values(): s.set_visible(False)
    a.text(.54, .87, h, fontsize=13.5, weight="bold"); a.text(.54, .64, sub, fontsize=11, color=MUTED)
f.text(.015, .95, "Lost updates break django-16256 in 4 of 5 overparallel runs, but django-15503 in only 1 of 5", fontsize=16, weight="bold", va="center")
f.text(.015, .885, "Same plan, 5 repetitions per topology. Orange outline = the run failed because a good file version was overwritten (checked by testing the overwritten version).", fontsize=11, color=MUTED, va="center")
f.savefig(OUT / "fig4_repetitions.png", dpi=170, facecolor="white"); plt.close(f)

CAUSES = [("Worker wrote wrong code", ["django-10554", "django-11532", "django-15161", "django-15732", "pylint-8898"]),
          ("Plan leaves out a file that needs fixing", ["django-13344", "django-14376", "sympy-14531"]),
          ("Tests need a name the issue never mentions", ["django-12406", "pylint-4551"]),
          ("Plan gap and wrong code", ["sphinx-9461"])]
f, a = plt.subplots(figsize=(13.3, 4.6)); f.subplots_adjust(left=.31, right=.98, top=.76, bottom=.06)
for i, (c, ts) in enumerate(CAUSES):
    a.barh(-i, len(ts), height=.42, color=BLUE)
    a.text(len(ts) + .08, -i, str(len(ts)), va="center", fontsize=13, weight="bold")
    a.text(0, -i - .36, ", ".join(ts), va="center", fontsize=10.5, color=MUTED)
a.set_yticks([-i for i in range(len(CAUSES))], [c for c, _ in CAUSES]); a.set_xticks([]); a.tick_params(length=0)
a.set_xlim(0, 6.2); a.set_ylim(-len(CAUSES) + .4, .45)
for s in ("top", "right", "bottom"): a.spines[s].set_visible(False)
a.spines["left"].set_color(GRID)
f.text(.015, .94, "Without any concurrency, 11 of the 21 new tasks still fail", fontsize=16, weight="bold", va="center")
f.text(.015, .865, "Main cause per task, sequential topology, one run each. Causes were read from test errors, plans and patches.", fontsize=11, color=MUTED, va="center")
f.savefig(OUT / "fig5_causes.png", dpi=170, facecolor="white"); plt.close(f)
