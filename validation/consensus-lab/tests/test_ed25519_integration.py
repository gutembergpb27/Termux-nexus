"""Ed25519 identities across bootstrap, recovery, quorum certificates and fencing.

Runs only with the audited ``cryptography`` package (the lab venv); otherwise
every test is reported as skipped (NOT EXECUTED). In-process consensus only,
no sockets. Private seeds stay in memory and reach child processes via stdin.
"""
import hashlib
import importlib.util
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from nexus.compute.consensus_auth import provision
from nexus.compute.consensus_bootstrap import (
    BootstrapError, _signed_manifest, bootstrap_existing, bootstrap_new,
)
from nexus.compute.consensus_engine import DEFAULT_SOURCE, load_engine_class
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.local_fenced_sink import FenceRejected
from nexus.compute.quorum_authority import (
    AuthorityRejected, QuorumAuthorityVerifier, QuorumFencedSink, grant_command, protected_worker,
    revoke_command,
)
from nexus.compute.quorum_certificate import (
    Ed25519Scheme, HmacScheme, Manifest, build_certificate, sign_commit,
)
from nexus.compute.task import ComputeTask
from nexus.compute.task_queue import TaskQueue

MEMBERS = ('a', 'b', 'c')
pytestmark = [
    pytest.mark.skipif(importlib.util.find_spec('cryptography') is None,
                       reason='NOT EXECUTED: audited package "cryptography" not installed'),
    pytest.mark.skipif(not DEFAULT_SOURCE.is_file(), reason='external consensus engine unavailable'),
]


def make_identities(seeds=None):
    seeds = seeds or {m: secrets.token_bytes(32) for m in MEMBERS}
    scheme = Ed25519Scheme()
    return {m: scheme.identity_from_private_bytes(m, seeds[m]) for m in MEMBERS}, seeds


def id_manifest(identities, cluster='lab'):
    return Manifest(cluster, MEMBERS, 'ed25519', {m: pub for m, (_, pub) in identities.items()})


def elect(c, candidate, *voters):
    c.nodes[candidate].start_election()
    for v in voters:
        if c.nodes[candidate].role != 'CANDIDATE':
            break
        c.link.exchange(candidate, v, 'vote')
    return c.nodes[candidate].role == 'LEADER'


def commit(c, leader, command, *followers):
    index = c.nodes[leader].propose(command)
    for _ in range(2):  # replicate, then heartbeat so followers learn the commit
        for f in followers:
            c.link.exchange(leader, f, 'append')
    return index, c.nodes[leader].state['log'][index - 1]


def certify(c, identities, index, signers):
    idm = id_manifest(identities)
    return build_certificate(idm, [sign_commit(c.nodes[m], idm, identities[m][0], index) for m in signers])


@pytest.fixture
def setup(tmp_path):
    rings, _ = provision('lab', MEMBERS)
    identities, seeds = make_identities()
    return rings, identities, seeds


def healthy(tmp_path, rings, identities):
    c = bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=identities)
    assert elect(c, 'a', 'b')
    index, entry = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    c.close()
    return c, index, entry


def rewrite(path, mutate):
    doc = json.loads(path.read_text())
    mutate(doc)
    path.write_text(json.dumps(doc))


# --- 1. identities and proof of possession in the manifest ---------------------

def test_signed_manifest_possession_and_generation_link(tmp_path, setup):
    rings, identities, seeds = setup
    healthy(tmp_path, rings, identities)
    m1 = json.loads((tmp_path / 'g1' / 'cluster.json').read_text())
    assert m1['version'] == 2 and m1['generation'] == 1 and m1['parent'] is None
    assert set(m1['possession']) == set(m1['signatures']) == set(MEMBERS)
    c2 = bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)
    m2 = json.loads((tmp_path / 'g2' / 'cluster.json').read_text())
    assert m2['generation'] == 2 == c2.generation
    assert m2['parent']['manifest_sha256'] == hashlib.sha256((tmp_path / 'g1' / 'cluster.json').read_bytes()).hexdigest()
    assert m2['parent']['checkpoint_sha256'] == hashlib.sha256((tmp_path / 'g1' / 'checkpoint.json').read_bytes()).hexdigest()
    for p in tmp_path.rglob('*'):                                        # no private seed anywhere on disk
        if p.is_file():
            data = p.read_bytes()
            assert not any(s in data or s.hex().encode() in data for s in seeds.values())


