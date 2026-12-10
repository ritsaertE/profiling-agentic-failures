"""Run the whole pipeline for one or more tasks, then collect the metrics.

For every task:
  1. setup     task_setup.py        - skipped if tasks/<id>/ is already set up
  2. gold      task_env.py          - gold check in Docker (cached in env.json)
  3. plan      plan_task.py         - skipped if graphs/<id>.<label>.decomp.txt
                                      exists (the decomposition is reused)
  4. render    render_topologies.py
  5. execute   execute_graph.py     - once per rendered topology; a run whose
                                      runs/<run>/trace.json exists is reused
  6. grade     grade.py --runs <run>  - reused runs are only regraded if
                                      ungraded, if their grading hit an env
                                      error, or with --regrade

Then the metrics of ALL runs in runs/ are (re)collected into analysis/:

  runs.csv    one row per run: phase times, tokens and cost (plan and
              execute), coordination signals, and per deliverable
              (mechanical / emitted) the outcome, F2P/P2P counts and the
              failing tests
  nodes.csv   one row per node per run: time, tokens, status, error, and
              the node's coordination signals; also start_s / end_s (newer
              runs), reads (path<-writer), planned_reads, planned_writes
  diff_pairs.csv  line similarity of the mechanical diffs of every pair of
              runs of the same task (see "Diff metrics" below)
  tests.csv   one row per FAIL_TO_PASS test and per failing PASS_TO_PASS
              test, per run and deliverable, with an error excerpt from the
              test log when one can be found
  invocations.jsonl   one record per task per invocation of this script
                      (phase times, what was reused)
  pipeline_logs/      full console output of every step

Outcome (where it failed), per deliverable, first matching:
  no_output, patch_does_not_apply, conflicts_with_test_patch, env_error,
  no_test_output, not_tested, resolved, f2p_ok_p2p_broken, partial_f2p,
  f2p_all_failing

Coordination signals (candidate reasons, computed from trace.json and the
decomposition; they are correlates, not proven causes):
  node_failed          node status failure (API error, no FILE blocks / no
                       parseable diff, diff did not apply, ...)
  premature_read       the node ran before a declared dependency had output
  stale_read           the node read a file in its original (seed) version,
                       although an ancestor in the plan DID write that file
                       in this run (an ordering/visibility problem)
  upstream_not_written the node read the seed version because the ancestor
                       that should write the file failed or did not write it
                       (a consequence of that node's failure, not of timing)
  undeclared_read      the node read a version written by a node that is not
                       its ancestor in the plan (data flow the plan did not
                       declare)
  lost_update          a file written by one node was overwritten by another
                       (trace overwrite_events, WAW)
  write_missing        the node declared writes but did not write them all
  undeclared_writes    the node emitted FILE blocks (diff runs: a diff) for
                       files outside its declared writes; the executor drops
                       these, so they never reach the workspace (nodes.csv
                       also lists attempted_writes: every FILE block / diff
                       path). Taken from trace.json, or recomputed from
                       nodes/<id>.txt for runs made before execute_graph
                       recorded it
  finish_reason        why the model stopped (stop / length / end_turn /
                       max_tokens / ...), as recorded by execute_graph;
                       empty for runs made before it was recorded
  hit_token_limit      finish_reason is length / max_tokens; for older runs
                       without finish_reason: output_tokens >= the current
                       MAX_TOKENS (a truncation under an older, lower limit
                       is then not seen)
  write_format         how writer nodes had to return their edits: "file"
                       (===FILE=== blocks, the earlier runs) or "diff" (a
                       unified diff, runs named ...--agent-<model>--diff...)
  output_format        what the node's raw output looks like: file_blocks,
                       file_blocks_unterminated (===FILE: without ===END===),
                       malformed_file_blocks (a FILE marker the parser does
                       not accept, e.g. a stray character), diff,
                       fenced_diff (```diff), code_block, text, empty
  no_file_blocks       file runs only. Tag: the node had to write files
                       (declared writes, not the final node), its API call
                       succeeded, but its output contains no parseable
                       ===FILE=== block; output_format says what it produced
                       instead
  no_diff              diff runs only. Same, for a writer node whose output
                       contains no parseable diff
  diff_apply_failed    diff runs only. Declared files whose diff did not
                       apply to the version the node saw (path: reason); the
                       file was left untouched. The node still counts as
                       success if another of its files applied
  diff_fuzzy           diff runs only. Declared files whose diff applied,
                       but not exactly: fuzz (1 trailing whitespace ignored,
                       2 all surrounding whitespace ignored), ambiguous (the
                       context occurs more than once), out_of_order,
                       no_context. Line-number offsets alone are not listed
                       (they are the norm; see write_reports in trace.json)
  output_unterminated  file runs only: the node's output opens more ===FILE:
                       blocks than it closes with ===END=== (typically a
                       truncated output)
  empty_output         the node returned no text although it used output
                       tokens (e.g. a reasoning model spent the whole budget
                       on hidden reasoning). Analysis nodes still count as
                       "success" in trace.json, so this is the only trace of it

Diff metrics (scripts/diff_metrics.py; textual, from files_after/, node
outputs and the gold patch, so ungraded runs get them too):
  Gap 1 (runs.csv): changed_files (files of the mechanical diff),
    mech_lines, gold_files, gold_file_recall,
    gold_files_missed, extra_src_files, gold_line_recall,
    gold_line_jaccard_src, and sim_to_sequential (all files),
    sim_to_sequential_src (source files only), identical_to_sequential
    (vs. the sequential run with the same task, planner, agent and tag).
    diff_pairs.csv: line similarity of every pair of runs of a task.
  Gap 2 (nodes.csv): stale_read_lines (path:lines the node missed),
    stale_lines, premature_missed_bytes (size of the upstream outputs it
    started without), patch_lines / patch_share (changed lines of the
    mechanical diff this node originated), lost_lines (its changes missing
    from the final file after an overwrite), read_hash_mismatch.
  Gap 2 (runs.csv): stale_lines_total, premature_missed_bytes,
    patch_authors, conflicted_patch_share (share of the mechanical diff
    originated by nodes with a premature or stale read),
    lost_update_lines, lost_update_detail.

Usage:
  python scripts/run_task.py <instance_id> [...]
  python scripts/run_task.py <id> --topologies sequential parallel
  python scripts/run_task.py <id> --reps 3          # runs tagged rep1..rep3
  python scripts/run_task.py <id> --mock            # no API calls, no grading
                                                    # (needs an existing plan)
  python scripts/run_task.py --collect-only         # only rebuild analysis/
Options --agent (workers), --planner-agent and --label as in the scripts.
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import diff_metrics

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TASKS = ROOT / "tasks"
GRAPHS = ROOT / "graphs"
RENDERED = GRAPHS / "rendered"
RUNS = ROOT / "runs"
ANALYSIS = ROOT / "analysis"
# same pattern as execute_graph.FILE_BLOCK (not imported: that module needs
# langgraph); used to recompute attempted writes for older runs
FILE_BLOCK = re.compile(r"===FILE: (.*?)===\n(.*?)===END===", re.DOTALL)
PLOGS = ANALYSIS / "pipeline_logs"
LENGTH_REASONS = ("length", "max_tokens")
STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wtext(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def rjson(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ running --

def step(name: str, args: list, log_name: str) -> dict:
    """Run one pipeline script, echo + log its output, time it."""
    cmd = [sys.executable, str(SCRIPTS / args[0])] + args[1:]
    log = PLOGS / f"{STAMP}_{log_name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    print(f"\n--- {name}: {' '.join(args)}", flush=True)
    t0 = time.time()
    with open(log, "w", encoding="utf-8") as lf:
        lf.write(f"$ {' '.join(cmd)}\n")
        p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")
        tail = []
        for line in p.stdout:
            print("    " + line, end="", flush=True)
            lf.write(line)
            tail = (tail + [line.rstrip()])[-15:]
        rc = p.wait()
    secs = round(time.time() - t0, 2)
    print(f"--- {name}: exit {rc}, {secs}s", flush=True)
    return {"name": name, "exit": rc, "seconds": secs,
            "log": str(log.relative_to(ROOT)), "tail": tail}


def is_set_up(task: str) -> bool:
    d = TASKS / task
    return all((d / p).exists() for p in
               ("meta.json", "task_context.md", "repo", "gold/test_patch.diff"))


def env_valid(task: str):
    m = rjson(TASKS / task / "env.json")
    return (m or {}).get("validation", {}).get("valid")


def check_keys(agents, mock):
    if mock:
        return
    sys.path.insert(0, str(SCRIPTS))
    from execute_graph import MODELS, OPENAI_COMPAT_MODELS
    for a in agents:
        need = ("ANTHROPIC_API_KEY" if a in MODELS
                else OPENAI_COMPAT_MODELS[a][1])
        if not os.environ.get(need):
            sys.exit(f"environment variable {need} is not set "
                     f"(needed for agent {a})")


# mirrors execute_graph.WRITE_FORMAT (not imported: that module needs
# langgraph); part of the run name, so diff runs never reuse FILE-block runs
WRITE_FORMAT = "diff"


def run_name(graph: Path, agent: str, mock: bool, tag: str) -> str:
    # mirrors execute_graph.py
    return (f"{graph.stem}--agent-{agent}--{WRITE_FORMAT}"
            + ("--mock" if mock else "") + (f"--{tag}" if tag else ""))


def run_pipeline(task: str, a) -> dict:
    inv = {"task": task, "invoked_at": now_iso(), "label": a.label,
           "agent": a.agent, "planner_agent": a.planner_agent,
           "mock": a.mock, "phases": {}, "runs": []}
    ph = inv["phases"]

    # 1. setup
    if is_set_up(task):
        ph["setup"] = {"reused": True, "seconds": 0}
    else:
        s = step("setup", ["task_setup.py", task, "--no-env"],
                 f"{task}_setup")
        ph["setup"] = {"reused": False, **s}
        if s["exit"] != 0 or not is_set_up(task):
            inv["stopped"] = "setup failed"
            return inv

    # 2. gold check in Docker; before any tokens are spent
    if a.no_tests or a.mock:
        ph["gold_check"] = {"skipped": True, "seconds": 0}
    else:
        cached = env_valid(task) is not None
        s = step("gold check", ["task_env.py", task], f"{task}_gold_check")
        ph["gold_check"] = {"reused": cached, **s, "valid": env_valid(task)}
        if env_valid(task) is not True and not a.allow_invalid_env:
            inv["stopped"] = ("gold check not valid (see "
                              f"tasks/{task}/env.json); use "
                              "--allow-invalid-env to run anyway")
            return inv

    # 3. plan (reused when a decomposition exists)
    decomp = GRAPHS / f"{task}.{a.label}.decomp.txt"
    if decomp.exists():
        ph["plan"] = {"reused": True, "seconds": 0}
    else:
        s = step("plan", ["plan_task.py", task, "--label", a.label,
                          "--agent", a.planner_agent], f"{task}_plan")
        ph["plan"] = {"reused": False, **s}
        if s["exit"] != 0 or not decomp.exists():
            inv["stopped"] = "planning failed"
            return inv

    # 4. render (all decompositions; deterministic)
    s = step("render", ["render_topologies.py"], f"{task}_render")
    ph["render"] = s
    graphs = sorted(RENDERED.glob(f"{task}.{a.label}.*.json"))
    if a.topologies:
        graphs = [g for g in graphs if g.stem.split(".")[2] in a.topologies]
    if s["exit"] != 0 or not graphs:
        inv["stopped"] = "render failed or no matching topologies"
        return inv

    # 5. execute + 6. grade, per topology (and repetition)
    tags = ([""] if a.reps == 1 else [f"rep{i}" for i in
                                       range(1, a.reps + 1)])
    for g in graphs:
        for tag in tags:
            name = run_name(g, a.agent, a.mock, tag)
            rdir = RUNS / name
            rec = {"run": name, "topology": g.stem.split(".")[2], "tag": tag}
            if (rdir / "trace.json").exists():
                rec["execute"] = {"reused": True, "seconds": 0}
            elif rdir.exists():
                # execute_graph.py does not clear an existing run dir, so
                # stale files_after/ would be graded as this run's output
                rec["execute"] = {"skipped": "incomplete run dir exists; "
                                  "delete it to rerun"}
                print(f"\n!!! {name}: incomplete run directory without "
                      "trace.json - delete it to rerun this topology")
                inv["runs"].append(rec)
                continue
            else:
                args = ["execute_graph.py", str(g.relative_to(ROOT)),
                        "--agent", a.agent]
                if a.mock:
                    args.append("--mock")
                if tag:
                    args += ["--tag", tag]
                rec["execute"] = step("execute", args, f"{name}_execute")
            prev_grade = next((r for r in (rjson(RUNS / "grades.json") or [])
                               if r.get("run") == name), None)
            graded_ok = (prev_grade is not None and not str(
                prev_grade.get("tests", "")).startswith("env error")
                and (a.no_tests or prev_grade.get("gold_check")))
            if a.mock or not (rdir / "trace.json").exists():
                rec["grade"] = {"skipped": True, "seconds": 0}
            elif graded_ok and not a.regrade and rec["execute"].get("reused"):
                rec["grade"] = {"reused": True, "seconds": 0}
            else:
                gargs = ["grade.py", "--runs", name]
                if a.no_tests:
                    gargs.append("--no-tests")
                rec["grade"] = step("grade", gargs, f"{name}_grade")
            if rdir.exists():
                prev = rjson(rdir / "pipeline.json") or {}
                prev.setdefault("history", []).append({
                    "invoked_at": inv["invoked_at"],
                    "setup_s": ph["setup"].get("seconds"),
                    "gold_check_s": ph.get("gold_check", {}).get("seconds"),
                    "plan_s": ph["plan"].get("seconds"),
                    "plan_reused": ph["plan"].get("reused"),
                    "render_s": ph["render"]["seconds"],
                    "execute_s": rec["execute"].get("seconds"),
                    "execute_reused": rec["execute"].get("reused", False),
                    "grade_s": rec["grade"].get("seconds")})
                wtext(rdir / "pipeline.json", json.dumps(prev, indent=2))
            inv["runs"].append(rec)
    return inv


# --------------------------------------------------------------- collecting --

def ancestors(nodes: list) -> dict:
    deps = {n["id"]: set(n.get("deps", [])) for n in nodes}
    memo = {}

    def anc(i):
        if i not in memo:
            memo[i] = set()
            for d in deps.get(i, ()):
                memo[i] |= {d} | anc(d)
        return memo[i]
    return {i: anc(i) for i in deps}


def output_format(txt) -> str:
    """Coarse shape of a node's raw output (see the docstring)."""
    if txt is None:
        return "missing"
    if not txt.strip():
        return "empty"
    if FILE_BLOCK.search(txt):
        return "file_blocks"
    if "===FILE:" in txt and "===END===" not in txt:
        return "file_blocks_unterminated"
    if "FILE:" in txt and "===" in txt:
        return "malformed_file_blocks"
    fenced = re.search(r"^\s*```", txt, re.MULTILINE)
    if re.search(r"^(diff --git |--- \S|\+\+\+ \S|@@ )", txt, re.MULTILINE):
        return "fenced_diff" if fenced else "diff"
    return "code_block" if fenced else "text"


