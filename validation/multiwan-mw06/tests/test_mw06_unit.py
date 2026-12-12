"""MW06 unit tests (LAB ONLY, stdlib unittest, no server process, no network).

Run from the repo root:  python -B -m unittest -v tests.test_mw06_unit

The AdaptiveClient tests use a FAKE SafeClient with scripted answers. They are LOGIC tests of the client state
machine only; they are NOT network evidence and say nothing about the real MW05E server or a real link.
"""

import json
import os
import random
import shutil
import sys
import tempfile
import unittest
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(REPO, "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import mw06_adaptive as A  # noqa: E402

A.setup_paths(os.path.join(REPO, "base", "v2700"))

import mw06_telemetry as T  # noqa: E402
import mw06_verify as V  # noqa: E402
import mw05e_common as C  # noqa: E402


class TmpDirMixin:
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mw06-unit-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ============================================================================================ AdaptiveTimeout
class TestAdaptiveTimeout(unittest.TestCase):
    def test_first_sample_init(self):
        at = A.AdaptiveTimeout()
        at.observe(1.0)
        self.assertEqual(at.srtt, 1.0)
        self.assertEqual(at.rttvar, 0.5)
        self.assertAlmostEqual(at.rto, 1.0 + 4 * 0.5)

    def test_rfc6298_update(self):
        at = A.AdaptiveTimeout()
        at.observe(1.0)
        at.observe(2.0)
        # RTTVAR = 0.75*0.5 + 0.25*|1-2| ; SRTT = 0.875*1 + 0.125*2 (RTTVAR uses the OLD srtt)
        self.assertAlmostEqual(at.rttvar, 0.625)
        self.assertAlmostEqual(at.srtt, 1.125)
        self.assertAlmostEqual(at.rto, 1.125 + 4 * 0.625)

    def test_min_clamp(self):
        at = A.AdaptiveTimeout(min_rto=0.5)
        at.observe(0.01)
        self.assertEqual(at.rto, 0.5)

    def test_max_clamp(self):
        at = A.AdaptiveTimeout(max_rto=30.0)
        at.observe(100.0)
        self.assertEqual(at.rto, 30.0)

    def test_negative_sample_treated_as_zero(self):
        at = A.AdaptiveTimeout()
        at.observe(-5)
        self.assertEqual(at.srtt, 0.0)
        self.assertEqual(at.rto, at.min_rto)

    def test_on_timeout_doubles_capped(self):
        at = A.AdaptiveTimeout(initial=3.0, max_rto=30.0)
        seq = []
        for _ in range(5):
            at.on_timeout()
            seq.append(at.rto)
        self.assertEqual(seq, [6.0, 12.0, 24.0, 30.0, 30.0])
        self.assertEqual(at.backoffs, 5)

    def test_observe_resets_backoff(self):
        at = A.AdaptiveTimeout()
        at.on_timeout()
        at.on_timeout()
        self.assertEqual(at.backoffs, 2)
        at.observe(1.0)
        self.assertEqual(at.backoffs, 0)
        self.assertAlmostEqual(at.rto, 3.0)  # recomputed from the sample, not the backed-off value

    def test_read_timeout_exec_margin_per_class(self):
        at = A.AdaptiveTimeout(exec_alpha=0.3, exec_margin=1.5)
        at.observe(1.0, "heavy", 2.0)
        at.observe(1.0, "heavy", 4.0)
        at.observe(1.0, "light", 0.1)
        rto = at.rto
        self.assertAlmostEqual(at.exec_s["heavy"], 0.7 * 2.0 + 0.3 * 4.0)
        self.assertAlmostEqual(at.read_timeout("heavy"), rto + 1.5 * 2.6)
        self.assertAlmostEqual(at.read_timeout("light"), rto + 1.5 * 0.1)
        self.assertAlmostEqual(at.read_timeout("never_seen"), rto)
        self.assertAlmostEqual(at.read_timeout(None), rto)

    def test_read_timeout_max_clamp(self):
        at = A.AdaptiveTimeout(max_timeout=10.0)
        at.observe(1.0, "huge", 1000.0)
        self.assertEqual(at.read_timeout("huge"), 10.0)

    def test_connect_timeout_bounds(self):
        at = A.AdaptiveTimeout(initial=0.2, min_rto=0.1, max_rto=30.0)
        self.assertEqual(at.connect_timeout(), 1.0)  # floor 1s
        at = A.AdaptiveTimeout(initial=3.0)
        self.assertEqual(at.connect_timeout(), 6.0)  # 2*RTO
        at = A.AdaptiveTimeout(initial=25.0, max_rto=30.0)
        self.assertEqual(at.connect_timeout(), 30.0)  # cap max_rto


# ============================================================================================ Backoff
class TestBackoff(unittest.TestCase):
    def test_bounds(self):
        b = A.Backoff(base=0.25, cap=8.0, rng=random.Random(1))
        for n in range(12):
            hi = min(8.0, 0.25 * 2 ** n)
            d = b.next()
            self.assertGreaterEqual(d, 0.0)
            self.assertLessEqual(d, hi)

    def test_bounds_many_seeds(self):
        for seed in range(50):
            b = A.Backoff(base=1.0, cap=5.0, rng=random.Random(seed))
            for n in range(6):
                self.assertLessEqual(b.next(), min(5.0, 2 ** n))

    def test_reset(self):
        b = A.Backoff(base=1.0, cap=100.0, rng=random.Random(0))
        for _ in range(5):
            b.next()
        self.assertEqual(b.n, 5)
        b.reset()
        self.assertEqual(b.n, 0)
        self.assertLessEqual(b.next(), 1.0)

    def test_many_calls_no_overflow(self):
        """Regression: base*2**n overflowed float after ~1024 calls (OverflowError in long resolve loops)."""
        b = A.Backoff(base=0.25, cap=8.0, rng=random.Random(2))
        for _ in range(5000):
            d = b.next()
            self.assertTrue(0.0 <= d <= 8.0)
        b0 = A.Backoff(base=0)
        for _ in range(5000):
            self.assertEqual(b0.next(), 0.0)

    def test_zero_base(self):
        b = A.Backoff(base=0)
        self.assertEqual([b.next() for _ in range(5)], [0.0] * 5)


# ============================================================================================ Ledger
def _intent(task_id, name="echo", payload=None, allow=False):
    payload = payload if payload is not None else {"x": 1}
    return {"l": "intent", "task_id": task_id, "name": name, "payload": payload,
            "payload_sha": C.payload_sha(name, payload), "allow_retry_interrupted": allow}


class TestLedger(TmpDirMixin, unittest.TestCase):
    def test_replay_after_reopen(self):
        lg = A.Ledger(self.tmp)
        lg.append(_intent("t1"))
        lg.append({"l": "attempt", "task_id": "t1", "mid": "m1"})
        lg.append({"l": "attempt", "task_id": "t1", "mid": "m2"})
        lg.append({"l": "outcome", "task_id": "t1", "cls": "CONFIRMED", "output_sha": "abc"})
        lg.append(_intent("t2", allow=True))
        lg.append({"l": "attempt", "task_id": "t2", "mid": "m3"})
        lg.append({"l": "outcome", "task_id": "t2", "cls": "UNRESOLVED", "detail": "task_deadline"})
        lg.close()
        lg = A.Ledger(self.tmp)
        try:
            self.assertEqual(lg.torn, 0)
            t1, t2 = lg.tasks["t1"], lg.tasks["t2"]
            self.assertEqual((t1["state"], t1["cls"], t1["attempts"], t1["output_sha"]), ("terminal", "CONFIRMED", 2, "abc"))
            self.assertEqual((t2["state"], t2["cls"], t2["attempts"]), ("open", "UNRESOLVED", 1))
            self.assertTrue(t2["allow_retry_interrupted"])
            self.assertEqual(lg.open_tasks(), ["t2"])
        finally:
            lg.close()

    def test_open_tasks_excludes_all_terminal(self):
        lg = A.Ledger(self.tmp)
        try:
            for i, c in enumerate(A.TERMINAL):
                lg.append(_intent(f"term{i}"))
                lg.append({"l": "outcome", "task_id": f"term{i}", "cls": c})
            lg.append(_intent("fresh"))
            lg.append(_intent("unres"))
            lg.append({"l": "outcome", "task_id": "unres", "cls": "UNRESOLVED"})
            self.assertEqual(sorted(lg.open_tasks()), ["fresh", "unres"])
        finally:
            lg.close()

    def test_torn_last_line(self):
        lg = A.Ledger(self.tmp)
        lg.append(_intent("t1"))
        lg.close()
        path = os.path.join(self.tmp, "ledger.jsonl")
        with open(path, "ab") as f:
            f.write(b'{"l": "outcome", "task_id": "t1", "cl')  # crash mid-write, no newline
        lg = A.Ledger(self.tmp)
        try:
            self.assertEqual(lg.torn, 1)
            self.assertEqual(lg.tasks["t1"]["state"], "open")  # torn outcome ignored
            lg.append({"l": "outcome", "task_id": "t1", "cls": "CONFIRMED"})
        finally:
            lg.close()
        with open(path, "rb") as f:
            lines = f.read().split(b"\n")
        self.assertEqual(lines[-1], b"")  # file ends with LF
        good = [json.loads(x) for x in lines[:-1]]  # every remaining line parses
        self.assertEqual(good[-1]["cls"], "CONFIRMED")
        self.assertNotIn(b"\r", b"\n".join(lines))
        with open(path + ".torn", "rb") as f:  # the cut tail is preserved as evidence
            self.assertIn(b'"task_id": "t1", "cl', f.read())
        lg = A.Ledger(self.tmp)
        try:
            self.assertEqual(lg.torn, 0)  # the torn tail was cut on the first reopen, the file is now all-valid
            self.assertEqual(lg.tasks["t1"]["state"], "terminal")
            self.assertEqual(lg.tasks["t1"]["cls"], "CONFIRMED")
        finally:
            lg.close()

    def test_single_writer_lock(self):
        lg = A.Ledger(self.tmp)
        try:
            with self.assertRaises(RuntimeError):
                A.Ledger(self.tmp)
        finally:
            lg.close()
        lg2 = A.Ledger(self.tmp)  # lock released on close
        lg2.close()


# ============================================================================================ telemetry
class TestTelemetrySummarize(unittest.TestCase):
    def test_known_sequence(self):
        samples = [{"t": 0, "ok": True, "rtt_ms": 10.0}, {"t": 5, "ok": False, "rtt_ms": None},
                   {"t": 10, "ok": False, "rtt_ms": None}, {"t": 15, "ok": False, "rtt_ms": None},
                   {"t": 20, "ok": True, "rtt_ms": 20.0}, {"t": 25, "ok": True, "rtt_ms": 10.0},
                   {"t": 27, "ok": True, "rtt_ms": 30.0}]
        s = T.summarize(samples, window_s=10.0)
        self.assertEqual(s["sent"], 7)
        self.assertEqual(s["delivered"], 4)
        self.assertEqual(s["loss"], round(3 / 7, 3))
        lat = s["latency_ms"]
        self.assertEqual((lat["min"], lat["max"], lat["mean"]), (10.0, 30.0, 17.5))
        self.assertEqual(lat["p50"], 15.0)   # sorted [10,10,20,30], k=1.5
        self.assertEqual(lat["p95"], 28.5)   # k=2.85
        # RFC 3550: J += (|D|-J)/16 over D = 10, 10, 20
        j = 0.0
        for d in (10, 10, 20):
            j += (d - j) / 16
        self.assertEqual(s["jitter_ms"]["rtt_variation_rfc3550_estimator"], round(j, 3))
        self.assertEqual(s["jitter_ms"]["rtt_variation_rfc3550_estimator"], 2.385)
        self.assertEqual(s["jitter_ms"]["mean_abs_successive_diff"], round(40 / 3, 3))
        av = s["availability"]
        self.assertEqual((av["windows"], av["windows_up"], av["ratio_windows_with_delivery"]), (3, 2, 0.667))
        self.assertEqual(av["longest_interval_between_deliveries_s"], 20.0)

    def test_trailing_outage_counts_as_gap(self):
        samples = [{"t": 0, "ok": True, "rtt_ms": 5.0}, {"t": 1, "ok": True, "rtt_ms": 5.0},
                   {"t": 50, "ok": False, "rtt_ms": None}]
        s = T.summarize(samples)
        self.assertEqual(s["availability"]["longest_interval_between_deliveries_s"], 49.0)
        self.assertEqual(s["jitter_ms"]["rtt_variation_rfc3550_estimator"], 0.0)

    def test_all_lost(self):
        samples = [{"t": i, "ok": False, "rtt_ms": None} for i in range(0, 30, 3)]
        s = T.summarize(samples)
        self.assertEqual(s["loss"], 1.0)
        self.assertIsNone(s["latency_ms"]["p50"])
        self.assertIsNone(s["jitter_ms"]["rtt_variation_rfc3550_estimator"])
        self.assertEqual(s["availability"]["ratio_windows_with_delivery"], 0.0)
        self.assertEqual(s["availability"]["longest_interval_between_deliveries_s"], 27.0)

    def test_single_delivered_no_jitter(self):
        s = T.summarize([{"t": 0, "ok": True, "rtt_ms": 7.0}])
        self.assertIsNone(s["jitter_ms"]["rtt_variation_rfc3550_estimator"])
        self.assertEqual(s["latency_ms"]["p95"], 7.0)

    def test_empty(self):
        s = T.summarize([])
        self.assertEqual((s["sent"], s["delivered"]), (0, 0))
        self.assertIsNone(s["loss"])
        self.assertTrue(all(v is None for v in s["latency_ms"].values()))
        self.assertIsNone(s["jitter_ms"]["rtt_variation_rfc3550_estimator"])
        self.assertEqual(s["availability"]["windows"], 0)
        self.assertIsNone(s["availability"]["ratio_windows_with_delivery"])
        self.assertEqual(s["availability"]["longest_interval_between_deliveries_s"], 0.0)


class TestTelemetryTailscale(unittest.TestCase):
    def test_parse_ping(self):
        text = ("pong from motorola (100.64.0.2) via DERP(sao) in 182ms\n"
                "some unrelated line\n"
                "pong from motorola (100.64.0.2) via 189.1.2.3:41641 in 35ms\n"
                "pong from motorola (100.64.0.2) in 12.5ms\n")
        out = T.parse_ping(text)
        self.assertEqual(out, [{"path": "derp", "derp_region": "sao", "ms": 182.0},
                               {"path": "direct", "derp_region": None, "ms": 35.0},
                               {"path": "unknown", "derp_region": None, "ms": 12.5}])
        self.assertNotIn("189.1.2.3", json.dumps(out))  # peer address redacted
        self.assertNotIn("100.64.0.2", json.dumps(out))

    def test_parse_ping_empty(self):
        self.assertEqual(T.parse_ping(""), [])

    def test_classify_direct(self):
        p = {"CurAddr": "189.1.2.3:41641", "Relay": "sao", "Online": True, "Active": True, "OS": "android"}
        c = T.classify_status_peer(p)
        self.assertEqual(c["path"], "direct")
        self.assertTrue(c["observable"])
        self.assertEqual(c["home_derp_region"], "sao")
        self.assertNotIn("189.1.2.3", json.dumps(c))

    def test_classify_active_relay_no_curaddr_is_derp(self):
        c = T.classify_status_peer({"CurAddr": "", "Relay": "sao", "Online": True, "Active": True})
        self.assertEqual(c["path"], "derp")
        self.assertEqual(c["home_derp_region"], "sao")

    def test_classify_relay_alone_is_not_derp(self):
        """Relay is only the HOME DERP region: an online but idle peer has no current path."""
        c = T.classify_status_peer({"CurAddr": "", "Relay": "sao", "Online": True, "Active": False})
        self.assertEqual(c["path"], "idle_no_current_path")
        self.assertEqual(c["home_derp_region"], "sao")
        c = T.classify_status_peer({"Relay": "sao", "Online": True})  # Active missing
        self.assertEqual(c["path"], "idle_no_current_path")

    def test_classify_offline(self):
        for p in ({"CurAddr": "189.1.2.3:41641", "Relay": "sao", "Online": False, "Active": True},
                  {"CurAddr": "", "Relay": "sao", "Active": True},  # Online missing -> offline
                  {"Relay": "sao", "Online": False}):
            self.assertEqual(T.classify_status_peer(p)["path"], "offline", p)

    def test_classify_online_active_no_relay_no_curaddr(self):
        c = T.classify_status_peer({"CurAddr": "", "Relay": "", "Online": True, "Active": True})
        self.assertEqual(c["path"], "idle_no_current_path")
        self.assertIsNone(c["home_derp_region"])

    def test_classify_none(self):
        self.assertEqual(T.classify_status_peer(None), {"observable": False})


# ============================================================================================ verifier
class TestVerify(unittest.TestCase):
    P = "run1-"

    def _clean(self):
        j = [{"j": "task", "task_id": "run1-a"}, {"j": "done", "task_id": "run1-a", "status": "completed", "output_sha": "o1"},
             {"j": "task", "task_id": "run1-b"}, {"j": "done", "task_id": "run1-b", "status": "completed", "output_sha": "o2"},
             {"j": "task", "task_id": "other-x"}, {"j": "task", "task_id": "other-x"}]  # other run: out of scope
        lg = [_intent("run1-a", payload={"i": 1}), _intent("run1-b", payload={"i": 2}),
              {"l": "outcome", "task_id": "run1-a", "cls": "CONFIRMED", "output_sha": "o1"},
              {"l": "outcome", "task_id": "run1-b", "cls": "CONFIRMED_CACHED", "output_sha": "o2"}]
        return j, lg

    def test_clean_pass(self):
        j, lg = self._clean()
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["verdict"], "NO_DUPLICATE_EFFECTS_PASS")
        self.assertEqual(r["D1_duplicate_executions"], 0)
        self.assertEqual(r["journal_task_ids"], 2)
        self.assertEqual(r["unresolved_in_ledger"], 0)
        r = V.verify(j, lg, "")  # without prefix: scope = ledger intents
        self.assertEqual(r["verdict"], "NO_DUPLICATE_EFFECTS_PASS")

    def test_d1_duplicate_fails(self):
        j, lg = self._clean()
        j.insert(1, {"j": "task", "task_id": "run1-a"})
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["D1_duplicate_executions"], 1)
        self.assertEqual(r["verdict"], "FAIL")

    def test_d1_allowed_repeat_after_interrupt(self):
        j, lg = self._clean()
        j.insert(1, {"j": "task", "task_id": "run1-a"})
        lg[0] = _intent("run1-a", payload={"i": 1}, allow=True)
        lg.append({"l": "retry_auth", "task_id": "run1-a"})  # review r1: a repeat needs a durable retry_auth
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["D1_duplicate_executions"], 0)
        self.assertEqual(r["D1_declared_repeats_after_interrupt"], 1)
        self.assertEqual(r["verdict"], "PASS_WITH_DECLARED_REPEATS")

    def test_l1_confirmed_without_done(self):
        j, lg = self._clean()
        j = [r for r in j if not (r["j"] == "done" and r["task_id"] == "run1-b")]
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["L1_confirmed_not_matching_journal"], 1)
        self.assertEqual(r["verdict"], "FAIL")

    def test_l1_output_sha_mismatch(self):
        j, lg = self._clean()
        lg[2] = dict(lg[2], output_sha="different")
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["L1_confirmed_not_matching_journal"], 1)
        self.assertEqual(r["verdict"], "FAIL")

    def test_l2_orphan(self):
        j, lg = self._clean()
        j.append({"j": "task", "task_id": "run1-ghost"})
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["L2_orphan_executions"], 1)
        self.assertEqual(r["verdict"], "FAIL")

    def test_d2_multi_done(self):
        j, lg = self._clean()
        j.append({"j": "done", "task_id": "run1-a", "status": "completed", "output_sha": "o1"})
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["D2_multi_done"], 1)
        self.assertEqual(r["verdict"], "FAIL")

    def test_l3_reported(self):
        j, lg = self._clean()
        lg.append(_intent("run1-c", payload={"i": 1}))  # same payload as run1-a, new task id
        r = V.verify(j, lg, self.P)
        self.assertEqual(r["L3_payloads_with_several_task_ids"], 1)

    def test_load_jsonl_torn(self):
        d = tempfile.mkdtemp(prefix="mw06-unit-")
        try:
            p = os.path.join(d, "j.jsonl")
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write('{"j": "task", "task_id": "a"}\n\n{"j": "do')
            recs, torn = V.load_jsonl(p)
            self.assertEqual((len(recs), torn), (1, 1))
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ============================================================================================ AdaptiveClient
class FakeSafeClient:
    """Stub of mw05e_client_lib.SafeClient with SCRIPTED answers (no socket, no server, no HMAC).

    Used only to test the AdaptiveClient state machine LOGIC; these are not network evidence."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []  # (type, task_id, kind, message_id)
        self.connect_timeout = None
        self.ev = "sentinel"

    def task_envelope(self, task_id, name, task_payload, allow_retry_interrupted=False, **kw):
        return {"type": "COMPUTE_TASK", "message_id": str(uuid.uuid4()),
                "payload": {"task_id": task_id, "name": name, "task_payload": task_payload,
                            "allow_retry_interrupted": bool(allow_retry_interrupted)}}

    def status_envelope(self, task_id):
        return {"type": "COMPUTE_STATUS", "message_id": str(uuid.uuid4()), "payload": {"task_id": task_id}}

    def exchange(self, env, *, timeout=None, scenario=None, kind=None, expected_payload_sha=None):
        self.calls.append((env["type"], env["payload"]["task_id"], kind, env["message_id"]))
        if not self.script:
            raise AssertionError(f"unexpected extra exchange #{len(self.calls)}: {env['type']}")
        nxt = self.script.pop(0)
        rec = dict(nxt(env) if callable(nxt) else nxt)
        rec.setdefault("task_id", env["payload"]["task_id"])
        return rec

    def types(self):
        return [c[0][8] for c in self.calls]  # 'T' (COMPUTE_TASK) or 'S' (COMPUTE_STATUS)


UNKNOWN = {"cls": "UNKNOWN", "detail": "read_timeout", "connect_ms": 1}
NOT_RECEIVED = {"cls": "NOT_RECEIVED", "correlated": True, "connect_ms": 1, "wait_ms": 2, "status": "unknown_task"}
PENDING = {"cls": "PENDING", "correlated": True, "connect_ms": 1, "wait_ms": 2, "status": "running"}
REFUSED = {"cls": "NOT_CONFIRMED", "detail": "not_sent_refused"}
INTERRUPTED = {"cls": "INTERRUPTED", "correlated": True, "connect_ms": 1, "wait_ms": 2, "status": "interrupted"}


def confirmed(sha="out1", **kw):
    return dict({"cls": "CONFIRMED", "correlated": True, "connect_ms": 1, "wait_ms": 3, "server_exec_ms": 1.0,
                 "status": "completed", "output_sha256": sha}, **kw)


def rejected(reason):
    return {"cls": "REJECTED", "correlated": True, "connect_ms": 1, "wait_ms": 1, "status": "rejected", "reason": reason}


class TestAdaptiveClientLogic(TmpDirMixin, unittest.TestCase):
    """LOGIC tests of AdaptiveClient.drive() against a scripted FakeSafeClient. Not network evidence."""

    def setUp(self):
        super().setUp()
        self.lg = A.Ledger(self.tmp)

    def tearDown(self):
        self.lg.close()
        super().tearDown()

    def client(self, script, deadline=5.0):
        self.sc = FakeSafeClient(script)
        return A.AdaptiveClient(self.sc, self.lg, task_deadline=deadline, backoff=lambda: A.Backoff(base=0),
                                rng=random.Random(0))

    def ledger_lines(self):
        with open(os.path.join(self.tmp, "ledger.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def assert_single_task_id(self, tid):
        self.assertEqual({c[1] for c in self.sc.calls}, {tid})
        intents = [r for r in self.ledger_lines() if r["l"] == "intent"]
        self.assertEqual([r["task_id"] for r in intents], [tid])

    def test_init_clears_safeclient_evidence(self):
        ac = self.client([])
        self.assertIsNone(ac.sc.ev)

    def test_a_unknown_leads_to_status_not_resubmit(self):
        """(a) UNKNOWN after submit -> status queries only, never a second submit while no NOT_RECEIVED."""
        ac = self.client([UNKNOWN, UNKNOWN, PENDING, PENDING, confirmed()])
        res = ac.run_task("echo", {"x": 1}, task_id="tA")
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertEqual(self.sc.types(), ["T", "S", "S", "S", "S"])
        self.assert_single_task_id("tA")
        self.assertEqual(self.lg.tasks["tA"]["attempts"], 1)
        self.assertEqual(self.lg.tasks["tA"]["state"], "terminal")
        self.assertEqual(self.lg.tasks["tA"]["output_sha"], "out1")

    def test_a_unknown_timeout_backs_off_rto(self):
        ac = self.client([UNKNOWN, confirmed()])
        rto0 = ac.at.rto
        ac.run_task("echo", {"x": 1}, task_id="tA2")
        # the read_timeout doubled the RTO; the later verified FIRST-transmission status answer resets back-off
        self.assertEqual(ac.at.backoffs, 0)
        self.assertIsNotNone(ac.at.srtt)
        self.assertNotEqual(ac.at.rto, rto0 * 2)

    def test_b_not_received_resubmits_same_task_id(self):
        """(b) NOT_RECEIVED -> resubmit with the SAME task_id."""
        ac = self.client([UNKNOWN, NOT_RECEIVED, confirmed()])
        res = ac.run_task("echo", {"x": 1}, task_id="tB")
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertEqual(self.sc.types(), ["T", "S", "T"])
        self.assertEqual([c[2] for c in self.sc.calls], ["submit", "status", "resubmit"])
        self.assert_single_task_id("tB")
        self.assertEqual(self.lg.tasks["tB"]["attempts"], 2)
        mids = [c[3] for c in self.sc.calls if c[0] == "COMPUTE_TASK"]
        self.assertEqual(len(set(mids)), 2)  # fresh envelope (message id) for the resubmit, same task_id

    def test_c_not_sent_refused_resends(self):
        """(c) not_sent_refused (provably never delivered) -> resend the same task_id without a status query."""
        ac = self.client([REFUSED, REFUSED, confirmed()])
        res = ac.run_task("echo", {"x": 1}, task_id="tC")
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertEqual(self.sc.types(), ["T", "T", "T"])
        self.assert_single_task_id("tC")

    def test_d_rejected_busy_retried(self):
        """(d) REJECTED reason=busy is admission back-pressure: retry the submit."""
        ac = self.client([rejected("busy"), rejected("busy"), confirmed()])
        res = ac.run_task("echo", {"x": 1}, task_id="tD1")
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertEqual(self.sc.types(), ["T", "T", "T"])
        self.assert_single_task_id("tD1")

    def test_d_rejected_other_terminal(self):
        """(d) REJECTED with any other reason is terminal."""
        ac = self.client([rejected("unknown_handler")])
        res = ac.run_task("echo", {"x": 1}, task_id="tD2")
        self.assertEqual(res["final"], "REJECTED")
        self.assertEqual(self.sc.types(), ["T"])
        self.assertEqual(self.lg.tasks["tD2"]["cls"], "REJECTED")
        self.assertEqual(self.lg.open_tasks(), [])

    def test_e_interrupted_terminal_by_default(self):
        """(e) INTERRUPTED is terminal when allow_retry_interrupted is False."""
        ac = self.client([UNKNOWN, INTERRUPTED])
        res = ac.run_task("echo", {"x": 1}, task_id="tE1")
        self.assertEqual(res["final"], "INTERRUPTED")
        self.assertEqual(self.sc.types(), ["T", "S"])

    def test_e_interrupted_terminal_on_submit_answer(self):
        ac = self.client([INTERRUPTED])
        res = ac.run_task("echo", {"x": 1}, task_id="tE0")
        self.assertEqual(res["final"], "INTERRUPTED")
        self.assertEqual(self.sc.types(), ["T"])

    def test_e_interrupted_one_retry_when_allowed(self):
        """(e) allow_retry_interrupted -> exactly one explicit retry; a second INTERRUPTED is terminal."""
        ac = self.client([UNKNOWN, INTERRUPTED, UNKNOWN, INTERRUPTED])
        res = ac.run_task("echo", {"x": 1}, task_id="tE2", allow_retry_interrupted=True)
        self.assertEqual(res["final"], "INTERRUPTED")
        self.assertEqual(self.sc.types(), ["T", "S", "T", "S"])
        self.assert_single_task_id("tE2")
        self.assertEqual(self.lg.tasks["tE2"]["attempts"], 2)

    def test_e_interrupted_retry_succeeds_possibly_repeated(self):
        ac = self.client([UNKNOWN, INTERRUPTED, confirmed(possibly_repeated=True)])
        res = ac.run_task("echo", {"x": 1}, task_id="tE3", allow_retry_interrupted=True)
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertTrue(res["possibly_repeated"])
        self.assertEqual(self.sc.types(), ["T", "S", "T"])
        out = [r for r in self.ledger_lines() if r["l"] == "outcome"]
        self.assertTrue(out[-1]["possibly_repeated"])

    def test_f_reconcile_status_first_original_ids(self):
        """(f) reconcile(): every open ledger task resumes with its ORIGINAL task_id, status query first."""
        p1, p2 = {"i": 1}, {"i": 2}
        self.lg.append(_intent("orig-1", payload=p1))
        self.lg.append({"l": "attempt", "task_id": "orig-1", "mid": "m"})
        self.lg.append(_intent("orig-2", payload=p2))
        self.lg.append(_intent("done-3", payload={"i": 3}))
        self.lg.append({"l": "outcome", "task_id": "done-3", "cls": "CONFIRMED"})
        # simulate client crash + restart: reopen the ledger from disk
        self.lg.close()
        self.lg = A.Ledger(self.tmp)
        ac = self.client([confirmed("o1"),            # orig-1: status says it already ran
                          NOT_RECEIVED, confirmed("o2")])  # orig-2: never arrived -> resubmit same id
        out = ac.reconcile()
        self.assertEqual(sorted(r["task_id"] for r in out), ["orig-1", "orig-2"])
        self.assertTrue(all(r["final"] == "CONFIRMED" for r in out))
        self.assertEqual([(c[0], c[1]) for c in self.sc.calls],
                         [("COMPUTE_STATUS", "orig-1"), ("COMPUTE_STATUS", "orig-2"), ("COMPUTE_TASK", "orig-2")])
        self.assertEqual(self.lg.open_tasks(), [])
        self.assertEqual(sum(1 for r in self.ledger_lines() if r["l"] == "intent"), 3)  # no new intents

    def test_f_reconcile_unknown_never_resends(self):
        ac = self.client([UNKNOWN] * 5 + [confirmed()])
        self.lg.append(_intent("orig-u"))
        res = ac.reconcile()
        self.assertEqual(res[0]["final"], "CONFIRMED")
        self.assertEqual(self.sc.types(), ["S"] * 6)

    def test_g_task_deadline_unresolved(self):
        """(g) task_deadline exceeded while only UNKNOWN answers -> UNRESOLVED outcome, task stays open."""
        ac = self.client([UNKNOWN] * 100000, deadline=0.05)
        res = ac.run_task("echo", {"x": 1}, task_id="tG")
        self.assertEqual(res["final"], "UNRESOLVED")
        out = [r for r in self.ledger_lines() if r["l"] == "outcome"]
        self.assertEqual([(r["cls"], r.get("detail")) for r in out], [("UNRESOLVED", "task_deadline")])
        self.assertEqual(self.lg.open_tasks(), ["tG"])
        types = self.sc.types()
        self.assertEqual(types[0], "T")
        self.assertTrue(all(t == "S" for t in types[1:]))  # never a blind resend

    def test_payload_hash_mismatch_conflict(self):
        ac = self.client([UNKNOWN, {"cls": "UNKNOWN", "detail": "payload_hash_mismatch", "connect_ms": 1}])
        res = ac.run_task("echo", {"x": 1}, task_id="tH")
        self.assertEqual(res["final"], "CONFLICT")
        self.assertEqual(self.lg.tasks["tH"]["cls"], "CONFLICT")

    def test_failed_is_terminal(self):
        ac = self.client([{"cls": "NOT_CONFIRMED", "status": "failed", "correlated": True, "connect_ms": 1, "wait_ms": 1}])
        res = ac.run_task("echo", {"x": 1}, task_id="tF")
        self.assertEqual(res["final"], "FAILED")

    def test_run_task_existing_id_no_second_intent(self):
        ac = self.client([UNKNOWN, NOT_RECEIVED, confirmed()])
        self.lg.append(_intent("tX"))
        ac.run_task("echo", {"x": 1}, task_id="tX")
        self.assertEqual(sum(1 for r in self.ledger_lines() if r["l"] == "intent"), 1)

    def test_status_carries_expected_payload_sha(self):
        seen = []

        def cap(env):
            return UNKNOWN

        ac = self.client([UNKNOWN, cap, confirmed()])
        orig = self.sc.exchange

        def spy(env, **kw):
            seen.append((env["type"], kw.get("expected_payload_sha")))
            return orig(env, **kw)

        self.sc.exchange = spy
        ac.run_task("echo", {"x": 1}, task_id="tS")
        want = C.payload_sha("echo", {"x": 1})
        self.assertEqual([s for t, s in seen if t == "COMPUTE_STATUS"], [want, want])


if __name__ == "__main__":
    unittest.main()
