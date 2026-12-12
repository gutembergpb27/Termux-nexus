"""MW05E local validation on Windows LOOPBACK (127.0.0.1 only; no external network; nothing on the Android device).
Starts mw05e_server.py processes, drives them with mw05e_client_lib (and the unmodified TransportNodeExecutor for the
compatibility check), and writes evidence into a NEW directory. Fresh random secret per run, never written.

Usage: python -I -B mw05e_local_validation.py --repo C:\\Nexus-W12-lab\\multiwan04-offline-main --out <NEW dir>
"""

import argparse
import json
import os
import random
import secrets
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mw05e_common as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--n", type=int, default=100)
ap.add_argument("--min-free-mib", type=int, default=300)
a = ap.parse_args()
REPO, OUT = os.path.abspath(a.repo), os.path.abspath(a.out)
if os.path.exists(OUT):
    sys.exit(f"--out must be new: {OUT}")
fm = C.free_mib()
if fm is not None and fm < a.min_free_mib:
    sys.exit(f"BLOCKED_RAM: {fm} MiB free < {a.min_free_mib}")
os.makedirs(OUT)
EV = C.Evidence(os.path.join(OUT, "client.jsonl"))
PROV = C.provenance(REPO)
EV.write({"event": "header", "schema": C.SCHEMA, "run": "local-validation", "network_scope": "127.0.0.1 only",
          "free_mib": fm, "provenance": PROV,
          "tools_sha256": {f: __import__("hashlib").sha256(open(os.path.join(HERE, f), "rb").read()).hexdigest()
                           for f in sorted(os.listdir(HERE)) if f.endswith(".py")}})
sys.path.insert(0, REPO)
from nexus_protocol import NexusProtocol, ReplayCache  # noqa: E402
import nexus.compute.transport_executor as te  # noqa: E402
from nexus.compute.task import ComputeTask  # noqa: E402
from nexus_transport import recv_message, send_message  # noqa: E402
import socket  # noqa: E402
from mw05e_client_lib import SafeClient  # noqa: E402

SECRET = secrets.token_hex(32)
PROTO = NexusProtocol(SECRET)
EV.write({"event": "secret", "fingerprint": C.fingerprint(SECRET)})
SRV = {}


def start(label, state, port=0, **opts):
    cmd = [sys.executable, "-I", "-B", os.path.join(HERE, "mw05e_server.py"), "--repo", REPO, "--bind", "127.0.0.1",
           "--port", str(port), "--state-dir", os.path.join(OUT, state), "--evidence",
           os.path.join(OUT, f"server-{label}.jsonl"), "--label", label]
    for k, v in opts.items():
        cmd += [f"--{k.replace('_', '-')}", str(v)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open(os.path.join(OUT, f"server-{label}.stderr.txt"), "x"),
                         text=True, env={**os.environ, "MW05E_SECRET": SECRET})
    line = p.stdout.readline().strip()
    if not line.startswith("PORT "):
        raise RuntimeError(f"server {label}: {line!r}")
    SRV[label] = p
    EV.write({"event": "server_start", "label": label, "state": state, "opts": opts})
    return int(line.split()[1])


def stop(label, kill=False):
    p = SRV[label]
    p.kill() if kill else p.terminate()
    p.wait(10)
    EV.write({"event": "server_stop", "label": label, "kill": kill})


def note(**kw):
    EV.write({"event": "check", **kw})
    return kw


def journal(state):
    path = os.path.join(OUT, state, "journal.jsonl")
    out = []
    for ln in open(path, encoding="utf-8"):
        try:
            out.append(json.loads(ln))
        except ValueError:
            out.append({"j": "TORN"})
    return out


def runs_of(state, task_id):
    return sum(1 for j in journal(state) if j.get("j") == "task" and j.get("task_id") == task_id)


def matrix(n):
    return {"left": [[(i + j) % 7 for j in range(n)] for i in range(n)], "right": [[(i * j) % 5 for j in range(n)] for i in range(n)]}


SLOW = matrix(300)
checks = []

# ------------------------------------------------------------------ L1 latency baseline + L2 compatibility
port = start("A", "state-A")
cl = SafeClient(PROTO, "127.0.0.1", port, evidence=EV)
for i in range(5):
    cl.submit("echo", {"v": i}, scenario="L1-warmup", kind="echo_tiny")
kinds = [("echo_tiny", "echo", {"v": 1}), ("data_transform", "data_transform", {"operation": "sum", "values": list(range(8))}),
         ("matrix_8x8", "matrix_multiply", matrix(8))] * a.n
