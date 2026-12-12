"""MW06 adaptive Multi-WAN client layer (LAB ONLY; experimental; never part of the Nexus runtime).

Built ON TOP of the unchanged MW05E tools v3 (vendor/mw05e-tools-v3) and the unchanged V2700 protocol:
  * SafeClient (envelope, HMAC, TTL, response replay check, request/response correlation, outcome classes)
  * the MW05E server journal + task_id idempotency bound to the payload hash + COMPUTE_STATUS
  * resolution of UNKNOWN outcomes by status queries only (never a blind resend of an executed task)

MW06 additions (client side only, nothing on the server changes):
  AdaptiveTimeout  RFC 6298-style RTO (SRTT + 4*RTTVAR, Karn back-off) for the network part, plus an EWMA of the
                   server execution time per task class -> per-request read timeout and connect timeout
  Backoff          capped exponential back-off with full jitter for reconnection
  Ledger           client-side append-only JSONL (LF, fsync per record, single-writer lock, torn-line tolerant) of
                   every task intent / attempt / outcome. After a client crash or link loss, reconcile() resumes
                   every non-terminal task WITH ITS ORIGINAL task_id, resolving it by COMPUTE_STATUS first
  AdaptiveClient   run_task(): submit -> on not-sent: back off + reconnect and resend (provably never delivered) ->
                   on UNKNOWN/PENDING: resolve by status with back-off -> on NOT_RECEIVED: resubmit the SAME task_id
                   (the server's task_id idempotency absorbs a late-arriving original) -> on INTERRUPTED: stop unless
                   the caller explicitly allows a retry of an idempotent handler (reported as possibly_repeated)

Safety argument (scope of this lab): the client never generates a second task_id for the same intent, and the
server executes a task_id at most once unless it was INTERRUPTED and the client explicitly opted in to a retry.
The verifier (mw06_verify.py) checks this against the server journal; it is not a formal proof.
"""

import json
import os
import random
import threading
import time
import uuid

TERMINAL = ("CONFIRMED", "CONFIRMED_CACHED", "REJECTED", "FAILED", "INTERRUPTED", "CONFLICT")  # CONFLICT: audit L8


def setup_paths(repo, vendor=None):
    """Put the V2700 checkout and the unchanged MW05E tools on sys.path (read-only use)."""
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    vendor = vendor or os.path.join(os.path.dirname(here), "vendor", "mw05e-tools-v3")
    for p in (os.path.abspath(repo), vendor, here):
        if p not in sys.path:
            sys.path.insert(0, p)


# ---------------------------------------------------------------------------------------------- adaptive timeout
class AdaptiveTimeout:
    """RFC 6298 estimator on the network round trip (total_ms - server_exec_ms), plus per-class execution EWMA."""

    def __init__(self, initial=3.0, min_rto=1.0, max_rto=10.0, max_timeout=120.0, alpha=0.125, beta=0.25,
                 exec_alpha=0.3, exec_margin=1.5):
        self.srtt = None
        self.rttvar = None
        self.rto = float(initial)
        self.min_rto, self.max_rto, self.max_timeout = float(min_rto), float(max_rto), float(max_timeout)
        self.alpha, self.beta, self.exec_alpha, self.exec_margin = alpha, beta, exec_alpha, exec_margin
        self.exec_s = {}  # task class -> EWMA of server execution seconds
        self.backoffs = 0
        self.lock = threading.Lock()

    def observe(self, rtt_s, task_class=None, exec_s=None):
        """A sample from an exchange with a verified, correlated answer. Every MW06 (re)transmission is a NEW
        envelope (new message_id/nonce) and the signed answer names that exact request, so the retransmission
        ambiguity Karn's rule guards against cannot occur; samples from resubmits are therefore valid."""
        with self.lock:
            rtt_s = max(0.0, float(rtt_s))
            if self.srtt is None:
                self.srtt, self.rttvar = rtt_s, rtt_s / 2
            else:
                self.rttvar = (1 - self.beta) * self.rttvar + self.beta * abs(self.srtt - rtt_s)
                self.srtt = (1 - self.alpha) * self.srtt + self.alpha * rtt_s
            self.rto = min(self.max_rto, max(self.min_rto, self.srtt + 4 * self.rttvar))
            self.backoffs = 0
            if task_class is not None and exec_s is not None:
                prev = self.exec_s.get(task_class)
                self.exec_s[task_class] = exec_s if prev is None else (1 - self.exec_alpha) * prev + self.exec_alpha * exec_s

    def on_timeout(self):
        with self.lock:
            self.backoffs += 1
            self.rto = min(self.max_rto, self.rto * 2)

    def read_timeout(self, task_class=None):
        with self.lock:
            ex = self.exec_s.get(task_class, 0.0) if task_class else 0.0
            return min(self.max_timeout, self.rto + self.exec_margin * ex)

    def connect_timeout(self):
        with self.lock:
            return min(self.max_rto, max(1.0, 2 * self.rto))

    def snapshot(self):
        with self.lock:
            return {"srtt_ms": None if self.srtt is None else round(self.srtt * 1000, 3),
                    "rttvar_ms": None if self.rttvar is None else round(self.rttvar * 1000, 3),
                    "rto_ms": round(self.rto * 1000, 3), "backoffs": self.backoffs,
                    "exec_ms": {k: round(v * 1000, 3) for k, v in self.exec_s.items()}}


