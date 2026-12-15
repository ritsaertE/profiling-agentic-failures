"""Unified diffs written by worker nodes: find them, parse them, apply them.

Shared by execute_graph.py (applies the diffs of writer nodes) and by the
analysis (run_task.py, diff_metrics.py).

Write model  a node's diff is applied inside the node, to the
file versions the node saw when it started. The node still hands whole
files to the workspace, so the workspace itself is unchanged from the
FILE-block design: last writer wins, overwrites are recorded as before,
files_after/ holds whole files. Only the output format of writer nodes
differs.
"""

import hashlib
import re

FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```[ \t]*$",
                   re.MULTILINE | re.DOTALL)
DIFFISH = re.compile(r"^(diff --git |--- |\+\+\+ |@@ )", re.MULTILINE)
HUNK_HDR = re.compile(r"^@@ -?(\d+)?(?:,\d+)? \+?(\d+)?(?:,\d+)? ?@@")
GIT_HDR = re.compile(r"^diff --git (\S+) (\S+)")


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _path(raw: str):
    """Repo-relative path of a ---/+++ header value, None for /dev/null."""
    p = raw.split("\t")[0].strip().strip('"')
    if p == "/dev/null":
        return None
    if p.startswith(("a/", "b/")):
        p = p[2:]
    if p.startswith("./"):
        p = p[2:]
    return p


def extract(text: str):
    """(diff_text, fenced): the diff part of a node's raw output. When the
    output has ``` fences that contain a diff, their contents (joined);
    otherwise the raw text (the parser skips prose itself)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    blocks = [b for b in FENCE.findall(text) if DIFFISH.search(b)]
    if blocks:
        return "\n".join(blocks), True
    return text, False


def parse(diff_text: str) -> list:
    """File patches in order of appearance:
    [{"path", "old_path", "new_path", "new_file", "deleted",
      "hunks": [{"old_start", "lines": [(tag, text)]}], "raw"}]
    tag: ' ' context, '-' removed, '+' added. Only patches with at least one
    hunk, or a new file, are returned."""
    lines = diff_text.split("\n")
    files, cur, hunk, raw = [], None, None, []

    def close_hunk():
        nonlocal hunk
        if hunk is not None:
            # blank lines taken as context at the end of a hunk are more
            # likely the gap before trailing prose: drop them
            while hunk["lines"] and hunk["lines"][-1] == ("b", ""):
                hunk["lines"].pop()
            hunk["lines"] = [(" " if t == "b" else t, s)
                             for t, s in hunk["lines"]]
            if hunk["lines"]:
                cur["hunks"].append(hunk)
            hunk = None

    def close_file():
        nonlocal cur
        close_hunk()
        if cur is not None:
            cur["raw"] = "\n".join(raw).rstrip("\n") + "\n"
            cur["path"] = cur["new_path"] or cur["old_path"]
            cur["new_file"] = cur["old_path"] is None and cur["seen_minus"]
            cur["deleted"] = cur["new_path"] is None and cur["seen_plus"]
            if cur["path"] and (cur["hunks"] or cur["new_file"]):
                files.append(cur)
        cur = None

    def open_file(old=None, new=None):
        nonlocal cur
        close_file()
        raw.clear()
        cur = {"old_path": old, "new_path": new, "hunks": [],
               "seen_minus": False, "seen_plus": False}

    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        m = GIT_HDR.match(line)
        if m:
            open_file(_path(m.group(1)), _path(m.group(2)))
            raw.append(line)
            continue
        # a "--- x" line followed by "+++ y" is a file header, even inside
        # a hunk (a removed line starting with "-- " is the rare exception)
        if line.startswith("--- ") and nxt.startswith("+++ "):
            if cur is None or cur["seen_minus"] or cur["hunks"] or hunk:
                open_file()
            close_hunk()
            cur["old_path"] = _path(line[4:])
            cur["seen_minus"] = True
            raw.append(line)
            continue
        if line.startswith("+++ ") and cur is not None and cur["seen_minus"] \
                and not cur["seen_plus"] and hunk is None:
            cur["new_path"] = _path(line[4:])
            cur["seen_plus"] = True
            raw.append(line)
            continue
        if line.startswith("@@"):
            if cur is None:
                continue  # hunk without a file header: unusable
            close_hunk()
            hm = HUNK_HDR.match(line)
            start = int(hm.group(1)) if hm and hm.group(1) else None
            hunk = {"old_start": start, "lines": []}
            raw.append(line)
            continue
        if hunk is not None:
            if line[:1] in (" ", "-", "+"):
                hunk["lines"].append((line[0], line[1:]))
            elif line == "":
                hunk["lines"].append(("b", ""))  # context without its space
            elif line.startswith("\\"):
                pass  # "\ No newline at end of file"
            else:
                close_hunk()  # prose after the hunk
                continue
            raw.append(line)
    close_file()
    for f in files:
        del f["seen_minus"], f["seen_plus"]
    return files


def _norm(level):
    if level == 0:
        return lambda s: s
    if level == 1:
        return lambda s: s.rstrip()
    return lambda s: s.strip()


def _find(lines, old, hint, start_from):
    """(position, fuzz, n_matches, out_of_order) of the old side in lines,
    or None. Prefers matches at or after start_from, then the one closest
    to hint."""
    n = len(old)
    for level in (0, 1, 2):
        f = _norm(level)
        want = [f(s) for s in old]
        hits = [i for i in range(len(lines) - n + 1)
                if f(lines[i]) == want[0]
                and [f(s) for s in lines[i:i + n]] == want]
        if not hits:
            continue
        later = [i for i in hits if i >= start_from]
        pool = later or hits
        pos = min(pool, key=lambda i: (abs(i - hint), i))
        return pos, level, len(hits), not later
    return None