def node_signals(graph: dict, trace: dict, max_tokens: int,
                 run_dir: Path, versions=None) -> dict:
    nodes = graph["nodes"]
    spec = {n["id"]: n for n in nodes}
    anc = ancestors(nodes)
    writers_of = {}
    for n in nodes:
        for p in n.get("writes", []):
            writers_of.setdefault(p, set()).add(n["id"])
    wave = {nid: i for i, w in enumerate(graph.get("schedule", []))
            for nid in w}
    ow = trace.get("overwrite_events", [])
    diff_run = trace.get("write_format") == "diff"
    wrote = {r["node"]: set(r.get("files_written", []))
             for r in trace.get("nodes", []) if r.get("status") == "success"}
    out = {}
    for rec in trace.get("nodes", []):
        nid = rec["node"]
        s = spec.get(nid, {})
        stale, upstream, undeclared, notfound = [], [], [], []
        for r in rec.get("reads", []):
            p, w = r["path"], r.get("writer")
            if w is None:
                notfound.append(p)
            elif w == "__seed__":
                planned = writers_of.get(p, set()) & anc.get(nid, set())
                if any(p in wrote.get(x, ()) for x in planned):
                    stale.append(p)
                elif planned:
                    upstream.append(p)
            elif w != nid and w not in anc.get(nid, set()):
                undeclared.append(f"{p}<-{w}")
        declared = s.get("writes", []) if nid != graph["final_node"] else []
        written = rec.get("files_written", [])
        unterminated, empty, txt = False, False, None
        try:
            txt = (run_dir / "nodes" / f"{nid}.txt").read_text(
                encoding="utf-8", errors="replace")
            unterminated = (not diff_run
                            and txt.count("===FILE:") > txt.count("===END==="))
            empty = not txt.strip() and rec.get("output_tokens", 0) > 0
        except OSError:
            pass
        # writes outside the plan: recorded by execute_graph since it stores
        # attempted_writes; for older traces recomputed the same way from the
        # node's raw output (successful non-final nodes only, as there)
        if "attempted_writes" in rec:
            attempted = rec["attempted_writes"]
        elif (txt is not None and rec.get("status") == "success"
              and nid != graph["final_node"] and not diff_run):
            attempted = sorted({p for p, _ in FILE_BLOCK.findall(txt)})
        else:
            attempted = []
        undeclared_w = rec.get("undeclared_writes",
                               [p for p in attempted
                                if p not in s.get("writes", [])])
        fmt = output_format(txt)
        err = rec.get("error") or ""
        api_ok = (rec.get("status") == "success"
                  or "no parseable FILE blocks" in err
                  or "no parseable diff" in err
                  or err.startswith("diff did not apply"))
        reports = rec.get("write_reports", [])
        fuzzy = []
        for r in reports:
            notes = [f"{k}={r[k]}" for k in ("fuzz", "ambiguous",
                                             "out_of_order", "no_context")
                     if r.get("applied") and r.get(k)]
            if notes:
                fuzzy.append(f"{r['path']}:{','.join(notes)}")
        finish = rec.get("finish_reason")
        if finish is not None or "finish_reason" in rec:
            hit_limit = finish in LENGTH_REASONS
        else:
            hit_limit = rec.get("output_tokens", 0) >= max_tokens
        gap2 = {}
        if versions is not None:
            planned = {p: writers_of.get(p, set()) & anc.get(nid, set())
                       for p in stale}
            st = diff_metrics.staleness(nid, stale, planned, trace, versions)
            gap2 = {
                "stale_read_lines": [f"{p}:{n}" for p, n in st.items()],
                "stale_lines": sum(st.values()),
                "premature_missed_bytes": diff_metrics.missed_output_bytes(
                    rec.get("missing_deps", []), run_dir),
            }
        out[nid] = {
            "wave": wave.get(nid),
            "is_final": nid == graph["final_node"],
            "deps": s.get("deps", []),
            "premature_read": rec.get("missing_deps", []),
            "stale_read": stale,
            "upstream_not_written": upstream,
            "undeclared_read": undeclared,  # reads; see undeclared_w below
            "read_not_found": notfound,
            "write_missing": [p for p in declared if p not in written]
                             if rec.get("status") == "success" else [],
            "overwrote": [e["path"] for e in ow if e["new_writer"] == nid],
            "overwritten_by": [f"{e['path']}->{e['new_writer']}"
                               for e in ow if e["prev_writer"] == nid],
            "finish_reason": finish or "",
            "hit_token_limit": hit_limit,
            "output_unterminated": unterminated,
            "empty_output": empty,
            "output_format": fmt,
            "write_format": "diff" if diff_run else "file",
            "no_file_blocks": (not diff_run and bool(declared) and api_ok
                               and fmt != "file_blocks"),
            "no_diff": diff_run and bool(declared) and api_ok
                       and not attempted,
            "diff_apply_failed": [f"{r['path']}: {r['error']}"
                                  for r in reports if not r.get("applied")],
            "diff_fuzzy": fuzzy,
            "attempted_writes": attempted,
            "undeclared_writes": undeclared_w,
            **gap2,
        }
    return out


