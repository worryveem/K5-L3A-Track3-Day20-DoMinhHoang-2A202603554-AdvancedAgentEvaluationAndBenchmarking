"""Block 3.3 — 5-bucket MECE failure breakdown of the dev-baseline run.

Every FAILED trial (final attempt status 'fail' or 'error') gets exactly ONE bucket: the first rule that fires.

  5a Harness / Infra Error        status == 'error' OR termination_reason in {'infra_error', 'max_turns'}
  4 Simulator / Ambiguity Breakdown   audit.sim_drift_evidence(...) fires OR audit.has_uncertainty(...)
  2 Tool Schema / Arg Error       a WRITE tool call returned "Error: ..." and no LATER call to the same tool name
                                  succeeded (the agent never recovered)
  1 Policy / Reasoning Violation  replaying the successful write calls in order on a fresh env, at least one
                                  violates policy_rules.check_action (evaluated on the DB *before* that call)
  5b Harness / Infra Error        some TOOL message contains "[truncated by harness]" AND the trajectory has no
                                  successful write call (the agent never saw the data it needed)
  3 Context / State Tracking Loss  the agent performed FEWER successful write calls than the golden answer has,
                                  or wrote to an order that no golden action touches
  Other                           none of the above (should stay < 15 %)

Evaluation order: 5a -> 4 -> 2 -> 1 -> 5b -> 3 -> Other (MECE by construction).
"""
from __future__ import annotations

import copy
from collections import Counter

from benchmarks.tau2_bench_lite import RetailEnv, WRITE_TOOLS, load_fresh_db

from . import audit
from .common import FAILURE_BUCKETS, OTHER_BUCKET, tool_calls_with_results, user_messages
from .ofat import final_attempts
from .policy_rules import check_action

TRUNC = "[truncated by harness]"


def classify_failure(rec: dict, task: dict, rules: dict, fresh_db: dict | None = None) -> tuple[str, str]:
    """Return (bucket, evidence) for ONE failed final attempt."""
    fresh_db = fresh_db or load_fresh_db()
    calls = tool_calls_with_results(rec)
    good_writes = audit.successful_write_calls(rec)
    infra = FAILURE_BUCKETS[4]
    # TODO(Block 3.8 – failure rules: infra & simulator): rules 5a and 4
    if rec["status"] == "error" or rec.get("termination_reason") in {"infra_error", "max_turns"}:
        return infra, (f"5a: status={rec['status']}, termination_reason={rec.get('termination_reason')}"
                       + (f", error={rec.get('error')}" if rec.get("error") else ""))
    drift = audit.sim_drift_evidence(rec, task, fresh_db, rules)
    if drift:
        return FAILURE_BUCKETS[3], f"4: simulator drift - {drift}"
    if audit.has_uncertainty(rec, rules):
        quote = next(m for m in user_messages(rec)
                     if any(mk in m.lower() for mk in rules["uncertainty_markers"]))
        return FAILURE_BUCKETS[3], f"4: user could not resolve the request: \"{quote[:60]}\""
    # TODO(Block 3.9 – failure rule: tool error): rule 2 (unrecovered tool error)
    for i, (tc, res) in enumerate(calls):
        if tc["name"] not in WRITE_TOOLS or not str(res).startswith("Error"):
            continue
        recovered = any(later["name"] == tc["name"] and not str(later_res).startswith("Error")
                        for later, later_res in calls[i + 1:])
        if not recovered:
            return FAILURE_BUCKETS[1], (f"2: {tc['name']} ({tc['id']}) returned \"{str(res)[:90]}\" and was never "
                                        f"retried successfully; args={tc['arguments']}")
    # TODO(Block 3.10 – failure rule: policy): rule 1 (replay, check before applying each write)
    env = RetailEnv(db=copy.deepcopy(fresh_db))
    for tc in good_writes:
        violated = check_action(env.db, tc["name"], tc["arguments"])
        if violated:
            return FAILURE_BUCKETS[0], (f"1: {tc['name']} ({tc['id']}) violates {', '.join(violated)}; "
                                        f"args={tc['arguments']}")
        env.call(tc["name"], tc["arguments"])
    # TODO(Block 3.11 – failure rules: truncation & state): rule 5b, rule 3, else Other
    if not good_writes and any(TRUNC in str(m["content"]) for m in rec["messages"] if m["role"] == "tool"):
        n_trunc = sum(TRUNC in str(m["content"]) for m in rec["messages"] if m["role"] == "tool")
        return infra, (f"5b: {n_trunc} tool output(s) cut by the harness ('{TRUNC}') and no successful "
                       f"write call (termination_reason={rec.get('termination_reason')})")
    golden_writes = [a for a in task["golden_actions"] if a["name"] in WRITE_TOOLS]
    golden_orders = {a["arguments"].get("order_id") for a in task["golden_actions"]}
    stray = sorted({tc["arguments"].get("order_id") for tc in good_writes} - golden_orders)
    if len(good_writes) < len(golden_writes) or stray:
        why = (f"{len(good_writes)} successful write(s) < {len(golden_writes)} golden write(s)"
               if len(good_writes) < len(golden_writes) else f"wrote to order(s) {stray} that no golden action touches")
        return FAILURE_BUCKETS[2], f"3: {why} (termination_reason={rec.get('termination_reason')})"
    return OTHER_BUCKET, (f"no rule fired: {len(good_writes)} successful write(s) vs {len(golden_writes)} golden, "
                          f"termination_reason={rec.get('termination_reason')}")


def failure_breakdown(records: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """One row per failed trial, sorted by (task_id, trial): task_id, trial, attempt, status, bucket, evidence."""
    fresh = load_fresh_db()
    rows = []
    for (tid, trial), r in sorted(final_attempts(records).items()):
        if r["status"] == "pass":
            continue
        bucket, ev = classify_failure(r, tasks[tid], rules, fresh)
        rows.append({"task_id": tid, "trial": trial, "attempt": r["attempt"], "status": r["status"],
                     "bucket": bucket, "evidence": ev})
    return rows


def prioritise(rows: list[dict], leverage: dict[str, float]) -> list[dict]:
    """Frequency x Fix-Leverage matrix. One row per bucket in FAILURE_BUCKETS + [OTHER_BUCKET] with keys
    bucket, count, share (= count / total failures, round 4), leverage, priority_score (= share * leverage,
    round 4), rank (1 = highest score; ties broken by higher count, then bucket name). Sorted by rank."""
    # TODO(Block 3.12 – prioritisation): Frequency x Fix-Leverage ranking
    counts = Counter(r["bucket"] for r in rows)
    total = sum(counts.values())
    out = []
    for bucket in FAILURE_BUCKETS + [OTHER_BUCKET]:
        share = round(counts[bucket] / total, 4) if total else 0.0
        lev = float(leverage.get(bucket, 0.0))
        out.append({"bucket": bucket, "count": counts[bucket], "share": share, "leverage": lev,
                    "priority_score": round(share * lev, 4)})
    out.sort(key=lambda p: (-p["priority_score"], -p["count"], p["bucket"]))
    for rank, p in enumerate(out, start=1):
        p["rank"] = rank
    return out