random.Random(505).shuffle(kinds)
lat_fail = 0
for kind, name, payload in kinds:
    r = cl.submit(name, payload, scenario="L1-latency", kind=kind)
    lat_fail += r.get("cls") != "CONFIRMED"
    time.sleep(0.01)
checks.append(note(id="L1", what="latency baseline, all CONFIRMED and correlated", ok=lat_fail == 0, failures=lat_fail))
ex = te.TransportNodeExecutor({"MW05E-SRV": {"ip": "127.0.0.1", "tcp_port": port}}, protocol=PROTO, sender_id="MW05E-CLI",
                              timeout=10, replay_cache=ReplayCache())
ok = 0
for i in range(20):
    try:
        ok += ex("MW05E-SRV", ComputeTask(name="echo", payload={"v": i})) == {"v": i}
    except Exception:  # noqa: BLE001
        pass
checks.append(note(id="L2", what="unmodified TransportNodeExecutor works against the MW05E server (wire compatible)", ok=ok == 20, confirmed=ok))

# ------------------------------------------------------------------ L3 client timeout -> resolve by status, no re-execution
r = cl.submit("matrix_multiply", SLOW, scenario="L3-client-timeout", kind="matrix_300", timeout=0.5)
tid = r["task_id"]
res = cl.resolve(tid, expected_payload_sha=C.payload_sha("matrix_multiply", SLOW), scenario="L3-client-timeout", attempts=40, pause=0.5)
again = cl.submit("matrix_multiply", SLOW, task_id=tid, scenario="L3-client-timeout", kind="resend_same_task_id")
checks.append(note(id="L3", what="timeout is UNKNOWN; status query resolves it to CONFIRMED_CACHED; resending the same task_id returns the journaled result without re-execution",
                   ok=r["cls"] == "UNKNOWN" and res["cls"] == "CONFIRMED_CACHED" and again["cls"] == "CONFIRMED_CACHED" and runs_of("state-A", tid) == 1,
                   first=r["cls"], resolved=res["cls"], resend=again["cls"], executions=runs_of("state-A", tid)))

# ------------------------------------------------------------------ L4 same task_id with another payload
r = cl.submit("matrix_multiply", matrix(3), task_id=tid, scenario="L4-task-id-conflict", kind="conflict")
checks.append(note(id="L4", what="same task_id, different payload -> REJECTED task_id_conflict, not executed",
                   ok=r["cls"] == "REJECTED" and r.get("reason") == "task_id_conflict" and runs_of("state-A", tid) == 1, cls=r["cls"], reason=r.get("reason")))

# ------------------------------------------------------------------ L5 identical envelope resent
e = cl.task_envelope("l5-" + secrets.token_hex(4), "echo", {"v": "l5"})
r1 = cl.exchange(e, scenario="L5-identical-resend", kind="first")
r2 = cl.exchange(e, scenario="L5-identical-resend", kind="identical")
checks.append(note(id="L5", what="identical envelope resent -> no response (replay), executed once",
                   ok=r1["cls"] == "CONFIRMED" and r2["cls"] == "UNKNOWN" and runs_of("state-A", e["payload"]["task_id"]) == 1, first=r1["cls"], second=r2["cls"]))

# ------------------------------------------------------------------ L6 negative controls: never executed
neg_ids = []
other = NexusProtocol(secrets.token_hex(32))
for i in range(5):
    t = cl.task_envelope(f"neg-tamper-{i}", "echo", {"v": i}); t["payload"]["task_payload"] = {"v": "tampered"}
    neg_ids.append(t["payload"]["task_id"]); cl.exchange(t, scenario="L6-negative", kind="tampered")
    w = SafeClient(other, "127.0.0.1", port).task_envelope(f"neg-secret-{i}", "echo", {"v": i})
    neg_ids.append(w["payload"]["task_id"]); cl.exchange(w, scenario="L6-negative", kind="wrong_secret")
    for kind, ts in (("expired", time.time() - 120), ("future", time.time() + 120)):
        x = cl.task_envelope(f"neg-{kind}-{i}", "echo", {"v": i}, timestamp=ts)
        neg_ids.append(x["payload"]["task_id"]); cl.exchange(x, scenario="L6-negative", kind=kind)
    good = cl.task_envelope(f"neg-order-{i}", "echo", {"v": i}); cl.exchange(good, scenario="L6-negative", kind="original")
    bad = json.loads(json.dumps(good)); bad["payload"]["task_payload"] = {"v": "tampered"}
    cl.exchange(bad, scenario="L6-negative", kind="tampered_after_accept")
