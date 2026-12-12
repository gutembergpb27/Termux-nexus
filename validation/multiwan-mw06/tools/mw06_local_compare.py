"""MW06 local comparison: ORIGINAL (MW05E SafeClient semantics) vs ADAPTIVE (MW06) under identical, controlled
interruptions (LAB ONLY, loopback only).

Real components: the unchanged MW05E v3 server process (V2700 protocol, journal, task_id idempotency, real TaskWorker),
the unchanged SafeClient, real TCP. Emulated: the link failures (mw06_faultproxy on 127.0.0.1). The results are a
local emulation and are NOT evidence of physical Starlink/fiber behaviour.

Each mode gets its own fresh server process and state dir, so each server journal is verified on its own.
Scenarios (same plan for both modes):
  S1 clean          20 echo tasks, no faults
  S2 lost_answer    10 tasks, the first answer of each is dropped after server execution
  S3 refused        10 tasks, the first connection of each is reset before anything is sent
  S4 outage         10 tasks; an outage of --outage seconds starts right before EACH submission (identical
                    per-task fault for both modes; review r1 #6)
  S5 spike          10 tasks, first answer delayed 1500 ms (adaptive RTO may fire early: must stay duplicate-free)
  S6 client_crash   adaptive: a child client process is killed while its tasks are in flight, a new process
                    reconciles the ledger (original ids). original: the same kill; the child holds no ledger, so
                    the outcome of the in-flight tasks is lost to the client (counted, server checked)
  S7 server_restart a long matrix task is in flight when the server process is killed and restarted on the same
                    state dir; the client must not cause a silent re-execution

Usage: python -B mw06_local_compare.py --out <NEW dir> [--outage 5]
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(HERE)
REPO = os.path.join(LAB, "base", "v2700")
VENDOR = os.path.join(LAB, "vendor", "mw05e-tools-v3")
sys.path[:0] = [HERE, VENDOR, REPO]
import mw05e_common as C  # noqa: E402
import mw06_adaptive as A  # noqa: E402
import mw06_verify as V  # noqa: E402
from mw06_faultproxy import FaultProxy  # noqa: E402
from mw05e_client_lib import SafeClient  # noqa: E402
from nexus_protocol import NexusProtocol  # noqa: E402

BASE_TIMEOUT = 10.0  # MW05E remote client default


def matrix(n):
    return {"left": [[(i + j) % 7 for j in range(n)] for i in range(n)], "right": [[(i * j) % 5 for j in range(n)] for i in range(n)]}


class Server:
    def __init__(self, state, evdir, label):
        self.state, self.evdir, self.label, self.n = state, evdir, label, 0
        self.p = None
        self.start()

    def start(self):
        self.n += 1
        env = dict(os.environ, MW05E_SECRET=SECRET)
        self.p = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(VENDOR, "mw05e_server.py"), "--repo", REPO,
                                   "--bind", "127.0.0.1", "--port", str(getattr(self, "port", 0)), "--state-dir", self.state,
                                   "--evidence", os.path.join(self.evdir, f"server-{self.label}-{self.n}.jsonl"),
                                   "--label", self.label], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True)
        line = self.p.stdout.readline()
        if not line.startswith("PORT "):
            raise RuntimeError("server did not start")
        self.port = int(line.split()[1])

    def kill(self):
        self.p.kill()
        self.p.wait(10)

    def restart(self):
        self.kill()
        for _ in range(50):  # the port may linger briefly on Windows
            try:
                self.start()
                return
            except RuntimeError:
                time.sleep(0.2)
        raise RuntimeError("restart failed")


def baseline_task(sc, ledger, name, payload, task_id, scenario):
    """Original MW05E client behaviour: one submit with a fixed 10 s timeout; on UNKNOWN/PENDING, resolve() by status
    (20 x 0.5 s); nothing else. The ledger here only RECORDS for verification; the logic never reads it."""
    psha = C.payload_sha(name, payload)
    ledger.append({"l": "intent", "task_id": task_id, "name": name, "payload": payload, "payload_sha": psha})
    t0 = time.monotonic()
    env = sc.task_envelope(task_id, name, payload)
    ledger.append({"l": "attempt", "task_id": task_id, "mid": env["message_id"]})
    r = sc.exchange(env, timeout=BASE_TIMEOUT, scenario=scenario, kind="submit")
    n = 1
    if r.get("cls") in ("UNKNOWN", "PENDING"):
        r = sc.resolve(task_id, expected_payload_sha=psha, scenario=scenario, attempts=20, pause=0.5)
        n += 20 if r is None else 1
    fin = A.AdaptiveClient._final_cls(r or {}) or (r or {}).get("cls") or "UNKNOWN"
    if fin == "NOT_CONFIRMED":
        fin = "GAVE_UP_NOT_CONFIRMED"
    ledger.append({"l": "outcome", "task_id": task_id, "cls": fin, "output_sha": (r or {}).get("output_sha256")})
    return {"task_id": task_id, "final": fin, "elapsed_ms": round((time.monotonic() - t0) * 1000, 3), "exchanges": n}


def child_main(a):
    """Client process that gets killed mid-flight (S6)."""
    proto = NexusProtocol(C.read_secret())
    sc = SafeClient(proto, "127.0.0.1", a.child_port, timeout=BASE_TIMEOUT)
    ids = a.child_ids.split(",")
    if a.child_mode == "adaptive":
        led = A.Ledger(a.child_state)
        ac = A.AdaptiveClient(sc, led, task_deadline=600)
        for tid in ids:
            led.append({"l": "intent", "task_id": tid, "name": "echo", "payload": {"v": tid},
                        "payload_sha": C.payload_sha("echo", {"v": tid}), "allow_retry_interrupted": False})
        print("READY", flush=True)
        for tid in ids:
            ac.drive(tid, scenario="S6-child")
    else:
        print("READY", flush=True)
        for tid in ids:
            sc.exchange(sc.task_envelope(tid, "echo", {"v": tid}), timeout=BASE_TIMEOUT, scenario="S6-child")
    time.sleep(3600)


def run_mode(mode, out):
    st = os.path.join(out, mode, "server-state")
    cst = os.path.join(out, mode, "client-state")
    os.makedirs(st)
    srv = Server(st, os.path.join(out, mode), mode)
    px = FaultProxy(srv.port)
    ev = C.Evidence(os.path.join(out, mode, "client.jsonl"))
    proto = NexusProtocol(SECRET)
    sc = SafeClient(proto, "127.0.0.1", px.port, timeout=BASE_TIMEOUT, evidence=ev if mode == "original" else None)
    led = A.Ledger(cst)
    ac = A.AdaptiveClient(sc, led, evidence=ev, task_deadline=120) if mode == "adaptive" else None
    res = {}
    pfx = f"mw06-{RUN}-{mode[:4]}-"

    def go(scn, name, payload, **kw):
        tid = f"{pfx}{scn}-{secrets.token_hex(4)}"
        if mode == "original":
            r = baseline_task(sc, led, name, payload, tid, scn)
        else:
            r = ac.run_task(name, payload, task_id=tid, scenario=scn, **kw)
        res.setdefault(scn, []).append(r)
        return r

    # warm the adaptive estimator identically for both (5 clean echoes, recorded under S0)
    for i in range(5):
        go("S0", "echo", {"w": i})
    for i in range(20):
        go("S1", "echo", {"v": i})
    for i in range(10):
        px.set_plan(["drop_response"])
        go("S2", "data_transform", {"operation": "sum", "values": list(range(i + 2))})
    for i in range(10):
        px.set_plan(["refuse"])
        go("S3", "echo", {"r": i})
    t_out = time.monotonic()
    for i in range(10):
        px.start_outage(OUTAGE)
        go("S4", "echo", {"o": i})
    res["S4_outage_s"] = OUTAGE
    res["S4_batch_wall_s"] = round(time.monotonic() - t_out, 3)
    for i in range(10):
        px.set_plan(["delay:1500"])
        go("S5", "echo", {"d": i})
    px.set_plan([])

    # S6 client crash: child client process, killed while tasks are blackholed in flight
    ids = [f"{pfx}S6-{secrets.token_hex(4)}" for _ in range(5)]
    cst6 = os.path.join(out, mode, "client-state-S6")
    # deterministic in-flight state at the kill: task 1 executes and its answer is lost, the very next connection
    # starts a long outage, so the child is stuck with task 1 unresolved and tasks 2..5 not yet sent
    px.set_plan(["drop_response", "outage:60"])
    env = dict(os.environ, MW05E_SECRET=SECRET)
    ch = subprocess.Popen([sys.executable, "-B", __file__, "--child", "--child-mode", mode, "--child-port", str(px.port),
                           "--child-state", cst6, "--child-ids", ",".join(ids), "--out", "-"], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    ch.stdout.readline()
    t_wait = time.monotonic()  # kill only once the proxy has OBSERVED the lost answer and the outage (review r2)
    while time.monotonic() - t_wait < 30 and px.log[-2:] != ["drop_response", "blackhole"]:
        time.sleep(0.05)
    time.sleep(0.5)
    s6_obs = list(px.log[-2:])
    ch.kill()
    ch.wait(10)
    px.start_outage(0)  # link back
    px.set_plan([])
    s6 = {"killed_child_with_tasks": len(ids), "proxy_observed_before_kill": s6_obs,
          "server_tasks_before_reconcile": sum(1 for r in V.load_jsonl(os.path.join(st, "journal.jsonl"))[0]
                                               if r.get("j") == "task" and r["task_id"] in ids)}
    if mode == "adaptive":
        led6 = A.Ledger(cst6)
        ac6 = A.AdaptiveClient(sc, led6, evidence=ev, task_deadline=120)
        rec = ac6.reconcile(scenario="S6-reconcile")
        s6["reconciled"] = [r["final"] for r in rec]
        s6["reconciled_ids_preserved"] = sorted(r["task_id"] for r in rec) == sorted(
            k for k in led6.tasks if k in ids) and set(r["task_id"] for r in rec) <= set(ids)
        led6.close()
    else:
        s6["client_outcome_known"] = 0  # no client state survives the crash in the original client
        s6["intents_lost_by_client"] = len(ids)
    res["S6"] = s6

    # S7 server restart while a long task is in flight
    tid7 = f"{pfx}S7-{secrets.token_hex(4)}"
    big = matrix(300)
    import threading
    box = {}

    def run7():
        if mode == "original":
            box["r"] = baseline_task(sc, led, "matrix_multiply", big, tid7, "S7")
        else:
            box["r"] = ac.run_task("matrix_multiply", big, task_id=tid7, scenario="S7")

    th = threading.Thread(target=run7)
    th.start()
    jp = os.path.join(st, "journal.jsonl")  # synchronize on the server journal, not on a fixed sleep (review r1 #6)
    t_wait = time.monotonic()
    running = False
    while time.monotonic() - t_wait < 30 and not running:
        time.sleep(0.05)
        recs = V.load_jsonl(jp)[0]
        running = any(r.get("j") == "task" and r.get("task_id") == tid7 for r in recs) and             not any(r.get("j") == "done" and r.get("task_id") == tid7 for r in recs)
    res["S7_in_flight_at_kill_proven_by_journal"] = running
    srv.restart()
    px.up = ("127.0.0.1", srv.port)
    th.join(300)
    res["S7"] = [box.get("r")]
    px.close()
    srv.kill()
    led.close()
    ev.close()

    # verification on the REAL server journal (both ledgers of the mode)
    j, _, ji = V.load_jsonl_detail(os.path.join(st, "journal.jsonl"))
    lg, _, li = V.load_jsonl_detail(os.path.join(cst, "ledger.jsonl"))
    if os.path.exists(os.path.join(cst6, "ledger.jsonl")):
        lg += V.load_jsonl(os.path.join(cst6, "ledger.jsonl"))[0]
    else:  # original S6: record the intents the killed child had, for orphan accounting only
        lg += [{"l": "intent", "task_id": t, "name": "echo", "payload": {"v": t},
                "payload_sha": C.payload_sha("echo", {"v": t})} for t in ids]
    ver = V.verify(j, lg, prefix=pfx, journal_interior_malformed=ji, ledger_interior_malformed=li)
    s6_exec = sum(1 for r in j if r.get("j") == "task" and r["task_id"] in ids)
    res["S6"]["server_executions_of_child_tasks"] = s6_exec
    res["S6"]["child_tasks_executed_more_than_once"] = sum(
        1 for t in ids if sum(1 for r in j if r.get("j") == "task" and r["task_id"] == t) > 1)
    return res, ver


def agg(rows):
    rows = [r for r in rows if r]
    fin = {}
    for r in rows:
        fin[r["final"]] = fin.get(r["final"], 0) + 1
    el = sorted(r["elapsed_ms"] for r in rows)
    return {"n": len(rows), "finals": fin, "confirmed": sum(v for k, v in fin.items() if k.startswith("CONFIRMED")),
            "elapsed_ms_p50": el[len(el) // 2] if el else None, "elapsed_ms_max": el[-1] if el else None,
            "exchanges": sum(r.get("exchanges", 0) for r in rows)}


def main():
    global SECRET, RUN, OUTAGE
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--outage", type=float, default=5.0, help="per-task outage seconds in S4")
    ap.add_argument("--child", action="store_true")
    ap.add_argument("--child-mode")
    ap.add_argument("--child-port", type=int)
    ap.add_argument("--child-state")
    ap.add_argument("--child-ids")
    a = ap.parse_args()
    if a.child:
        return child_main(a)
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        sys.exit("--out must be new")
    os.makedirs(out)
    SECRET, RUN, OUTAGE = secrets.token_hex(32), time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), a.outage
    summary = {"schema": "nexus-mw06-local-compare/1", "run": RUN, "kind": "LOCAL_EMULATION_NOT_PHYSICAL",
               "secret_fingerprint": C.fingerprint(SECRET), "python": sys.version.split()[0],
               "tools_sha256": {f: __import__("hashlib").sha256(open(os.path.join(d, f), "rb").read()).hexdigest()
                                for d in (HERE, VENDOR) for f in sorted(os.listdir(d)) if f.endswith(".py")}}
    for mode in ("original", "adaptive"):
        res, ver = run_mode(mode, out)
        summary[mode] = {"verify": ver, "S4_outage_s": res.pop("S4_outage_s"), "S4_batch_wall_s": res.pop("S4_batch_wall_s"),
                         "S7_in_flight_at_kill_proven_by_journal": res.pop("S7_in_flight_at_kill_proven_by_journal"),
                         "S6": res.pop("S6"),
                         "scenarios": {k: agg(v) for k, v in sorted(res.items())}}
        print(mode, json.dumps(summary[mode], sort_keys=True), flush=True)
    with open(os.path.join(out, "summary.json"), "x", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("manifest:", C.write_manifest(out), "out:", out)


if __name__ == "__main__":
    main()
