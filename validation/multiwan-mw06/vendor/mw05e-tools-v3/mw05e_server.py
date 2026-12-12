"""MW05E experimental compute server, tools v3 (LAB ONLY; the Nexus source is imported read-only and never modified).

Real components reused: NexusProtocol.verify_envelope / create_envelope, ReplayCache, nexus_transport framing,
NexusDistributedCore.submit_compute_task / wait_for_compute_task (core assembled like tests/test_compute_tcp_handler.py:
no __init__, no rendezvous, no persistence layer, no distributed sync), TaskWorker, TaskCompletionRegistry, handlers.

Experimental additions (this wrapper only):
  * journal (append-only JSONL, LF, fsync per record) in --state-dir, guarded by an exclusive single-writer lock;
    a torn last line is terminated before appending (audit v2 S1/S3: it no longer swallows the next record)
  * replay protection that survives a restart (accepted ids reloaded into the ReplayCache within the TTL window)
  * authenticated request/response correlation: request_message_id, request_nonce, sha256 of the canonical request and
    the task payload hash travel inside every signed response
  * task_id idempotency bound to the payload hash; a completed task is answered from the journal (duplicate=true)
  * a result is answered as completed ONLY after its 'done' record is fsynced (audit v2 S3)
  * the completion thread always journals an outcome, even if the result cannot be serialized (audit v2 S2)
  * interrupted tasks are reported as status=interrupted; re-run only with allow_retry_interrupted (possibly_repeated)
  * COMPUTE_STATUS query; strict admission (types, matrix rows AND cols, size product, integer magnitude, payload size,
    pending limit) against head-of-line blocking and resource exhaustion
  * connection cap, per-connection total deadline, pre-authentication frame size cap; unauthenticated input is never
    echoed into the evidence (only a fixed type label)
Unauthenticated / invalid messages get NO response and never execute.

Usage: python -I -B mw05e_server.py --repo <worktree> --bind <explicit address> --port N --state-dir <dir>
                                     --evidence <NEW .jsonl> [--ttl 60] [--max-pending 2] [--max-matrix-dim 300]
       Secret: MW05E_SECRET (removed from the environment at once) or a hidden prompt. Prints "PORT <n>".
       Unspecified addresses (0.0.0.0, ::, ::0, 0, ...) are refused: bind loopback or the Tailscale address only.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import socket
import struct
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mw05e_common as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--bind", required=True)
ap.add_argument("--port", type=int, default=0)
ap.add_argument("--state-dir", required=True)
ap.add_argument("--evidence", required=True)
ap.add_argument("--ttl", type=float, default=60.0)
ap.add_argument("--max-pending", type=int, default=2)
ap.add_argument("--max-matrix-dim", type=int, default=300)
ap.add_argument("--max-payload-bytes", type=int, default=524288,
                help="canonical task payload size limit (a 300x300 matrix pair is ~360 KB; local-v3 finding)")
ap.add_argument("--max-frame-bytes", type=int, default=1048576, help="pre-authentication frame size limit")
ap.add_argument("--max-output-bytes", type=int, default=65536)
ap.add_argument("--max-connections", type=int, default=32)
ap.add_argument("--label", default="srv")
a = ap.parse_args()
try:
    BIND_IP = ipaddress.ip_address(a.bind.strip("[]"))
except ValueError:
    sys.exit("--bind must be a literal IP address (loopback or the Tailscale address), not a name")
if BIND_IP.is_unspecified:
    sys.exit("refusing an unspecified (all-interfaces) bind address")

REPO = os.path.abspath(a.repo)
os.makedirs(a.state_dir, exist_ok=True)
# ------------------------------------------------------------------ single writer per state dir (audit v2 S6)
LOCKF = open(os.path.join(a.state_dir, "writer.lock"), "a+")
try:
    if os.name == "nt":
        import msvcrt
        LOCKF.seek(0)
        msvcrt.locking(LOCKF.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(LOCKF.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit("state dir is in use by another MW05E server (single-writer lock held)")

sys.path.insert(0, REPO)
import logging  # noqa: E402

logging.disable(logging.CRITICAL)
from nexus_distributed_core import NexusDistributedCore  # noqa: E402
from nexus.compute import TaskQueue, TaskWorker  # noqa: E402
from nexus.compute.handlers import build_default_task_registry  # noqa: E402
from nexus.compute.task import ComputeTask  # noqa: E402
from nexus.compute.task_completion import TaskCompletionRegistry  # noqa: E402
from nexus_protocol import NexusProtocol, ProtocolError, ReplayCache  # noqa: E402
from nexus_transport import recv_message, send_message  # noqa: E402

SECRET = C.read_secret()
FP = C.fingerprint(SECRET)
core = NexusDistributedCore.__new__(NexusDistributedCore)
core.node_id = "MW05E-SRV"
core.protocol = NexusProtocol(SECRET)
del SECRET
core.compute_replay_cache = ReplayCache()
core.compute_task_handlers = build_default_task_registry()
core.compute_task_queue = TaskQueue()
core.compute_task_completions = TaskCompletionRegistry()
core.compute_task_worker = TaskWorker(queue=core.compute_task_queue, registry=core.compute_task_handlers,
                                      completions=core.compute_task_completions)
core.compute_message_ttl = float(a.ttl)
core.compute_completion_retention_seconds = 300.0  # bounds the real registry (audit v2 S7); journal keeps the outcome
TTL = float(a.ttl)
INSTANCE = uuid.uuid4().hex[:12]
EV = C.Evidence(a.evidence)
LOCK = threading.RLock()
JPATH = os.path.join(a.state_dir, "journal.jsonl")
KNOWN_TYPES = ("COMPUTE_TASK", "COMPUTE_STATUS")

# ------------------------------------------------------------------ journal load (state survives a restart)
TASKS = {}  # task_id -> {"state", "payload_sha", "attempts", "status", "output", "output_sha", "error"}
DONE = {}   # task_id -> threading.Event set once the 'done' record is fsynced
restored_replay = torn = 0
now = time.time()
if os.path.exists(JPATH):
    with open(JPATH, encoding="utf-8", newline="\n") as f:
        for ln in f:
            try:
                j = json.loads(ln)
            except ValueError:
                torn += 1  # a torn line after a crash: that entry was never acted upon
                continue
            if j["j"] == "accept":
                if now - j["ts"] <= TTL:
                    core.compute_replay_cache.add(j["mid"], j["sender"], j["nonce"], j["ts"])
                    restored_replay += 1
            elif j["j"] == "task":
                t = TASKS.setdefault(j["task_id"], {"payload_sha": j["payload_sha"], "attempts": 0})
                t.update(state="received", attempts=j["attempt"], payload_sha=j["payload_sha"])
            elif j["j"] == "done":
                t = TASKS.setdefault(j["task_id"], {"payload_sha": j.get("payload_sha"), "attempts": 1})
                t.update(state="done", status=j["status"], output=j.get("output"), output_sha=j.get("output_sha"),
                         error=j.get("error"), output_retained=j.get("output_retained", True))
    with open(JPATH, "rb") as f:  # audit v2 S1: terminate a torn last line so the next record stays parseable
        f.seek(0, 2)
        size = f.tell()
        if size:
            f.seek(size - 1)
            needs_nl = f.read(1) != b"\n"
    if size and needs_nl:
        with open(JPATH, "ab") as f:
            f.write(b"\n")
            f.flush()
            os.fsync(f.fileno())
interrupted = [k for k, v in TASKS.items() if v["state"] == "received"]
for k in interrupted:
    TASKS[k]["state"] = "interrupted"
JOURNAL = open(JPATH, "a", encoding="utf-8", newline="\n")


def journal(rec):
    with LOCK:
        JOURNAL.write(json.dumps(rec, sort_keys=True) + "\n")
        JOURNAL.flush()
        os.fsync(JOURNAL.fileno())


def tools_sha():
    return {f: hashlib.sha256(open(os.path.join(HERE, f), "rb").read()).hexdigest()
            for f in sorted(os.listdir(HERE)) if f.endswith(".py")}


EV.write({"event": "start", "schema": C.SCHEMA, "tools_version": "v3", "label": a.label, "instance": INSTANCE,
          "secret_fingerprint": FP, "bind": "loopback" if BIND_IP.is_loopback else "explicit-non-loopback (redacted)",
          "ttl": TTL, "limits": {k: getattr(a, k) for k in ("max_pending", "max_matrix_dim", "max_payload_bytes",
                                                             "max_frame_bytes", "max_output_bytes", "max_connections")},
          "restored_replay_entries": restored_replay, "torn_journal_lines": torn, "restored_tasks": len(TASKS),
          "interrupted_tasks": interrupted, "free_mib": C.free_mib(), "tools_sha256": tools_sha(),
          "provenance": C.provenance(REPO)})


def respond(conn, mtype, req, payload):
    corr = {"request_message_id": req.get("message_id"), "request_nonce": req.get("nonce"),
            "request_sha256": C.sha256_json(req), "server_instance": INSTANCE}
    env = core.protocol.create_envelope(sender=core.node_id, message_type=mtype, payload={**payload, **corr})
    try:
        send_message(conn, env)
        return "sent"
    except (OSError, ValueError) as e:  # ValueError: frame over 16 MiB
        return f"send_failed:{type(e).__name__}"


def finish(task_id, payload_sha):
    """Wait for the worker without a deadline and ALWAYS journal an outcome (audit v2 S2), then release the state."""
    status, out, err, retained, out_sha = "failed", None, None, True, None
    try:
        comp = core.wait_for_compute_task(task_id, timeout=None)
        status, err = comp.status, comp.error
        if comp.status == "completed":
            enc = C.canonical(comp.result)  # may raise (e.g. int too large to serialize)
            out_sha = hashlib.sha256(enc.encode("utf-8")).hexdigest()
            retained = len(enc.encode("utf-8")) <= a.max_output_bytes
            out = comp.result if retained else None
    except Exception as e:  # noqa: BLE001
        status, out, out_sha, retained, err = "failed", None, None, True, f"result_not_recordable: {type(e).__name__}"
    rec = {"j": "done", "task_id": task_id, "payload_sha": payload_sha, "status": status, "output": out,
           "output_sha": out_sha, "output_retained": retained, "error": err}
    try:
        journal(rec)
        journaled = True
    except Exception as e:  # noqa: BLE001 - e.g. disk full: the state stays recoverable as 'interrupted' after restart
        journaled = False
        err = f"journal_failed: {type(e).__name__}"
    with LOCK:
        TASKS[task_id].update(state="done", status=status if journaled else "failed", output=out, output_sha=out_sha,
                              error=err, output_retained=retained)
        DONE.setdefault(task_id, threading.Event()).set()
    EV.write({"event": "task_done", "task_id": task_id, "status": status, "output_sha": out_sha, "journaled": journaled})


def answer_known(t, task_id):
    base = {"task_id": task_id, "duplicate": True, "attempts": t["attempts"], "payload_sha256": t.get("payload_sha")}
    if t["state"] == "done":
        base.update(status=t["status"], output_sha256=t.get("output_sha"))
        if t["status"] == "completed":
            if t.get("output_retained", True):
                base["output"] = t.get("output")
            else:
                base["output_not_retained"] = True
        else:
            base["error"] = t.get("error")
        return base
    base["status"] = t["state"]  # running / interrupted
    return base


def _int_ok(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 10 ** 15


def admission(name, tp):
    """None if admissible, else a rejection reason. Never raises (audit v2 S5/N1)."""
    try:
        if len(C.canonical(tp).encode("utf-8")) > a.max_payload_bytes:
            return "payload_too_large"
        if name == "matrix_multiply":
            left, right = tp.get("left"), tp.get("right")
            if not (isinstance(left, list) and isinstance(right, list) and left and right
                    and all(isinstance(r, list) and r for r in left) and all(isinstance(r, list) and r for r in right)):
                return "invalid_matrix"
            if not all(_int_ok(x) for r in left + right for x in r):
                return "invalid_matrix_values"
            rows, inner, cols = len(left), len(left[0]), len(right[0])
            if max(rows, inner, cols, len(right)) > a.max_matrix_dim or rows * inner * cols > a.max_matrix_dim ** 3:
                return "too_expensive"
        elif name == "data_transform":
            vals = tp.get("values")
            if not isinstance(vals, list) or len(vals) > 10000 or not all(_int_ok(v) for v in vals):
                return "invalid_values"
        elif name != "echo":
            return "unknown_handler"
    except Exception:  # noqa: BLE001
        return "invalid_task_fields"
    return None


SEM = threading.BoundedSemaphore(a.max_connections)


def handle(conn, n):
    rec = {"event": "conn", "conn": n}
    t_first = None
    deadline = threading.Timer(2 * TTL + 30, lambda: conn.close())  # total per-connection deadline (audit v1 S2)
    deadline.daemon = True
    deadline.start()
    conn.settimeout(max(TTL, 10) + 30)
    try:
        try:
            hdr = conn.recv(4, socket.MSG_PEEK)
            if len(hdr) == 4 and struct.unpack("!I", hdr)[0] > a.max_frame_bytes:
                rec.update(outcome="no_message", cause="frame_over_preauth_limit")
                return
            msg = recv_message(conn)
            t_first = time.perf_counter_ns()
        except (ConnectionError, OSError, ValueError) as e:
            rec.update(outcome="no_message", cause=type(e).__name__)
            return
        mtype = msg.get("type") if isinstance(msg, dict) else None
        rec["type"] = mtype if mtype in KNOWN_TYPES else "other"  # never echo unauthenticated input (audit v3 #1)
        try:  # REAL protocol verification against the (restart-restored) replay cache
            core.protocol.verify_envelope(msg, now=time.time(), ttl=TTL, replay_cache=core.compute_replay_cache)
        except (ProtocolError, ValueError, TypeError, KeyError, AttributeError) as e:
            rec.update(outcome="rejected_unauthenticated", cause=str(e)[:60] if isinstance(e, ProtocolError) else type(e).__name__)
            return
        rec["clock_skew_s"] = round(time.time() - float(msg["timestamp"]), 3)  # receive time - sender clock (audit v1 S6)
        journal({"j": "accept", "mid": msg["message_id"], "sender": msg["sender"], "nonce": msg["nonce"],
                 "ts": float(msg["timestamp"])})
        p = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
        task_id = p.get("task_id") if isinstance(p.get("task_id"), str) else ""
        rec.update(task_id=task_id, request_message_id=msg["message_id"])
        if mtype == "COMPUTE_STATUS":
            with LOCK:
                t = TASKS.get(task_id)
                body = answer_known(t, task_id) if t else {"task_id": task_id, "status": "unknown_task", "duplicate": False}
            rec.update(outcome="status_answered", answered_status=body["status"],
                       delivery=respond(conn, "COMPUTE_STATUS_RESULT", msg, body))
            return
        if mtype != "COMPUTE_TASK":
            rec.update(outcome="rejected", cause="type_not_served",
                       delivery=respond(conn, "COMPUTE_RESULT", msg, {"task_id": task_id, "status": "rejected", "reason": "type_not_served"}))
            return
        name, tp = p.get("name"), p.get("task_payload")
        payload_sha = C.sha256_json({"name": name, "task_payload": tp})

        def reject(reason):
            rec.update(outcome="rejected", cause=reason, delivery=respond(conn, "COMPUTE_RESULT", msg, {
                "task_id": task_id, "status": "rejected", "reason": reason, "payload_sha256": payload_sha}))

        if not task_id.strip() or task_id != task_id.strip() or not isinstance(name, str) or not name or not isinstance(tp, dict):
            return reject("invalid_task_fields")
        if "payload_sha256" in p and p.get("payload_sha256") != payload_sha:
            return reject("payload_hash_mismatch")
        rec["legacy_request"] = "payload_sha256" not in p
        retry = False
        reason = None
        with LOCK:
            t = TASKS.get(task_id)
            if t is not None:
                if t["payload_sha"] != payload_sha:
                    reason = "task_id_conflict"
                elif t["state"] == "interrupted" and p.get("allow_retry_interrupted") is True:
                    retry = True
                else:
                    body, reason = answer_known(t, task_id), "known"
            if reason is None:
                reason = admission(name, tp)
                if reason is None and sum(1 for v in TASKS.values() if v["state"] == "running") >= a.max_pending:
                    reason = "busy"
                if reason is None:
                    attempt = (t["attempts"] + 1) if t else 1
                    TASKS[task_id] = {"state": "running", "payload_sha": payload_sha, "attempts": attempt}
                    DONE[task_id] = threading.Event()
        if reason == "known":
            rec.update(outcome="answered_from_journal", answered_status=body["status"],
                       delivery=respond(conn, "COMPUTE_RESULT", msg, body))
            return
        if reason is not None:
            return reject(reason)
        journal({"j": "task", "task_id": task_id, "payload_sha": payload_sha, "attempt": attempt})
        t0 = time.perf_counter_ns()
        try:
            core.submit_compute_task(ComputeTask(name=name, payload=tp, task_id=task_id))
        except Exception as e:  # noqa: BLE001 - keep memory and journal consistent (audit v3 #12)
            err = f"submit: {type(e).__name__}"
            journal({"j": "done", "task_id": task_id, "payload_sha": payload_sha, "status": "failed", "error": err,
                     "output": None, "output_sha": None})
            with LOCK:
                TASKS[task_id].update(state="done", status="failed", error=err, output=None, output_sha=None)
                DONE[task_id].set()
            return reject("submit_failed")
        if not core.compute_task_worker.running:
            core.compute_task_worker.start()
        threading.Thread(target=finish, args=(task_id, payload_sha), daemon=True).start()
        finished = DONE[task_id].wait(timeout=TTL)  # answer completed only after the 'done' fsync (audit v2 S3)
        exec_ms = round((time.perf_counter_ns() - t0) / 1e6, 3)
        with LOCK:
            body = answer_known(TASKS[task_id], task_id) if finished else {
                "task_id": task_id, "status": "running", "attempts": attempt, "payload_sha256": payload_sha}
        body.update(duplicate=False, possibly_repeated=retry, server_exec_ms=exec_ms)
        rec.update(outcome="executed", answered_status=body["status"], attempt=attempt, possibly_repeated=retry,
                   server_exec_ms=exec_ms)
        rec["delivery"] = respond(conn, "COMPUTE_RESULT", msg, body)
    finally:
        deadline.cancel()
        if t_first is not None:
            rec["server_total_ms"] = round((time.perf_counter_ns() - t_first) / 1e6, 3)
        try:
            conn.close()
        except OSError:
            pass
        SEM.release()
        EV.write(rec)


srv = socket.socket(socket.AF_INET6 if BIND_IP.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
if os.name == "nt":
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # audit v1 S4: no second listener on the port
else:
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Linux: restart through TIME_WAIT, no double listener
srv.bind((str(BIND_IP), a.port))
srv.listen(16)
print(f"PORT {srv.getsockname()[1]}", flush=True)
print(f"MW05E server v3 listening; secret fingerprint {FP}; instance {INSTANCE}; Ctrl+C to stop", file=sys.stderr, flush=True)
n = 0
try:
    while True:
        try:
            conn, _ = srv.accept()
        except OSError as e:  # e.g. EMFILE: keep serving (audit v1 S3)
            EV.write({"event": "accept_error", "cause": type(e).__name__})
            time.sleep(0.5)
            continue
        if not SEM.acquire(blocking=False):
            conn.close()
            EV.write({"event": "conn", "outcome": "refused_connection_cap"})
            continue
        n += 1
        try:
            threading.Thread(target=handle, args=(conn, n), daemon=True).start()
        except RuntimeError:
            SEM.release()
            conn.close()
            EV.write({"event": "conn", "outcome": "thread_start_failed"})
except KeyboardInterrupt:
    EV.write({"event": "stop", "reason": "KeyboardInterrupt", "connections": n})