@pytest.mark.parametrize('mutate, match', [
    (lambda d: d.update(generation=7), 'signatures'),
    (lambda d: d['public_keys'].update(b=d['public_keys']['c']), 'signatures|identities'),
    (lambda d: d['possession'].update(b=d['possession']['a']), 'signatures'),
    (lambda d: d['signatures'].pop('c'), 'insufficient'),
    (lambda d: d['signatures'].update(c='00' * 64), 'invalid'),
    (lambda d: d.update(members=['a', 'b', 'c', 'd']), 'members'),
])
def test_tampered_signed_manifest_refused(tmp_path, setup, mutate, match):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    rewrite(tmp_path / 'g1' / 'cluster.json', mutate)
    with pytest.raises(BootstrapError, match=match):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)
    assert not (tmp_path / 'g2').exists()


def test_expected_keys_are_the_trust_anchor(tmp_path, setup):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    attacker, _ = make_identities()
    with pytest.raises(BootstrapError, match='signatures|identities'):       # caller expects other keys
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=attacker)
    # An attacker re-signs a coherent manifest with its own keys: useless against the expected keys.
    g1 = tmp_path / 'g1' / 'cluster.json'
    base = {k: v for k, v in json.loads(g1.read_text()).items()
            if k in ('format', 'cluster', 'members', 'config', 'pair_keys', 'clean_shutdown')}
    forged = _signed_manifest(base, 'lab', attacker, id_manifest(attacker), 1, None)
    g1.write_text(json.dumps(forged))
    with pytest.raises(BootstrapError):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)


def test_no_downgrade_in_either_direction(tmp_path, setup):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    with pytest.raises(BootstrapError, match='version'):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings)          # signed, no ids
    legacy = bootstrap_new(tmp_path / 'legacy', 'lab', MEMBERS, rings)
    assert elect(legacy, 'a', 'b')
    legacy.close()
    with pytest.raises(BootstrapError, match='version'):
        bootstrap_existing(tmp_path / 'legacy', tmp_path / 'l2', 'lab', MEMBERS, rings, identities=identities)


def test_small_order_identity_refused_at_creation(tmp_path, setup):
    rings, identities, _ = setup
    bad = dict(identities)
    bad['b'] = (identities['b'][0], '01' + '00' * 31)
    with pytest.raises(BootstrapError, match='small-order'):
        bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=bad)


# --- 2. checkpoint authentication and generation binding -----------------------

@pytest.mark.parametrize('mutate, match', [
    (lambda d: d.pop('signatures'), 'not signed'),
    (lambda d: [d['signatures'].pop(m) for m in ('b', 'c')], 'insufficient'),   # minority
    (lambda d: d.update(generation=2), 'signatures'),
    (lambda d: d['files'].update({'a.json': '0' * 64}), 'signatures'),
])
def test_tampered_checkpoint_refused(tmp_path, setup, mutate, match):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    rewrite(tmp_path / 'g1' / 'checkpoint.json', mutate)
    with pytest.raises(BootstrapError, match=match):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)


def test_checkpoint_bound_to_its_generation(tmp_path, setup):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    c2 = bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)
    c2.close()
    (tmp_path / 'g2' / 'checkpoint.json').write_bytes((tmp_path / 'g1' / 'checkpoint.json').read_bytes())
    with pytest.raises(BootstrapError, match='another manifest or generation'):
        bootstrap_existing(tmp_path / 'g2', tmp_path / 'g3', 'lab', MEMBERS, rings, identities=identities)


