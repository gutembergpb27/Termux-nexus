"""MW05E client library, tools v3 (LAB ONLY). Real components: NexusProtocol (envelope, HMAC, TTL, replay check of
responses), ReplayCache, nexus_transport framing. Adds: payload hash, authenticated request/response correlation (incl.
the task payload hash, audit v2 S4), outcome classes and resolution of UNKNOWN outcomes by COMPUTE_STATUS queries
(never by blind resending). Connect and read use separate timeouts (audit v1 S1).

Outcome classes (client side):
  CONFIRMED          signed result, correlated with THIS request and THIS payload, status completed, executed now
  CONFIRMED_CACHED   signed + correlated, status completed, answered from the server journal (no new execution)
  NOT_CONFIRMED      signed + correlated status failed, or the request was provably never sent (refused / connect timeout)
  PENDING            signed + correlated status running (outcome not known yet: query again)
  INTERRUPTED        signed + correlated status interrupted (server restarted before completing; NOT re-run)
  REJECTED           signed + correlated status rejected (with reason)
  NOT_RECEIVED       COMPUTE_STATUS answer: the server has no record of the task
  UNKNOWN            no verified response after the request was sent (timeout, closed, reset, verification or
                     correlation failure, payload hash mismatch)
"""

import socket
import time
import uuid

import mw05e_common as C