TEST_ERR = re.compile(r"^\s*(?:E\s+)?([\w.]*(?:Error|Exception|Failure)\b.*"
                      r"|assert .*)$")


def error_excerpt(log: str, test: str):
    """Heuristic: the assertion/error line of the test's failure section.

    pytest and sympy print a section '____ <test> ____' with the traceback
    (pytest marks the failing lines with 'E   '); django prints
    'FAIL: <test> (...)' / 'ERROR: ...' blocks. Without such a section, the
    last mention of the test is used (pytest -rA: 'FAILED id - Error: msg')."""
    if not log:
        return None
    key = test
    m = re.match(r"^(\S+) \(", test)          # django: "test_x (mod.Class)"
    if m:
        key = m.group(1)
    elif "::" in test:                        # pytest: "path::test[param]"
        key = test.split("::")[-1]
    lines = log.splitlines()
    heads = [i for i, l in enumerate(lines) if key in l and (
        re.match(r"^_{3,} .* _{3,}$", l.strip())
        or l.startswith(("FAIL:", "ERROR:")))]
    if heads:
        i = heads[0]
        block = []
        for l in lines[i + 1:i + 200]:
            if re.match(r"^_{3,} .* _{3,}$", l.strip()) or l.startswith(
                    ("FAIL:", "ERROR:", "=====")):
                break
            block.append(l)
        marked = [l[1:].strip() for l in block if l.startswith("E ")]
        if marked:  # pytest: the first E-line is the failing assert/error
            return " ".join(marked[:2])[:300]
        for l in block:
            mm = TEST_ERR.match(l)
            if mm:
                return mm.group(1).strip()[:300]
    idx = [i for i, l in enumerate(lines) if key in l]
    if not idx:
        return None
    i = idx[-1]
    if " - " in lines[i] and re.search(r"Error|Exception|assert", lines[i]):
        return lines[i].split(" - ", 1)[1].strip()[:300]
    for l in lines[i + 1:i + 80]:
        mm = TEST_ERR.match(l)
        if mm:
            return mm.group(1).strip()[:300]
    return None


