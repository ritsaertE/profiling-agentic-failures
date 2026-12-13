"""Diff-based metrics for analysis/ (used by run_task.collect).

Pure Python (difflib), no git and no Docker, so ungraded runs get them too.
A "changed line" is a (sign, text) pair: sign '+' or '-', text the line with
surrounding whitespace stripped; blank lines are ignored. Diffs are compared
as multisets of changed lines per file. This is a textual measure: two fixes
that do the same thing with different code score low, so read low similarity
as "different text", not as "different behaviour".

Gap 1 - did the patch itself change, and how close is it to the gold patch?
  mechanical_changes  the changed lines of files_after/ against the base
                      (gold-test files excluded, as in grade.mechanical_diff)
  gold_metrics        file recall, missed gold files, extra source files,
                      line recall and line Jaccard against the gold patch
  similarity          line Jaccard between two runs' mechanical diffs

Gap 2 - did a conflict actually change what a node saw or what survived?
  Versions            reconstructs every file version a node could read: the
                      seed is tasks/<id>/repo/<path>; a node's version is, in
                      diff runs, the file execute_graph stored under
                      runs/<run>/versions/<node>/<path> (its diff applied to
                      the version it saw), and in the earlier FILE-block runs
                      its FILE block in runs/<run>/nodes/<node>.txt (the same
                      parse execute_graph applied). New traces store a sha1
                      per read, which is checked against the reconstruction.
  staleness           lines between the version a node read and the version
                      the plan meant it to read
  provenance          for every changed line of the mechanical diff, the
                      earliest node (in completion order) whose written
                      version contains that change
  lost_update         for every overwrite event, how many of the overwritten
                      node's changes are missing from the final file
"""

import difflib
import hashlib
import re
from collections import Counter
from pathlib import Path

FILE_BLOCK = re.compile(r"===FILE: (.*?)===\n(.*?)===END===", re.DOTALL)
TEST_DIRS = {"tests", "test", "testing"}


