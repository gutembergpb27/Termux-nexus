"""Consensus grant -> fenced sink -> real worker, using the external engine read-only.

Messages between engines are relayed in-process by the test only after the
real engine responses; no sockets are used.
"""
import importlib.util
from types import SimpleNamespace
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from nexus.compute.completion_store import TaskCompletionStore
from nexus.compute.consensus_engine import load_original_module
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.local_fenced_sink import FenceRejected, LocalFencedSink
from nexus.compute.quorum_authority import (
    AuthorityRejected, FencedCompletionRegistry, QuorumAuthorityVerifier,
    QuorumFencedSink, grant_command, protected_worker, revoke_command,
)
from nexus.compute.task import ComputeTask
from nexus.compute.task_queue import TaskQueue
from nexus.compute.task_worker import TaskWorker

ENGINE_SOURCE = Path(r'C:\Nexus-v31-auditoria\nexus_consensus_engine.py')
MEMBERS = ('a', 'b', 'c')


@pytest.fixture(scope='module')
def engine_mod():
    if not ENGINE_SOURCE.is_file():
        pytest.skip('external consensus engine unavailable')
    mod = load_original_module(ENGINE_SOURCE)
    # Lab paths use the corrected engine; the original is only for defect reproduction.
    return SimpleNamespace(ConsensusEngine=mod.SafeConsensusEngine, ConsensusError=mod.ConsensusError)


@pytest.fixture
def cluster(tmp_path, engine_mod):
    paths = {m: tmp_path / f'{m}.json' for m in MEMBERS}
    nodes = {m: engine_mod.ConsensusEngine(paths[m], m, MEMBERS) for m in MEMBERS}
    verifier = QuorumAuthorityVerifier(engine_mod.ConsensusEngine, MEMBERS, paths)
    sink = QuorumFencedSink(tmp_path / 'fence.db', verifier, create=True)
    return nodes, verifier, sink, paths


def elect(candidate, *voters):
    req = candidate.start_election()
    for voter in voters:
        granted = voter.request_vote(**req)
        candidate.record_vote(voter=voter.node_id, term=req['term'], granted=granted)
    return candidate.role == 'LEADER'


def replicate(leader, follower):
    ok = follower.append_entries(term=leader.state['term'], leader=leader.node_id, prev_index=0,
                                 prev_term=0, entries=leader.state['log'],
                                 leader_commit=leader.state['commit_index'])
    if ok:
        # Raft: the follower matches prev_index + len(entries), not its whole log.
        leader.acknowledge(follower=follower.node_id, term=follower.state['term'],
                           index=len(leader.state['log']))
    return ok


def committed_grant(leader, *followers):
    index = leader.propose(grant_command(leader))
    for follower in followers:
        replicate(leader, follower)
    return index


def fenced_worker(sink, token, values, holder):
    queue = TaskQueue()
    registry = build_default_task_registry()
    worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder=holder)
    task = ComputeTask(name='data_transform', payload={'values': values, 'operation': 'square'})
    completions.create(task.task_id)
    queue.enqueue(task)
    return worker, completions, registry, task


def test_election_quorum_commit_and_authorization(cluster):
    nodes, verifier, sink, _ = cluster
    a, b, c = nodes['a'], nodes['b'], nodes['c']
    assert elect(a, b)
    index = a.propose(grant_command(a))
    # Leader role alone is not authority: entry is only on the leader's log.
    assert a.role == 'LEADER' and a.state['commit_index'] == 0
    with pytest.raises(AuthorityRejected):
        sink.adopt(index)
    with pytest.raises(FenceRejected):
        sink.issue()
    assert replicate(a, b) and a.state['commit_index'] == index
    assert verifier.verify_grant(index).witnesses == ('a', 'b')
    assert sink.adopt(index) == index
    sink.assert_current(index, 'a')
    with pytest.raises(FenceRejected):
        sink.adopt(index)


def test_non_grant_or_foreign_grant_is_not_authority(cluster):
    nodes, verifier, sink, _ = cluster
    a, b = nodes['a'], nodes['b']
    assert elect(a, b)
    job = a.propose({'event': 'JOB_SUBMIT', 'data': {}})
    foreign = a.propose({'event': 'EXECUTION_GRANT', 'data': {'leader': 'c', 'term': 1}})
    assert replicate(a, b) and a.state['commit_index'] == foreign
    with pytest.raises(AuthorityRejected, match='not an execution grant'):
        sink.adopt(job)
    with pytest.raises(AuthorityRejected, match='leader has not committed'):
        sink.adopt(foreign)
    with pytest.raises(AuthorityRejected):
        sink.adopt(99)


