"""Grade patches in SWE-bench's official per-task Docker images.

Nothing in this file is specific to a task, repo or version. Since swebench 5,
every SWE-bench instance carries its own evaluation setup in the dataset:

  image        a prebuilt Docker image with the repo at the base commit and
               the exact environment the benchmark uses
  eval_script  eval.sh: applies the gold test patch, runs the task's test
               command between markers, resets the test files
  log_parser   which SWE-bench parser turns the test log into per-test status

evaluate() does what swebench's own run_instance() does - start the image,
apply the patch with the same fallback chain, run eval.sh, grade with
get_eval_report() - with one change: the patch and eval.sh are written
byte-exact. swebench writes them in text mode, which on Windows turns LF into
CRLF and breaks both `git apply` and bash inside the Linux container.

Per task, the instance record is fetched once from the SWE-bench dataset on
Hugging Face and kept in tasks/<id>/swebench_instance.json, and the setup is
checked once (validate()), with the result in tasks/<id>/env.json:

  without fix  eval.sh on the untouched repo -> no FAIL_TO_PASS test may pass
  gold patch   eval.sh after the gold patch  -> every FAIL_TO_PASS test passes

Container logs: logs/swebench/<id>/<label>-<hash>/ (report.json is reused
when the same patch is graded again).

Usage:
  python scripts/task_env.py <instance_id> [...]    fetch + check (once)
  python scripts/task_env.py --all                  every task in tasks/
  python scripts/task_env.py <id> --recheck         re-run the gold check
  python scripts/task_env.py <id> --refetch         re-download the instance
"""

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "tasks"
LOGS = ROOT / "logs" / "swebench"

DATASETS = ["SWE-bench/SWE-bench", "SWE-bench/SWE-bench_Lite",
            "SWE-bench/SWE-bench_Verified"]
EVAL_TIMEOUT = 1800                     # seconds per eval.sh run
CONTAINER_PATCH = "/tmp/patch.diff"     # as in swebench
INSTANCE_FIELDS = ["instance_id", "repo", "version", "base_commit", "image",
                   "eval_script", "log_parser", "eval_type", "FAIL_TO_PASS",
                   "PASS_TO_PASS", "patch", "image_assets",
                   "environment_setup_commit"]


class EnvError(Exception):
    """The task cannot be evaluated."""


def ensure_utf8_mode():
    """swebench reads and writes logs with the default encoding, which on
    Windows is not UTF-8. Re-run the current command in Python's UTF-8 mode."""
    if os.name == "nt" and not sys.flags.utf8_mode:
        r = subprocess.run([sys.executable, "-X", "utf8"] + sys.argv)
        sys.exit(r.returncode)


def _sb():
    try:
        from swebench.harness.run_evaluation import GIT_APPLY_CMDS
    except Exception:   # optional extras (modal, ...) missing: same list
        GIT_APPLY_CMDS = ["git apply --verbose", "git apply --verbose --3way",
                          "git apply --verbose --reject",
                          "patch --batch --forward --fuzz=5 -p1 -i"]
    try:
        import docker
        import swebench
        from swebench.harness.docker_utils import (
            cleanup_container, copy_to_container, exec_run_with_timeout)
        from swebench.harness.grading import get_eval_report
        from swebench.harness.utils import (load_swebench_dataset,
                                            make_test_spec)
    except ImportError as e:
        raise EnvError(f"cannot import swebench/docker ({e}); "
                       "pip install -r requirements.txt")
    return dict(docker=docker, version=swebench.__version__,
                GIT_APPLY_CMDS=GIT_APPLY_CMDS,
                cleanup_container=cleanup_container,
                copy_to_container=copy_to_container,
                exec_run_with_timeout=exec_run_with_timeout,
                get_eval_report=get_eval_report,
                load_swebench_dataset=load_swebench_dataset,
                make_test_spec=make_test_spec)


