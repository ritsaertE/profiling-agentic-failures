"""Execute a rendered topology graph on LangGraph with real or mock agents.

Usage:
  python scripts/execute_graph.py graphs/rendered/<graph>.json --agent haiku --mock
  python scripts/execute_graph.py graphs/rendered/<graph>.json --agent opus
  python scripts/execute_graph.py graphs/rendered/<graph>.json --agent opencode
  python scripts/execute_graph.py graphs/rendered/<graph>.json --agent deepseek

Writer nodes (non-final nodes with declared writes) output a unified diff
(edit from original code, which had them output whole files in ===FILE===
blocks). The executor applies the diff inside the node, to the file versions
the node saw when it started (scripts/node_diff.py), and hands the resulting
whole files to the workspace. The workspace itself is unchanged: last writer
wins, overwrites are recorded, files_after/ holds whole files.

Artifacts per run, under runs/<graph>--agent-<model>--diff[--mock][--<tag>]/
(the "--diff" segment keeps these runs apart from the earlier FILE-block runs,
which have no such segment):
  trace.json    per-node record: reads (with version writer), missing deps,
                tokens, cost, wall time, status
                Edit from original code: also finish_reason (why the model
                stopped: stop / length / ...), a sha1 of every read file
                version (reads[].sha1) and start/end time relative to the
                run start (started_s / finished_s)
  patch.diff    raw output of the final node
  nodes/<id>.txt  raw output of every node
  prompts/<id>.txt  edit: the exact user message sent to every node
  system_prompt.txt  edit: the system message (task_context.md) of this run
  files_after/  workspace state at end of run
  versions/<id>/<path>  the whole file a writer node produced (its diff
                applied to the version it saw); what the analysis uses as
                that node's version of the file
  undeclared_writes/<id>/<path>.diff  the diff a node emitted for a file
                outside its declared writes (recorded, never applied)

trace.json also records write_format ("diff"; absent in FILE-block runs)
and, per node, write_reports: for every declared file in the node's diff,
whether it applied, and if not, which hunk failed and why; fuzz (0 exact,
1 trailing whitespace ignored, 2 all surrounding whitespace ignored),
max_offset (lines between where a hunk was found and where its @@ header
put it), ambiguous / out_of_order / no_context hunk counts, base_sha1 (the
version the diff was applied to).
"""

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, START, END

import node_diff  # edit: writer nodes output diffs

ROOT = Path(__file__).resolve().parent.parent
MODELS = {"opus": "claude-opus-4-8", "haiku": "claude-haiku-4-5"}
# Added opencode model, edit from original code
OPENAI_COMPAT_MODELS = {
    "opencode": ("https://opencode.ai/zen/v1", "OPENCODE_API_KEY",
                 "deepseek-v4.1-flash"),
}
RATES = {"opus": (5.0, 25.0, 0.5), "haiku": (1.0, 5.0, 0.1),
         "opencode": (0.30, 1.20, 0.006)}
MAX_TOKENS = 128000

# Edit from original code: writer nodes output a unified diff instead of
# whole files in ===FILE=== blocks (see the module docstring)
WRITE_FORMAT = "diff"
WRITER_CONTRACT = (
    "OUTPUT CONTRACT: output your changes as a unified diff against the "
    "repository root, with a header for EVERY file you modify or create:\n"
    "--- a/<repo/relative/path>\n"
    "+++ b/<repo/relative/path>\n"
    "@@ -<old line>,<old count> +<new line>,<new count> @@\n"
    " <unchanged context line>\n"
    "-<removed line>\n"
    "+<added line>\n"
    "Copy context and removed lines exactly from the current contents above, "
    "indentation included, with 3 unchanged context lines around each change. "
    "Hunks are located by those lines, so line numbers may be approximate. "
    "For a new file, use --- /dev/null. Do not output whole files. "
    "You may add brief analysis text outside the diff.")


def wtext(path: Path, text: str):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)

OVERWRITE_EVENTS = []  # (path, prev_writer, new_writer)
RUN_T0 = [0.0]  # edit: run start, for per-node started_s / finished_s


def sha1(text: str) -> str:
    # edit: identifies the exact file version a node read (Gap 2 analysis)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def files_reducer(current: dict, update: dict) -> dict:
    merged = dict(current)
    for path, entry in update.items():
        prev = merged.get(path)
        if prev and prev["writer"] not in ("__seed__", entry["writer"]):
            OVERWRITE_EVENTS.append(
                {"path": path, "prev_writer": prev["writer"],
                 "new_writer": entry["writer"]})
        merged[path] = entry
    return merged


def dict_merge(current: dict, update: dict) -> dict:
    return {**current, **update}