time.sleep(0.5)  # the server writes its per-connection evidence after closing the connection
executed_neg = [x for x in neg_ids if runs_of("state-A", x)]
srvA = [json.loads(ln) for ln in open(os.path.join(OUT, "server-A.jsonl"), encoding="utf-8")]
causes = sorted({r.get("cause") for r in srvA if r.get("outcome") == "rejected_unauthenticated"})
checks.append(note(id="L6", what="25 invalid messages: none executed, causes recorded by the server",
                   ok=not executed_neg and len([r for r in srvA if r.get("outcome") == "rejected_unauthenticated"]) >= 26,
                   executed=executed_neg, causes=causes))

# ------------------------------------------------------------------ L7 correlation: a valid response for ANOTHER request
ea = cl.task_envelope("l7-a-" + secrets.token_hex(4), "echo", {"v": "a"})
with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
    send_message(s, ea)
    resp_a = recv_message(s)
eb = cl.task_envelope("l7-b-" + secrets.token_hex(4), "echo", {"v": "a"})
eb2 = cl.task_envelope(ea["payload"]["task_id"], "echo", {"v": "a"})  # same task_id, different request
probe = SafeClient(PROTO, "127.0.0.1", port)
rec_b, rec_b2 = {}, {}
from nexus_protocol import ProtocolError  # noqa: E402
probe._classify(eb, resp_a, rec_b, ProtocolError)
probe2 = SafeClient(PROTO, "127.0.0.1", port)
probe2._classify(eb2, resp_a, rec_b2, ProtocolError)
checks.append(note(id="L7", what="a signed response is accepted only for the request it answers (other task_id, or same task_id other request)",
                   ok=rec_b.get("cls") == "UNKNOWN" and rec_b.get("correlated") is False and rec_b2.get("correlated") is False,
                   other_task=rec_b.get("detail"), same_task_other_request=rec_b2.get("detail")))

# ------------------------------------------------------------------ L8 restart with persistent journal
done_echo = cl.submit("echo", {"v": "before-restart"}, scenario="L8-restart", kind="confirmed_before")
kept = cl.task_envelope("l8-kept-" + secrets.token_hex(4), "echo", {"v": "kept"})
cl.exchange(kept, scenario="L8-restart", kind="accepted_by_A")
pend = cl.submit("matrix_multiply", SLOW, scenario="L8-restart", kind="pending_at_kill", timeout=0.5)
stop("A", kill=True)
down = cl.submit("echo", {"v": "down"}, scenario="L8-restart", kind="during_downtime")
port_b = start("B", "state-A", port=port)
assert port_b == port
replayed = cl.exchange(kept, scenario="L8-restart", kind="same_envelope_after_restart")
st_pend = cl.status(pend["task_id"], scenario="L8-restart", kind="status_pending_after_restart",
                    expected_payload_sha=C.payload_sha("matrix_multiply", SLOW))
plain = cl.submit("matrix_multiply", SLOW, task_id=pend["task_id"], scenario="L8-restart", kind="resend_interrupted_no_retry")
retry = cl.submit("matrix_multiply", SLOW, task_id=pend["task_id"], scenario="L8-restart", kind="resend_interrupted_explicit_retry",
                  allow_retry_interrupted=True)
st_done = cl.status(done_echo["task_id"], scenario="L8-restart", kind="status_confirmed_task_after_restart")
checks.append(note(id="L8", what="after kill+restart: replay still rejected; pending task INTERRUPTED and not re-run unless explicitly retried (then flagged possibly_repeated); completed task answered from journal",
                   ok=(pend["cls"] == "UNKNOWN" and down["cls"] == "NOT_CONFIRMED" and replayed["cls"] == "UNKNOWN"
                       and runs_of("state-A", kept["payload"]["task_id"]) == 1 and st_pend["cls"] == "INTERRUPTED"
                       and plain["cls"] == "INTERRUPTED" and retry["cls"] == "CONFIRMED" and retry.get("possibly_repeated") is True
                       and st_done["cls"] == "CONFIRMED_CACHED"),
                   pending=pend["cls"], downtime=down["cls"], replay_after_restart=replayed["cls"],
                   kept_executions=runs_of("state-A", kept["payload"]["task_id"]), status_pending=st_pend["cls"],
                   resend_no_retry=plain["cls"], explicit_retry=retry["cls"], possibly_repeated=retry.get("possibly_repeated"),
                   status_completed=st_done["cls"]))