def wtext(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------ instance data --

def instance_path(iid: str) -> Path:
    return TASKS / iid / "swebench_instance.json"


def fetch_instance(iid: str, refetch=False, log=print) -> dict:
    """The task's SWE-bench record (image, eval.sh, parser, tests, gold patch),
    downloaded once and kept with the task."""
    p = instance_path(iid)
    if p.exists() and not refetch:
        return json.loads(p.read_text(encoding="utf-8"))
    sb = _sb()
    row, source, errors = None, None, []
    for name in DATASETS:
        log(f"{iid}: looking up the instance in {name} ...")
        try:
            rows = sb["load_swebench_dataset"](name, "test", [iid])
        except ValueError:          # loaded, but the id is not in it
            errors.append(f"{name}: not in dataset")
            continue
        except Exception as e:      # could not load (network, name, ...)
            errors.append(f"{name}: {type(e).__name__}: {e}")
            continue
        row, source = dict(rows[0]), name
        break
    if row is None:
        raise EnvError(f"{iid} not found: " + "; ".join(errors))
    missing = [k for k in ("image", "eval_script", "log_parser", "eval_type")
               if not row.get(k)]
    if missing:
        raise EnvError(f"{source} has no {', '.join(missing)} for {iid}")
    inst = {k: row.get(k) for k in INSTANCE_FIELDS}
    for k in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        if isinstance(inst[k], str):
            inst[k] = json.loads(inst[k])
    inst["_source"] = {"dataset": source, "swebench": sb["version"],
                       "fetched_at": _now()}
    wtext(p, json.dumps(inst, indent=2) + "\n")
    return inst


def test_spec(iid: str):
    inst = fetch_instance(iid)
    if inst.get("image_assets"):
        raise EnvError(f"{iid} needs binary test assets (multimodal); "
                       "not supported here")
    return _sb()["make_test_spec"](inst)


# ---------------------------------------------------------------- evaluate --

def _logger(name: str, path: Path) -> logging.Logger:
    lg = logging.getLogger(f"task_env.{name}")
    lg.handlers.clear()
    lg.setLevel(logging.INFO)
    lg.propagate = False
    h = logging.FileHandler(path, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    lg.addHandler(h)
    return lg


def evaluate(iid: str, patch: str, label: str, skip_patch=False,
             timeout=EVAL_TIMEOUT, log=print) -> dict:
    """Grade `patch` (unified diff text) for task iid in its official image.

    Returns {"applied", "f2p_pass", "f2p_fail", "p2p_pass", "p2p_fail",
    "swebench_resolved", "infra_failure", "test_output", "log_dir"}."""
    sb = _sb()
    spec = test_spec(iid)
    key = hashlib.sha256("\0".join([
        "" if skip_patch else patch, spec.eval_script, spec.image,
        sb["version"]]).encode()).hexdigest()[:12]
    out = LOGS / iid / f"{label}-{key}"
    summary = out / "summary.json"
    if summary.exists():
        return json.loads(summary.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    lg = _logger(f"{iid}.{key}", out / "run_instance.log")
    docker = sb["docker"]
    try:
        client = docker.from_env(timeout=EVAL_TIMEOUT)
        client.ping()
    except Exception as e:
        raise EnvError(f"Docker is not reachable - is Docker Desktop "
                       f"running? ({e})")

    try:
        client.images.get(spec.image)
    except docker.errors.ImageNotFound:
        log(f"  pulling {spec.image} (first use of this task; can take "
            "a few minutes) ...")
        try:
            client.images.pull(spec.image)
        except Exception as e:
            raise EnvError(f"cannot pull {spec.image}: {e}")

    res = {"label": label, "skip_patch": skip_patch, "image": spec.image,
           "applied": None, "f2p_pass": [], "f2p_fail": [], "p2p_pass": [],
           "p2p_fail": [], "swebench_resolved": False,
           "infra_failure": False, "test_output": None,
           "log_dir": str(out.relative_to(ROOT)), "at": _now()}
    container = None
    name = f"bep.{iid.lower()}.{key}"
    try:   # a container left over from an interrupted run
        client.containers.get(name).remove(force=True)
    except Exception:
        pass
    try:
        container = client.containers.create(
            image=spec.image, name=name, user="root",
            detach=True, command="tail -f /dev/null",
            cap_add=["SYS_ADMIN"])  # as swebench's create_container
        container.start()
        wd = "/testbed"

        if not skip_patch:
            pf = out / "patch.diff"
            pf.write_bytes(patch.encode("utf-8"))      # byte-exact, LF kept
            sb["copy_to_container"](container, pf,
                                    PurePosixPath(CONTAINER_PATCH))
            applied = False
            for i, cmd in enumerate(sb["GIT_APPLY_CMDS"]):
                if i:
                    container.exec_run(["/bin/bash", "-c",
                                        "git checkout -- . ; git clean -fd"],
                                       workdir=wd, user="root")
                r = container.exec_run(f"{cmd} {CONTAINER_PATCH}",
                                       workdir=wd, user="root")
                lg.info(f"{cmd}: exit {r.exit_code}\n"
                        + r.output.decode("utf-8", "replace"))
                if r.exit_code == 0:
                    applied = True
                    break
            if not applied:
                r = container.exec_run(
                    f"git apply --check --reverse {CONTAINER_PATCH}",
                    workdir=wd, user="root")
                applied = r.exit_code == 0
            res["applied"] = applied
            if not applied:
                res["f2p_fail"] = list(spec.FAIL_TO_PASS)
                res["p2p_fail"] = list(spec.PASS_TO_PASS)
                wtext(summary, json.dumps(res, indent=2))
                return res

        ef = out / "eval.sh"
        ef.write_bytes(spec.eval_script.encode("utf-8"))
        sb["copy_to_container"](container, ef, PurePosixPath("/eval.sh"))
        output, timed_out, secs = sb["exec_run_with_timeout"](
            container, "/bin/bash /eval.sh", timeout)
        tof = out / "test_output.txt"
        wtext(tof, output + (f"\n\nTimeout error: {timeout} seconds "
                             "exceeded." if timed_out else ""))
        res["test_output"] = str(tof.relative_to(ROOT))
        res["seconds"] = round(secs, 1)
        if timed_out:
            res["timed_out"] = True

        pred = {"instance_id": iid, "model_name_or_path": label,
                "model_patch": patch if not skip_patch else ""}
        rep = sb["get_eval_report"](test_spec=spec, prediction=pred,
                                    test_log_path=str(tof),
                                    include_tests_status=True)[iid]
        wtext(out / "report.json", json.dumps(rep, indent=2))
        st = rep.get("tests_status") or {}
        res["swebench_resolved"] = bool(rep.get("resolved"))
        res["infra_failure"] = bool(rep.get("infra_failure"))
        if rep.get("infra_failure_reason"):
            res["infra_failure_reason"] = rep["infra_failure_reason"]
        if st:
            res["f2p_pass"] = st["FAIL_TO_PASS"]["success"]
            res["f2p_fail"] = st["FAIL_TO_PASS"]["failure"]
            res["p2p_pass"] = st["PASS_TO_PASS"]["success"]
            res["p2p_fail"] = st["PASS_TO_PASS"]["failure"]
        else:   # no parseable test output at all
            res["f2p_fail"] = list(spec.FAIL_TO_PASS)
            res["p2p_fail"] = list(spec.PASS_TO_PASS)
            res["no_test_output"] = True
        if res["applied"] is None and not skip_patch:
            res["applied"] = True
        wtext(summary, json.dumps(res, indent=2))
        return res
    finally:
        sb["cleanup_container"](client, container, lg)
        for h in list(lg.handlers):
            h.close()
            lg.removeHandler(h)


# -------------------------------------------------------------- validation --

def manifest_path(iid: str) -> Path:
    return TASKS / iid / "env.json"


def load_manifest(iid: str):
    p = manifest_path(iid)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def validate(iid: str, log=print) -> dict:
    """Check that the task's image and eval.sh behave: without a fix no
    FAIL_TO_PASS test passes, with the gold patch all of them do."""
    inst = fetch_instance(iid, log=log)
    log(f"{iid}: checking the evaluation setup (no fix, then gold patch)")
    before = evaluate(iid, "", "nofix", skip_patch=True, log=log)
    after = evaluate(iid, inst["patch"], "gold", log=log)
    f2p = inst["FAIL_TO_PASS"]
    v = {
        "at": _now(),
        "image": inst["image"],
        "f2p_pass_without_fix": before["f2p_pass"],
        "f2p_fail_with_gold": after["f2p_fail"],
        "p2p_fail_with_gold": after["p2p_fail"],
        "f2p_with_gold": f"{len(after['f2p_pass'])}/{len(f2p)}",
        "p2p_with_gold": (f"{len(after['p2p_pass'])}/"
                          f"{len(inst['PASS_TO_PASS'])}"),
        "logs": [before["log_dir"], after["log_dir"]],
    }
    v["valid"] = (after.get("applied") is True
                  and not before["f2p_pass"] and not after["f2p_fail"])
    # the task's local tests.json (from task_setup) vs the record graded against
    tj = TASKS / iid / "gold" / "tests.json"
    if tj.exists():
        local = json.loads(tj.read_text(encoding="utf-8"))
        v["tests_json_matches_dataset"] = (
            local.get("FAIL_TO_PASS") == f2p
            and local.get("PASS_TO_PASS") == inst["PASS_TO_PASS"])
    m = {"instance_id": iid, "source": inst["_source"], "validation": v}
    wtext(manifest_path(iid), json.dumps(m, indent=2) + "\n")
    log(f"{iid}: {'VALID' if v['valid'] else 'INVALID'} - with gold patch "
        f"F2P {v['f2p_with_gold']}, P2P {v['p2p_with_gold']}; "
        f"F2P passing without fix: {len(v['f2p_pass_without_fix'])}")
    for t in v["f2p_pass_without_fix"]:
        log(f"  passes without the fix: {t}")
    for t in v["f2p_fail_with_gold"]:
        log(f"  fails with the gold patch: {t}")
    if v.get("tests_json_matches_dataset") is False:
        log(f"  note: tasks/{iid}/gold/tests.json differs from the dataset "
            "record; grading uses the dataset record")
    return v


def setup(iid: str, recheck=False, refetch=False, log=print) -> dict:
    fetch_instance(iid, refetch=refetch, log=log)
    m = load_manifest(iid)
    if m and m.get("validation") and not (recheck or refetch):
        v = m["validation"]
        log(f"{iid}: setup checked earlier: "
            f"{'VALID' if v.get('valid') else 'INVALID'}")
        return v
    return validate(iid, log=log)


def status(iid: str) -> str:
    """The gold check in one value: "valid", "unchecked", or "invalid: ..."
    naming every part that failed. The check covers the environment (the
    gold patch applies and passes) and the task's test list (no
    FAIL_TO_PASS test passes without a fix)."""
    m = load_manifest(iid)
    if not m or not m.get("validation"):
        return "unchecked"
    v = m["validation"]
    if v.get("valid"):
        return "valid"
    why = []
    if v.get("f2p_fail_with_gold"):
        why.append(f"gold patch fails {len(v['f2p_fail_with_gold'])} F2P")
    if v.get("f2p_pass_without_fix"):
        why.append(f"{len(v['f2p_pass_without_fix'])} F2P pass without fix")
    return "invalid: " + ("; ".join(why) or "gold patch did not apply")


def f2p_list(iid: str) -> list:
    return fetch_instance(iid)["FAIL_TO_PASS"]


# --------------------------------------------------------------------- cli --

def main():
    ensure_utf8_mode()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--recheck", action="store_true")
    ap.add_argument("--refetch", action="store_true")
    args = ap.parse_args()
    ids = args.ids
    if args.all:
        ids = sorted(d.name for d in TASKS.iterdir()
                     if (d / "meta.json").exists())
    if not ids:
        ap.error("give instance ids or --all")
    bad = 0
    for iid in ids:
        try:
            v = setup(iid, recheck=args.recheck, refetch=args.refetch)
            bad += not v.get("valid")
        except EnvError as e:
            print(f"{iid}: ERROR: {e}")
            bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
