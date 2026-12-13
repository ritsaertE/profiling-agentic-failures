"""Pull the selected SWE-bench instances, clone their repos at the
base commit, and write a frozen task_context.md per task.

The context file is the single source of truth fed to every harness model and
every executor node. The gold patch and test patch are stored separately under
tasks/<id>/gold/ and must never enter any model context.

After cloning, each task's official SWE-bench evaluation setup (Docker image
+ eval.sh) is fetched and checked against the gold patch (scripts/task_env.py;
needs Docker Desktop running).

Usage:  python scripts/task_setup.py <instance_id> ...
        python scripts/task_setup.py ... --no-env       # skip the Docker check
"""

import json
import subprocess
import sys
from pathlib import Path

from datasets import load_dataset

import task_env

ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = ROOT / "tasks"

TREE_MAX_LINES = 2500  # cap the file listing in the context
EXCLUDE_PARTS = ("locale/", "doc/", "docs/", "examples/", "release/", ".ci/",
                 ".tx/", "data/")  # path prefixes/segments with no planning value


def sh(args, cwd=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"command failed: {' '.join(args)}\n{r.stderr}")
    return r.stdout


def wtext(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# EDIT to originial repo: clone task repository. 
# Clones of previously run tasks from same repo are reused if applicable

def github_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def local_clone_of(repo: str, exclude: Path):
    """tasks/<other>/repo of a task with the same repo, if there is one."""
    for meta in sorted(TASKS_DIR.glob("*/meta.json")):
        d = meta.parent / "repo"
        if d == exclude or not (d / ".git").exists():
            continue
        try:
            if json.loads(meta.read_text(encoding="utf-8")).get("repo") == repo:
                return d
        except ValueError:
            continue
    return None


def has_commit(repo_dir: Path, commit: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"],
                          cwd=repo_dir, capture_output=True).returncode == 0


def ensure_repo(repo: str, commit: str, repo_dir: Path):
    """Make repo_dir a clone of `repo` that contains `commit`: keep an
    existing clone, else clone another task's local copy, else GitHub;
    fetch from GitHub only if the commit is still missing."""
    url = github_url(repo)
    if not (repo_dir / ".git").exists():
        src = local_clone_of(repo, repo_dir)
        if src is not None:
            print(f"  cloning {repo} from the local copy in "
                  f"{src.parent.name} (no download) ...")
            sh(["git", "clone", "--no-checkout", str(src), str(repo_dir)])
            sh(["git", "remote", "set-url", "origin", url], cwd=repo_dir)
        else:
            print(f"  cloning {repo} from {url} ...")
            sh(["git", "clone", "--no-checkout", url, str(repo_dir)])
    if not has_commit(repo_dir, commit):
        print(f"  {commit[:12]} is not in the clone; fetching from {url} ...")
        subprocess.run(["git", "fetch", url, "+refs/heads/*:refs/remotes/origin/*"],
                       cwd=repo_dir, capture_output=True)
        if not has_commit(repo_dir, commit):  # e.g. not on any branch
            subprocess.run(["git", "fetch", url, commit], cwd=repo_dir,
                           capture_output=True)
        if not has_commit(repo_dir, commit):
            sys.exit(f"commit {commit} of {repo} could not be fetched")


def main():
    task_env.ensure_utf8_mode()
    args = sys.argv[1:]
    build_envs = "--no-env" not in args
    instance_ids = [a for a in args if not a.startswith("--")]
    if not instance_ids:
        sys.exit("usage: python scripts/task_setup.py <instance_id> ... [--no-env]")
    print("loading SWE-bench ...")
    ds = load_dataset("princeton-nlp/SWE-bench", split="test")
    by_id = {row["instance_id"]: row for row in ds}

    for iid in instance_ids:
        if iid not in by_id:
            sys.exit(f"instance {iid} not found in SWE-bench")
        row = by_id[iid]
        tdir = TASKS_DIR / iid
        repo_dir = tdir / "repo"
        gold_dir = tdir / "gold"
        gold_dir.mkdir(parents=True, exist_ok=True)

        # clone (or reuse a local clone) + checkout base commit
        ensure_repo(row["repo"], row["base_commit"], repo_dir)
        sh(["git", "checkout", "-f", row["base_commit"]], cwd=repo_dir)
        sh(["git", "clean", "-fdx"], cwd=repo_dir)

        # gold artifacts: for grading reference only, never model-visible
        wtext(gold_dir / "test_patch.diff", row["test_patch"])
        wtext(gold_dir / "tests.json", json.dumps(
                {
                    "FAIL_TO_PASS": json.loads(row["FAIL_TO_PASS"]),
                    "PASS_TO_PASS": json.loads(row["PASS_TO_PASS"]),
                },
                indent=2,
            ))

        # frozen model-visible context: .py files only, junk paths excluded
        tree = [
            p for p in sh(["git", "ls-files"], cwd=repo_dir).splitlines()
            if p.endswith(".py")
            and not any(seg in p for seg in EXCLUDE_PARTS)
        ]
        shown = tree[:TREE_MAX_LINES]
        omitted = len(tree) - len(shown)
        tree_block = "\n".join(shown) + (
            f"\n... ({omitted} more files omitted)" if omitted > 0 else ""
        )

        context = (
            f"# Task: {iid}\n\n"
            f"Repository: {row['repo']} @ {row['base_commit']}\n\n"
            f"## Problem statement\n\n{row['problem_statement']}\n\n"
            f"## Repository file listing\n\n```\n{tree_block}\n```\n\n"
            f"## Deliverable\n\n"
            f"A unified diff against the repository root that resolves the "
            f"problem. The diff must apply cleanly with `git apply`.\n"
        )
        wtext(tdir / "task_context.md", context)

        # metadata for downstream scripts
        (tdir / "meta.json").write_text(
            json.dumps(
                {
                    "instance_id": iid,
                    "repo": row["repo"],
                    "base_commit": row["base_commit"],
                    "version": row.get("version", ""),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"  {iid}: repo ready, context {len(context)} chars")

        if build_envs:
            try:
                task_env.setup(iid, log=lambda m: print(f"  {m}"))
            except task_env.EnvError as e:
                print(f"  {iid}: EVALUATION SETUP NOT CHECKED: {e}")

    print("done. Read both task_context.md files now and verify the problem "
          "statements match the selection rationale before generating graphs.")


if __name__ == "__main__":
    main()