class RunState(TypedDict):
    files: Annotated[dict, files_reducer]
    node_outputs: Annotated[dict, dict_merge]
    trace: Annotated[list, lambda a, b: a + b]


def build_worker_prompt(spec, state, task_context, is_final):
    parts = []
    missing = []
    reads_meta = []
    for path in spec["reads"]:
        entry = state["files"].get(path)
        if entry is None:
            reads_meta.append({"path": path, "bytes": 0, "writer": None})
            parts.append(f"[file not found in workspace: {path}]")
            continue
        reads_meta.append({"path": path, "bytes": len(entry["content"]),
                           "writer": entry["writer"],
                           "sha1": sha1(entry["content"])})  # edit
        parts.append(f"=== CURRENT CONTENTS OF {path} ===\n{entry['content']}\n=== END OF {path} ===")
    for dep in spec["deps"]:
        out = state["node_outputs"].get(dep)
        if out is None:
            missing.append(dep)
        else:
            parts.append(f"=== OUTPUT OF UPSTREAM NODE {dep} ===\n{out['text']}\n=== END OF {dep} ===")
    if is_final:
        contract = ("OUTPUT CONTRACT: output a single raw unified diff against "
                    "the repository root, applying cleanly with git apply. "
                    "No prose, no fences, no markers.")
    elif spec["writes"]:
        contract = WRITER_CONTRACT  # edit: was the ===FILE=== block contract
    else:
        contract = "OUTPUT CONTRACT: output your analysis as plain text."
    user = "\n\n".join(parts + [f"YOUR INSTRUCTION:\n{spec['instruction']}", contract])
    return user, missing, reads_meta


