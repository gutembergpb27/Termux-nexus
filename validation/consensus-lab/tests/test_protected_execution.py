"""Protected execution: mandatory handler gate and atomic effect + completion.

Reuses the in-process consensus helpers of test_quorum_authority; no sockets.
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing

import pytest

from nexus.compute.cancellation import CancellationToken
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.local_fenced_sink import FenceRejected
from nexus.compute.quorum_authority import (
    FencedCompletionRegistry, FencedHandlerRegistry, ProtectedExecutionRejected,
    protected_worker, revoke_command,
)
from nexus.compute.task import ComputeTask
from nexus.compute.task_completion import TaskCompletionRegistry
from nexus.compute.task_queue import TaskQueue
from nexus.compute.task_worker import TaskWorker

from test_quorum_authority import (  # noqa: F401  (fixtures)
    ENGINE_SOURCE, cluster, committed_grant, elect, engine_mod, replicate,
)


@pytest.fixture
def granted(cluster):
    nodes, verifier, sink, paths = cluster
    assert elect(nodes['a'], nodes['b'])
    token = committed_grant(nodes['a'], nodes['b'])
    sink.adopt(token)
    return nodes, sink, token, paths


def square(values, task_id=None):
    kwargs = {} if task_id is None else {'task_id': task_id}
    return ComputeTask(name='data_transform', payload={'values': values, 'operation': 'square'}, **kwargs)


def rows(sink, task_id):
    with closing(sink._connect()) as db:
        return (db.execute('SELECT count(*) FROM effects WHERE effect_id=?', (task_id,)).fetchone()[0],
                db.execute('SELECT count(*) FROM task_completions WHERE task_id=?', (task_id,)).fetchone()[0])


def run_protected(sink, token, task, holder='a', create=True):
    queue, registry = TaskQueue(), build_default_task_registry()
    worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder=holder)
    if create:
        completions.create(task.task_id)
    queue.enqueue(task)
    return worker, completions, registry


# --- Stage 1: mandatory barrier -------------------------------------------

def test_task_without_record_never_reaches_handler(granted):
    _, sink, token, _ = granted
    task = square([2])
    worker, completions, registry = run_protected(sink, token, task, create=False)
    with pytest.raises(ProtectedExecutionRejected):
        worker.run_once()
    assert registry.metrics('data_transform').runs == 0
    assert rows(sink, task.task_id) == (0, 0)


def test_bypass_attempts_are_rejected(granted):
    _, sink, token, _ = granted
    registry = build_default_task_registry()
    fenced = FencedCompletionRegistry(sink, token, 'a')
    gate = FencedHandlerRegistry(registry, fenced)
    payload = {'values': [3], 'operation': 'square'}

    # Gate used without any completion registry.
    queue = TaskQueue()
    queue.enqueue(square([3]))
    with pytest.raises(ProtectedExecutionRejected):
        TaskWorker(queue=queue, registry=gate, completions=None).run_once()

    # Gate used with a different, unfenced registry holding a record.
    other, queue, task = TaskCompletionRegistry(), TaskQueue(), square([3])
    other.create(task.task_id)
    queue.enqueue(task)
    with pytest.raises(ProtectedExecutionRejected):
        TaskWorker(queue=queue, registry=gate, completions=other).run_once()

    # Forged token: record exists but never passed the fenced start().
    fenced.create('forged')
    with pytest.raises(ProtectedExecutionRejected):
        gate.execute('data_transform', payload, cancellation_token=CancellationToken('forged', fenced))

    # Gate cannot be bound to an unfenced registry.
    with pytest.raises(TypeError):
        FencedHandlerRegistry(registry, TaskCompletionRegistry())
    assert registry.metrics('data_transform').runs == 0


def test_unknown_revoked_and_stale_tokens_block_handler(granted):
    nodes, sink, token, _ = granted
    a, b, c = nodes['a'], nodes['b'], nodes['c']
    for bad in (token + 100, 0):
        worker, _, registry = run_protected(sink, bad, square([1]))
        with pytest.raises(FenceRejected):
            worker.run_once()
        assert registry.metrics('data_transform').runs == 0
    # Base-class start() skips the fenced pre-check; the gate still re-checks.
    revoke = a.propose(revoke_command(token))
    assert replicate(a, b)
    task = square([1])
    worker, completions, registry = run_protected(sink, token, task)
    sink.revoke_committed(revoke)
    TaskCompletionRegistry.start(completions, task.task_id)
    gate = FencedHandlerRegistry(registry, completions)
    with pytest.raises(ProtectedExecutionRejected):
        gate.execute(task.name, task.payload, cancellation_token=CancellationToken(task.task_id, completions))
    assert registry.metrics('data_transform').runs == 0
    assert completions.get(task.task_id).status == 'failed'
    # Stale: b becomes leader of a later term and its grant supersedes.
    assert elect(b, c)
    sink.adopt(committed_grant(b, c))
    worker, _, registry = run_protected(sink, token, square([1]))
    with pytest.raises(FenceRejected):
        worker.run_once()
    assert registry.metrics('data_transform').runs == 0


def test_legacy_unprotected_path_unchanged():
    queue, registry = TaskQueue(), build_default_task_registry()
    queue.enqueue(square([4]))
    assert TaskWorker(queue=queue, registry=registry).run_once() == {'values': [16]}
    assert registry.metrics('data_transform').runs == 1


# --- Stage 2: transactional consistency -----------------------------------

def test_failure_before_commit_leaves_nothing(granted):
    _, sink, token, _ = granted
    task = square([5])
    with closing(sink._connect()) as db:
        db.execute("CREATE TRIGGER fail_completion BEFORE INSERT ON task_completions "
                   "BEGIN SELECT RAISE(ABORT, 'injected failure'); END")
    worker, completions, _ = run_protected(sink, token, task)
    with pytest.raises(sqlite3.IntegrityError, match='injected'):
        worker.run_once()
    assert completions.get(task.task_id).status == 'failed'
    assert rows(sink, task.task_id) == (0, 0)  # effect rolled back with completion
    with closing(sink._connect()) as db:
        db.execute('DROP TRIGGER fail_completion')
    worker, completions, _ = run_protected(sink, token, square([5], task.task_id))
    assert worker.run_once() == {'values': [25]}
    assert rows(sink, task.task_id) == (1, 1)
    assert sink.durable_completion(task.task_id) == (token, {'values': [25]})


def test_replay_is_idempotent_and_skips_handler(granted):
    _, sink, token, _ = granted
    task = square([6])
    worker, _, _ = run_protected(sink, token, task)
    assert worker.run_once() == {'values': [36]}
    worker, completions, registry = run_protected(sink, token, square([6], task.task_id))
    assert worker.run_once() == {'values': [36]}
    assert registry.metrics('data_transform').runs == 0
    assert completions.get(task.task_id).status == 'completed'
    assert rows(sink, task.task_id) == (1, 1)


def test_concurrent_completions_commit_once(granted):
    _, sink, token, _ = granted
    registries = [FencedCompletionRegistry(sink, token, 'a') for _ in range(8)]
    for r in registries:
        r.create('race')
        r.start('race')
    barrier, results = threading.Barrier(8), [None] * 8

    def complete(i):
        barrier.wait()
        results[i] = registries[i].complete('race', {'writer': i}).result

    threads = [threading.Thread(target=complete, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    durable = sink.durable_completion('race')[1]
    assert all(r == durable for r in results)
    assert rows(sink, 'race') == (1, 1)


def test_stale_completion_rejected_before_commit(granted):
    nodes, sink, token, _ = granted
    stale = FencedCompletionRegistry(sink, token, 'a')
    stale.create('slow')
    stale.start('slow')
    assert elect(nodes['b'], nodes['c'])
    sink.adopt(committed_grant(nodes['b'], nodes['c']))
    with pytest.raises(FenceRejected):
        stale.complete('slow', {'late': True})
    assert stale.get('slow').status == 'failed'
    assert rows(sink, 'slow') == (0, 0)


CRASH_SCRIPT = r'''import importlib.util, json, os, sys
sys.dont_write_bytecode = True
from nexus.compute.quorum_authority import QuorumAuthorityVerifier, QuorumFencedSink, protected_worker
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.task import ComputeTask
from nexus.compute.task_queue import TaskQueue
from nexus.compute.consensus_engine import load_engine_class
E = load_engine_class(sys.argv[1])
root, token, task_id, mode = sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
v = QuorumAuthorityVerifier(E, 'abc', {n: root + '/' + n + '.json' for n in 'abc'})
sink = QuorumFencedSink(root + '/fence.db', v)
connect = sink._connect
class Crashing:
    def __init__(self, db): self.db = db
    def __getattr__(self, attr): return getattr(self.db, attr)
    def commit(self):
        if mode == 'after':
            self.db.commit()
        os._exit(17)  # abrupt process death, no cleanup
if mode in ('before', 'after'):
    sink._connect = lambda: Crashing(connect())
queue, registry = TaskQueue(), build_default_task_registry()
worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder='a')
completions.create(task_id)
queue.enqueue(ComputeTask(name='data_transform', payload={'values': [7], 'operation': 'square'}, task_id=task_id))
result = worker.run_once()
print(json.dumps({'result': result, 'runs': registry.metrics('data_transform').runs}))
'''


def crash_run(paths_root, token, task_id, mode):
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    return subprocess.run([sys.executable, '-c', CRASH_SCRIPT, str(ENGINE_SOURCE), str(paths_root),
                           str(token), task_id, mode], capture_output=True, text=True, env=env, timeout=60)


def test_crash_before_and_after_commit_in_independent_processes(granted, tmp_path):
    _, sink, token, _ = granted
    # Crash inside the transaction, before commit: nothing becomes durable.
    out = crash_run(tmp_path, token, 'crash-before', 'before')
    assert out.returncode == 17, out.stderr
    assert rows(sink, 'crash-before') == (0, 0)
    out = crash_run(tmp_path, token, 'crash-before', 'normal')
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {'result': {'values': [49]}, 'runs': 1}
    assert rows(sink, 'crash-before') == (1, 1)
    # Crash right after commit, before memory/JSON: effect and completion
    # are both durable, and a later process replays without the handler.
    out = crash_run(tmp_path, token, 'crash-after', 'after')
    assert out.returncode == 17, out.stderr
    assert rows(sink, 'crash-after') == (1, 1)
    out = crash_run(tmp_path, token, 'crash-after', 'normal')
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {'result': {'values': [49]}, 'runs': 0}
    assert sink.durable_completion('crash-after') == (token, {'values': [49]})


# --- Audit regressions ----------------------------------------------------

def test_whitespace_task_id_replays_without_handler(granted):
    _, sink, token, _ = granted
    worker, _, _ = run_protected(sink, token, square([3], 't1'))
    assert worker.run_once() == {'values': [9]}
    for variant, values in (('t1 ', [3]), (' t1', [5])):
        worker, completions, registry = run_protected(sink, token, square(values, variant))
        assert worker.run_once() == {'values': [9]}
        assert registry.metrics('data_transform').runs == 0
        assert completions.get('t1').result == {'values': [9]}
    assert rows(sink, 't1') == (1, 1)


def test_run_once_returns_the_durable_result(granted):
    _, sink, token, _ = granted
    registry = build_default_task_registry()
    rival = FencedCompletionRegistry(sink, token, 'a')

    def racer(payload):
        rival.create('raced')
        rival.start('raced')
        rival.complete('raced', {'other': True})  # rival commits first
        return {'mine': True}

    registry.register('racer', racer)
    queue = TaskQueue()
    worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder='a')
    completions.create('raced')
    queue.enqueue(ComputeTask(name='racer', task_id='raced'))
    assert worker.run_once() == {'other': True}
    assert completions.get('raced').result == {'other': True}
    assert sink.durable_completion('raced') == (token, {'other': True})


def test_concurrent_cancel_during_handler_commits_nothing(granted):
    _, sink, token, _ = granted
    registry, entered, release = build_default_task_registry(), threading.Event(), threading.Event()

    def slow(payload):
        entered.set()
        release.wait(10)
        return {'late': True}

    registry.register('slow', slow)
    queue = TaskQueue()
    worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder='a')
    completions.create('cancel-me')
    queue.enqueue(ComputeTask(name='slow', task_id='cancel-me'))
    errors = []
    thread = threading.Thread(target=lambda: errors.append(pytest.raises(ValueError, worker.run_once)))
    thread.start()
    assert entered.wait(10)
    completions.cancel('cancel-me')
    release.set()
    thread.join(10)
    assert errors and completions.get('cancel-me').status == 'cancelled'
    assert rows(sink, 'cancel-me') == (0, 0)


def test_raw_handler_not_exposed(granted):
    _, sink, token, _ = granted
    gate = FencedHandlerRegistry(build_default_task_registry(), FencedCompletionRegistry(sink, token, 'a'))
    with pytest.raises(ProtectedExecutionRejected):
        gate.get('data_transform')