class SafeClient:
    def __init__(self, protocol, host, port, *, sender="MW05E-CLI", server_id="MW05E-SRV", timeout=10.0,
                 connect_timeout=10.0, ttl=60.0, evidence=None, replay_cache=None):
        from nexus_protocol import ReplayCache
        self.p, self.host, self.port = protocol, host, int(port)
        self.sender, self.server_id = sender, server_id
        self.timeout, self.connect_timeout, self.ttl = float(timeout), float(connect_timeout), float(ttl)
        self.rc = replay_cache or ReplayCache()
        self.ev = evidence

    # ------------------------------------------------------------------ envelopes
    def task_envelope(self, task_id, name, task_payload, allow_retry_interrupted=False, **kw):
        payload = {"task_id": task_id, "name": name, "task_payload": task_payload,
                   "payload_sha256": C.sha256_json({"name": name, "task_payload": task_payload}),
                   "allow_retry_interrupted": bool(allow_retry_interrupted)}
        return self.p.create_envelope(sender=self.sender, message_type="COMPUTE_TASK", payload=payload, **kw)

    def status_envelope(self, task_id):
        return self.p.create_envelope(sender=self.sender, message_type="COMPUTE_STATUS", payload={"task_id": task_id})

    # ------------------------------------------------------------------ one exchange
    def exchange(self, env, *, timeout=None, scenario=None, kind=None, expected_payload_sha=None):
        from nexus_protocol import ProtocolError
        from nexus_transport import recv_message, send_message
        if expected_payload_sha is None and env["type"] == "COMPUTE_TASK":
            expected_payload_sha = env["payload"].get("payload_sha256")
        rec = {"event": "attempt", "scenario": scenario, "kind": kind, "type": env["type"],
               "task_id": env["payload"].get("task_id"), "request_message_id": env["message_id"]}
        t0 = time.perf_counter_ns()
        resp, sent = None, False
        try:
            with socket.create_connection((self.host, self.port), timeout=self.connect_timeout) as s:
                rec["connect_ms"] = round((time.perf_counter_ns() - t0) / 1e6, 3)
                s.settimeout(timeout or self.timeout)
                send_message(s, env)
                sent = True
                t1 = time.perf_counter_ns()
                resp = recv_message(s)
                rec["wait_ms"] = round((time.perf_counter_ns() - t1) / 1e6, 3)
        except ConnectionRefusedError as e:
            rec.update(cls="NOT_CONFIRMED", detail="not_sent_refused", exc=type(e).__name__)
        except (socket.timeout, TimeoutError) as e:
            if "connect_ms" not in rec:
                rec.update(cls="NOT_CONFIRMED", detail="not_sent_connect_timeout", exc=type(e).__name__)
            else:
                rec.update(cls="UNKNOWN", detail="read_timeout" if sent else "send_timeout", exc=type(e).__name__)
        except (ConnectionError, OSError, ValueError) as e:
            rec.update(cls="UNKNOWN" if "connect_ms" in rec else "NOT_CONFIRMED",
                       detail="no_verified_response" if "connect_ms" in rec else "not_sent_connect_error", exc=type(e).__name__)
        rec["total_ms"] = round((time.perf_counter_ns() - t0) / 1e6, 3)
        if resp is not None:
            self._classify(env, resp, rec, ProtocolError, expected_payload_sha)
        if self.ev:
            self.ev.write(rec)
        rec["_response"] = resp
        return rec

    def _classify(self, env, resp, rec, ProtocolError, expected_payload_sha=None):
        try:
            rec["clock_skew_s"] = round(float(resp.get("timestamp")) - time.time(), 3)  # server clock - receive time
        except (TypeError, ValueError):
            pass
        try:
            self.p.verify_envelope(resp, now=time.time(), ttl=self.ttl, replay_cache=self.rc)
        except ProtocolError as e:
            rec.update(cls="UNKNOWN", detail=f"response_verification_failed: {e}")
            return
        pl = resp.get("payload") if isinstance(resp.get("payload"), dict) else {}
        want_type = "COMPUTE_STATUS_RESULT" if env["type"] == "COMPUTE_STATUS" else "COMPUTE_RESULT"
        corr_ok = (resp.get("type") == want_type and resp.get("sender") == self.server_id
                   and pl.get("task_id") == env["payload"].get("task_id")
                   and pl.get("request_message_id") == env["message_id"] and pl.get("request_nonce") == env["nonce"]
                   and pl.get("request_sha256") == C.sha256_json(env))
        rec.update(correlated=corr_ok, status=pl.get("status"), duplicate=pl.get("duplicate"),
                   possibly_repeated=pl.get("possibly_repeated"), attempts=pl.get("attempts"),
                   server_instance=pl.get("server_instance"), server_exec_ms=pl.get("server_exec_ms"),
                   reason=pl.get("reason"), output_sha256=pl.get("output_sha256"),
                   output_not_retained=pl.get("output_not_retained"), payload_sha256=pl.get("payload_sha256"))
        if not corr_ok:
            rec.update(cls="UNKNOWN", detail="correlation_failed")
            return
        st = pl.get("status")
        # audit v2 S4: a result counts only for the payload this client sent (task_id alone is not enough)
        if expected_payload_sha is not None and st in ("completed", "failed", "running", "interrupted") \
                and pl.get("payload_sha256") != expected_payload_sha:
            rec.update(cls="UNKNOWN", detail="payload_hash_mismatch")
            return
        if st == "completed":
            if "output" in pl and pl.get("output_sha256") != C.sha256_json(pl.get("output")):
                rec.update(cls="UNKNOWN", detail="output_hash_mismatch")
            elif "output" not in pl and not pl.get("output_not_retained"):
                rec.update(cls="UNKNOWN", detail="output_missing")
            else:
                rec["cls"] = "CONFIRMED_CACHED" if pl.get("duplicate") else "CONFIRMED"
        elif st == "failed":
            rec["cls"] = "NOT_CONFIRMED"
        elif st == "running":
            rec["cls"] = "PENDING"
        elif st == "interrupted":
            rec["cls"] = "INTERRUPTED"
        elif st == "rejected":
            rec["cls"] = "REJECTED"
        elif st == "unknown_task" and env["type"] == "COMPUTE_STATUS":
            rec["cls"] = "NOT_RECEIVED"
        else:
            rec["cls"] = "UNKNOWN"

    # ------------------------------------------------------------------ high level
    def submit(self, name, task_payload, *, task_id=None, scenario=None, kind=None, timeout=None, **kw):
        env = self.task_envelope(task_id or str(uuid.uuid4()), name, task_payload, **kw)
        return self.exchange(env, timeout=timeout, scenario=scenario, kind=kind)

    def status(self, task_id, *, scenario=None, kind="status", expected_payload_sha=None):
        return self.exchange(self.status_envelope(task_id), scenario=scenario, kind=kind,
                             expected_payload_sha=expected_payload_sha)

    def resolve(self, task_id, *, expected_payload_sha, scenario=None, attempts=20, pause=0.5):
        """Resolve an UNKNOWN / PENDING outcome by status queries only (never resends the task). The answer must
        carry the payload hash of the request whose outcome is being resolved."""
        last = None
        for _ in range(attempts):
            last = self.status(task_id, scenario=scenario, kind="resolve", expected_payload_sha=expected_payload_sha)
            if last.get("cls") in ("CONFIRMED", "CONFIRMED_CACHED", "NOT_CONFIRMED", "INTERRUPTED", "NOT_RECEIVED", "REJECTED"):
                return last
            if last.get("detail") == "payload_hash_mismatch":
                return last  # another payload owns this task_id: never take its result as ours
            time.sleep(pause)
        return last