stop("B")

# ------------------------------------------------------------------ L9 admission control instead of head-of-line timeouts
pc = start("C", "state-C", ttl=1.0, max_pending=1)
cc = SafeClient(PROTO, "127.0.0.1", pc, evidence=EV)
slow = cc.submit("matrix_multiply", SLOW, scenario="L9-admission", kind="slow_over_ttl")
busy = cc.submit("echo", {"v": "behind-slow"}, scenario="L9-admission", kind="echo_while_busy")
big = cc.submit("matrix_multiply", matrix(301), scenario="L9-admission", kind="matrix_301")
res_slow = cc.resolve(slow["task_id"], expected_payload_sha=C.payload_sha("matrix_multiply", SLOW), scenario="L9-admission", attempts=40, pause=0.5)
after = cc.submit("echo", {"v": "after-slow"}, scenario="L9-admission", kind="echo_after")
checks.append(note(id="L9", what="slow task answered PENDING (not a failure); a second task is REJECTED busy immediately instead of timing out; oversized task REJECTED; slow task later CONFIRMED by status",
                   ok=(slow["cls"] == "PENDING" and busy["cls"] == "REJECTED" and busy.get("reason") == "busy"
                       and big.get("reason") == "too_expensive" and res_slow["cls"] == "CONFIRMED_CACHED" and after["cls"] == "CONFIRMED"),
                   slow=slow["cls"], busy=(busy["cls"], busy.get("reason"), busy.get("total_ms")), big=big.get("reason"),
                   slow_resolved=res_slow["cls"], after=after["cls"]))
stop("C")

# ------------------------------------------------------------------ L10 torn journal line (crash while appending)
with open(os.path.join(OUT, "state-C", "journal.jsonl"), "a", encoding="utf-8") as f:
    f.write('{"j": "task", "task_id": "torn')  # simulated crash mid-write: no newline, invalid JSON
pd = start("D", "state-C")
cd = SafeClient(PROTO, "127.0.0.1", pd, evidence=EV)
ok_after = cd.submit("echo", {"v": "after-torn"}, scenario="L10-torn-journal", kind="echo")
st_old = cd.status(slow["task_id"], scenario="L10-torn-journal", kind="status_old_task")
x_env = cd.task_envelope("l10-x-" + secrets.token_hex(4), "echo", {"v": "accepted-after-torn"})
x1 = cd.exchange(x_env, scenario="L10-torn-journal", kind="accepted_after_torn")
stop("D")
pe = start("E", "state-C", port=pd)  # SECOND restart: the accept written right after the torn line must still be parseable
x2 = SafeClient(PROTO, "127.0.0.1", pe, evidence=EV).exchange(x_env, scenario="L10-torn-journal", kind="same_envelope_after_second_restart")
stop("E")
checks.append(note(id="L10", what="torn journal line terminated before appending: server starts, earlier results answered, and replay protection of an envelope accepted right after the torn line survives a SECOND restart (audit v2 S1)",
                   ok=(ok_after["cls"] == "CONFIRMED" and st_old["cls"] == "CONFIRMED_CACHED" and x1["cls"] == "CONFIRMED"
                       and x2["cls"] == "UNKNOWN" and runs_of("state-C", x_env["payload"]["task_id"]) == 1),
                   after=ok_after["cls"], old=st_old["cls"], second_restart_replay=x2["cls"],
                   executions=runs_of("state-C", x_env["payload"]["task_id"])))

# ------------------------------------------------------------------ L11 resolve never adopts another payload's result (audit v2 S4)
pf = start("F", "state-F")
cf = SafeClient(PROTO, "127.0.0.1", pf, evidence=EV)
shared = "l11-" + secrets.token_hex(4)
cf.submit("echo", {"v": "B"}, task_id=shared, scenario="L11-payload-binding", kind="payload_B")
lost_A = C.payload_sha("echo", {"v": "A"})
resA = cf.resolve(shared, expected_payload_sha=lost_A, scenario="L11-payload-binding", attempts=3, pause=0.1)
checks.append(note(id="L11", what="resolving task A never returns the result of payload B under the same task_id",
                   ok=resA["cls"] == "UNKNOWN" and resA.get("detail") == "payload_hash_mismatch", cls=resA["cls"], detail=resA.get("detail")))

