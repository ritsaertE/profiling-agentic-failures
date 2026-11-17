"""Planner: Let an orchestrator decompose a task into sub tasks executable by different agents.

Inputs:  prompts/orchestrator_prompt.txt
         tasks/<task>/task_context.md            
Outputs: graphs/<task>.<label>.decomp.txt        (raw model output)
         graphs/<task>.<label>.decomp.meta.json  (metrics: model, temperature,
                                                  tokens, cost, prompt hash)
         graphs/<task>.<label>.reasoning.txt     (if applicable for this model)

Usage:
  python scripts/plan_task.py <task>
  python scripts/plan_task.py django__django-11099 --label deepseek

A decomposition is a frozen input to every run of the experiment: generate it
once and keep it under version control. Existing files are not overwritten
unless --force is given.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# single source of truth for endpoint, model, prices and token limit
from execute_graph import MAX_TOKENS, OPENAI_COMPAT_MODELS, RATES, wtext

ROOT = Path(__file__).resolve().parent.parent
PROMPT = ROOT / "prompts" / "orchestrator_prompt.txt"
TASKS = ROOT / "tasks"
GRAPHS = ROOT / "graphs"

# render_topologies.py derives (task, label) from the first two dot-separated
# parts of the file name, so a label must not contain dots
LABEL_OK = re.compile(r"^[A-Za-z0-9_-]+$")


def build_prompt(task: str) -> str:
    ctx_path = TASKS / task / "task_context.md"
    if not ctx_path.exists():
        sys.exit(f"missing {ctx_path.relative_to(ROOT)} - run task_setup.py first")
    prompt = PROMPT.read_text(encoding="utf-8").rstrip("\n")
    context = ctx_path.read_text(encoding="utf-8")
    return prompt + "\n" + context


def call_planner(agent: str, prompt: str):
    from openai import OpenAI
    base_url, key_env, model = OPENAI_COMPAT_MODELS[agent]
    if key_env not in os.environ:
        sys.exit(f"environment variable {key_env} is not set")
    client = OpenAI(base_url=base_url, api_key=os.environ[key_env])
    stream = client.chat.completions.create(
        model=model,
        max_tokens=MAX_TOKENS,
        temperature=0.0,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
        stream_options={"include_usage": True},
    )
    chunks, reasoning, final_usage, finish = [], [], None, None
    for chunk in stream:
        if chunk.usage:
            final_usage = chunk.usage
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        if choice.finish_reason:
            finish = choice.finish_reason
        delta = choice.delta
        if delta.content:
            chunks.append(delta.content)
        r = getattr(delta, "reasoning_content", None)
        if r:
            reasoning.append(r)
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read": 0}
    if final_usage:
        details = getattr(final_usage, "prompt_tokens_details", None)
        cached = (getattr(final_usage, "prompt_cache_hit_tokens", None)
                  or getattr(details, "cached_tokens", None) or 0)
        usage["input_tokens"] = final_usage.prompt_tokens - cached
        usage["output_tokens"] = final_usage.completion_tokens
        usage["cache_read"] = cached
    return "".join(chunks), "".join(reasoning), usage, finish, model

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", help="instance id, e.g. django__django-11099")
    ap.add_argument("--agent", choices=list(OPENAI_COMPAT_MODELS),
                    default="opencode")
    ap.add_argument("--label", default="deepseek",
                    help="what to label the decomp file")
    args = ap.parse_args()

    if not LABEL_OK.match(args.label):
        sys.exit(f"label {args.label!r} may only contain letters, digits, "
                 "'-' and '_' (render_topologies.py splits file names on dots)")

    out = GRAPHS / f"{args.task}.{args.label}.decomp.txt"
    meta_path = GRAPHS / f"{args.task}.{args.label}.decomp.meta.json"
    reasoning_path = GRAPHS / f"{args.task}.{args.label}.reasoning.txt"
    if out.exists() and not args.force:
        sys.exit(f"{out.relative_to(ROOT)} exists - decompositions are frozen "
                 "inputs; pass --force to regenerate")

    prompt = build_prompt(args.task)
    prompt_sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    t0 = time.time()
    text, reasoning, usage, finish, model = call_planner(
        args.agent, prompt)
    wall = round(time.time() - t0, 2)

    inp, outp, cache = RATES[args.agent]
    cost = (usage["input_tokens"] * inp + usage["output_tokens"] * outp
            + usage["cache_read"] * cache) / 1e6
    meta = {
        "task": args.task, "label": args.label, "agent": args.agent,
        "model": model, "temperature": 0.0,
        "max_tokens": MAX_TOKENS, "finish_reason": finish,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt_sha256": prompt_sha, "prompt_chars": len(prompt),
        "wall_s": wall, **usage, "cost_usd": round(cost, 5),
        "output_chars": len(text), "reasoning_chars": len(reasoning),
    }
    GRAPHS.mkdir(exist_ok=True)
    wtext(meta_path, json.dumps(meta, indent=2))
    if reasoning:
        wtext(reasoning_path, reasoning)
    if not text.strip():
        # an empty decomp.txt would crash render_topologies.py; record the
        # attempt in the meta file but write no decomposition
        sys.exit(f"empty model output (finish_reason={finish}); "
                 f"see {meta_path.relative_to(ROOT)}")
    wtext(out, text)
    print(f"wrote {out.relative_to(ROOT)}: wall {wall}s, "
          f"{usage['input_tokens']}+{usage['cache_read']} in / "
          f"{usage['output_tokens']} out, ${round(cost, 5)}, "
          f"finish_reason={finish}")
    if finish == "length":
        print("warning: output hit max_tokens and is probably truncated")


if __name__ == "__main__":
    main()