class Backoff:
    """Capped exponential back-off with full jitter (delay ~ U(0, min(cap, base*2^n)))."""

    def __init__(self, base=0.25, cap=8.0, rng=None):
        self.base, self.cap, self.n = float(base), float(cap), 0
        self.rng = rng or random.Random()

    def next(self):
        # exponent bounded: base*2**n with an unbounded int n overflows float after ~1024 calls (long resolve loops)
        d = self.rng.uniform(0, min(self.cap, self.base * (2.0 ** min(self.n, 1000))))
        self.n += 1
        return d

    def reset(self):
        self.n = 0


# ---------------------------------------------------------------------------------------------- client ledger
class Ledger:
    """Append-only client ledger. Records: intent / attempt / outcome. Survives a client crash; a torn last line is
    ignored on load and terminated before the next append (same discipline as the MW05E server journal)."""

    def __init__(self, state_dir):
        os.makedirs(state_dir, exist_ok=True)
        self.lockf = open(os.path.join(state_dir, "client.lock"), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.lockf.seek(0)
                msvcrt.locking(self.lockf.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lockf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("client state dir is in use by another MW06 client (single-writer lock held)")
        self.path = os.path.join(state_dir, "ledger.jsonl")
        self.tasks = {}  # task_id -> {"name","payload","payload_sha","state","cls","attempts","output_sha"}
        self.torn = 0
        created = not os.path.exists(self.path)
        if not created:
            with open(self.path, encoding="utf-8", newline="\n") as f:
                lines = f.readlines()
            for i, ln in enumerate(lines):
                try:
                    rec = json.loads(ln)
                except ValueError:
                    if i == len(lines) - 1 and not ln.endswith("\n"):
                        self.torn += 1  # incomplete final record of a crashed writer: it was never acted upon
                        continue
                    raise RuntimeError(f"ledger corrupt at line {i + 1}: refusing to reconcile on damaged state")
                try:
                    self._apply(rec)
                except (KeyError, TypeError) as e:  # e.g. an attempt/outcome without its intent
                    raise RuntimeError(f"ledger record sequence invalid at line {i + 1}: {type(e).__name__}")
            if self.torn:
                # cut the incomplete tail so every remaining line is a valid record (interior damage stays fatal);
                # the cut bytes are kept beside the ledger as evidence
                with open(self.path, "r+b") as f:
                    data = f.read()
                    cut = data.rfind(b"\n") + 1
                    with open(self.path + ".torn", "ab") as tf:
                        tf.write(data[cut:] + b"\n")
                        tf.flush()
                        os.fsync(tf.fileno())
                    f.truncate(cut)
                    f.flush()
                    os.fsync(f.fileno())
            with open(self.path, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                needs_nl = False
                if size:
                    f.seek(size - 1)
                    needs_nl = f.read(1) != b"\n"
            if needs_nl:
                with open(self.path, "ab") as f:
                    f.write(b"\n")
                    f.flush()
                    os.fsync(f.fileno())
        self.f = open(self.path, "a", encoding="utf-8", newline="\n")
        if created and os.name != "nt":  # make the new directory entry durable (POSIX)
            dfd = os.open(state_dir, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        self.lock = threading.Lock()

    def _apply(self, r):
        k = r["l"]
        if k == "intent":
            if r["task_id"] in self.tasks:  # review r2: a second intent would erase the first one's history
                raise KeyError("duplicate intent")
            self.tasks[r["task_id"]] = {"name": r["name"], "payload": r["payload"], "payload_sha": r["payload_sha"],
                                        "state": "open", "cls": None, "attempts": 0, "output_sha": None,
                                        "allow_retry_interrupted": r.get("allow_retry_interrupted", False),
                                        "retry_used": False}
        elif k == "retry_auth":
            self.tasks[r["task_id"]]["retry_used"] = True  # the single opt-in retry is consumed, durably
        elif k == "attempt":
            self.tasks[r["task_id"]]["attempts"] += 1
        elif k == "outcome":
            t = self.tasks[r["task_id"]]
            t["cls"], t["output_sha"] = r["cls"], r.get("output_sha")
            t["state"] = "terminal" if r["cls"] in TERMINAL else "open"
        else:
            raise KeyError("unknown ledger record type")

    def append(self, rec):
        rec = dict(rec, t=time.time())
        with self.lock:
            self.f.write(json.dumps(rec, sort_keys=True) + "\n")
            self.f.flush()
            os.fsync(self.f.fileno())
            self._apply(rec)

    def open_tasks(self):
        with self.lock:
            return [k for k, v in self.tasks.items() if v["state"] == "open"]

    def close(self):
        self.f.close()
        self.lockf.close()


# ---------------------------------------------------------------------------------------------- adaptive client
class AdaptiveClient:
    def __init__(self, safe_client, ledger, *, timeout=None, task_deadline=180.0, backoff=None, evidence=None,
                 status_rounds=40, rng=None):
        import mw05e_common as C
        self.C = C
        self.sc = safe_client
        self.ledger = ledger
        self.at = timeout or AdaptiveTimeout()
        self.task_deadline = float(task_deadline)
        self.rng = rng or random.Random()
        self.backoff_factory = backoff or (lambda: Backoff(rng=self.rng))
        self.ev = evidence
        self.status_rounds = status_rounds
        self.sc.ev = None  # MW06 writes its own enriched records (the SafeClient record is embedded)

    # -- one exchange with the current adaptive timeouts
    def _exchange(self, env, *, task_class, kind, scenario, expected_payload_sha=None, first_tx=True):
        self.sc.connect_timeout = self.at.connect_timeout()
        to = self.at.read_timeout(task_class)
        r = self.sc.exchange(env, timeout=to, scenario=scenario, kind=kind, expected_payload_sha=expected_payload_sha)
        r.pop("_response", None)
        r["read_timeout_ms"] = round(to * 1000, 3)
        r["adaptive"] = self.at.snapshot()
        verified = r.get("correlated") is True and r.get("cls") not in (None, "UNKNOWN")
        if verified and first_tx and "wait_ms" in r:
            if env["type"] != "COMPUTE_TASK":  # only a fresh execution's time belongs to this exchange (review r2)
                r["server_exec_ms"] = None
            exec_s = (r.get("server_exec_ms") or 0.0) / 1000.0
            rtt = max(0.0, (r["connect_ms"] + r["wait_ms"]) / 1000.0 - exec_s)
            self.at.observe(rtt, task_class if r.get("server_exec_ms") is not None else None,
                            exec_s if r.get("server_exec_ms") is not None else None)
        elif r.get("detail") in ("read_timeout", "not_sent_connect_timeout", "send_timeout"):
            self.at.on_timeout()
        if self.ev:
            self.ev.write(dict(r, event="mw06_attempt"))
        return r

    def _status(self, task_id, payload_sha, task_class, scenario):
        env = self.sc.status_envelope(task_id)
        return self._exchange(env, task_class=None, kind="status", scenario=scenario, expected_payload_sha=payload_sha)

    def _submit(self, task_id, t, task_class, scenario, kind, *, first_tx, retry=False):
        # the retry authorization travels ONLY on the explicit retry envelope (a delayed ordinary submission can never
        # trigger a re-run) and its consumption is journaled before sending, so a crash cannot grant a second one
        if retry:
            self.ledger.append({"l": "retry_auth", "task_id": task_id})
        env = self.sc.task_envelope(task_id, t["name"], t["payload"], allow_retry_interrupted=retry)
        self.ledger.append({"l": "attempt", "task_id": task_id, "mid": env["message_id"], "retry": retry})
        return self._exchange(env, task_class=task_class, kind=kind, scenario=scenario, first_tx=first_tx)

    @staticmethod
    def _final_cls(r):
        c = r.get("cls")
        if c == "NOT_CONFIRMED" and r.get("status") == "failed":
            return "FAILED"  # signed, correlated server-side failure: terminal
        if c == "REJECTED" and r.get("reason") == "busy":
            return None  # admission back-pressure: retryable
        return c if c in TERMINAL else None

    def run_task(self, name, payload, *, task_id=None, task_class=None, scenario=None, allow_retry_interrupted=False):
        task_id = task_id or str(uuid.uuid4())
        known = self.ledger.tasks.get(task_id)
        if known is not None and (known["name"] != name or known["payload_sha"] != self.C.payload_sha(name, payload)):
            raise ValueError("task_id already bound to another request in the ledger")
        if known is not None:  # review r2: a known id is never blindly resubmitted
            if known["state"] == "terminal":
                return {"task_id": task_id, "final": known["cls"], "exchanges": 0, "elapsed_ms": 0.0,
                        "output_sha256": known["output_sha"], "possibly_repeated": None, "from_ledger": True}
            return self.drive(task_id, task_class=task_class or name, scenario=scenario, start="status")
        self.ledger.append({"l": "intent", "task_id": task_id, "name": name, "payload": payload,
                            "payload_sha": self.C.payload_sha(name, payload),
                            "allow_retry_interrupted": bool(allow_retry_interrupted)})
        return self.drive(task_id, task_class=task_class or name, scenario=scenario, start="submit")

    def drive(self, task_id, *, task_class=None, scenario=None, start="submit"):
        """State machine for one task. start='status' is used by reconcile(): never resend before asking."""
        t = self.ledger.tasks[task_id]
        task_class = task_class or t["name"]
        t0 = time.monotonic()
        bo = self.backoff_factory()
        step, first_tx, n = start, True, 0
        resend_allowed_after_interrupt = t["allow_retry_interrupted"] and not t.get("retry_used")
        retry_next = False
        last = None
        while time.monotonic() - t0 < self.task_deadline:
            n += 1
            if step == "submit":
                last = self._submit(task_id, t, task_class, scenario,
                                    "retry_interrupted" if retry_next else ("submit" if first_tx else "resubmit"),
                                    first_tx=first_tx, retry=retry_next)
                first_tx = retry_next = False
            else:
                last = self._status(task_id, t["payload_sha"], task_class, scenario)
            cls, detail = last.get("cls"), last.get("detail", "")
            fin = self._final_cls(last)
            if fin == "INTERRUPTED" and resend_allowed_after_interrupt and step == "status":
                resend_allowed_after_interrupt = False  # one explicit, reported retry at most
                step, retry_next = "submit", True
                continue
            if fin:
                self.ledger.append({"l": "outcome", "task_id": task_id, "cls": fin,
                                    "output_sha": last.get("output_sha256"), "possibly_repeated": last.get("possibly_repeated")})
                return self._result(task_id, fin, last, n, t0)
            if detail == "payload_hash_mismatch" or detail == "output_hash_mismatch":
                self.ledger.append({"l": "outcome", "task_id": task_id, "cls": "CONFLICT", "detail": detail})
                return self._result(task_id, "CONFLICT", last, n, t0)
            if cls == "NOT_CONFIRMED" and detail.startswith("not_sent"):
                pass  # provably never delivered: reconnect and resend the SAME task_id (step unchanged)
            elif cls == "NOT_RECEIVED":
                step = "submit"  # server has no record: resubmit the SAME task_id (late original is deduplicated)
            elif cls == "REJECTED":
                step = "submit"  # busy: back off and retry
            else:
                step = "status"  # UNKNOWN / PENDING: ask, never resend blindly
            time.sleep(0 if cls == "PENDING" and n == 1 else bo.next())
        self.ledger.append({"l": "outcome", "task_id": task_id, "cls": "UNRESOLVED", "detail": "task_deadline"})
        return self._result(task_id, "UNRESOLVED", last or {}, n, t0)

    def _result(self, task_id, cls, last, n, t0):
        res = {"task_id": task_id, "final": cls, "exchanges": n, "elapsed_ms": round((time.monotonic() - t0) * 1000, 3),
               "output_sha256": last.get("output_sha256"), "possibly_repeated": last.get("possibly_repeated")}
        if self.ev:
            self.ev.write(dict(res, event="mw06_task"))
        return res

    def reconcile(self, scenario="reconcile"):
        """Resume every non-terminal ledger task with its ORIGINAL task_id; status first, never a blind resend."""
        out = []
        for tid in self.ledger.open_tasks():
            out.append(self.drive(tid, scenario=scenario, start="status"))
        if self.ev:
            self.ev.write({"event": "mw06_reconcile", "resumed": len(out),
                           "finals": {c: sum(1 for r in out if r["final"] == c) for c in {r["final"] for r in out}}})
        return out