def test_authorized_worker_executes_and_persists(cluster, tmp_path):
    nodes, _, sink, _ = cluster
    token = committed_grant(nodes['a'], nodes['b']) if elect(nodes['a'], nodes['b']) else None
    sink.adopt(token)
    worker, completions, registry, task = fenced_worker(sink, token, [2, 3, 5], 'a')
    assert worker.run_once() == {'values': [4, 9, 25]}
    assert completions.get(task.task_id).status == 'completed'
    assert sink.read_effect(task.task_id) == (token, {'values': [4, 9, 25]})
    store = TaskCompletionStore(tmp_path / 'completions.json')
    store.save(completions)
    assert store.load().get(task.task_id).result == {'values': [4, 9, 25]}


def test_stale_leader_is_fenced(cluster):
    nodes, verifier, sink, _ = cluster
    a, b, c = nodes['a'], nodes['b'], nodes['c']
    assert elect(a, b)
    old = committed_grant(a, b)
    sink.adopt(old)
    # b becomes leader of term 2 with c; a is never informed.
    assert elect(b, c)
    new = committed_grant(b, c)
    assert new > old and verifier.verify_grant(new).witnesses == ('b', 'c')
    sink.adopt(new)
    assert a.role == 'LEADER' and a.state['term'] == 1
    worker, completions, registry, task = fenced_worker(sink, old, [7], 'a')
    with pytest.raises(FenceRejected):
        worker.run_once()
    assert registry.metrics('data_transform').runs == 0
    assert completions.get(task.task_id).status == 'failed'
    assert sink.read_effect(task.task_id) is None
    with pytest.raises(FenceRejected):
        sink.write_effect(old, 'late', {}, holder='a')
    # The stale leader cannot obtain new authority: the majority moved on.
    stale = a.propose(grant_command(a))
    assert not replicate(a, b) and not replicate(a, c)
    # That slot resolves only to b's committed grant, never to a's entry.
    assert stale == new and a.state['log'][stale - 1]['term'] == 1
    assert verifier.verify_grant(stale).command['data'] == {'leader': 'b', 'term': 2}
    with pytest.raises(FenceRejected):
        sink.adopt(stale)
    stale_next = a.propose(grant_command(a))
    with pytest.raises(AuthorityRejected):
        sink.adopt(stale_next)
    with pytest.raises(AuthorityRejected):
        sink.adopt(old)
    sink.write_effect(new, 'current', {'ok': True}, holder='b')


def test_prior_term_entry_on_majority_is_not_authority(cluster):
    nodes, verifier, sink, _ = cluster
    a, b = nodes['a'], nodes['b']
    assert elect(a, b)
    old = a.propose(grant_command(a))
    # a wins term 2 and copies its term-1 entry to b: a majority holds it, but
    # only in a later term, so Raft does not consider it committed.
    assert elect(a, b) and a.state['term'] == 2
    assert replicate(a, b) and b.state['log'] == a.state['log']
    with pytest.raises(AuthorityRejected, match='no in-term majority'):
        verifier.committed_entry(old)
    with pytest.raises(AuthorityRejected):
        sink.adopt(old)


def test_committed_revocation(cluster):
    nodes, _, sink, _ = cluster
    a, b = nodes['a'], nodes['b']
    assert elect(a, b)
    token = committed_grant(a, b)
    sink.adopt(token)
    revoke = a.propose(revoke_command(token))
    with pytest.raises(AuthorityRejected):
        sink.revoke_committed(revoke)
    sink.write_effect(token, 'before', {}, holder='a')
    assert replicate(a, b)
    sink.revoke_committed(revoke)
    with pytest.raises(FenceRejected):
        sink.write_effect(token, 'after', {}, holder='a')
    with pytest.raises(AuthorityRejected, match='not a revocation'):
        sink.revoke_committed(token)


def test_silent_quorum_loss_yields_no_new_authority(cluster, engine_mod):
    nodes, _, sink, _ = cluster
    a, b, c = nodes['a'], nodes['b'], nodes['c']
    assert elect(a, b)
    token = committed_grant(a, b)
    sink.adopt(token)
    # b and c become silent: no relayed messages.
    second = a.propose(grant_command(a))
    with pytest.raises(AuthorityRejected):
        sink.adopt(second)
    assert not elect(c)
    with pytest.raises(engine_mod.ConsensusError):
        c.propose(grant_command(c))
    # Known limit: silence alone does not revoke the adopted token.
    sink.write_effect(token, 'still-current', {}, holder='a')