def test_signatures_alone_do_not_prevent_rollback(tmp_path, setup):
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    c2 = bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)
    c2.close()
    # The older generation is still validly signed: accepted unless the caller knows better.
    old = bootstrap_existing(tmp_path / 'g1', tmp_path / 'g1b', 'lab', MEMBERS, rings, identities=identities)
    assert old.generation == 2
    with pytest.raises(BootstrapError, match='rollback'):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g1c', 'lab', MEMBERS, rings, identities=identities,
                           min_generation=2)


# --- 3. certificates in authority and fencing ---------------------------------

@pytest.fixture
def fenced(tmp_path, setup):
    rings, identities, _ = setup
    c = bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=identities)
    sink = QuorumFencedSink(tmp_path / 'fence.db', None, create=True,
                            certificates=(id_manifest(identities), Ed25519Scheme()))
    return c, identities, sink


def run_task(sink, token, holder, task_id, values):
    queue, registry = TaskQueue(), build_default_task_registry()
    worker, completions = protected_worker(queue=queue, registry=registry, sink=sink, token=token, holder=holder)
    completions.create(task_id)
    queue.enqueue(ComputeTask(name='data_transform', payload={'values': values, 'operation': 'square'},
                              task_id=task_id))
    return worker.run_once(), registry


def test_certificate_adoption_drives_fenced_execution(fenced):
    c, identities, sink = fenced
    assert elect(c, 'a', 'b')
    index, entry = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    cert = certify(c, identities, index, ('a', 'b'))
    assert sink.adopt_certificate(cert, entry) == index
    result, _ = run_task(sink, index, 'a', 't1', [3])
    assert result == {'values': [9]} and sink.durable_completion('t1') == (index, {'values': [9]})


def test_invalid_certificates_and_wrong_pins_rejected(fenced, tmp_path):
    c, identities, sink = fenced
    assert elect(c, 'a', 'b')
    index, entry = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    with pytest.raises(AuthorityRejected, match='insufficient'):
        sink.adopt_certificate(certify(c, identities, index, ('a',)), entry)       # minority
    job, job_entry = commit(c, 'a', {'event': 'JOB', 'data': {}}, 'b', 'c')
    with pytest.raises(AuthorityRejected, match='not an execution grant'):
        sink.adopt_certificate(certify(c, identities, job, ('a', 'b')), job_entry)
    other, _ = make_identities()                                                 # other keys, re-opened
    reopened = QuorumFencedSink(tmp_path / 'fence.db', None, certificates=(id_manifest(other), Ed25519Scheme()))
    with pytest.raises(FenceRejected, match='pinned'):
        reopened.adopt_certificate(certify(c, identities, index, ('a', 'b')), entry)
    with pytest.raises(FenceRejected, match='Ed25519'):
        QuorumFencedSink(tmp_path / 'hmac.db', None, create=True,
                         certificates=(HmacScheme({m: secrets.token_bytes(32) for m in MEMBERS}).manifest('lab'),
                                       HmacScheme({m: secrets.token_bytes(32) for m in MEMBERS})))
    with pytest.raises(FenceRejected, match='verifier'):
        sink.adopt(index)                                                        # no state verifier configured


def test_stale_leader_fenced_by_newer_certificate(fenced):
    c, identities, sink = fenced
    assert elect(c, 'a', 'b')
    old, old_entry = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    old_cert = certify(c, identities, old, ('a', 'b', 'c'))
    sink.adopt_certificate(old_cert, old_entry)
    assert elect(c, 'b', 'c')
    new, new_entry = commit(c, 'b', grant_command(c.nodes['b']), 'c', 'a')
    sink.adopt_certificate(certify(c, identities, new, ('b', 'c')), new_entry)
    with pytest.raises(FenceRejected):
        sink.adopt_certificate(old_cert, old_entry)       # still a valid historical proof, not current authority
    with pytest.raises(FenceRejected):
        run_task(sink, old, 'a', 'late', [1])
    assert run_task(sink, new, 'b', 'now', [2])[0] == {'values': [4]}


