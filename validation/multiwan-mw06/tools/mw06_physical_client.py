"""MW06 physical pilot driver, Windows side (LAB ONLY; experimental; never part of the Nexus runtime).

Drives an UNCHANGED MW05E server (vendor/mw05e-tools-v3/mw05e_server.py) started BY THE OPERATOR on the Android
device (Termux) over Tailscale, and compares the MW05E SafeClient defaults (BASELINE) with the MW06 adaptive client
layer (ADAPTIVE: mw06_adaptive.AdaptiveClient + Ledger) under operator-driven link interruptions.

Safety rules (same as mw05e_remote_client.py):
  * --host must be a literal IP address; a non-loopback host is refused without --authorized-remote-run
  * --out must be a NEW directory; the host address, the port and local paths are never written to the evidence
  * the HMAC secret comes from a hidden prompt (or MW05E_SECRET, popped from the environment at once); it is never
    written or printed (only its 16-hex fingerprint). The P5 child process receives it through a stdin pipe.
  * this script never touches the Windows link, the firewall or the antivirus: physical cuts are done BY THE OPERATOR
    on the phone side only, when prompted
  * evidence: mw05e_common.Evidence (append-only JSONL, fsync per record) + SHA256SUMS via write_manifest

Phases (each one can be skipped):
  --  authentication preflight (3 status probes; exit 3 unless at least one signed, correlated NOT_RECEIVED)
  P0  Tailscale path snapshot (mw06_telemetry.tailscale_path; `tailscale ping` and `netcheck` are ACTIVE probes)
  P1  telemetry baseline (authenticated COMPUTE_STATUS probes; nothing is executed)
  P2  BASELINE = MW05E SafeClient defaults: fixed 10 s read timeout, one submit, on UNKNOWN resolve(20 x 0.5 s);
      a resolution that never got a verified answer is recorded as UNKNOWN_UNRESOLVED (audit H2)
  P3  ADAPTIVE: AdaptiveClient + Ledger (<out>/client-state)
  P4  controlled interruption, once for baseline and once for adaptive (order recorded): background probes + tasks on a
      FIXED schedule (one task every --p4-pace s, independent of completions) while the OPERATOR cuts the phone's link.
      The outage is bounded by the probes; a cut with any delivered probe inside it is CUT_NOT_OBSERVED and excluded
      from the comparison (audit H3/M5)
  P5  client-crash reconcile: adaptive tasks in a CHILD process, killed; the Ledger is reopened and reconcile()
      resumes every open task with its ORIGINAL task_id (status first). The first status class per P5 task tells
      whether the server already had it at the kill (audit M1); id preservation is judged by mw06_verify (L2/D1)
  P6  Tailscale path snapshot again; summary event; manifest

--dry-run-loopback: host must be loopback; every exchange goes through mw06_faultproxy and the P4 cuts are replaced
by faultproxy outages. Such a run is a LOCAL EMULATION, labelled as such in the evidence; it is NOT physical evidence.

Exit codes: 0 done, 2 P5 ledger could not be reopened, 3 authentication preflight failed.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import random
import secrets
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ap = argparse.ArgumentParser(description="MW06 physical pilot client (LAB ONLY)")
ap.add_argument("--repo", default=os.path.join(ROOT, "base", "v2700"), help="V2700 checkout (read-only)")
ap.add_argument("--vendor", default=os.path.join(ROOT, "vendor", "mw05e-tools-v3"), help="unchanged MW05E tools v3")
ap.add_argument("--host", required=True, help="literal IP: the phone's Tailscale address, or 127.0.0.1 for a dry run")
ap.add_argument("--port", type=int, required=True)
ap.add_argument("--out", help="NEW evidence directory")
ap.add_argument("--authorized-remote-run", action="store_true")
ap.add_argument("--dry-run-loopback", action="store_true",
                help="loopback only; P4 cuts are emulated with a faultproxy outage (NOT physical evidence)")
ap.add_argument("--min-free-mib", type=int, default=300)
ap.add_argument("--k", type=int, default=10, help="tasks per behaviour in P2 and P3")
ap.add_argument("--workload", choices=("matrix", "echo", "transform"), default="matrix")
ap.add_argument("--matrix-n", type=int, default=8)
ap.add_argument("--task-deadline", type=float, default=180.0, help="adaptive per-task deadline (s)")
ap.add_argument("--probe-count", type=int, default=30)
ap.add_argument("--probe-interval", type=float, default=1.0)
ap.add_argument("--probe-timeout", type=float, default=5.0, help="probe connect AND read timeout (s)")
ap.add_argument("--active-pings", type=int, default=5, help="`tailscale ping` count in P0/P6 (0 = passive only)")
ap.add_argument("--cut-seconds", type=float, default=30.0)
ap.add_argument("--end-edge", choices=("after-restore", "before-restore"), default="after-restore",
                help="when the operator declares the END of a cut: after restoring (original) or while the link is "
                     "still cut, followed by a guard > probe timeout before restoring (complementary P4)")
ap.add_argument("--pre-cut", type=float, default=15.0, help="seconds of normal traffic before each cut")
ap.add_argument("--post-cut", type=float, default=30.0, help="seconds of traffic after the link is restored")
ap.add_argument("--p4-order", choices=("base-first", "adap-first"), default="base-first")
ap.add_argument("--p4-pace", type=float, default=3.0, help="fixed schedule: one P4 task every N seconds")
ap.add_argument("--p4-max-tasks", type=int, default=200)
ap.add_argument("--p4-max-concurrency", type=int, default=30,
                help="slots beyond this are recorded as skipped (kept below the server --max-connections 32)")
ap.add_argument("--cut-method", choices=("airplane", "starlink-wan", "wifi-off", "other"), default="airplane",
                help="operator-declared cut method on the PHONE side (recorded, not measured)")
ap.add_argument("--crash-tasks", type=int, default=6)
ap.add_argument("--crash-after", type=int, default=2, help="kill once this many intents exist and one is in flight")
ap.add_argument("--crash-delay", type=float, default=0.3)
ap.add_argument("--crash-matrix-n", type=int, default=150, help="P5 matrix size (slow enough to be in flight)")
ap.add_argument("--crash-threads", type=int, default=2)
ap.add_argument("--crash-timeout", type=float, default=180.0)
for _p in range(7):
    ap.add_argument(f"--skip-p{_p}", action="store_true")
# hidden: P5 child mode
ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
ap.add_argument("--child-state", help=argparse.SUPPRESS)
ap.add_argument("--child-evidence", help=argparse.SUPPRESS)
ap.add_argument("--child-prefix", help=argparse.SUPPRESS)
ap.add_argument("--child-n", type=int, default=0, help=argparse.SUPPRESS)
a = ap.parse_args()

try:
    LOOP = ipaddress.ip_address(a.host.strip("[]")).is_loopback  # a literal IP only, no DNS names
except ValueError:
    sys.exit("--host must be a literal IP address (loopback for dry runs, or the Tailscale address)")
if not LOOP and not a.authorized_remote_run:
    sys.exit("refusing a non-loopback host without --authorized-remote-run (requires the operator's specific authorization)")
if a.dry_run_loopback and not LOOP:
    sys.exit("--dry-run-loopback requires a loopback --host")
if not LOOP and not a.dry_run_loopback and not a.child and not sys.stdin.isatty() and not a.skip_p4:
    sys.exit("P4 needs the operator at an interactive console (or pass --skip-p4)")
HOST = a.host.strip("[]")

REPO, VENDOR = os.path.abspath(a.repo), os.path.abspath(a.vendor)
for p in (REPO, VENDOR, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
import mw05e_common as C  # noqa: E402
from mw05e_client_lib import SafeClient  # noqa: E402
from nexus_protocol import NexusProtocol  # noqa: E402
import mw06_adaptive as A  # noqa: E402
import mw06_telemetry as T  # noqa: E402

MODE = "LOOPBACK_EMULATION_NOT_PHYSICAL" if a.dry_run_loopback else ("loopback" if LOOP else "physical")
SERVER_KNOWS = {"CONFIRMED": True, "CONFIRMED_CACHED": True, "PENDING": True, "INTERRUPTED": True,
                "NOT_CONFIRMED": None, "NOT_RECEIVED": False, "UNKNOWN": None, "REJECTED": None}


def workload(kind, n, tag, i):
    """Distinct payload per task (so no two intents share a payload)."""
    salt = int(hashlib.sha256(f"{tag}:{i}".encode()).hexdigest()[:6], 16)
    if kind == "echo":
        return "echo", {"tag": tag, "i": i}
    if kind == "transform":
        return "data_transform", {"operation": "sum", "values": [salt % 1000, i] + list(range(8))}
    left = [[(r + c) % 7 for c in range(n)] for r in range(n)]
    left[0][0] = salt % 100000
    return "matrix_multiply", {"left": left, "right": [[(r * c) % 5 for c in range(n)] for r in range(n)]}


def redact_walk(o):
    if isinstance(o, dict):
        return {k: redact_walk(v) for k, v in o.items()}
    if isinstance(o, list):
        return [redact_walk(v) for v in o]
    if isinstance(o, str):
        return C.redact(o)
    return o


def err_rec(where, e):
    return {"event": "mw06_thread_error", "where": where, "exc": type(e).__name__, "msg": C.redact(str(e))[:200]}


def ledger_counts(path):
    c = {"intents": 0, "attempts": 0, "outcomes": 0, "torn": 0}
    att, out = set(), set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="\n") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    c["torn"] += 1
                    continue
                k = r.get("l")
                if k == "intent":
                    c["intents"] += 1
                elif k == "attempt":
                    c["attempts"] += 1
                    att.add(r["task_id"])
                elif k == "outcome":
                    c["outcomes"] += 1
                    out.add(r["task_id"])
    c["inflight"] = len(att - out)
    return c


# ============================================================================================ P5 child process
if a.child:
    line = sys.stdin.readline()  # secret through a pipe from the parent (never argv, never a file)
    os.environ["MW05E_SECRET"] = line.strip()
    SECRET = C.read_secret()  # validates and pops it again
    PROTO = NexusProtocol(SECRET)
    del SECRET, line
    L = A.Ledger(a.child_state)
    EVC = C.Evidence(a.child_evidence)
    EVC.write({"event": "child_header", "schema": "nexus-mw06/1", "run": "mw06-physical-p5-child", "mode": MODE,
               "n": a.child_n, "threads": a.crash_threads})
    nxt = iter(range(a.child_n))
    nlock = threading.Lock()

    def worker():
        try:
            ac = A.AdaptiveClient(SafeClient(PROTO, HOST, a.port), L, evidence=EVC, task_deadline=a.task_deadline,
                                  rng=random.Random(secrets.randbits(32)))
            while True:
                with nlock:
                    i = next(nxt, None)
                if i is None:
                    return
                name, payload = workload("matrix", a.crash_matrix_n, "p5", i)
                ac.run_task(name, payload, task_id=f"{a.child_prefix}{i:03d}", scenario="P5-child")
        except Exception as e:  # noqa: BLE001 - recorded, never silently dropped (audit L7)
            EVC.write(err_rec("P5-child-worker", e))

    ths = [threading.Thread(target=worker) for _ in range(max(1, a.crash_threads))]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    EVC.write({"event": "child_done"})
    EVC.close()
    L.close()
    sys.exit(0)

# ============================================================================================ parent
if not a.out:
    sys.exit("--out is required")
OUT = os.path.abspath(a.out)
OUT_NAME = os.path.basename(OUT)  # console output never shows full local paths (audit L2)
if os.path.exists(OUT):
    sys.exit(f"--out must be new: {OUT_NAME}")
fm = C.free_mib()
if fm is not None and fm < a.min_free_mib:
    sys.exit(f"BLOCKED_RAM: {fm} MiB free < {a.min_free_mib}")
SECRET = C.read_secret()
PROTO = NexusProtocol(SECRET)
FP = C.fingerprint(SECRET)
print(f"secret fingerprint: {FP}   (must be identical to the one printed by the server)", flush=True)  # audit H1
if a.skip_p5:
    del SECRET
os.makedirs(OUT)
EV = C.Evidence(os.path.join(OUT, "client.jsonl"))
RUN = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(2)
PFX = {"base": f"mw06-{RUN}-base-", "adap": f"mw06-{RUN}-adap-"}

PROXY = None
PORT_EFF = a.port
if a.dry_run_loopback:
    from mw06_faultproxy import FaultProxy
    PROXY = FaultProxy(a.port, plan=[], upstream_host=HOST)
    PORT_EFF = PROXY.port


def file_shas(d, pred):
    return {f: hashlib.sha256(open(os.path.join(d, f), "rb").read()).hexdigest()
            for f in sorted(os.listdir(d)) if pred(f)}


EV.write({"event": "header", "schema": "nexus-mw06/1", "run": "mw06-physical-client", "run_id": RUN, "mode": MODE,
          "emulated": bool(a.dry_run_loopback), "target": "loopback" if LOOP else "remote",
          "secret_fingerprint": FP, "free_mib": fm, "task_id_prefixes": PFX,
          "baseline_definition": "MW05E SafeClient defaults: read timeout 10 s, connect timeout 10 s, one submit, "
                                 "on UNKNOWN resolve(attempts=20, pause=0.5)",
          "args": {k: v for k, v in vars(a).items() if k not in ("host", "port", "repo", "vendor", "out")
                   and not k.startswith("child")},
          "vendor_tools_sha256": file_shas(VENDOR, lambda f: f.endswith(".py")),
          "mw06_tools_sha256": file_shas(HERE, lambda f: f.startswith("mw06_") and f.endswith(".py")),
          "components_sha256": {c: (hashlib.sha256(open(os.path.join(REPO, c), "rb").read()).hexdigest()
                                    if os.path.exists(os.path.join(REPO, c)) else "absent_in_client_package")
                                for c in C.COMPONENTS},
          "python": sys.version.split()[0], "platform": sys.platform,
          "operator_wan_declaration": C.redact(os.environ.get("MW05E_WAN_DECLARATION", "not declared"))[:200],
          "note": ("LOCAL EMULATION over mw06_faultproxy: no physical link was cut" if a.dry_run_loopback else
                   "physical link cuts are operator-driven on the phone side; timestamps are operator-confirmed and "
                   "the outage itself is bounded by the probes")})
with open(os.path.join(OUT, "RUN_INFO.json"), "x", encoding="utf-8", newline="\n") as f:
    f.write(json.dumps({"run_id": RUN, "mode": MODE, "task_id_prefixes": PFX, "secret_fingerprint": FP,
                        "ledgers": {"adaptive": "client-state/ledger.jsonl",
                                    "baseline": "client-state-baseline/ledger.jsonl"}}, indent=1, sort_keys=True) + "\n")


class CountingClient(SafeClient):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.n = 0

    def exchange(self, env, **kw):
        self.n += 1
        return super().exchange(env, **kw)


def new_sc(**kw):
    return SafeClient(PROTO, HOST, PORT_EFF, **kw)


def probe_sc():
    """Probe client: connect AND read bounded by --probe-timeout (audit L7: not the 10 s SafeClient default)."""
    return new_sc(timeout=a.probe_timeout, connect_timeout=a.probe_timeout)


def finish_and_exit(code, **summary):
    EV.write({"event": "summary", "run_id": RUN, "mode": MODE, **summary})
    for x in ("BL", "LEDGER"):
        try:
            globals()[x].close()
        except Exception:  # noqa: BLE001
            pass
    EV.close()
    if PROXY:
        PROXY.close()
    print("manifest:", C.write_manifest(OUT), "out:", OUT_NAME)
    sys.exit(code)


# ------------------------------------------------------------------------------------------------ auth preflight
pre = [T.probe(probe_sc(), timeout=a.probe_timeout) for _ in range(3)]
pre_ok = sum(1 for s in pre if s["ok"])
EV.write({"event": "mw06_auth_preflight", "sent": 3, "verified_not_received": pre_ok,
          "classes": [s["cls"] for s in pre], "details": [s["detail"] for s in pre]})
if not pre_ok:
    print("AUTH PREFLIGHT FAILED: no signed, correlated answer to 3 status probes.\n"
          "Check: same secret on both sides (compare fingerprints), server running and showing PORT, correct IP/port, "
          "Tailscale connected on both devices. Nothing was executed.", flush=True)
    if not a.skip_p5:
        del SECRET
    finish_and_exit(3, aborted="auth_preflight_failed")
print(f"auth preflight: {pre_ok}/3 verified", flush=True)

SB = CountingClient(PROTO, HOST, PORT_EFF, evidence=EV, timeout=10.0)  # MW05E SafeClient defaults
BL = A.Ledger(os.path.join(OUT, "client-state-baseline"))  # records the baseline (does not change its behaviour)
LEDGER = A.Ledger(os.path.join(OUT, "client-state"))
ADAP = A.AdaptiveClient(new_sc(), LEDGER, evidence=EV, task_deadline=a.task_deadline,
                        rng=random.Random(secrets.randbits(32)))
PHASES, TELEM, CUTS = {}, {}, []


def phase(name, state, **kw):
    EV.write({"event": "mw06_phase", "phase": name, "state": state, "t_monotonic": round(time.monotonic(), 3), **kw})
    print(f"[{time.strftime('%H:%M:%S')}] {name} {state}", flush=True)


RESOLVED_OK = ("CONFIRMED", "CONFIRMED_CACHED", "INTERRUPTED", "NOT_RECEIVED", "REJECTED")


def run_base(tid, name, payload, scenario, sb=None):
    """BASELINE = MW05E SafeClient defaults: one submit with a fixed 10 s timeout; on UNKNOWN, resolve by status
    (20 x 0.5 s). No reconnect/resend, no ledger-driven recovery (the ledger only records what happened).
    A resolution that never got a verified answer (e.g. every status query not_sent during the outage) is recorded
    as UNKNOWN_UNRESOLVED, never as NOT_CONFIRMED (audit H2): the server may well have executed the task."""
    sb = sb or SB
    t0 = time.monotonic()
    n0 = sb.n
    psha = C.payload_sha(name, payload)
    BL.append({"l": "intent", "task_id": tid, "name": name, "payload": payload, "payload_sha": psha,
               "allow_retry_interrupted": False})
    BL.append({"l": "attempt", "task_id": tid, "mid": "baseline"})
    r = sb.submit(name, payload, task_id=tid, scenario=scenario, kind="baseline_submit", timeout=10.0)
    r.pop("_response", None)
    first_cls, resolved = r.get("cls"), False
    fin = first_cls or "UNKNOWN"
    if first_cls == "UNKNOWN":
        r = sb.resolve(tid, expected_payload_sha=psha, scenario=scenario, attempts=20, pause=0.5) or r
        r.pop("_response", None)
        resolved = True
        c = r.get("cls")
        if c in RESOLVED_OK:
            fin = c
        elif c == "NOT_CONFIRMED" and r.get("status") == "failed":
            fin = "FAILED"
        else:
            fin = "UNKNOWN_UNRESOLVED"
    elif fin == "NOT_CONFIRMED" and r.get("status") == "failed":
        fin = "FAILED"
    BL.append({"l": "outcome", "task_id": tid, "cls": fin, "output_sha": r.get("output_sha256"), "baseline": True,
               "first_cls": first_cls, "detail": r.get("detail")})
    res = {"task_id": tid, "final": fin, "first_cls": first_cls, "exchanges": sb.n - n0,
           "resolved_by_status": resolved, "elapsed_ms": round((time.monotonic() - t0) * 1000, 3),
           "detail": r.get("detail"), "possibly_repeated": r.get("possibly_repeated")}
    EV.write(dict(res, event="mw06_baseline_task", scenario=scenario))
    return res


def summarize_results(rs):
    el = [r["elapsed_ms"] for r in rs]
    r3 = lambda v: None if v is None else round(v, 3)  # noqa: E731
    return {"n": len(rs), "finals": dict(Counter(r["final"] for r in rs)),
            "by_final_detail": dict(Counter(f"{r['final']}|{r.get('detail') or '-'}" for r in rs)),
            "exchanges_total": sum(r.get("exchanges", 0) for r in rs),
            "possibly_repeated": sum(1 for r in rs if r.get("possibly_repeated")),
            "elapsed_ms": {"p50": r3(T.pctl(el, .5)), "p95": r3(T.pctl(el, .95)), "max": r3(max(el)) if el else None,
                           "mean": r3(statistics.fmean(el)) if el else None}}


def ts_snapshot(label):
    if LOOP:
        EV.write({"event": "mw06_tailscale_path", "label": label, "observable": False,
                  "reason": "loopback run: no Tailscale peer involved"})
        return
    rec = redact_walk(T.tailscale_path(HOST, active_pings=a.active_pings))
    EV.write({"event": "mw06_tailscale_path", "label": label, "active_pings_requested": a.active_pings,
              "note": "status --json is passive; `tailscale ping` (disco) and `netcheck` (DERP/STUN) are ACTIVE and "
                      "may themselves trigger a path upgrade; addresses are never recorded", **rec})
    print(f"{label} tailscale path: passive={rec.get('passive', {}).get('path')} "
          f"active={ {k: rec.get('active', {}).get(k) for k in ('direct', 'derp')} }", flush=True)


# ------------------------------------------------------------------------------------------------ P0 / P1
if not a.skip_p0:
    phase("P0", "start")
    ts_snapshot("P0")
    phase("P0", "end")
if not a.skip_p1:
    phase("P1", "start")
    _, TELEM["P1"] = T.run_probes(probe_sc(), count=a.probe_count, interval=a.probe_interval, timeout=a.probe_timeout,
                                  evidence=EV, label="P1-baseline-telemetry")
    phase("P1", "end", summary=TELEM["P1"])
    print(f"P1 telemetry: loss={TELEM['P1']['loss']} p50_ms={TELEM['P1']['latency_ms']['p50']} "
          f"p95_ms={TELEM['P1']['latency_ms']['p95']}", flush=True)

# ------------------------------------------------------------------------------------------------ P2 / P3
if not a.skip_p2:
    phase("P2", "start", behaviour="baseline (MW05E SafeClient defaults)")
    rs = [run_base(f"{PFX['base']}{i:03d}", *workload(a.workload, a.matrix_n, "p2", i), "P2-baseline")
          for i in range(a.k)]
    PHASES["P2-baseline"] = summarize_results(rs)
    phase("P2", "end", summary=PHASES["P2-baseline"])
    print("P2 finals:", PHASES["P2-baseline"]["finals"], flush=True)
if not a.skip_p3:
    phase("P3", "start", behaviour="adaptive")
    rs = [ADAP.run_task(*workload(a.workload, a.matrix_n, "p3", i), task_id=f"{PFX['adap']}{i:03d}",
                        scenario="P3-adaptive") for i in range(a.k)]
    PHASES["P3-adaptive"] = summarize_results(rs)
    phase("P3", "end", summary=PHASES["P3-adaptive"], adaptive_timeout=ADAP.at.snapshot())
    print("P3 finals:", PHASES["P3-adaptive"]["finals"], flush=True)


# ------------------------------------------------------------------------------------------------ P4
def ask(msg):
    print("\n" + "=" * 78 + "\n" + msg + "\n" + "=" * 78, flush=True)
    input("Pressione ENTER / press ENTER > ")


def outage_bounds(samples, t_cut, t_restore):
    """Probe-measured outage around the operator's cut: the maximal run of undelivered probes that overlaps
    [t_cut, t_restore]. inner = [first failed send, last failed send]; outer = [last delivery before, first after].
    Returns None when no undelivered probe overlaps the declared cut."""
    s = sorted(samples, key=lambda x: x["t"])
    runs, cur = [], []
    for x in s:
        if not x["ok"]:
            cur.append(x)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    for run in runs:
        lo, hi = run[0]["t"], run[-1]["t"] + a.probe_timeout
        if lo <= t_restore and hi >= t_cut:
            before = [x["t"] + (x["rtt_ms"] or 0) / 1000 for x in s if x["ok"] and x["t"] < lo]
            after = [x["t"] for x in s if x["ok"] and x["t"] > run[-1]["t"]]
            return {"inner_start": run[0]["t"], "inner_end": run[-1]["t"],
                    "outer_start": max(before) if before else None, "outer_end": min(after) if after else None,
                    "undelivered_probes": len(run)}
    return None


def p4_window(mode, idx):
    label = f"P4-{mode}"
    stop_probe, stop_sched = threading.Event(), threading.Event()
    samples, results, skipped, task_threads = [], [], [], []
    psc = probe_sc()
    sem = threading.BoundedSemaphore(a.p4_max_concurrency)
    sched_t0 = [None]

    def probe_loop():
        i = 0
        try:
            while not stop_probe.is_set():
                s = T.probe(psc, timeout=a.probe_timeout)
                s["i"] = i
                i += 1
                samples.append(s)
                EV.write(dict(s, event="mw06_probe", label=label))
                stop_probe.wait(max(0.0, a.probe_interval - (time.monotonic() - s["t"])))
        except Exception as e:  # noqa: BLE001
            EV.write(err_rec(f"{label}-probe-loop", e))

    def run_slot(i, t_sched):
        try:
            name, payload = workload(a.workload, a.matrix_n, f"p4-{mode}", i)
            tid = f"{PFX[mode]}p4-{i:03d}"
            ts0 = time.monotonic()
            if mode == "base":
                r = run_base(tid, name, payload, label, sb=CountingClient(PROTO, HOST, PORT_EFF, evidence=EV, timeout=10.0))
            else:  # own SafeClient per slot, shared ledger and shared RTO estimator
                ac = A.AdaptiveClient(new_sc(), LEDGER, timeout=ADAP.at, evidence=EV, task_deadline=a.task_deadline,
                                      rng=random.Random(secrets.randbits(32)))
                r = ac.run_task(name, payload, task_id=tid, scenario=label)
            results.append(dict(r, slot=i, t_sched=t_sched, t_start=ts0, t_end=time.monotonic()))
        except Exception as e:  # noqa: BLE001
            EV.write(dict(err_rec(f"{label}-slot", e), slot=i))
        finally:
            sem.release()

    def scheduler():
        t0 = sched_t0[0] = time.monotonic()
        i = 0
        try:
            while not stop_sched.is_set() and i < a.p4_max_tasks:
                t_s = t0 + i * a.p4_pace
                if stop_sched.wait(max(0.0, t_s - time.monotonic())):
                    break
                if sem.acquire(blocking=False):
                    th = threading.Thread(target=run_slot, args=(i, t_s), daemon=True)
                    task_threads.append(th)
                    th.start()
                else:
                    skipped.append(i)
                    EV.write({"event": "mw06_p4_slot_skipped", "label": label, "slot": i, "cause": "max_concurrency"})
                i += 1
        except Exception as e:  # noqa: BLE001
            EV.write(err_rec(f"{label}-scheduler", e))

    phase("P4", "start", behaviour=mode, cut_index=idx, cut_seconds=a.cut_seconds, pace_s=a.p4_pace,
          cut_method="faultproxy-outage (EMULATED)" if a.dry_run_loopback else a.cut_method)
    if not a.dry_run_loopback:
        ask(f"P4 [{mode}] corte {idx + 1}/2. Prepare o Motorola (metodo declarado: {a.cut_method}).\n"
            f"Ao pressionar ENTER, comecam sondas + tarefas (uma a cada {a.p4_pace:g} s). Apos {a.pre_cut:.0f} s voce\n"
            "sera chamado para CORTAR. NUNCA desligue a fibra/rede do Windows; NAO mexa em firewall/antivirus.")
    th_probe = threading.Thread(target=probe_loop, daemon=True)
    th_sched = threading.Thread(target=scheduler, daemon=True)
    th_probe.start()
    th_sched.start()
    time.sleep(a.pre_cut)
    if a.dry_run_loopback:
        t_cut = time.monotonic()
        PROXY.start_outage(a.cut_seconds)
        EV.write({"event": "mw06_cut", "edge": "start", "behaviour": mode, "emulated": True, "physical": False,
                  "source": "faultproxy.start_outage", "t_monotonic": round(t_cut, 3)})
        time.sleep(a.cut_seconds)
        t_restore = time.monotonic()
        EV.write({"event": "mw06_cut", "edge": "end", "behaviour": mode, "emulated": True, "physical": False,
                  "source": "faultproxy outage expired", "t_monotonic": round(t_restore, 3)})
    else:
        ask(f">>> CORTE AGORA o enlace do Motorola ({a.cut_method}) e pressione ENTER logo em seguida.\n"
            "    (modo aviao: confira que o icone do Wi-Fi APAGOU; o Android pode manter o Wi-Fi ligado)")
        t_cut = time.monotonic()
        EV.write({"event": "mw06_cut", "edge": "start", "behaviour": mode, "emulated": False,
                  "source": "operator_confirmed", "cut_method": a.cut_method, "t_monotonic": round(t_cut, 3)})
        print(f"Mantenha cortado por {a.cut_seconds:.0f} s (o programa conta o tempo)...", flush=True)
        time.sleep(a.cut_seconds)
        EV.write({"event": "mw06_cut", "edge": "restore_requested", "behaviour": mode,
                  "t_monotonic": round(time.monotonic(), 3)})
        if a.end_edge == "before-restore":
            # Phase 2 diagnosis: with "ENTER after restoring", the declared end always LAGS the real restoration
            # (Wi-Fi reconnects first), so probes delivered after the real restoration fall inside the declared
            # window. Here the end is declared while the link is STILL CUT, and the link stays cut for a guard of at
            # least twice the probe timeout, so a probe started inside the window normally times out before the
            # restoration (connect and read timeouts are separate, so this is not a strict bound; any delivery inside
            # the window stays visible to the criterion). The CUT_OBSERVED criterion itself is unchanged.
            ask(">>> TEMPO ESGOTADO. Pressione ENTER AGORA, AINDA SEM religar o Wi-Fi do Motorola.")
            t_restore = time.monotonic()
            EV.write({"event": "mw06_cut", "edge": "end", "behaviour": mode, "emulated": False,
                      "source": "operator_confirmed", "end_edge": "declared_before_restore",
                      "t_monotonic": round(t_restore, 3), "confirmed_duration_s": round(t_restore - t_cut, 3)})
            guard = max(10.0, 2 * a.probe_timeout)
            print(f"    Mantenha o Wi-Fi DESLIGADO por mais {guard:.0f} s (margem de seguranca)...", flush=True)
            time.sleep(guard)
            EV.write({"event": "mw06_cut", "edge": "restore_instructed", "behaviour": mode, "guard_s": guard,
                      "t_monotonic": round(time.monotonic(), 3)})
            print(">>> RELIGUE AGORA o Wi-Fi do Motorola (rede da Starlink). Nao precisa pressionar nada.", flush=True)
        else:
            ask(">>> RESTAURE AGORA o enlace do Motorola e pressione ENTER logo apos restaurar.")
            t_restore = time.monotonic()
            EV.write({"event": "mw06_cut", "edge": "end", "behaviour": mode, "emulated": False,
                      "source": "operator_confirmed", "t_monotonic": round(t_restore, 3),
                      "confirmed_duration_s": round(t_restore - t_cut, 3)})
    time.sleep(a.post_cut)
    stop_sched.set()
    th_sched.join()
    for th in list(task_threads):
        th.join()
    stop_probe.set()
    th_probe.join()

    seg = lambda lo, hi: T.summarize([s for s in samples if lo <= s["t"] < hi], window_s=5.0)  # noqa: E731
    during = seg(t_cut, t_restore)
    # audit H3 + Codex r3: a cut counts as observed only if (a) probes were sent and none delivered during it,
    # (b) every failure during it is a NETWORK failure (not an authentication/correlation/server failure), and
    # (c) the authenticated path worked both before and after it (so the failure is attributable to the link)
    NET_DETAILS = ("not_sent_refused", "not_sent_connect_timeout", "not_sent_connect_error", "read_timeout", "send_timeout", "no_verified_response")
    fails = [s for s in samples if t_cut <= s["t"] < t_restore and not s["ok"]]
    net_only = all((s.get("detail") or "") in NET_DETAILS for s in fails)
    pre_ok = any(s["ok"] for s in samples if s["t"] < t_cut)
    post_ok = any(s["ok"] for s in samples if s["t"] >= t_restore)
    observed = during["sent"] > 0 and during["delivered"] == 0 and net_only and pre_ok and post_ok
    ob = outage_bounds(samples, t_cut, t_restore)
    tel = {"all": T.summarize(samples, window_s=5.0), "pre_cut": seg(float("-inf"), t_cut), "during_cut": during,
           "post_cut": seg(t_restore, float("inf"))}
    # classify each scheduled task against the probe-measured outage (outer bounds), audit M5
    o_lo = (ob["outer_start"] if ob and ob["outer_start"] is not None else (ob["inner_start"] if ob else t_cut))
    o_hi = (ob["outer_end"] if ob and ob["outer_end"] is not None else (ob["inner_end"] if ob else t_restore))
    for r in results:
        r["vs_outage"] = "before" if r["t_end"] < o_lo else ("after" if r["t_start"] > o_hi else "overlap")
    results.sort(key=lambda r: r["slot"])
    t0 = sched_t0[0]
    rel = lambda v: None if v is None else round(v - t0, 3)  # noqa: E731
    summ = {"cut_status": "CUT_OBSERVED" if observed else "CUT_NOT_OBSERVED",
            "end_edge": a.end_edge, "cut_method": a.cut_method,
            "cut_checks": {"probes_sent_during": during["sent"], "delivered_during": during["delivered"],
                           "failures_all_network_class": net_only, "path_ok_before": pre_ok, "path_ok_after": post_ok},
            "declared_cut_s": [rel(t_cut), rel(t_restore)], "declared_duration_s": round(t_restore - t_cut, 3),
            "probe_outage_s": None if ob is None else {k: (rel(v) if k != "undelivered_probes" else v)
                                                        for k, v in ob.items()},
            "schedule": {"pace_s": a.p4_pace, "slots_launched": len(task_threads), "slots_completed": len(results),
                         "slots_skipped": len(skipped)},
            "all": summarize_results(results),
            "before_outage": summarize_results([r for r in results if r["vs_outage"] == "before"]),
            "overlapping_outage": summarize_results([r for r in results if r["vs_outage"] == "overlap"]),
            "after_outage": summarize_results([r for r in results if r["vs_outage"] == "after"]),
            "slots": [{"slot": r["slot"], "t_sched": rel(r["t_sched"]), "t_end": rel(r["t_end"]),
                       "vs_outage": r["vs_outage"], "final": r["final"]} for r in results]}
    TELEM[label], PHASES[label] = tel, summ
    CUTS.append({"order": idx, "behaviour": mode, "emulated": bool(a.dry_run_loopback), "end_edge": a.end_edge,
                 "cut_status": summ["cut_status"], "declared_duration_s": summ["declared_duration_s"]})
    EV.write({"event": "mw06_telemetry_summary", "label": label, **tel})
    phase("P4", "end", behaviour=mode, summary={k: v for k, v in summ.items() if k != "slots"})
    print(f"{label}: {summ['cut_status']} (probes during cut sent={during['sent']} delivered={during['delivered']}); "
          f"overlapping finals {summ['overlapping_outage']['finals']}", flush=True)
    if not observed:
        print("  AVISO: o corte NAO foi observado pelas sondas; esta janela fica FORA da comparacao.", flush=True)


if not a.skip_p4:
    order = ["base", "adap"] if a.p4_order == "base-first" else ["adap", "base"]
    EV.write({"event": "mw06_p4_order", "order": order})
    for idx, mode in enumerate(order):
        p4_window(mode, idx)
    obs = {c["behaviour"]: c["cut_status"] == "CUT_OBSERVED" for c in CUTS}
    PHASES["P4-comparison"] = {
        "included": [m for m in order if obs.get(m)], "excluded_cut_not_observed": [m for m in order if not obs.get(m)],
        "overlapping_outage_finals": {m: PHASES[f"P4-{m}"]["overlapping_outage"]["finals"]
                                      for m in order if obs.get(m)},
        # Codex r3 M5: comparable only if both cuts were observed AND both windows ran the same full schedule
        "slots_launched": {m: PHASES[f"P4-{m}"]["schedule"]["slots_launched"] for m in order},
        "slots_skipped": {m: PHASES[f"P4-{m}"]["schedule"]["slots_skipped"] for m in order},
        "comparable": all(obs.get(m) for m in order)
        and len({PHASES[f"P4-{m}"]["schedule"]["slots_launched"] for m in order}) == 1
        and all(PHASES[f"P4-{m}"]["schedule"]["slots_skipped"] == 0 for m in order)}

# ------------------------------------------------------------------------------------------------ P5
if not a.skip_p5:
    phase("P5", "start")
    state = os.path.join(OUT, "client-state")
    LEDGER.close()  # release the single-writer lock: the child becomes the writer
    cprefix = f"{PFX['adap']}p5-"
    cmd = [sys.executable, "-I", "-B", os.path.abspath(__file__), "--child", "--repo", REPO, "--vendor", VENDOR,
           "--host", HOST, "--port", str(PORT_EFF), "--child-state", state,
           "--child-evidence", os.path.join(OUT, "child-p5.jsonl"), "--child-prefix", cprefix,
           "--child-n", str(a.crash_tasks), "--crash-matrix-n", str(a.crash_matrix_n),
           "--crash-threads", str(a.crash_threads), "--task-deadline", str(a.task_deadline)]
    if a.authorized_remote_run:
        cmd.append("--authorized-remote-run")
    lpath = os.path.join(state, "ledger.jsonl")
    base_counts = ledger_counts(lpath)
    child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    child.stdin.write(SECRET + "\n")
    child.stdin.close()
    del SECRET
    t0, killed, at_kill, trigger = time.monotonic(), False, None, "timeout"
    while time.monotonic() - t0 < a.crash_timeout and child.poll() is None:
        c = ledger_counts(lpath)
        if c["intents"] - base_counts["intents"] >= a.crash_after and c["inflight"] - base_counts["inflight"] >= 1:
            time.sleep(a.crash_delay)
            trigger = "inflight_seen"
            break
        time.sleep(0.05)
    at_kill = ledger_counts(lpath)
    if child.poll() is None:
        child.kill()  # hard kill (TerminateProcess / SIGKILL): a client crash, no cleanup runs
        killed = True
    else:
        trigger = "child_exited_before_kill"
    try:
        _, err = child.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        err = ""
    EV.write({"event": "mw06_p5_kill", "killed": killed, "trigger": trigger, "child_returncode": child.returncode,
              "ledger_before_child": base_counts, "ledger_at_kill_snapshot": at_kill,
              "ledger_after_kill": ledger_counts(lpath),
              "note": "ledger_at_kill_snapshot is read just before the kill; tasks may progress in between",
              "child_stderr_tail": C.redact((err or "")[-600:])})
    try:
        LEDGER = A.Ledger(state)  # reopen after the crash (a torn tail is cut; interior damage refuses)
    except RuntimeError as e:
        EV.write({"event": "mw06_p5_ledger_reopen_failed", "error": C.redact(str(e))[:200]})
        phase("P5", "end", error="ledger_reopen_failed")
        finish_and_exit(2, phases=PHASES, telemetry=TELEM, cuts=CUTS, aborted="P5 ledger reopen failed")
    open_before = LEDGER.open_tasks()
    p5_open = [k for k in open_before if k.startswith(cprefix)]
    ADAP = A.AdaptiveClient(new_sc(), LEDGER, evidence=EV, task_deadline=a.task_deadline,
                            rng=random.Random(secrets.randbits(32)))
    first_status = {}
    _orig_exchange = ADAP._exchange

    def _hooked(env, **kw):  # observe (never alter) the first status answer per task during reconcile (audit M1)
        r = _orig_exchange(env, **kw)
        tid = env["payload"].get("task_id")
        if kw.get("kind") == "status" and tid not in first_status:
            first_status[tid] = r.get("cls")
        return r

    ADAP._exchange = _hooked
    rec = ADAP.reconcile(scenario="P5-reconcile")
    ADAP._exchange = _orig_exchange
    rec_p5 = [r for r in rec if r["task_id"].startswith(cprefix)]  # audit L8
    rec_other = [r for r in rec if not r["task_id"].startswith(cprefix)]
    p5_ids = sorted(k for k in LEDGER.tasks if k.startswith(cprefix))
    had = {k: SERVER_KNOWS.get(first_status.get(k)) for k in p5_open}
    PHASES["P5-reconcile"] = {
        "killed": killed, "trigger": trigger, "torn_ledger_lines_on_reopen": LEDGER.torn,
        "p5_intents": len(p5_ids), "p5_open_at_reopen": len(p5_open),
        "p5_first_status_class": {k[len(cprefix):]: first_status.get(k) for k in p5_open},
        "server_had_task_at_reconcile": {"yes": sum(1 for v in had.values() if v is True),
                                    "no": sum(1 for v in had.values() if v is False),
                                    "unknown": sum(1 for v in had.values() if v is None)},
        "p5_reconciled": summarize_results(rec_p5),
        "other_open_tasks_reconciled": summarize_results(rec_other),
        "p5_finals_in_ledger": dict(Counter(LEDGER.tasks[k]["cls"] for k in p5_ids)),
        "open_after_reconcile": len(LEDGER.open_tasks()),
        "id_preservation": "judged by mw06_verify (L2 orphan executions / D1 duplicates) on the server journal"}
    phase("P5", "end", summary=PHASES["P5-reconcile"])
    print(f"P5: killed={killed} open_at_reopen={len(p5_open)} server_had_task_at_reconcile="
          f"{PHASES['P5-reconcile']['server_had_task_at_reconcile']} reconciled={PHASES['P5-reconcile']['p5_reconciled']['finals']}",
          flush=True)

# ------------------------------------------------------------------------------------------------ P6
if not a.skip_p6:
    phase("P6", "start")
    ts_snapshot("P6")
    phase("P6", "end")
finals_ledger = dict(Counter(v["cls"] for v in LEDGER.tasks.values()))
finals_base = dict(Counter(v["cls"] for v in BL.tasks.values()))
print(json.dumps({"run_id": RUN, "mode": MODE, "adaptive_ledger_finals": finals_ledger,
                  "baseline_ledger_finals": finals_base,
                  "p4_comparison": PHASES.get("P4-comparison")}, indent=1, sort_keys=True, default=str))
print("prefixes:", PFX["base"], PFX["adap"])
finish_and_exit(0, emulated=bool(a.dry_run_loopback), phases=PHASES, telemetry=TELEM, cuts=CUTS,
                adaptive_ledger_finals=finals_ledger, baseline_ledger_finals=finals_base,
                proxy_actions=dict(Counter(PROXY.log)) if PROXY else None, free_mib_end=C.free_mib())
