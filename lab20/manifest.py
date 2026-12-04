"""Block 3.4 — build, validate and freeze baseline_manifest.yaml (Gate 4)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .common import BENCH_DIR, CONFIG, HARNESS_DIR, ROOT, SLICES, load_yaml
from .preflight import check_lockfile, sha256_file, tree_sha256, verify_harness_pin

SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ICT = timezone(timedelta(hours=7))


def harness_commit_sha(path: Path = HARNESS_DIR) -> dict:
    """Commit SHA of the team harness.
    * inside a git work tree whose top level is this lab folder: ``git rev-parse HEAD`` + ``dirty`` =
      (``git status --porcelain -- <path>`` non-empty), source "git";
    * otherwise (e.g. a zip hand-out, or the lab unpacked inside some unrelated outer repository whose HEAD says
      nothing about this harness): sha1 of the tree_sha256 string of the harness folder, source "content-sha1",
      dirty False.
    Return {"sha": 40-hex, "source": ..., "dirty": bool}."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        if Path(top).resolve() != ROOT.resolve():
            raise subprocess.CalledProcessError(1, "git")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=path, capture_output=True,
                               text=True, check=True).stdout.strip() != ""
        if SHA1_RE.match(sha):
            return {"sha": sha, "source": "git", "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"sha": hashlib.sha1(tree_sha256(path).encode()).hexdigest(), "source": "content-sha1", "dirty": False}


def compute_budget_cap(full_run_cost_usd: float, sprint_plan: dict) -> float:
    """Hard budget cap for N21-N23 = full_run_cost x (sum of sprint full_runs + regression_runs) x (1 + safety_margin),
    rounded UP to the next cent (beware float noise: round to 6 decimals before the ceiling)."""
    # TODO(Block 3.13 – budget cap N21-N23): round up to the cent without float noise
    runs = sum(int(s["full_runs"]) for s in sprint_plan["sprints"].values()) + int(sprint_plan.get("regression_runs", 0))
    total = round(full_run_cost_usd * runs * (1 + float(sprint_plan.get("safety_margin", 0.0))), 6)
    return math.ceil(round(total * 100, 6)) / 100


def build_manifest(team_name: str, baseline: dict, exclusions: list[dict], k: int, n_trials: int,
                   harness: str = "team", simulator: str = "ref", model: str = "team",
                   frozen_at: str | None = None) -> dict:
    """Assemble the manifest following the template in the lab guide (same keys, same order).

    * benchmark.repo_commit_sha  <- PIN.json commit_sha (only if the tree hash still matches PIN.json, else raise)
    * benchmark.task_ids_sha256  <- sha256 of the ORIGINAL slices/retail_dev_task_ids.json (must match SHA256SUMS)
    * benchmark.total_tasks      <- number of ids in that file; also add evaluated_tasks (after exclusions)
    * harness.git_commit_sha     <- harness_commit_sha() (the team's own commit) + sha_source + dirty
    * harness.release_sha / release_tree_match <- agent_harness/PIN.json and verify_harness_pin(HARNESS_DIR)
    * harness.system_prompt_sha256 <- sha256 of the prompt file of the harness used for the baseline
    * models.*                   <- SNAPSHOT ids (never aliases) + params from config/models.yaml
    * protocol.hard_budget_cap_usd_n21_n23 <- compute_budget_cap(baseline full_run_cost_usd, sprint_plan)
    * baseline_metrics           <- rounded: rates 4 d.p., USD 4 d.p., seconds 2 d.p.
    * environment                <- python version, requirements.lock sha256 and the INSTALLED versions
                                    (check_lockfile); refuse to build if the lockfile check fails
    """
    registry = load_yaml(CONFIG / "models.yaml")
    guard = load_yaml(CONFIG / "eval_config.yaml")["guardrails"]
    pin = json.loads((BENCH_DIR / "PIN.json").read_text())
    rel = baseline["reliability"]
    econ = baseline["economics"]
    # TODO(Block 3.14 – build manifest): fill every field; refuse an unpinned benchmark or a wrong lockfile
    tree = tree_sha256(BENCH_DIR)
    if tree != pin["tree_sha256"]:
        raise ValueError(f"benchmark tree {tree} does not match PIN.json {pin['tree_sha256']}: refusing to freeze")
    lock_path = ROOT / "requirements.lock"
    lock = check_lockfile(lock_path)
    if not lock["ok"]:
        raise ValueError("installed packages do not match requirements.lock: " + "; ".join(lock["mismatches"]))

    task_file = SLICES / "retail_dev_task_ids.json"
    task_sha = sha256_file(task_file)
    expected = _sums_entry(SLICES / "SHA256SUMS", task_file.name)
    if task_sha != expected:
        raise ValueError(f"{task_file.name} sha256 {task_sha} != SHA256SUMS {expected}: slice was modified")
    task_ids = json.loads(task_file.read_text(encoding="utf-8"))
    task_ids = task_ids["task_ids"] if isinstance(task_ids, dict) else task_ids
    excluded = sorted({e["id"] for e in exclusions})

    hpin = json.loads((HARNESS_DIR / "PIN.json").read_text())
    hcheck = verify_harness_pin(HARNESS_DIR)
    commit = harness_commit_sha()
    prompt_rel = registry["harnesses"][harness]["system_prompt"]
    target, sim = registry["targets"][model], registry["simulators"][simulator]
    sprint_plan = load_yaml(CONFIG / "sprint_plan.yaml")
    eval_cfg = load_yaml(CONFIG / "eval_config.yaml")

    return {
        "team_name": team_name,
        "milestone": "C-M1",
        "frozen_at": frozen_at or datetime.now(ICT).isoformat(timespec="seconds"),
        "benchmark": {
            "name": "tau2-bench-retail",
            "upstream": pin["upstream"],
            "fork": pin["fork"],
            "version": pin["version"],
            "repo_commit_sha": pin["commit_sha"],
            "tree_sha256": tree,
            "task_ids_file": "slices/retail_dev_task_ids.json",
            "task_ids_sha256": task_sha,
            "total_tasks": len(task_ids),
            "evaluated_tasks": len([t for t in task_ids if t not in excluded]),
            "clean_task_ids_file": "slices/retail_dev_clean_task_ids.json",
            "audit_exclusions": [{"id": e["id"], "reason": e["reason"],
                                  "trajectories": list(e.get("trajectories", []))} for e in exclusions],
        },
        "harness": {
            "config": harness,
            "git_commit_sha": commit["sha"],
            "sha_source": commit["source"],
            "dirty": commit["dirty"],
            "release": hpin["release"],
            "release_sha": hpin["release_sha"],
            "release_tree_sha256": hpin["tree_sha256"],
            "release_tree_match": hcheck["ok"],
            "system_prompt_file": prompt_rel,
            "system_prompt_sha256": sha256_file(ROOT / prompt_rel),
        },
        "models": {
            "target_model": target["snapshot"],
            "target_params": dict(target.get("params") or {}),
            "user_simulator": sim["snapshot"],
            "user_simulator_params": dict(sim.get("params") or {}),
        },
        "protocol": {
            "k": int(k),
            "n_trials": int(n_trials),
            "trial_outcome": "status of the final attempt of each (task, trial); error counts as fail",
            "pass_k_estimator": "mean over tasks of C(c,k)/C(n,k)",
            "ci_method": "pass^1 Wilson 95%; pass^k percentile bootstrap over tasks (2000 resamples, seed 20261203)",
            "seed": eval_cfg["seed"],
            "max_turns": guard["max_turns"],
            "max_retries": guard["max_retries"],
            "request_timeout_sec": guard["request_timeout_sec"],
            "max_budget_usd_per_run": guard["max_budget_usd"],
            "hard_budget_cap_usd_n21_n23": compute_budget_cap(econ["full_run_cost_usd"], sprint_plan),
        },
        "baseline_metrics": {
            "N_tasks": rel["N_tasks"],
            "pass_1": round(rel["pass_1"], 4),
            "ci_95_pass_1": [round(x, 4) for x in rel["pass_1_wilson_ci"]],
            "pass_k": round(rel["pass_k"], 4),
            "ci_95_pass_k": [round(x, 4) for x in rel["pass_k_bootstrap_ci"]],
            "n_attempts": econ["n_attempts"],
            "n_trials": econ["n_trials"],
            "n_solved": econ["n_solved"],
            "cost_per_solved_task_usd": round(econ["cost_per_solved_task_usd"], 4),
            "latency_per_solved_task_sec": round(econ["latency_per_solved_task_sec"], 2),
            "p50_latency_sec": round(econ["p50_latency_sec"], 2),
            "p95_latency_sec": round(econ["p95_latency_sec"], 2),
            "eval_overhead_usd": round(econ["eval_overhead_usd"], 4),
            "full_run_cost_usd": round(econ["full_run_cost_usd"], 4),
        },
        "environment": {
            "python": lock["python"],
            "requirements_lock_sha256": sha256_file(lock_path),
            "packages": lock["packages"],
        },
    }


def _sums_entry(sums_file: Path, name: str) -> str | None:
    """Digest listed for ``name`` in a sha256sum-style file (None if absent)."""
    for line in Path(sums_file).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            digest, rel = line.split(maxsplit=1)
            if rel.lstrip("*") == name:
                return digest.lower()
    return None


def validate_manifest(m: dict) -> list[str]:
    """Gate 4 checks. Return problems (empty == OK):
      * team_name set and not a template placeholder (contains '<' or '>');
      * frozen_at parses as ISO-8601 WITH a timezone offset;
      * benchmark.repo_commit_sha and harness.git_commit_sha are 40 lowercase hex;
        benchmark.task_ids_sha256 and harness.system_prompt_sha256 are 64 lowercase hex;
      * models.target_model / models.user_simulator present and contain neither 'latest' nor 'preview';
      * protocol: 1 <= k <= n_trials (ints) and hard_budget_cap_usd_n21_n23 > 0;
      * baseline_metrics: pass_1, pass_k in [0, 1]; ci_95_pass_k = [lo, hi] with lo <= pass_k <= hi;
        cost/latency/overhead values >= 0;
      * every audit_exclusions entry has id and reason in {Ambiguous-Instruction, Checker-Bug}.
      * harness.dirty is not True: a manifest frozen from uncommitted harness changes is not reproducible.
    """
    # TODO(Block 3.15 – validate manifest): Gate 4 checks listed in the docstring
    problems = []
    if not isinstance(m, dict):
        return ["manifest is not a mapping"]

    def sec(name):
        v = m.get(name)
        if not isinstance(v, dict):
            problems.append(f"missing section '{name}'")
            return {}
        return v

    def num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    def isint(x):
        return isinstance(x, int) and not isinstance(x, bool)

    team = m.get("team_name")
    if not isinstance(team, str) or not team.strip() or "<" in team or ">" in team:
        problems.append(f"team_name missing or a template placeholder: {team!r}")
    try:
        ts = datetime.fromisoformat(str(m.get("frozen_at")))
        if ts.tzinfo is None or ts.utcoffset() is None:
            problems.append("frozen_at has no timezone offset")
    except ValueError:
        problems.append(f"frozen_at is not ISO-8601: {m.get('frozen_at')!r}")

    bench, harness, models = sec("benchmark"), sec("harness"), sec("models")
    protocol, metrics_ = sec("protocol"), sec("baseline_metrics")
    for where, key, rx in [(bench, "repo_commit_sha", SHA1_RE), (harness, "git_commit_sha", SHA1_RE),
                           (bench, "task_ids_sha256", SHA256_RE), (harness, "system_prompt_sha256", SHA256_RE)]:
        v = where.get(key)
        if not isinstance(v, str) or not rx.match(v):
            problems.append(f"{key} is not {'40' if rx is SHA1_RE else '64'} lowercase hex: {v!r}")
    for key in ("target_model", "user_simulator"):
        v = models.get(key)
        if not isinstance(v, str) or not v:
            problems.append(f"models.{key} missing")
        elif "latest" in v.lower() or "preview" in v.lower():
            problems.append(f"models.{key} is a moving alias, not a snapshot: {v!r}")

    k, n = protocol.get("k"), protocol.get("n_trials")
    if not (isint(k) and isint(n) and 1 <= k <= n):
        problems.append(f"protocol needs integers 1 <= k <= n_trials (k={k!r}, n_trials={n!r})")
    cap = protocol.get("hard_budget_cap_usd_n21_n23")
    if not (num(cap) and cap > 0):
        problems.append(f"protocol.hard_budget_cap_usd_n21_n23 must be > 0: {cap!r}")

    for key in ("pass_1", "pass_k"):
        v = metrics_.get(key)
        if not (num(v) and 0 <= v <= 1):
            problems.append(f"baseline_metrics.{key} must be in [0, 1]: {v!r}")
    ci, pk = metrics_.get("ci_95_pass_k"), metrics_.get("pass_k")
    if not (isinstance(ci, (list, tuple)) and len(ci) == 2 and all(num(x) for x in ci)):
        problems.append(f"baseline_metrics.ci_95_pass_k must be [lo, hi]: {ci!r}")
    elif num(pk) and not ci[0] <= pk <= ci[1]:
        problems.append(f"ci_95_pass_k {list(ci)} does not contain pass_k {pk}")
    for key in ("cost_per_solved_task_usd", "latency_per_solved_task_sec", "p95_latency_sec", "eval_overhead_usd"):
        v = metrics_.get(key)
        if not (num(v) and v >= 0):
            problems.append(f"baseline_metrics.{key} must be a number >= 0: {v!r}")

    excl = bench.get("audit_exclusions", [])
    if not isinstance(excl, list):
        problems.append("benchmark.audit_exclusions must be a list")
    else:
        for e in excl:
            if not isinstance(e, dict) or not e.get("id") or e.get("reason") not in {"Ambiguous-Instruction",
                                                                                   "Checker-Bug"}:
                problems.append(f"invalid audit exclusion entry: {e!r}")
    if harness.get("dirty") is True:
        problems.append("harness.dirty is True: commit the harness before freezing the manifest")
    return problems


def write_manifest(m: dict, path: Path) -> None:
    problems = validate_manifest(m)
    if problems:
        raise ValueError("manifest invalid:\n - " + "\n - ".join(problems))
    path.write_text("# Frozen baseline contract — Milestone C-M1. Do NOT edit by hand after the freeze.\n"
                    + yaml.safe_dump(m, sort_keys=False, allow_unicode=True), encoding="utf-8")