def test_certified_revocation_before_and_after_adoption(fenced, tmp_path):
    c, identities, sink = fenced
    assert elect(c, 'a', 'b')
    g1, e1 = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    r1, re1 = commit(c, 'a', revoke_command(g1), 'b', 'c')
    sink.revoke_certificate(certify(c, identities, r1, ('a', 'b')), re1)        # before adoption: remembered
    with pytest.raises(AuthorityRejected, match='revoked before adoption'):
        sink.adopt_certificate(certify(c, identities, g1, ('a', 'b')), e1)
    files = QuorumFencedSink(tmp_path / 'fence.db', QuorumAuthorityVerifier(
        load_engine_class(), MEMBERS, {m: c.nodes[m].path for m in MEMBERS}))
    with pytest.raises(AuthorityRejected):
        files.adopt(g1)                                                         # state path honours it too
    g2, e2 = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    sink.adopt_certificate(certify(c, identities, g2, ('a', 'b')), e2)
    r2, re2 = commit(c, 'a', revoke_command(g2), 'b', 'c')
    sink.revoke_certificate(certify(c, identities, r2, ('a', 'b')), re2)        # current token: deactivated
    with pytest.raises(FenceRejected):
        run_task(sink, g2, 'a', 'after-revoke', [1])


# --- 5. three nodes, two processes ----------------------------------------------

SCRIPT = r'''import json, sys
from nexus.compute.consensus_auth import Keyring
from nexus.compute.consensus_bootstrap import bootstrap_existing, bootstrap_new
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.local_fenced_sink import FenceRejected
from nexus.compute.quorum_authority import QuorumFencedSink, grant_command, protected_worker
from nexus.compute.quorum_certificate import Ed25519Scheme, Manifest, build_certificate, sign_commit
from nexus.compute.task import ComputeTask
from nexus.compute.task_queue import TaskQueue
k = json.loads(sys.stdin.read()); M = ('a', 'b', 'c'); phase, base = sys.argv[1], sys.argv[2]
rings = {m: Keyring(m, 'lab', M, {p: bytes.fromhex(h) for p, h in k['peer'][m].items()}, bytes.fromhex(k['ver'][m])) for m in M}
scheme = Ed25519Scheme()
ids = {m: scheme.identity_from_private_bytes(m, bytes.fromhex(k['seed'][m])) for m in M}
idm = Manifest('lab', M, 'ed25519', {m: pub for m, (_, pub) in ids.items()})
def elect(c, cand, *v):
    c.nodes[cand].start_election()
    for x in v:
        if c.nodes[cand].role == 'CANDIDATE': c.link.exchange(cand, x, 'vote')
    return c.nodes[cand].role == 'LEADER'
def commit(c, leader, *f):
    i = c.nodes[leader].propose(grant_command(c.nodes[leader]))
    for _ in range(2):
        for x in f: c.link.exchange(leader, x, 'append')
    return i, c.nodes[leader].state['log'][i - 1]
def certify(c, i, signers):
    return build_certificate(idm, [sign_commit(c.nodes[m], idm, ids[m][0], i) for m in signers])
def run(sink, token, holder, task_id, values):
    q, reg = TaskQueue(), build_default_task_registry()
    w, comp = protected_worker(queue=q, registry=reg, sink=sink, token=token, holder=holder)
    comp.create(task_id)
    q.enqueue(ComputeTask(name='data_transform', payload={'values': values, 'operation': 'square'}, task_id=task_id))
    return w.run_once(), reg.metrics('data_transform').runs
out = {}
if phase == 'create':
    c = bootstrap_new(base + '/g1', 'lab', M, rings, identities=ids)
    assert elect(c, 'a', 'b'); i, e = commit(c, 'a', 'b', 'c')
    cert = certify(c, i, M)
    sink = QuorumFencedSink(base + '/fence.db', None, create=True, certificates=(idm, scheme))
    out['adopted'] = sink.adopt_certificate(cert, e)
    out['result'], out['runs'] = run(sink, i, 'a', 'task-1', [2, 3])
    open(base + '/evidence.json', 'w').write(json.dumps({'cert': cert, 'entry': e}))  # public data only
    c.close(); out['commits'] = [c.nodes[m].state['commit_index'] for m in M]
else:
    ev = json.load(open(base + '/evidence.json'))
    c = bootstrap_existing(base + '/g1', base + '/g2', 'lab', M, rings, identities=ids, min_generation=1)
    out['generation'] = c.generation
    out['roles'] = [c.nodes[m].role for m in M]
    out['recovered_entry_matches'] = c.nodes['c'].committed()[ev['cert']['index'] - 1] == ev['entry']
    sink = QuorumFencedSink(base + '/fence.db', None, certificates=(idm, scheme))
    try:
        sink.adopt_certificate(ev['cert'], ev['entry']); out['readopted'] = True
    except FenceRejected:
        out['readopted'] = False
    old = ev['cert']['index']
    out['replay'] = run(sink, old, 'a', 'task-1', [2, 3])
    assert elect(c, 'b', 'c'); j, e2 = commit(c, 'b', 'c', 'a')
    out['new_token'] = sink.adopt_certificate(certify(c, j, ('b', 'c')), e2)
    try:
        run(sink, old, 'a', 'task-2', [5]); out['old_token_executes'] = True
    except FenceRejected:
        out['old_token_executes'] = False
    out['new_result'] = run(sink, j, 'b', 'task-3', [4])[0]
    c.close()
print(json.dumps(out))
'''