def test_plain_local_sink_is_not_quorum_sink(tmp_path, engine_mod):
    path = tmp_path / 'plain.db'
    LocalFencedSink(path, create=True)
    paths = {m: tmp_path / f'{m}.json' for m in MEMBERS}
    verifier = QuorumAuthorityVerifier(engine_mod.ConsensusEngine, MEMBERS, paths)
    with pytest.raises(FenceRejected):
        QuorumFencedSink(path, verifier)


def test_recovery_in_second_process(cluster, tmp_path):
    nodes, _, sink, paths = cluster
    assert elect(nodes['a'], nodes['b'])
    token = committed_grant(nodes['a'], nodes['b'])
    sink.adopt(token)
    worker, completions, _, task = fenced_worker(sink, token, [3], 'a')
    worker.run_once()
    TaskCompletionStore(tmp_path / 'completions.json').save(completions)
    script = r'''import importlib.util, sys
sys.dont_write_bytecode = True
from nexus.compute.quorum_authority import QuorumAuthorityVerifier, QuorumFencedSink
from nexus.compute.local_fenced_sink import FenceRejected
from nexus.compute.completion_store import TaskCompletionStore
from nexus.compute.consensus_engine import load_engine_class
E = load_engine_class(sys.argv[1])
root, token, task_id = sys.argv[2], int(sys.argv[3]), sys.argv[4]
v = QuorumAuthorityVerifier(E, 'abc', {n: root + '/' + n + '.json' for n in 'abc'})
s = QuorumFencedSink(root + '/fence.db', v)
assert v.verify_grant(token).witnesses == ('a', 'b')
s.assert_current(token, 'a')
try:
    s.adopt(token)
except FenceRejected:
    pass
else:
    raise SystemExit('re-adopted')
assert s.read_effect(task_id) == (token, {'values': [9]})
assert TaskCompletionStore(root + '/completions.json').load().get(task_id).result == {'values': [9]}
print('recovered')
'''
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    out = subprocess.run([sys.executable, '-c', script, str(ENGINE_SOURCE), str(tmp_path), str(token), task.task_id],
                         capture_output=True, text=True, env=env, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == 'recovered'


def test_token_is_bound_to_grant_holder(cluster):
    nodes, _, sink, _ = cluster
    a, b, c = nodes['a'], nodes['b'], nodes['c']
    assert elect(a, b)
    sink.adopt(committed_grant(a, b))
    assert elect(b, c)
    new = committed_grant(b, c)
    sink.adopt(new)
    # The stale leader reading b's current token cannot use it as itself.
    with pytest.raises(FenceRejected, match='holder'):
        sink.write_effect(new, 'borrowed', {}, holder='a')
    worker, completions, registry, task = fenced_worker(sink, new, [1], 'a')
    with pytest.raises(FenceRejected):
        worker.run_once()
    assert registry.metrics('data_transform').runs == 0
    assert sink.read_effect(task.task_id) is None


def test_base_issue_cannot_mint_on_quorum_sink(cluster):
    nodes, _, sink, _ = cluster
    with pytest.raises(sqlite3.IntegrityError, match='without adopted grant'):
        LocalFencedSink(sink.path).issue()
    assert elect(nodes['a'], nodes['b'])
    token = committed_grant(nodes['a'], nodes['b'])
    assert sink.adopt(token) == token


def test_revocation_committed_before_adoption(cluster):
    nodes, _, sink, _ = cluster
    a, b = nodes['a'], nodes['b']
    assert elect(a, b)
    token = a.propose(grant_command(a))
    revoke = a.propose(revoke_command(token))
    assert replicate(a, b) and a.state['commit_index'] == revoke
    sink.revoke_committed(revoke)  # grant not adopted yet: moot here
    with pytest.raises(AuthorityRejected, match='revoked'):
        sink.adopt(token)


def test_effect_and_completion_stay_consistent(cluster):
    nodes, _, sink, _ = cluster
    assert elect(nodes['a'], nodes['b'])
    token = committed_grant(nodes['a'], nodes['b'])
    sink.adopt(token)
    worker, completions, _, task = fenced_worker(sink, token, [2], 'a')
    sink.write_effect(token, task.task_id, {'earlier': True}, holder='a')
    with pytest.raises(sqlite3.IntegrityError):
        worker.run_once()
    assert completions.get(task.task_id).status == 'failed'
    assert sink.read_effect(task.task_id) == (token, {'earlier': True})
    completions.create('cancelled-task')
    completions.start('cancelled-task')
    completions.cancel('cancelled-task')
    with pytest.raises(ValueError):
        completions.complete('cancelled-task', {'late': True})
    assert sink.read_effect('cancelled-task') is None
