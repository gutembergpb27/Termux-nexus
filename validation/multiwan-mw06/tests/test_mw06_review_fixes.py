"""Regression tests for the fixes made after the Codex independent review r1 (LAB ONLY, logic tests, no network).

Run from the lab root:  python -B -m unittest -v tests.test_mw06_review_fixes
"""

import json
import os
import random
import unittest

from tests.test_mw06_unit import (INTERRUPTED, UNKNOWN, A, FakeSafeClient, TmpDirMixin, V, confirmed)


class TestLedgerFailClosed(TmpDirMixin, unittest.TestCase):
    def test_interior_corruption_is_fatal(self):
        lg = A.Ledger(self.tmp)
        lg.append({"l": "intent", "task_id": "t1", "name": "echo", "payload": {}, "payload_sha": "p"})
        lg.close()
        path = os.path.join(self.tmp, "ledger.jsonl")
        with open(path, "ab") as f:
            f.write(b"garbage-not-json\n")
            f.write(b'{"l": "attempt", "task_id": "t1", "mid": "m"}\n')
        with self.assertRaises(RuntimeError):
            A.Ledger(self.tmp)

    def test_record_without_intent_is_fatal(self):
        path = os.path.join(self.tmp, "ledger.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"l": "outcome", "task_id": "ghost", "cls": "CONFIRMED"}\n')
        with self.assertRaises(RuntimeError):
            A.Ledger(self.tmp)


class TestRetryAuthorization(TmpDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.lg = A.Ledger(self.tmp)

    def tearDown(self):
        self.lg.close()
        super().tearDown()

    def client(self, script):
        self.sc = FakeSafeClient(script)
        return A.AdaptiveClient(self.sc, self.lg, task_deadline=5, backoff=lambda: A.Backoff(base=0), rng=random.Random(0))

    def test_flag_only_on_explicit_retry_envelope(self):
        sent = []

        def capture(ans):
            def f(env):
                if env["type"] == "COMPUTE_TASK":
                    sent.append(env["payload"]["allow_retry_interrupted"])
                return ans
            return f
        ac = self.client([capture(UNKNOWN), capture(INTERRUPTED), capture(confirmed(possibly_repeated=True))])
        res = ac.run_task("echo", {"x": 1}, task_id="r1", allow_retry_interrupted=True)
        self.assertEqual(res["final"], "CONFIRMED")
        self.assertEqual(sent, [False, True])  # the ordinary submission never carries the authorization
        kinds = [r["l"] for r in self.lg_lines()]
        self.assertLess(kinds.index("retry_auth"), len(kinds) - 1)

    def test_retry_not_regranted_after_reopen(self):
        ac = self.client([UNKNOWN, INTERRUPTED, UNKNOWN])
        with self.assertRaises(AssertionError):  # script exhausted after the retry was sent = client crash
            ac.run_task("echo", {"x": 1}, task_id="r2", allow_retry_interrupted=True)
        self.lg.close()
        self.lg = A.Ledger(self.tmp)
        self.assertTrue(self.lg.tasks["r2"]["retry_used"])
        ac2 = self.client([INTERRUPTED])
        res = ac2.reconcile()
        self.assertEqual([r["final"] for r in res], ["INTERRUPTED"])  # no second retry
        self.assertEqual([c[0] for c in self.sc.calls], ["COMPUTE_STATUS"])

    def lg_lines(self):
        with open(os.path.join(self.tmp, "ledger.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]


class TestTaskIdBinding(TmpDirMixin, unittest.TestCase):
    def test_reuse_with_other_payload_refused(self):
        lg = A.Ledger(self.tmp)
        try:
            ac = A.AdaptiveClient(FakeSafeClient([confirmed()]), lg, task_deadline=5, backoff=lambda: A.Backoff(base=0))
            ac.run_task("echo", {"x": 1}, task_id="b1")
            with self.assertRaises(ValueError):
                ac.run_task("echo", {"x": 2}, task_id="b1")
        finally:
            lg.close()


class TestRttSampling(unittest.TestCase):
    def test_unknown_and_resubmit_not_sampled(self):
        class SC(FakeSafeClient):
            pass
        at = A.AdaptiveTimeout()
        sc = SC([{"cls": "UNKNOWN", "correlated": True, "detail": "payload_hash_mismatch", "connect_ms": 1, "wait_ms": 1}])
        import tempfile
        import shutil
        d = tempfile.mkdtemp()
        lg = A.Ledger(d)
        try:
            ac = A.AdaptiveClient(sc, lg, timeout=at)
            ac._exchange(sc.status_envelope("x"), task_class=None, kind="status", scenario=None)
            self.assertIsNone(at.srtt)
            sc.script.append(confirmed())
            ac._exchange(sc.task_envelope("x", "echo", {}), task_class="echo", kind="resubmit", scenario=None,
                         first_tx=False)
            self.assertIsNone(at.srtt)
        finally:
            lg.close()
            shutil.rmtree(d, ignore_errors=True)


class TestVerifyFailClosed(unittest.TestCase):
    def test_requires_scope_and_ledger(self):
        res = V.verify([{"j": "task", "task_id": "x", "payload_sha": "p", "attempt": 1}], [], prefix="")
        self.assertNotIn("PASS", res["verdict"])

    def test_journal_only_ids_in_scope_fail(self):
        j = [{"j": "task", "task_id": "run-a", "payload_sha": "p", "attempt": 1},
             {"j": "task", "task_id": "run-a", "payload_sha": "p", "attempt": 2}]
        res = V.verify(j, [], prefix="run-")
        self.assertEqual(res["verdict"], "FAIL")

    def test_allowed_repeat_needs_interrupt_and_retry_auth(self):
        intent = {"l": "intent", "task_id": "r", "name": "e", "payload": {}, "payload_sha": "p",
                  "allow_retry_interrupted": True}
        j = [{"j": "task", "task_id": "r", "payload_sha": "p", "attempt": 1},
             {"j": "task", "task_id": "r", "payload_sha": "p", "attempt": 2},
             {"j": "done", "task_id": "r", "payload_sha": "p", "status": "completed", "output_sha": "o"}]
        self.assertEqual(V.verify(j, [intent], prefix="r")["verdict"], "FAIL")  # no retry_auth recorded
        led = [intent, {"l": "retry_auth", "task_id": "r"}]
        self.assertEqual(V.verify(j, led, prefix="r")["verdict"], "PASS_WITH_DECLARED_REPEATS")
        j_bad = [j[0], {"j": "done", "task_id": "r", "payload_sha": "p", "status": "completed", "output_sha": "o"}, j[1]]
        self.assertEqual(V.verify(j_bad, led, prefix="r")["verdict"], "FAIL")  # re-run after a completion

    def test_malformed_interior_journal_fails_closed(self):
        res = V.verify([], [{"l": "intent", "task_id": "a", "name": "e", "payload": {}, "payload_sha": "p"}],
                       prefix="a", journal_interior_malformed=1)
        self.assertEqual(res["verdict"], "FAIL_CLOSED_MALFORMED_EVIDENCE")


class TestReviewR2(TmpDirMixin, unittest.TestCase):
    """Regression tests for Codex review r2."""

    def _intent(self, tid, allow=False):
        return {"l": "intent", "task_id": tid, "name": "e", "payload": {}, "payload_sha": "p",
                "allow_retry_interrupted": allow}

    def test_known_terminal_id_answered_from_ledger_without_exchange(self):
        lg = A.Ledger(self.tmp)
        try:
            sc = FakeSafeClient([confirmed()])
            ac = A.AdaptiveClient(sc, lg, task_deadline=5, backoff=lambda: A.Backoff(base=0))
            ac.run_task("echo", {"x": 1}, task_id="k1")
            res = ac.run_task("echo", {"x": 1}, task_id="k1")
            self.assertTrue(res["from_ledger"])
            self.assertEqual(len(sc.calls), 1)
        finally:
            lg.close()

    def test_known_open_id_resumes_with_status(self):
        lg = A.Ledger(self.tmp)
        try:
            lg.append({"l": "intent", "task_id": "k2", "name": "echo", "payload": {"x": 1},
                       "payload_sha": __import__("mw05e_common").payload_sha("echo", {"x": 1})})
            sc = FakeSafeClient([confirmed()])
            ac = A.AdaptiveClient(sc, lg, task_deadline=5, backoff=lambda: A.Backoff(base=0))
            ac.run_task("echo", {"x": 1}, task_id="k2")
            self.assertEqual(sc.calls[0][0], "COMPUTE_STATUS")
        finally:
            lg.close()

    def test_duplicate_intent_and_unknown_type_fatal(self):
        path = os.path.join(self.tmp, "ledger.jsonl")
        for bad in (b'{"l": "intent", "task_id": "d", "name": "e", "payload": {}, "payload_sha": "p"}\n' * 2,
                    b'{"l": "weird", "task_id": "d"}\n'):
            with open(path, "wb") as f:
                f.write(bad)
            with self.assertRaises(RuntimeError):
                A.Ledger(self.tmp)

    def test_prefix_scopes_ledger(self):
        res = V.verify([], [self._intent("other-1")], prefix="run-")
        self.assertEqual(res["verdict"], "INCONCLUSIVE_NO_LEDGER")

    def test_three_runs_never_declared(self):
        j = [{"j": "task", "task_id": "r", "payload_sha": "p", "attempt": i} for i in (1, 2, 3)]
        led = [self._intent("r", allow=True), {"l": "retry_auth", "task_id": "r"}, {"l": "retry_auth", "task_id": "r"}]
        self.assertEqual(V.verify(j, led, prefix="r")["verdict"], "FAIL")

    def test_executed_but_not_confirmed_counted(self):
        """audit H2: a completed server task whose client outcome is not CONFIRMED is counted, never hidden."""
        j = [{"j": "task", "task_id": "x", "payload_sha": "p", "attempt": 1},
             {"j": "done", "task_id": "x", "payload_sha": "p", "status": "completed", "output_sha": "o"}]
        led = [self._intent("x"), {"l": "outcome", "task_id": "x", "cls": "UNKNOWN_UNRESOLVED"}]
        res = V.verify(j, led, prefix="x")
        self.assertEqual(res["executed_but_not_confirmed_by_client"], 1)
        self.assertEqual(res["D1_duplicate_executions"], 0)

    def test_torn_journal_tail_inconclusive(self):
        j = [{"j": "task", "task_id": "t", "payload_sha": "p", "attempt": 1}]
        res = V.verify(j, [self._intent("t")], prefix="t", journal_final_torn=1)
        self.assertEqual(res["verdict"], "INCONCLUSIVE_TORN_JOURNAL_TAIL")


if __name__ == "__main__":
    unittest.main()