def outcome(d: dict) -> str:
    t = str(d.get("tests", ""))
    if t in ("no workspace", "no patch") or d.get("stage") == 0:
        return "no_output"
    if not d.get("applies"):
        return "patch_does_not_apply"
    if not d.get("test_patch_applies"):
        return "conflicts_with_test_patch"
    if t.startswith("env error"):
        return "env_error"
    if "no test output" in t:
        return "no_test_output"
    if d.get("f2p_total") is None:
        return "not_tested"
    if d.get("resolved"):
        return ("resolved" if d.get("swebench_resolved", True)
                else "f2p_ok_p2p_broken")
    return "partial_f2p" if d.get("f2p_pass") else "f2p_all_failing"


def deliverable(prefix: str, d: dict, run: str, task_f2p: list,
                test_rows: list) -> dict:
    d = d or {}
    row = {f"{prefix}_outcome": outcome(d),
           f"{prefix}_stage": d.get("stage"),
           f"{prefix}_content": d.get("content"),
           f"{prefix}_f2p_pass": d.get("f2p_pass"),
           f"{prefix}_f2p_total": d.get("f2p_total"),
           f"{prefix}_p2p_pass": d.get("p2p_pass"),
           f"{prefix}_p2p_total": d.get("p2p_total"),
           f"{prefix}_resolved": d.get("resolved"),
           f"{prefix}_swebench_resolved": d.get("swebench_resolved"),
           f"{prefix}_apply_error": d.get("apply_error"),
           f"{prefix}_f2p_failed": "", f"{prefix}_p2p_failed": "",
           f"{prefix}_eval_log": d.get("eval_log")}
    # paths in grades.json/summary.json use the OS separator of the
    # machine that wrote them
    summ = rjson(ROOT / d["eval_log"].replace("\\", "/") / "summary.json") \
        if d.get("eval_log") else None
    if summ:
        log = ""
        if summ.get("test_output"):
            try:
                log = (ROOT / summ["test_output"].replace("\\", "/")).read_text(
                    encoding="utf-8", errors="replace")
            except OSError:
                pass
        row[f"{prefix}_f2p_failed"] = " | ".join(summ["f2p_fail"])
        row[f"{prefix}_p2p_failed"] = " | ".join(summ["p2p_fail"])
        for kind, ok, bad in (("F2P", summ["f2p_pass"], summ["f2p_fail"]),
                              ("P2P", [], summ["p2p_fail"])):
            for t in ok:
                test_rows.append({"run": run, "deliverable": prefix,
                                  "kind": kind, "test": t, "passed": True,
                                  "error_excerpt": ""})
            for t in bad:
                test_rows.append({"run": run, "deliverable": prefix,
                                  "kind": kind, "test": t, "passed": False,
                                  "error_excerpt": error_excerpt(log, t)
                                  or ""})
    return row