def test_three_nodes_two_processes_end_to_end(tmp_path, setup):
    rings, identities, seeds = setup
    secret = json.dumps({'peer': {m: {p: key.hex() for p, key in rings[m]._peer.items()} for m in MEMBERS},
                         'ver': {m: rings[m]._verifier.hex() for m in MEMBERS},
                         'seed': {m: s.hex() for m, s in seeds.items()}})

    def run(phase):
        out = subprocess.run([sys.executable, '-c', SCRIPT, phase, str(tmp_path)], input=secret,
                             capture_output=True, text=True, timeout=120,
                             env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

    first = run('create')
    assert first == {'adopted': 1, 'result': {'values': [4, 9]}, 'runs': 1, 'commits': [1, 1, 1]}
    g1 = {p.name: p.read_bytes() for p in (tmp_path / 'g1').iterdir()}
    second = run('recover')
    assert second['generation'] == 2 and second['roles'] == ['FOLLOWER'] * 3
    assert second['recovered_entry_matches'] and second['readopted'] is False
    assert second['replay'] == [{'values': [4, 9]}, 0]          # durable result, handler not re-run
    assert second['new_token'] == 2 and second['old_token_executes'] is False
    assert second['new_result'] == {'values': [16]}
    assert {p.name: p.read_bytes() for p in (tmp_path / 'g1').iterdir()} == g1   # first generation preserved
    material = [bytes.fromhex(h) for h in json.loads(secret)['seed'].values()]
    material += [bytes.fromhex(h) for peers in json.loads(secret)['peer'].values() for h in peers.values()]
    for p in tmp_path.rglob('*'):
        if p.is_file():
            data = p.read_bytes()
            assert not any(s in data or s.hex().encode() in data for s in material)


def test_possession_checked_even_when_all_members_sign(tmp_path, setup):
    """All real members sign a manifest whose possession proof for b is wrong."""
    from nexus.compute.consensus_bootstrap import _sign_document
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    g1 = tmp_path / 'g1' / 'cluster.json'
    body = {k: v for k, v in json.loads(g1.read_text()).items() if k != 'signatures'}
    body['possession'] = {**body['possession'], 'b': body['possession']['a']}
    g1.write_text(json.dumps(_sign_document('manifest', body, identities)))
    with pytest.raises(BootstrapError, match='possession'):
        bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities)