def _indent(s: str) -> str:
    return s[:len(s) - len(s.lstrip())]


def _realign(hunk_lines, matched):
    """New side of a hunk that was found only with fuzz (whitespace
    ignored). Edit (not in original repo): context lines keep the file's own
    text, and added lines are shifted by the indentation difference between
    the file and the model's diff at the nearest preceding context/removed
    line. Without this, the model's mis-indented lines were written into the
    file as they were (see pylint-6528 parallel: IndentationError)."""
    olds = [(t, s) for t, s in hunk_lines if t in (" ", "-")]
    pairs = list(zip(olds, matched))
    delta, fill = 0, " "
    for (t, s), f in pairs:  # initial offset: first non-blank old line
        if s.strip():
            delta = len(_indent(f)) - len(_indent(s))
            fill = (_indent(f) or " ")[0]
            break
    out, i = [], 0
    for t, s in hunk_lines:
        if t in (" ", "-"):
            f = matched[i]
            i += 1
            if s.strip():
                delta = len(_indent(f)) - len(_indent(s))
                fill = (_indent(f) or fill)[0]
            if t == " ":
                out.append(f)
            continue
        if not s.strip() or delta == 0:  # added line
            out.append(s if s.strip() else "")
        elif delta > 0:
            out.append(fill * delta + s)
        else:
            out.append(s[min(-delta, len(_indent(s))):])
    return out


def apply_file(content, fp: dict):
    """Apply one file patch to content (None: the file does not exist).
    Returns (new_content or None, report)."""
    rep = {"path": fp["path"], "hunks": len(fp["hunks"]), "applied": False,
           "error": None, "failed_hunk": None, "fuzz": 0, "max_offset": 0,
           "ambiguous": 0, "out_of_order": 0, "no_context": 0,
           "new_file": fp["new_file"],
           "base_sha1": sha1(content) if content is not None else None}
    if fp["deleted"]:
        rep["error"] = "file deletion is not supported"
        return None, rep
    if fp["new_file"]:
        if content:
            rep["error"] = "diff creates a file that already has content"
            return None, rep
        content = ""
    if content is None:
        rep["error"] = "file not in the workspace (not seeded, not created)"
        return None, rep
    trailing_nl = content.endswith("\n") or content == ""
    lines = content.split("\n")
    if content.endswith("\n"):
        lines.pop()
    elif content == "":
        lines = []
    offset, start_from = 0, 0
    for k, h in enumerate(fp["hunks"]):
        old = [s for t, s in h["lines"] if t in (" ", "-")]
        new = [s for t, s in h["lines"] if t in (" ", "+")]
        o = h["old_start"]
        expected = (o - 1 + offset) if o else start_from
        hint = max(0, min(expected, len(lines)))
        if not old:  # pure insertion without context: "@@ -N,0" = after N
            pos = len(lines) if o is None else max(0, min(o + offset,
                                                          len(lines)))
            if lines:
                rep["no_context"] += 1
            lines[pos:pos] = new
            start_from = pos + len(new)
            offset += len(new)
            continue
        found = _find(lines, old, hint, start_from)
        if found is None:
            rep["error"] = (f"hunk {k + 1} of {len(fp['hunks'])}: its context "
                            f"and removed lines were not found in the file")
            rep["failed_hunk"] = k + 1
            return None, rep
        pos, level, n_hits, ooo = found
        rep["fuzz"] = max(rep["fuzz"], level)
        rep["ambiguous"] += n_hits > 1
        rep["out_of_order"] += ooo
        if o:
            rep["max_offset"] = max(rep["max_offset"], abs(pos - expected))
        if level:  # edit: fuzzy match, keep the file's whitespace
            new = _realign(h["lines"], lines[pos:pos + len(old)])
            rep["realigned"] = rep.get("realigned", 0) + 1
        lines[pos:pos + len(old)] = new
        start_from = pos + len(new)
        offset += len(new) - len(old)
    out = "\n".join(lines) + ("\n" if trailing_nl and lines else "")
    rep["applied"] = True
    return out, rep


def apply_output(text: str, files: dict) -> dict:
    """Parse a node's raw output and apply every file patch in it to files
    ({path: content}, the versions the node saw). Several patches for one
    path are applied one after the other.
    Returns {"fenced", "attempted": [paths], "patches": {path: raw diff},
             "results": {path: (new_content or None, report)}}."""
    diff_text, fenced = extract(text)
    patches = parse(diff_text)
    results, raw = {}, {}
    for fp in patches:
        p = fp["path"]
        raw[p] = raw.get(p, "") + fp["raw"]
        if p in results:
            prev, prev_rep = results[p]
            if prev is None:
                continue  # an earlier patch for this file already failed
            new, rep = apply_file(prev, fp)
            rep["base_sha1"] = prev_rep["base_sha1"]
            rep["hunks"] += prev_rep["hunks"]
            for k in ("fuzz", "max_offset"):
                rep[k] = max(rep[k], prev_rep[k])
            for k in ("ambiguous", "out_of_order", "no_context"):
                rep[k] += prev_rep[k]
            results[p] = (new, rep)
        else:
            results[p] = apply_file(files.get(p), fp)
    return {"fenced": fenced, "attempted": sorted(results), "patches": raw,
            "results": results}