def collect():
    sys.path.insert(0, str(SCRIPTS))
    import task_env
    try:
        from execute_graph import MAX_TOKENS
    except Exception:
        MAX_TOKENS = 128000
    grades = {r["run"]: r for r in (rjson(RUNS / "grades.json") or [])}
    run_rows, node_rows, test_rows = [], [], []
    gold_cache, mech_by_run = {}, {}
    for rdir in sorted(d for d in RUNS.iterdir() if d.is_dir()):
        trace = rjson(rdir / "trace.json")
        if trace is None:
            continue
        name = rdir.name
        parts = name.split("--")[0].split(".")
        task, label = parts[0], parts[1] if len(parts) > 1 else ""
        extra = name.split("--agent-", 1)[-1].split("--")[1:]
        tag = "--".join(x for x in extra if x not in ("mock", "diff"))
        wfmt = trace.get("write_format", "file")
        graph = rjson(RENDERED / trace.get("graph", "")) or {
            "nodes": [], "final_node": None, "schedule": []}
        plan = rjson(GRAPHS / f"{task}.{label}.decomp.meta.json") or {}
        hist = (rjson(rdir / "pipeline.json") or {}).get("history") or [{}]
        # phase times of the invocation that executed this run; grading
        # time of the latest grading
        pipe = dict(next((h for h in hist if h.get("execute_reused") is False),
                         hist[0]))
        pipe["grade_s"] = next((h.get("grade_s") for h in reversed(hist)
                                if h.get("grade_s")), None)
        spec_of = {n["id"]: n for n in graph.get("nodes", [])}
        repo = TASKS / task / "repo"
        versions = diff_metrics.Versions(rdir, repo)
        sig = node_signals(graph, trace, MAX_TOKENS, rdir, versions)
        nrecs = trace.get("nodes", [])

        # Gap 1: the mechanical diff (textual) and its distance to gold
        inst = rjson(TASKS / task / "swebench_instance.json") or {}
        if task not in gold_cache:
            gold_cache[task] = diff_metrics.parse_patch(inst.get("patch", ""))
        try:
            gtests = set(re.findall(
                r"^diff --git a/(\S+)",
                (TASKS / task / "gold" / "test_patch.diff").read_text(
                    encoding="utf-8"), re.MULTILINE))
        except OSError:
            gtests = set()
        mech = diff_metrics.mechanical_changes(rdir, repo, gtests)
        mech_by_run[name] = mech
        # Gap 2: who originated the mechanical diff, what overwrites lost
        prov = diff_metrics.provenance(mech, trace, versions)
        hash_bad = diff_metrics.read_checks(trace, versions)
        lost = [diff_metrics.lost_update(e, rdir, versions)
                for e in trace.get("overwrite_events", [])]
        total = sum(prov.values())
        for nid, s in sig.items():
            s["patch_lines"] = prov.get(nid, 0)
            s["patch_share"] = round(prov.get(nid, 0) / total, 3) \
                if total else None
            s["lost_lines"] = sum(x["lost"] or 0 for x in lost
                                  if x["prev"] == nid)
            s["read_hash_mismatch"] = hash_bad.get(nid, [])

        for rec in nrecs:
            s = sig.get(rec["node"], {})
            node_rows.append({
                "run": name, "task": task, "topology": trace.get("topology"),
                "agent": trace.get("agent"), "tag": tag,
                "node": rec["node"], "wave": s.get("wave"),
                "is_final": s.get("is_final"),
                "deps": " ".join(s.get("deps", [])),
                "wall_s": rec.get("wall_s"),
                "input_tokens": rec.get("input_tokens"),
                "cache_read_tokens": rec.get("cache_read_tokens"),
                "output_tokens": rec.get("output_tokens"),
                "cost_usd": rec.get("cost_usd"),
                "status": rec.get("status"), "error": rec.get("error") or "",
                "files_written": " ".join(rec.get("files_written", [])),
                # recorded start/end (newer traces); the viewer reconstructs
                # them from the schedule when empty
                "start_s": rec.get("started_s"),
                "end_s": rec.get("finished_s"),
                "reads": " ".join(f"{r['path']}<-{r['writer']}"
                                  for r in rec.get("reads", [])
                                  if r.get("writer")),
                "planned_reads": " ".join(spec_of.get(rec["node"], {})
                                          .get("reads", [])),
                "planned_writes": " ".join(spec_of.get(rec["node"], {})
                                           .get("writes", [])),
                **{k: (" | ".join(v) if k == "diff_apply_failed"
                       else " ".join(v) if isinstance(v, list) else v)
                   for k, v in s.items()
                   if k not in ("wave", "is_final", "deps")}})

        def count(key):
            return sum(len(s.get(key, [])) for s in sig.values())
        row = {
            "run": name, "task": task, "planner_label": label,
            "topology": trace.get("topology"), "agent": trace.get("agent"),
            "tag": tag, "mock": trace.get("mock"),
            "write_format": wfmt,
            "n_nodes": len(nrecs),
            "plan_wall_s": plan.get("wall_s"),
            "plan_input_tokens": plan.get("input_tokens"),
            "plan_cache_read": plan.get("cache_read"),
            "plan_output_tokens": plan.get("output_tokens"),
            "plan_cost_usd": plan.get("cost_usd"),
            "plan_finish_reason": plan.get("finish_reason"),
            "setup_s": pipe.get("setup_s"),
            "gold_check_s": pipe.get("gold_check_s", pipe.get("env_s")),
            "render_s": pipe.get("render_s"),
            "execute_wall_s": trace.get("wall_s"),
            "node_time_sum_s": round(sum(r.get("wall_s", 0)
                                         for r in nrecs), 2),
            "exec_input_tokens": sum(r.get("input_tokens", 0) for r in nrecs),
            "exec_cache_read": sum(r.get("cache_read_tokens", 0)
                                   for r in nrecs),
            "exec_output_tokens": sum(r.get("output_tokens", 0)
                                      for r in nrecs),
            "exec_cost_usd": trace.get("total_cost_usd"),
            "grade_s": pipe.get("grade_s"),
            "nodes_failed": " | ".join(
                f"{r['node']}: {r.get('error')}" for r in nrecs
                if r.get("status") != "success"),
            "premature_reads": count("premature_read"),
            "stale_reads": count("stale_read"),
            "upstream_not_written": count("upstream_not_written"),
            "undeclared_reads": count("undeclared_read"),
            "lost_updates": len(trace.get("overwrite_events", [])),
            "write_missing": count("write_missing"),
            "nodes_hit_token_limit": " ".join(
                n for n, s in sig.items() if s.get("hit_token_limit")),
            "nodes_output_unterminated": " ".join(
                n for n, s in sig.items() if s.get("output_unterminated")),
            "nodes_empty_output": " ".join(
                n for n, s in sig.items() if s.get("empty_output")),
            # finish reasons as node:reason (empty for older runs)
            "finish_reasons": " ".join(
                f"{n}:{s['finish_reason']}" for n, s in sig.items()
                if s.get("finish_reason")),
            "nodes_no_file_blocks": " ".join(
                f"{n}:{s['output_format']}" for n, s in sig.items()
                if s.get("no_file_blocks")),
            "nodes_no_diff": " ".join(
                f"{n}:{s['output_format']}" for n, s in sig.items()
                if s.get("no_diff")),
            "diff_apply_failures": count("diff_apply_failed"),
            "diff_fuzzy_files": count("diff_fuzzy"),
            "planned_files": " ".join(sorted({
                p for n in graph.get("nodes", [])
                if n["id"] != graph.get("final_node")
                for p in n.get("writes", [])})),
            # Gap 1
            **diff_metrics.gold_metrics(mech, gold_cache[task]),
            # Gap 2
            "stale_lines_total": sum(s.get("stale_lines", 0)
                                     for s in sig.values()),
            "premature_missed_bytes": sum(s.get("premature_missed_bytes", 0)
                                          for s in sig.values()),
            "patch_authors": " ".join(f"{n}:{k}" for n, k in
                                      prov.most_common()),
            "conflicted_patch_share": (round(sum(
                prov.get(n, 0) for n, s in sig.items()
                if s.get("premature_read") or s.get("stale_read"))
                / total, 3) if total else None),
            "lost_update_lines": (sum(x["lost"] or 0 for x in lost)
                                  if lost else None),
            "lost_update_detail": " | ".join(
                f"{x['path']}:{x['prev']}->{x['new']} lost={x['lost']}/"
                f"{x['of']} identical={x['identical']}" for x in lost),
            "read_hash_mismatches": sum(len(v) for v in hash_bad.values()),
        }
        g = grades.get(name)
        row["graded"] = g is not None
        # the task's current gold check (task-level, so read it from
        # tasks/<id>/env.json rather than from a possibly older grade)
        row["gold_check"] = task_env.status(task)
        if g:
            f2p = (rjson(TASKS / task / "swebench_instance.json")
                   or {}).get("FAIL_TO_PASS", [])
            row.update(deliverable("mech", g, name, f2p, test_rows))
            row.update(deliverable("emit", g.get("emitted"), name, f2p,
                                   test_rows))
        run_rows.append(row)

    # Gap 1 across topologies: every pair of runs of the same task and
    # planner (all agents and tags), plus each run vs. its sequential twin
    pair_rows = []
    key = {r["run"]: (r["task"], r["planner_label"]) for r in run_rows}
    info = {r["run"]: r for r in run_rows}
    names = sorted(mech_by_run)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if key[a] != key[b]:
                continue
            ra, rb = info[a], info[b]
            pair_rows.append({
                "task": ra["task"], "planner_label": ra["planner_label"],
                "run_a": a, "run_b": b,
                "topology_a": ra["topology"], "topology_b": rb["topology"],
                "agent_a": ra["agent"], "agent_b": rb["agent"],
                "tag_a": ra["tag"], "tag_b": rb["tag"],
                "write_format_a": ra["write_format"],
                "write_format_b": rb["write_format"],
                "outcome_a": ra.get("mech_outcome", "ungraded"),
                "outcome_b": rb.get("mech_outcome", "ungraded"),
                **diff_metrics.similarity(mech_by_run[a], mech_by_run[b])})
    for r in run_rows:
        twin = next((x for x in run_rows if x["topology"] == "sequential"
                     and (x["task"], x["planner_label"], x["agent"],
                          x["tag"], x["mock"], x["write_format"])
                     == (r["task"], r["planner_label"], r["agent"],
                         r["tag"], r["mock"], r["write_format"])), None)
        if twin is None or twin is r:
            same = 1.0 if twin is r else None
            r["sim_to_sequential"] = r["sim_to_sequential_src"] = same
            r["identical_to_sequential"] = True if twin is r else None
            continue
        sim = diff_metrics.similarity(mech_by_run[r["run"]],
                                      mech_by_run[twin["run"]])
        r["sim_to_sequential"] = sim["line_jaccard"]
        r["sim_to_sequential_src"] = sim["line_jaccard_src"]
        r["identical_to_sequential"] = sim["identical"]

    def write_csv(path, rows):
        cols = []
        for r in rows:
            cols += [c for c in r if c not in cols]
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({k: ("" if v is None else v)
                            for k, v in r.items()})
    write_csv(ANALYSIS / "runs.csv", run_rows)
    write_csv(ANALYSIS / "nodes.csv", node_rows)
    write_csv(ANALYSIS / "tests.csv", test_rows)
    write_csv(ANALYSIS / "diff_pairs.csv", pair_rows)
    return run_rows