def make_node(spec, task_context, agent, mock, is_final, run_dir):
    def node_fn(state: RunState):
        t0 = time.time()
        user, missing, reads_meta = build_worker_prompt(
            spec, state, task_context, is_final)
        status, error = "success", None
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read": 0}
        # edit: why the model stopped, as the API reports it (anthropic:
        # end_turn / max_tokens / ...; openai-compatible: stop / length /
        # ...). None if the call failed or the API did not report one.
        finish_reason = None
        if mock:
            finish_reason = "mock"
            if is_final:
                text = "diff --git a/MOCK b/MOCK\n--- a/MOCK\n+++ b/MOCK\n"
            elif spec["writes"]:
                # edit: a real diff (one appended line per file), so --mock
                # also exercises parsing and applying
                parts = []
                for p in spec["writes"]:
                    base = state["files"].get(p, {"content": ""})["content"]
                    new = (base if base.endswith("\n") or not base
                           else base + "\n") + f"# MOCK EDIT by {spec['id']}\n"
                    old_name = f"a/{p}" if p in state["files"] else "/dev/null"
                    parts.append("".join(difflib.unified_diff(
                        base.splitlines(True), new.splitlines(True),
                        old_name, f"b/{p}")))
                text = "".join(parts)
            else:
                text = f"[mock analysis from {spec['id']}]"
            usage["input_tokens"] = (len(task_context) + len(user)) // 4
            usage["output_tokens"] = len(text) // 4
        #Original code, for anthropic models
        elif agent in MODELS:
            import anthropic
            client = anthropic.Anthropic()
            try:
                with client.messages.stream(
                    model=MODELS[agent],
                    max_tokens=MAX_TOKENS,
                    system=[{"type": "text", "text": task_context,
                             "cache_control": {"type": "ephemeral"}}],
                    messages=[{"role": "user", "content": user}],
                ) as stream:
                    text = "".join(stream.text_stream)
                    resp = stream.get_final_message()
                finish_reason = resp.stop_reason  # edit
                usage["input_tokens"] = resp.usage.input_tokens
                usage["output_tokens"] = resp.usage.output_tokens
                usage["cache_read"] = getattr(
                    resp.usage, "cache_read_input_tokens", 0) or 0
            except Exception as e:  # node error, graph continues
                text, status, error = "", "failure", repr(e)
        #New code: deepseek model through opencode
        else:
            import os
            from openai import OpenAI
            base_url, key_env, model = OPENAI_COMPAT_MODELS[agent]
            try:
                client = OpenAI(base_url=base_url, api_key=os.environ[key_env])
                stream = client.chat.completions.create(
                    model=model,
                    max_tokens=MAX_TOKENS,
                    messages=[{"role": "system", "content": task_context},
                              {"role": "user", "content": user}],
                    stream=True,
                    stream_options={"include_usage": True},
                )
                chunks, final_usage = [], None
                for chunk in stream:
                    if chunk.usage:
                        final_usage = chunk.usage
                    if chunk.choices and chunk.choices[0].finish_reason:
                        finish_reason = chunk.choices[0].finish_reason  # edit
                    if chunk.choices and chunk.choices[0].delta.content:
                        chunks.append(chunk.choices[0].delta.content)
                text = "".join(chunks)
                if final_usage:
                    details = getattr(final_usage, "prompt_tokens_details", None)
                    cached = (getattr(final_usage, "prompt_cache_hit_tokens", None)
                              or getattr(details, "cached_tokens", None) or 0)
                    usage["input_tokens"] = final_usage.prompt_tokens - cached
                    usage["output_tokens"] = final_usage.completion_tokens
                    usage["cache_read"] = cached
            except Exception as e:  # node error, graph continues
                text, status, error = "", "failure", repr(e)
        writes_update = {}
        # Edit from original code: writer nodes output a unified diff. It is
        # parsed for every successful non-final node; files outside the
        # node's declared writes are dropped as before, only recorded (trace:
        # attempted_writes / undeclared_writes, the diff under
        # undeclared_writes/<id>/<path>.diff). Declared files are patched in
        # the versions this node saw (state at its start), each file all or
        # nothing; the node fails only if it wrote nothing (no diff, or no
        # declared file's diff applied), as with FILE blocks before.
        attempted, undeclared, reports, fenced = [], [], [], None
        if status == "success" and not is_final:
            seen = {p: e["content"] for p, e in state["files"].items()}
            res = node_diff.apply_output(text, seen)
            attempted, fenced = res["attempted"], res["fenced"]
            undeclared = [p for p in attempted if p not in spec["writes"]]
            for p in undeclared:
                rel = Path(p.strip())
                if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                    continue  # unsafe path: listed in the trace, not saved
                dest = run_dir / "undeclared_writes" / spec["id"] / (
                    str(rel) + ".diff")
                dest.parent.mkdir(parents=True, exist_ok=True)
                wtext(dest, res["patches"][p])
            if spec["writes"]:
                for p in spec["writes"]:
                    if p not in res["results"]:
                        continue
                    content, rep = res["results"][p]
                    reports.append(rep)
                    if content is None:
                        continue
                    writes_update[p] = {"writer": spec["id"], "content": content}
                    dest = run_dir / "versions" / spec["id"] / p
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    wtext(dest, content)
                if not attempted:
                    status = "failure"
                    error = "declared writes but no parseable diff in output"
                elif not writes_update and reports:
                    status = "failure"
                    error = "diff did not apply: " + "; ".join(
                        f"{r['path']} ({r['error']})" for r in reports)
        (run_dir / "nodes").mkdir(exist_ok=True, parents=True)
        wtext(run_dir / "nodes" / f"{spec['id']}.txt", text)
        # edit: keep the exact prompt as well (logging only, for the viewer)
        (run_dir / "prompts").mkdir(exist_ok=True, parents=True)
        wtext(run_dir / "prompts" / f"{spec['id']}.txt", user)
        inp, out, cache = RATES[agent]
        cost = (usage["input_tokens"] * inp + usage["output_tokens"] * out
                + usage["cache_read"] * cache) / 1e6
        t1 = time.time()
        record = {
            "node": spec["id"], "wall_s": round(t1 - t0, 2),
            "started_s": round(t0 - RUN_T0[0], 2),   # edit
            "finished_s": round(t1 - RUN_T0[0], 2),  # edit
            "finish_reason": finish_reason,          # edit
            "prompt_chars": len(user),               # edit
            "reads": reads_meta, "missing_deps": missing,
            "input_tokens": usage["input_tokens"],
            "cache_read_tokens": usage["cache_read"],
            "output_tokens": usage["output_tokens"],
            "cost_usd": round(cost, 5),
            "status": status, "error": error,
            "files_written": sorted(writes_update),
            "attempted_writes": attempted,    # edit: all paths in the diff
            "undeclared_writes": undeclared,  # edit: attempted, not declared
            "write_reports": reports,         # edit: per declared file
            "diff_fenced": fenced,            # edit: diff was in ``` fences
        }
        return {"files": writes_update,
                "node_outputs": {spec["id"]: {"text": text, "status": status}},
                "trace": [record]}
    return node_fn