# ------------------------------------------------------------------ L12 admission hardening, no stuck state (audit v2 S2/S5/N1)
huge = cf.submit("data_transform", {"operation": "square", "values": [10 ** 4000]}, scenario="L12-admission", kind="huge_int")
wide = cf.submit("matrix_multiply", {"left": [[1]], "right": [[1] * 301]}, scenario="L12-admission", kind="wide_right")  # cols > max dim
bogus = cf.submit("matrix_multiply", {"left": 5, "right": 7}, scenario="L12-admission", kind="non_list")
after12 = cf.submit("echo", {"v": "still-admitting"}, scenario="L12-admission", kind="echo_after")
checks.append(note(id="L12", what="huge integers, wide matrices and malformed matrices are REJECTED before execution; the server keeps admitting work",
                   ok=(huge["cls"] == "REJECTED" and wide["cls"] == "REJECTED" and bogus["cls"] == "REJECTED" and after12["cls"] == "CONFIRMED"),
                   huge=huge.get("reason"), wide=wide.get("reason"), bogus=bogus.get("reason"), after=after12["cls"]))

# ------------------------------------------------------------------ L13 single writer per state dir (audit v2 S6)
dup = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "mw05e_server.py"), "--repo", REPO, "--bind", "127.0.0.1",
                      "--port", "0", "--state-dir", os.path.join(OUT, "state-F"), "--evidence", os.path.join(OUT, "server-F2.jsonl")],
                     capture_output=True, text=True, timeout=60, env={**os.environ, "MW05E_SECRET": SECRET})
checks.append(note(id="L13", what="a second server on the same state dir refuses to start (no double execution)",
                   ok=dup.returncode != 0 and "PORT" not in dup.stdout and "single-writer" in dup.stderr, rc=dup.returncode))

# ------------------------------------------------------------------ L14 unspecified bind spellings refused (audit v1 S5 / v3 #2)
refused = {}
for b in ("0.0.0.0", "::", "::0", "0:0:0:0:0:0:0:0", "0", "localhost"):
    rr = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "mw05e_server.py"), "--repo", REPO, "--bind", b, "--port", "0",
                         "--state-dir", os.path.join(OUT, "state-bindtest"), "--evidence", os.path.join(OUT, f"server-bind-{len(refused)}.jsonl")],
                        capture_output=True, text=True, timeout=60, env={**os.environ, "MW05E_SECRET": SECRET})
    refused[b] = rr.returncode != 0 and "PORT" not in rr.stdout
checks.append(note(id="L14", what="all-interfaces bind spellings and names are refused", ok=all(refused.values()), refused=refused))

# ------------------------------------------------------------------ L15 pre-auth limits and no echo of unauthenticated input (audit v1 S3 / v3 #1)
with socket.create_connection(("127.0.0.1", pf), timeout=10) as s:
    s.sendall((2 * 1024 * 1024).to_bytes(4, "big") + b"x" * 64)
    try:
        s.settimeout(5)
        closed_quickly = s.recv(1) == b""
    except OSError:
        closed_quickly = True
noise = {"type": "Q" * 5000 + "-10.1.2.3", "payload": {}}
with socket.create_connection(("127.0.0.1", pf), timeout=10) as s:
    send_message(s, noise)
    try:
        s.recv(1)
    except OSError:
        pass
after15 = cf.submit("echo", {"v": "after-noise"}, scenario="L15-preauth", kind="echo_after")
stop("F")
srvF = open(os.path.join(OUT, "server-F.jsonl"), encoding="utf-8").read()
checks.append(note(id="L15", what="oversized pre-auth frame closed without reading it; unauthenticated 'type' never echoed into evidence; service continues",
                   ok=closed_quickly and "QQQQ" not in srvF and "10.1.2.3" not in srvF and after15["cls"] == "CONFIRMED",
                   closed_quickly=closed_quickly, echoed="QQQQ" in srvF, after=after15["cls"]))

EV.write({"event": "footer", "checks_passed": sum(c["ok"] for c in checks), "checks_total": len(checks),
          "git_status_after": C.provenance(REPO)["git_status_porcelain"], "components_unchanged": C.provenance(REPO)["components"] == PROV["components"],
          "free_mib": C.free_mib()})
EV.close()
for c in checks:
    print(("PASS " if c["ok"] else "FAIL ") + c["id"] + "  " + json.dumps({k: v for k, v in c.items() if k not in ("id", "what", "ok")}, default=str)[:260])
print(f"checks {sum(c['ok'] for c in checks)}/{len(checks)}  out={OUT}")