def test_checkpoint_bound_to_its_manifest_same_generation(tmp_path, setup):
    """Two sibling generation-2 clusters: only the manifest hash tells their checkpoints apart."""
    rings, identities, _ = setup
    healthy(tmp_path, rings, identities)
    bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities).close()
    rotated, _ = provision('lab', MEMBERS)
    sibling = bootstrap_existing(tmp_path / 'g1', tmp_path / 'g2r', 'lab', MEMBERS, rotated,
                                 identities=identities, keys_rotated=True)
    assert sibling.generation == 2
    sibling.close()
    (tmp_path / 'g2r' / 'checkpoint.json').write_bytes((tmp_path / 'g2' / 'checkpoint.json').read_bytes())
    with pytest.raises(BootstrapError, match='another manifest or generation'):
        bootstrap_existing(tmp_path / 'g2r', tmp_path / 'g3', 'lab', MEMBERS, rotated, identities=identities)


# --- review regressions -------------------------------------------------------

def test_stripped_checkpoint_rollback_refused(tmp_path, setup):
    """Restore pre-commit states and delete the signed checkpoint: must not pass silently."""
    rings, identities, _ = setup
    c = bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=identities)
    assert elect(c, 'a', 'b')
    g1 = tmp_path / 'g1'
    snapshot = {p.name: p.read_bytes() for p in g1.iterdir() if p.name != 'cluster.json'}
    commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    c.close()
    with pytest.raises(BootstrapError, match='generation already closed'):
        c.close()                                                       # one checkpoint per generation
    for name, data in snapshot.items():
        (g1 / name).write_bytes(data)
    (g1 / 'checkpoint.json').unlink()
    with pytest.raises(BootstrapError, match='signed checkpoint missing'):
        bootstrap_existing(g1, tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities, min_generation=1)
    # An operator may accept an unclean shutdown explicitly; it is recorded, never silent.
    c2 = bootstrap_existing(g1, tmp_path / 'g2', 'lab', MEMBERS, rings, identities=identities,
                            accept_unclean_shutdown=True)
    m2 = json.loads((tmp_path / 'g2' / 'cluster.json').read_text())
    assert m2['unclean_accepted'] is True and m2['parent']['checkpoint_sha256'] is None and c2.generation == 2


def test_state_path_revocation_reaches_certificate_path(tmp_path, setup):
    rings, identities, _ = setup
    c = bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=identities)
    verifier = QuorumAuthorityVerifier(load_engine_class(), MEMBERS, {m: c.nodes[m].path for m in MEMBERS})
    sink = QuorumFencedSink(tmp_path / 'fence.db', verifier, create=True,
                            certificates=(id_manifest(identities), Ed25519Scheme()))
    assert elect(c, 'a', 'b')
    g, e = commit(c, 'a', grant_command(c.nodes['a']), 'b', 'c')
    r, _ = commit(c, 'a', revoke_command(g), 'b', 'c')
    sink.revoke_committed(r)                                            # state path, before adoption
    with pytest.raises(AuthorityRejected, match='revoked before adoption'):
        sink.adopt_certificate(certify(c, identities, g, ('a', 'b')), e)


def test_mismatched_signer_keys_refused_before_writing(tmp_path, setup):
    rings, identities, _ = setup
    other, _ = make_identities()
    mixed = {**identities, 'b': (other['b'][0], identities['b'][1])}    # signer key != declared key
    with pytest.raises(BootstrapError, match='signatures'):
        bootstrap_new(tmp_path / 'g1', 'lab', MEMBERS, rings, identities=mixed)
    assert not (tmp_path / 'g1' / 'cluster.json').exists()
