"""MW06 verifier (LAB ONLY): no-duplicate-effect check of a REAL MW05E server journal against the MW06 client ledger.

Effect = one 'task' record in the server journal (the server journals 'task' immediately before handing the task to
the real TaskWorker). A task_id with more than one 'task' record executed more than once.

Checks
  D1  every task_id has at most one 'task' record, except task ids whose later attempts the client explicitly
      allowed after INTERRUPTED (reported separately as possibly_repeated, never silently accepted)
  D2  every 'done' record belongs to a task_id with a 'task' record; at most one 'done' per task_id
  L1  every ledger task with a terminal CONFIRMED/CONFIRMED_CACHED outcome is 'done'/completed in the journal and
      the output_sha matches
  L2  every journal task_id that starts with the run prefix is known to the ledger (no orphan executions)
  L3  task ids are preserved: the ledger never holds two intents for the same payload within one run

Verdicts: NO_DUPLICATE_EFFECTS_PASS | PASS_WITH_DECLARED_REPEATS (opted-in retries after INTERRUPTED, each backed by
a durable retry_auth and never after a completion) | FAIL | INCONCLUSIVE_NO_LEDGER | FAIL_CLOSED_MALFORMED_EVIDENCE.

Usage: python -I -B mw06_verify.py --journal <server state>/journal.jsonl --ledger <client state>/ledger.jsonl
                                    (--prefix <task id prefix> | --ledger-ids-only) [--out <NEW json>]
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict


def load_jsonl_detail(path):
    """Returns (records, final_torn, interior_malformed). Only an unterminated, unparsable LAST line is a torn tail;
    anything else that does not parse is interior damage and makes the verification fail closed."""
    with open(path, encoding="utf-8", newline="\n") as f:
        lines = f.readlines()
    recs, final_torn, interior = [], 0, 0
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        try:
            recs.append(json.loads(ln))
        except ValueError:
            if i == len(lines) - 1 and not ln.endswith("\n"):
                final_torn += 1
            else:
                interior += 1
    return recs, final_torn, interior


def load_jsonl(path):
    recs, final_torn, interior = load_jsonl_detail(path)
    return recs, final_torn + interior


def verify(journal_recs, ledger_recs, prefix="", *, journal_interior_malformed=0, ledger_interior_malformed=0,
           journal_final_torn=0):
    """Fail-closed duplicate-effect check. Scope = task ids starting with prefix (journal AND ledger); with an empty
    prefix the scope is the ledger's own ids only (reported as such: journal-only ids cannot be seen then)."""
    intents, outcomes, retry_auths = {}, {}, Counter()
    if prefix:  # review r2: the scope applies to the ledger too, so unrelated intents cannot make an empty scope pass
        ledger_recs = [r for r in ledger_recs if str(r.get("task_id", "")).startswith(prefix)]
    for r in ledger_recs:
        if r.get("l") == "intent":
            intents[r["task_id"]] = r
        elif r.get("l") == "outcome":
            outcomes[r["task_id"]] = r
        elif r.get("l") == "retry_auth":
            retry_auths[r["task_id"]] += 1
    sel = (lambda k: k.startswith(prefix)) if prefix else (lambda k: k in intents)
    seq = defaultdict(list)  # task_id -> ordered journal kinds ('task' / 'done')
    dones = defaultdict(list)
    for r in journal_recs:
        k = r.get("j")
        if k in ("task", "done") and sel(r.get("task_id", "")):
            seq[r["task_id"]].append(k)
            if k == "done":
                dones[r["task_id"]].append(r)
    tasks = {k: v.count("task") for k, v in seq.items()}
    dup, declared = {}, {}
    for k, n in tasks.items():
        if n <= 1:
            continue
        it = intents.get(k)
        s = seq[k]
        # a declared repeat: opted in, one durable retry_auth per extra run, and no completion before a re-run
        clean = all(not (a == "done" and b == "task") for a, b in zip(s, s[1:]))
        # the client grants at most ONE retry, so at most two runs can ever be declared
        if it and it.get("allow_retry_interrupted") and n == 2 and retry_auths[k] >= 1 and clean:
            declared[k] = n
        else:
            dup[k] = n
    multi_done = {k: len(v) for k, v in dones.items() if len(v) > 1}
    done_without_task = [k for k in dones if tasks.get(k, 0) == 0]
    l1_bad = []
    for k, o in outcomes.items():
        if o["cls"] in ("CONFIRMED", "CONFIRMED_CACHED"):
            d = dones.get(k)
            if not d or d[-1].get("status") != "completed" or (o.get("output_sha") and d[-1].get("output_sha") != o["output_sha"]):
                l1_bad.append(k)
    orphans = [k for k in tasks if k not in intents]
    # audit H2: executed and completed on the server, but the client never confirmed it (lost acknowledgement)
    exec_not_conf = [k for k, d in dones.items() if d[-1].get("status") == "completed" and k in intents
                     and outcomes.get(k, {}).get("cls") not in ("CONFIRMED", "CONFIRMED_CACHED")]
    by_payload = Counter(r["payload_sha"] + "|" + r["name"] for r in intents.values())
    finals = Counter(o["cls"] for o in outcomes.values())
    unresolved = [k for k in intents if k not in outcomes or outcomes[k]["cls"] not in
                  ("CONFIRMED", "CONFIRMED_CACHED", "REJECTED", "FAILED", "INTERRUPTED")]
    res = {"scope": f"prefix:{prefix}" if prefix else "ledger_ids_only", "journal_task_ids": len(tasks),
           "ledger_intents": len(intents), "ledger_finals": dict(finals), "unresolved_in_ledger": len(unresolved),
           "D1_duplicate_executions": len(dup), "D1_declared_repeats_after_interrupt": len(declared),
           "D2_multi_done": len(multi_done), "D2_done_without_task": len(done_without_task),
           "L1_confirmed_not_matching_journal": len(l1_bad), "L2_orphan_executions": len(orphans),
           "L3_payloads_with_several_task_ids": sum(1 for v in by_payload.values() if v > 1),
           "executed_but_not_confirmed_by_client": len(exec_not_conf),
           "journal_interior_malformed": journal_interior_malformed,
           "ledger_interior_malformed": ledger_interior_malformed, "journal_final_torn": journal_final_torn}
    if journal_interior_malformed or ledger_interior_malformed:
        res["verdict"] = "FAIL_CLOSED_MALFORMED_EVIDENCE"
    elif dup or multi_done or done_without_task or l1_bad or orphans:
        res["verdict"] = "FAIL"
    elif not intents:
        res["verdict"] = "INCONCLUSIVE_NO_LEDGER"
    elif journal_final_torn:
        res["verdict"] = "INCONCLUSIVE_TORN_JOURNAL_TAIL"  # a record may be missing: no pass on partial evidence
    elif declared:
        res["verdict"] = "PASS_WITH_DECLARED_REPEATS"
    else:
        res["verdict"] = "NO_DUPLICATE_EFFECTS_PASS"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", required=True)
    ap.add_argument("--ledger", required=True)
    sc = ap.add_mutually_exclusive_group(required=True)  # explicit scope (fail closed)
    sc.add_argument("--prefix", default="")
    sc.add_argument("--ledger-ids-only", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    j, jt, ji = load_jsonl_detail(a.journal)
    lg, lt, li = load_jsonl_detail(a.ledger)
    res = verify(j, lg, a.prefix, journal_interior_malformed=ji, ledger_interior_malformed=li, journal_final_torn=jt)
    res.update(journal_final_torn_lines=jt, ledger_final_torn_lines=lt)
    txt = json.dumps(res, indent=1, sort_keys=True)
    print(txt)
    if a.out:
        if os.path.exists(a.out):
            sys.exit("--out must be new")
        with open(a.out, "x", encoding="utf-8", newline="\n") as f:
            f.write(txt + "\n")
    sys.exit(0 if res["verdict"] in ("NO_DUPLICATE_EFFECTS_PASS", "PASS_WITH_DECLARED_REPEATS") else 1)


if __name__ == "__main__":
    main()