def is_test_path(p: str) -> bool:
    parts = p.split("/")
    name = parts[-1]
    return (any(x in TEST_DIRS for x in parts[:-1])
            or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def read_text(path: Path):
    """Read like execute_graph does (utf-8, universal newlines)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------ changed lines --

def changes(old: str, new: str) -> Counter:
    """Changed lines between two versions of one file."""
    out = Counter()
    if old == new:
        return out
    for line in difflib.unified_diff((old or "").splitlines(),
                                     (new or "").splitlines(), n=0,
                                     lineterm=""):
        if line.startswith(("+++", "---", "@@")):
            continue
        if line[:1] in "+-" and line[1:].strip():
            out[(line[0], line[1:].strip())] += 1
    return out


def parse_patch(text: str) -> dict:
    """{path: Counter of changed lines} of a unified diff (git style)."""
    out, path, in_hunk = {}, None, False
    for line in (text or "").splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(\S+) b/(\S+)", line)
            path = m.group(2) if m else None
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and path and line[:1] in "+-" and line[1:].strip():
            out.setdefault(path, Counter())[(line[0], line[1:].strip())] += 1
    return {p: c for p, c in out.items() if c}


def size(ch: dict) -> int:
    return sum(sum(c.values()) for c in ch.values())


def overlap(a: dict, b: dict) -> int:
    return sum(sum((a[f] & b[f]).values()) for f in a if f in b)


def jaccard(a: dict, b: dict):
    i = overlap(a, b)
    u = size(a) + size(b) - i
    return round(i / u, 3) if u else None


def src_only(ch: dict) -> dict:
    return {f: c for f, c in ch.items() if not is_test_path(f)}


# -------------------------------------------------------------------- gap 1 --

def mechanical_changes(run_dir: Path, repo: Path, exclude: set) -> dict:
    after = run_dir / "files_after"
    out = {}
    if not after.is_dir():
        return out
    for f in sorted(after.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(after).as_posix()
        if rel in exclude:
            continue
        c = changes(read_text(repo / rel) or "", read_text(f) or "")
        if c:
            out[rel] = c
    return out


def gold_metrics(mech: dict, gold: dict) -> dict:
    gfiles, mfiles = set(gold), set(mech)
    msrc = src_only(mech)
    return {
        "changed_files": " ".join(sorted(mfiles)),
        "mech_lines": size(mech),
        "gold_files": " ".join(sorted(gfiles)),
        "gold_file_recall": (round(len(gfiles & mfiles) / len(gfiles), 3)
                             if gfiles else None),
        "gold_files_missed": " ".join(sorted(gfiles - mfiles)),
        "extra_src_files": " ".join(sorted(f for f in mfiles - gfiles
                                           if not is_test_path(f))),
        "gold_line_recall": (round(overlap(gold, mech) / size(gold), 3)
                             if size(gold) else None),
        "gold_line_jaccard_src": jaccard(gold, msrc) if (gold or msrc)
        else None,
    }


def similarity(a: dict, b: dict) -> dict:
    return {"line_jaccard": jaccard(a, b),
            "line_jaccard_src": jaccard(src_only(a), src_only(b)),
            "same_files": set(a) == set(b),
            "identical": a == b}


# -------------------------------------------------------------------- gap 2 --

class Versions:
    """Every file version a node could have read in one run."""

    def __init__(self, run_dir: Path, repo: Path):
        self.run_dir, self.repo = run_dir, repo
        self._blocks, self._seed = {}, {}

    def seed(self, path: str) -> str:
        if path not in self._seed:
            self._seed[path] = read_text(self.repo / path) or ""
        return self._seed[path]

    def blocks(self, node: str) -> dict:
        if node not in self._blocks:
            vdir = self.run_dir / "versions" / node
            if vdir.is_dir():  # diff runs: the stored whole files
                self._blocks[node] = {
                    f.relative_to(vdir).as_posix(): read_text(f)
                    for f in vdir.rglob("*") if f.is_file()}
            else:  # FILE-block runs: parse the node's raw output
                txt = read_text(self.run_dir / "nodes" / f"{node}.txt") or ""
                self._blocks[node] = {p: c
                                      for p, c in FILE_BLOCK.findall(txt)}
        return self._blocks[node]

    def get(self, path: str, writer):
        if writer is None:
            return None
        if writer == "__seed__":
            return self.seed(path)
        return self.blocks(writer).get(path)


def completion_order(trace: dict) -> list:
    """Node ids in the order they finished (finished_s when recorded, else
    the order of the trace, which LangGraph appends per superstep)."""
    recs = trace.get("nodes", [])
    if all("finished_s" in r for r in recs):
        recs = sorted(recs, key=lambda r: r["finished_s"])
    return [r["node"] for r in recs]


def node_writes(trace: dict) -> dict:
    return {r["node"]: set(r.get("files_written", []))
            for r in trace.get("nodes", []) if r.get("status") == "success"}


def read_checks(trace: dict, v: Versions) -> dict:
    """{node: [paths whose reconstructed version does not match the sha1
    the executor recorded]} (only traces that record sha1)."""
    out = {}
    for rec in trace.get("nodes", []):
        bad = []
        for r in rec.get("reads", []):
            if r.get("sha1") and r.get("writer"):
                c = v.get(r["path"], r["writer"])
                if c is None or sha1(c) != r["sha1"]:
                    bad.append(r["path"])
        out[rec["node"]] = bad
    return out


def staleness(nid: str, stale_paths: list, planned: dict, trace: dict,
              v: Versions) -> dict:
    """{path: changed lines between the seed version the node read and the
    version its latest-finishing planned ancestor wrote}.

    planned: {path: set of ancestor nodes that the plan says write it}."""
    order = completion_order(trace)
    wrote = node_writes(trace)
    out = {}
    for p in stale_paths:
        cands = [w for w in order if w in planned.get(p, ())
                 and p in wrote.get(w, ())]
        if not cands:
            continue
        exp = v.get(p, cands[-1])
        out[p] = size({p: changes(v.seed(p), exp or "")})
    return out


def missed_output_bytes(missing_deps: list, run_dir: Path) -> int:
    """Size of the upstream outputs a node started without."""
    return sum(len(read_text(run_dir / "nodes" / f"{d}.txt") or "")
               for d in missing_deps)


def provenance(mech: dict, trace: dict, v: Versions) -> Counter:
    """{node: changed lines of the mechanical diff it originated}. Each line
    goes to the earliest finishing node whose written version (vs. the seed)
    contains it; '?' if no writer version can be reconstructed."""
    order = completion_order(trace)
    wrote = node_writes(trace)
    out = Counter()
    for f, final in mech.items():
        left = Counter(final)
        for w in order:
            if f not in wrote.get(w, ()):
                continue
            c = v.get(f, w)
            if c is None:
                continue
            take = left & changes(v.seed(f), c)
            if take:
                out[w] += sum(take.values())
                left -= take
        if left:
            out["?"] += sum(left.values())
    return out


def lost_update(event: dict, run_dir: Path, v: Versions) -> dict:
    p = event["path"]
    prev = v.get(p, event["prev_writer"])
    new = v.get(p, event["new_writer"])
    final = read_text(run_dir / "files_after" / p)
    if prev is None or final is None:
        return {"path": p, "prev": event["prev_writer"],
                "new": event["new_writer"], "lost": None, "of": None,
                "identical": None}
    mine = changes(v.seed(p), prev)
    kept = changes(v.seed(p), final)
    return {"path": p, "prev": event["prev_writer"],
            "new": event["new_writer"],
            "lost": sum((mine - kept).values()),
            "of": sum(mine.values()),
            "identical": prev == new}