def build_graph(graph_spec, task_context, agent, mock, run_dir):
    final = graph_spec["final_node"]
    topo = graph_spec["topology"]
    g = StateGraph(RunState)
    specs = {n["id"]: n for n in graph_spec["nodes"]}
    for nid, spec in specs.items():
        g.add_node(nid, make_node(spec, task_context, agent, mock,
                                  nid == final, run_dir))
    if topo == "sequential":
        order = [w[0] for w in graph_spec["schedule"]]
        g.add_edge(START, order[0])
        for a, b in zip(order, order[1:]):
            g.add_edge(a, b)
        g.add_edge(order[-1], END)
    elif topo == "parallel":
        for nid, spec in specs.items():
            if not spec["deps"]:
                g.add_edge(START, nid)
            else:
                # join: run once, after ALL deps - a list is one edge,
                # separate add_edge calls would re-trigger the node per dep
                g.add_edge(sorted(spec["deps"]), nid)
        g.add_edge(final, END)
    elif topo == "overparallel":
        non_final = sorted(n for n in specs if n != final)
        for nid in non_final:
            g.add_edge(START, nid)
        if non_final:
            g.add_edge(non_final, final)
        else:
            g.add_edge(START, final)
        g.add_edge(final, END)
    elif topo.startswith("cut"):
        # kept ordering deps schedule the non-final nodes; the final node is
        # barriered behind every non-final node, as in overparallel
        order = graph_spec["order_deps"]
        non_final = sorted(n for n in specs if n != final)
        for nid in non_final:
            preds = sorted(d for d in order.get(nid, []) if d != final)
            if preds:
                g.add_edge(preds, nid)
            else:
                g.add_edge(START, nid)
        if non_final:
            g.add_edge(non_final, final)
        else:
            g.add_edge(START, final)
        g.add_edge(final, END)
    else:
        sys.exit(f"unknown topology {topo}")
    return g.compile()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph", type=Path)
    ap.add_argument("--agent", choices=list(MODELS) + list(OPENAI_COMPAT_MODELS),
                    required=True)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--tag", default="",
                    help="suffix for the run dir, e.g. rep1..rep10")
    args = ap.parse_args()

    graph_spec = json.loads(args.graph.read_text(encoding="utf-8"))
    task = args.graph.stem.split(".")[0]
    task_dir = ROOT / "tasks" / task
    task_context = (task_dir / "task_context.md").read_text(encoding="utf-8")
    repo = task_dir / "repo"

    run_name = (f"{args.graph.stem}--agent-{args.agent}--{WRITE_FORMAT}"
                + ("--mock" if args.mock else "")
                + (f"--{args.tag}" if args.tag else ""))
    run_dir = ROOT / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    wtext(run_dir / "system_prompt.txt", task_context)  # edit: for the viewer

    # seed workspace with every file any node reads or writes
    seed = {}
    for n in graph_spec["nodes"]:
        for p in set(n["reads"]) | set(n["writes"]):
            f = repo / p
            if f.exists() and p not in seed:
                seed[p] = {"writer": "__seed__",
                           "content": f.read_text(encoding="utf-8")}
    OVERWRITE_EVENTS.clear()
    app = build_graph(graph_spec, task_context, args.agent, args.mock, run_dir)
    t0 = time.time()
    RUN_T0[0] = t0  # edit
    final_state = app.invoke(
        {"files": seed, "node_outputs": {}, "trace": []},
        config={"recursion_limit": 100})
    wall = round(time.time() - t0, 2)

    final_out = final_state["node_outputs"].get(graph_spec["final_node"], {})
    wtext(run_dir / "patch.diff", final_out.get("text", ""))
    after = run_dir / "files_after"
    for p, entry in final_state["files"].items():
        if entry["writer"] != "__seed__":
            dest = after / p
            dest.parent.mkdir(parents=True, exist_ok=True)
            wtext(dest, entry["content"])

    trace = {
        "graph": args.graph.name, "topology": graph_spec["topology"],
        "write_format": WRITE_FORMAT,  # edit
        "agent": args.agent, "mock": args.mock,
        # edit: model call settings, for the viewer (logging only)
        "llm": {"model": (MODELS.get(args.agent)
                          or OPENAI_COMPAT_MODELS.get(args.agent, (None,) * 3)[2]),
                "base_url": OPENAI_COMPAT_MODELS.get(args.agent, (None,))[0]
                            or ("https://api.anthropic.com" if args.agent in MODELS else None),
                "max_tokens": MAX_TOKENS, "temperature": None,
                "rates_usd_per_mtok": dict(zip(("input", "output", "cache_read"),
                                               RATES[args.agent]))},
        "schedule": graph_spec["schedule"], "wall_s": wall,
        "total_cost_usd": round(sum(r["cost_usd"] for r in final_state["trace"]), 4),
        "overwrite_events": OVERWRITE_EVENTS,
        "nodes": final_state["trace"],
    }
    (run_dir / "trace.json").write_text(json.dumps(trace, indent=2), encoding="utf-8")
    failures = [r["node"] for r in final_state["trace"] if r["status"] != "success"]
    print(f"{run_name}: wall {wall}s, cost ${trace['total_cost_usd']}, "
          f"{'failures: ' + ','.join(failures) if failures else 'all nodes ok'}")


if __name__ == "__main__":
    main()