def print_summary(rows, names=None):
    rows = [r for r in rows if names is None or r["run"] in names]
    if not rows:
        return
    print("\n" + "=" * 78)
    hdr = (f"{'run':<52} {'exec_s':>7} {'out_tok':>8} {'$':>6} "
           f"{'mech':<20} {'F2P':>5}  signals")
    print(hdr)
    for r in rows:
        f2p = (f"{r.get('mech_f2p_pass')}/{r.get('mech_f2p_total')}"
               if r.get("mech_f2p_total") is not None else "-")
        sig = [f"{k}={r[k]}" for k in ("premature_reads", "stale_reads",
                                       "upstream_not_written",
                                       "undeclared_reads", "lost_updates",
                                       "write_missing") if r.get(k)]
        if r.get("nodes_failed"):
            sig.append("node_failed")
        if r.get("nodes_hit_token_limit"):
            sig.append("token_limit")
        if r.get("nodes_output_unterminated"):
            sig.append("truncated_output")
        if r.get("nodes_empty_output"):
            sig.append(f"empty_output={len(r['nodes_empty_output'].split())}")
        if r.get("nodes_no_file_blocks") or r.get("nodes_no_diff"):
            sig.append("no_edit_output")
        if r.get("diff_apply_failures"):
            sig.append(f"diff_apply_failed={r['diff_apply_failures']}")
        print(f"{r['run'][:52]:<52} {r['execute_wall_s'] or 0:>7.0f} "
              f"{r['exec_output_tokens']:>8} "
              f"{(r['exec_cost_usd'] or 0):>6.3f} "
              f"{r.get('mech_outcome', 'ungraded'):<20} {f2p:>5}  "
              f"{', '.join(sig)}")
        if r.get("mech_f2p_failed"):
            print(f"{'':<52}   failing: {r['mech_f2p_failed'][:120]}")
    print("details: analysis/runs.csv, nodes.csv, tests.csv")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tasks", nargs="*", help="SWE-bench instance ids")
    ap.add_argument("--agent", default="opencode",
                    help="worker agent for execute_graph.py")
    ap.add_argument("--planner-agent", default="opencode",
                    help="agent for plan_task.py (only used if no "
                         "decomposition exists yet)")
    ap.add_argument("--label", default="deepseek",
                    help="decomposition label: graphs/<id>.<label>.*")
    ap.add_argument("--topologies", nargs="*", default=None,
                    help="only these (default: every rendered topology)")
    ap.add_argument("--reps", type=int, default=1,
                    help="repetitions per topology (>1: tags rep1..repN)")
    ap.add_argument("--mock", action="store_true",
                    help="mock agents; no API calls, no grading. Needs an "
                         "existing decomposition (planning has no mock)")
    ap.add_argument("--no-tests", action="store_true",
                    help="no Docker: skip the gold check and the test runs")
    ap.add_argument("--allow-invalid-env", action="store_true",
                    help="run even if the task's gold check is not valid")
    ap.add_argument("--regrade", action="store_true",
                    help="grade reused runs again (default: only ungraded "
                         "runs and runs whose grading hit an env error)")
    ap.add_argument("--collect-only", action="store_true",
                    help="only rebuild analysis/ from existing runs")
    a = ap.parse_args()

    if a.collect_only:
        print_summary(collect())
        return
    if not a.tasks:
        ap.error("give one or more instance ids (or --collect-only)")
    unplanned = [t for t in a.tasks
                 if not (GRAPHS / f"{t}.{a.label}.decomp.txt").exists()]
    if a.mock and unplanned:
        # plan_task.py has no mock mode: planning would be a real API call
        sys.exit("--mock makes no API calls, but planning has no mock mode "
                 f"and these tasks have no {a.label} decomposition yet: "
                 f"{', '.join(unplanned)}. Run once without --mock (or run "
                 "plan_task.py) first.")
    check_keys({a.agent} | ({a.planner_agent} if unplanned else set()),
               a.mock)

    names = set()
    for task in a.tasks:
        print(f"\n######## {task}")
        inv = run_pipeline(task, a)
        with open(ANALYSIS / "invocations.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(inv) + "\n")
        if inv.get("stopped"):
            print(f"\n!!! {task}: stopped - {inv['stopped']}")
        names |= {r["run"] for r in inv["runs"]}
    print_summary(collect(), names)


if __name__ == "__main__":
    ANALYSIS.mkdir(exist_ok=True)
    main()
