"""Three independent processes running the corrected consensus over loopback TCP.

Real processes, real sockets on 127.0.0.1, real messages of the original
ConsensusRPC authenticated by PairwiseWire. Nothing is mocked: votes,
acknowledgements and signatures are produced by the member processes. Runs
only with the audited ``cryptography`` package (signed manifest); otherwise
every test is reported as skipped (NOT EXECUTED).
"""
import importlib.util
import json
import socket
import time

import pytest

from nexus.compute.consensus_auth import canonical, config_id
from nexus.compute.consensus_loopback import LOOPBACK, LoopbackError, check_loopback
from nexus.compute.consensus_state_audit import VERIFIED

HAS_CRYPTOGRAPHY = importlib.util.find_spec('cryptography') is not None
pytestmark = pytest.mark.skipif(not HAS_CRYPTOGRAPHY,
                                reason='NOT EXECUTED: audited package "cryptography" not installed')

if HAS_CRYPTOGRAPHY:
    from nexus.compute.loopback_pilot import CLUSTER, MEMBERS, Framed, PilotCluster, PilotError
    from nexus.compute.quorum_certificate import (
        AuthError, Ed25519Scheme, authorize, build_certificate, verify_certificate,
    )

ENTRY = {'type': 'PILOT_ENTRY', 'data': {'pilot': 'localhost-01', 'effect': None}}


class Terms:
    """Every observed term (replies and persisted files) must never decrease per member."""

    def __init__(self):
        self.seen = {}

    def check(self, pc, status=None):
        for m, s in (status or pc.status()).items():
            persisted = pc.state(m)['term']
            for value in (persisted, s['term']):
                assert value >= self.seen.get(m, 0), f'term of {m} regressed'
                self.seen[m] = max(self.seen.get(m, 0), value)


@pytest.fixture
def pilot(tmp_path):
    pc = PilotCluster(tmp_path).provision()
    try:
        for m in MEMBERS:
            pc.start(m)
        pc.distribute()
        pc.run()
        # Start from an established leader: a client commit in the leader's own term.
        # (Right after start, two timers can fire together; Raft then elects again.)
        pc.commit({'type': 'PILOT_WARMUP', 'data': {}})
        yield pc
    finally:
        pc.close()
    for m in MEMBERS:
        stderr = (tmp_path / 'logs' / f'{m}.stderr').read_text(encoding='utf-8')
        assert stderr == '', f'{m} wrote to stderr: {stderr[:500]}'
    assert not any(p.poll() is None for p in pc.procs.values())


def committed(pc, index, nodes=None):
    return pc.wait(lambda st: all(st[m]['commit_index'] >= index for m in (nodes or st)), 30)


def counter(status, prefix):
    return sum(v for k, v in status['counters'].items() if k.startswith(prefix))


def followers(leader):
    return [m for m in MEMBERS if m != leader]


def assert_verified(pc):
    """Never INCONSISTENTE; VERIFICADO once a fresh entry commits in the current term.

    The audit accepts only in-term majority evidence, so right after an
    election without a new entry it reports EVIDENCIA_INSUFICIENTE, which is
    correct; a client commits a fresh entry and the audit is repeated.
    """
    for attempt in range(3):
        before = {r.node_id: r.classification for r in pc.audit()}
        assert 'INCONSISTENTE' not in before.values(), before
        pc.commit({'type': 'PILOT_AUDIT', 'data': {'attempt': attempt}})
        found = {r.node_id: r.classification for r in pc.audit()}
        assert 'INCONSISTENTE' not in found.values(), found
        if set(found.values()) == {VERIFIED}:
            return
    raise AssertionError(f'not verified after fresh commits: {found}')


def test_three_processes_elect_replicate_and_commit_by_majority(pilot):
    status = pilot.status()
    pids = {s['pid'] for s in status.values()}
    ports = {s['address'][1] for s in status.values()}
    assert len(pids) == 3 and len(ports) == 3
    assert all(s['address'][0] == LOOPBACK for s in status.values())
    idm = pilot.identity_manifest()
    for attempt in range(3):
        index, leader, status = pilot.commit({**ENTRY, 'data': {**ENTRY['data'], 'attempt': attempt}})
        entry = status[leader]['log'][index - 1]
        if status[leader]['role'] != 'LEADER' or status[leader]['term'] != entry['term']:
            continue  # leadership moved after the commit: gather evidence on a fresh entry
        try:
            # Each process signs with its own key, only while it holds the entry in its current term.
            signatures = [pilot.call(m, 'sign', index=index) for m in MEMBERS]
        except PilotError:
            continue  # a member already moved to a newer term: it refuses, as it must
        break
    else:
        pytest.fail('no stable term to collect commit evidence in')
    # Majority evidence held by the leader comes only from TCP acknowledgements.
    match = status[leader]['match_index']
    assert sum(match.get(m, 0) >= index for m in followers(leader)) >= 1   # at least one follower ACK
    for m in MEMBERS:
        persisted = pilot.state(m)
        assert persisted['log'][index - 1] == entry and persisted['commit_index'] >= index
        if m != leader:
            assert counter(status[m], 'received:append_request') >= 1
    assert counter(status[leader], 'sent:append_request') >= 2
    assert_verified(pilot)
    # The certificate verifies with public keys only.
    proof = verify_certificate(idm, Ed25519Scheme(), build_certificate(idm, signatures), entry)
    assert proof.witnesses == MEMBERS and proof.index == index
    with pytest.raises(AuthError):
        authorize(proof)  # evidence of a commit, never execution authority


def test_follower_disconnect_reconnect_and_catch_up(pilot):
    terms = Terms()
    leader, _ = pilot.leader()
    off, on = followers(leader)
    pilot.disconnect(off)
    index, leader, _ = pilot.commit(ENTRY, among=(leader, on))   # leader + one follower is a majority
    assert len(pilot.state(off)['log']) < index   # the disconnected follower never received it
    with pytest.raises(PilotError, match='entry absent'):
        pilot.call(off, 'sign', index=index)      # no signature without the entry
    terms.check(pilot)
    entry = pilot.state(leader)['log'][index - 1]
    pilot.reconnect(off)
    status = committed(pilot, index)              # a committed entry is never lost, whoever leads now
    assert all(s['log'][index - 1] == entry for s in status.values())
    assert pilot.state(off)['log'][index - 1] == entry
    terms.check(pilot)
    assert_verified(pilot)


@pytest.mark.parametrize('hard', [False, True], ids=['graceful', 'killed'])
def test_restart_recovers_persisted_state_and_rejects_old_messages(pilot, hard):
    terms = Terms()
    first, leader, _ = pilot.commit(ENTRY)
    leader, _ = pilot.leader()
    target = followers(leader)[0]
    before = pilot.state(target)
    terms.check(pilot)
    old = [bytes.fromhex(raw) for peer, raw in pilot.call(leader, 'captured') if peer == target]
    assert old
    old_pid = pilot.status()[target]['pid']
    pilot.stop(target, hard=hard)
    second, _, _ = pilot.commit({**ENTRY, 'data': {'pilot': 'after-stop'}},
                                among=followers(target))           # majority without the target
    ready = pilot.start(target)
    # One state alone cannot prove a majority: its commit index is limited, not trusted.
    assert ready['recovery']['classification'] == 'EVIDENCIA_INSUFICIENTE'
    assert ready['recovery']['limited'] and ready['recovery']['stored_commit'] >= first
    assert pilot.call(target, 'status')['commit_index'] == 0
    assert ready['pid'] != old_pid
    pilot.distribute()
    pilot.run(target)
    status = committed(pilot, second)
    after = pilot.state(target)
    assert after['term'] >= before['term']
    assert after['log'][:len(before['log'])] == before['log']    # persisted log recovered, then extended
    assert after['log'][second - 1]['command']['data'] == {'pilot': 'after-stop'}
    terms.check(pilot, status)
    # Messages sent before the restart stay rejected: the replay window is durable.
    rejected = counter(pilot.status()[target], 'rejected:AuthError: replayed')
    for raw in old[-2:]:
        assert pilot.send_raw(target, raw) is None
    assert counter(pilot.status()[target], 'rejected:AuthError: replayed') == rejected + len(old[-2:])
    assert_verified(pilot)


def test_quorum_loss_never_commits_and_recovers_consistently(pilot):
    terms = Terms()
    base, _, _ = pilot.commit(ENTRY)
    leader, _ = pilot.leader()
    for m in followers(leader):
        pilot.disconnect(m)
    lost = pilot.call(leader, 'propose', command={'type': 'PILOT_ENTRY', 'data': {'pilot': 'no-quorum'}})
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        status = pilot.status()
        assert all(s['commit_index'] < lost for s in status.values())
        assert all(pilot.state(m)['commit_index'] < lost for m in MEMBERS)
        terms.check(pilot, status)
        time.sleep(0.2)
    for m in followers(leader):
        pilot.reconnect(m)
    # A client retries: the no-quorum entry may be committed later or discarded by a new
    # leader (it was never committed); the committed prefix is never forked.
    after, _, status = pilot.commit({'type': 'PILOT_ENTRY', 'data': {'pilot': 'recovered'}})
    logs = [s['log'][:after] for s in status.values()]
    assert logs[0] == logs[1] == logs[2]
    assert logs[0][base - 1]['command'] == ENTRY
    terms.check(pilot, status)
    assert_verified(pilot)


def test_late_responses_do_not_confirm(pilot):
    leader, _ = pilot.leader()
    slow, off = followers(leader)
    pilot.disconnect(off)
    pilot.call(slow, 'delay', seconds=2.0)          # replies arrive after the leader's 0.8 s timeout
    index = pilot.call(leader, 'propose', command=ENTRY)
    time.sleep(3)
    status = pilot.status()
    assert status[leader]['commit_index'] < index
    assert status[leader]['role'] == 'LEADER' and status[leader]['match_index'].get(slow, 0) < index
    assert len(pilot.state(slow)['log']) >= index   # the follower stored it; its late ACKs never counted
    assert counter(status[leader], 'exchange-failed:append_request: TimeoutError') >= 1
    pilot.call(slow, 'delay', seconds=0)
    committed(pilot, index, (leader, slow))


def test_stale_leader_steps_down_and_its_uncommitted_entry_is_replaced(pilot):
    terms = Terms()
    old, _ = pilot.leader()
    pilot.disconnect(old)
    stale = pilot.call(old, 'propose', command={'type': 'PILOT_ENTRY', 'data': {'pilot': 'stale'}})
    new, status = pilot.leader(timeout=40, among=followers(old))
    assert status[new]['term'] > status[old]['term'] and status[old]['role'] == 'LEADER'   # isolated, unaware
    index, _, _ = pilot.commit(ENTRY, among=followers(old))
    assert pilot.status()[old]['commit_index'] < stale
    stale_term = pilot.state(old)['term']
    pilot.reconnect(old)
    status = committed(pilot, index)
    # The old leader adopted the newer term and log. It may later be elected
    # again, legitimately, but only once its log matches the majority's.
    assert status[old]['term'] > stale_term
    assert status[old]['log'][index - 1]['command'] == ENTRY
    assert all(e['command']['data'].get('pilot') != 'stale' for e in status[old]['log'])
    terms.check(pilot, status)
    assert_verified(pilot)


def test_lagging_follower_catches_up_without_disrupting_the_leader(pilot):
    leader, _ = pilot.leader()
    behind, peer = followers(leader)
    pilot.disconnect(behind)
    for n in range(15):
        pilot.commit({'type': 'PILOT_ENTRY', 'data': {'n': n}}, among=(leader, peer))
    pilot.disconnect(leader)          # the up-to-date follower must now lead and repair the lagging one
    pilot.reconnect(behind)
    new, status = pilot.leader(timeout=40, among=(behind, peer))
    assert new == peer                # the lagging member cannot win: its log is older
    term = status[new]['term']
    goal = pilot.state(peer)['commit_index']   # warm-up entry plus the 15 committed above
    status = pilot.wait(lambda st: st[behind]['commit_index'] >= goal and st[new]['role'] == 'LEADER', 40)
    assert status[behind]['log'][:goal] == status[new]['log'][:goal]
    # Failed log checks still come from the current leader: no election storm while catching up.
    assert status[new]['term'] - term <= 2, (term, status[new]['term'])


def test_rejects_replayed_tampered_unknown_and_malformed_messages(pilot):
    pilot.commit(ENTRY)
    leader, _ = pilot.leader()
    target = followers(leader)[0]
    pilot.wait(lambda st: any(p == target for p, _ in pilot.call(leader, 'captured')), 10)
    raw = next(bytes.fromhex(r) for p, r in reversed(pilot.call(leader, 'captured')) if p == target)
    packet = json.loads(raw)
    tampered = dict(packet, body={**packet['body'], 'term': packet['body']['term'] + 5})
    unknown = dict(packet, sender='NO-X', seq=10 ** 9)
    foreign = dict(packet, config=config_id(CLUSTER, ('NO-A', 'NO-B', 'NO-C', 'NO-X')))
    cases = {
        'rejected:AuthError: replayed': raw,
        'rejected:AuthError: authentication failed': canonical(tampered),
        'rejected:AuthError: unknown sender identity': canonical(unknown),
        'rejected:AuthError: wrong protocol version or membership': canonical(foreign),
        'rejected:AuthError: non-canonical frame': json.dumps(packet, indent=1).encode(),
        'rejected:AuthError: malformed frame': b'\xff not json',
        'rejected:frame: ValueError': Framed(b'\x00\x00\x00\x00'),                 # empty frame
        'rejected:frame: TimeoutError': Framed(b'\x00\x00\x00\x10abc'),           # truncated, then silence
    }
    oversized = Framed((2 ** 31).to_bytes(4, 'big') + b'x' * 64)
    before = pilot.status()[target]
    for raw_case in cases.values():
        assert pilot.send_raw(target, raw_case) is None              # never an answer
    assert pilot.send_raw(target, oversized) is None
    after = pilot.status()[target]
    for prefix in cases:
        assert counter(after, prefix) >= counter(before, prefix) + 1, prefix
    assert counter(after, 'rejected:frame: ValueError') >= counter(before, 'rejected:frame: ValueError') + 2
    # Nothing forged was adopted: the log is unchanged and the tampered term (+5) never taken.
    assert after['log'][:len(before['log'])] == before['log']
    assert after['term'] < packet['body']['term'] + 5
    # The process keeps working after all of it.
    pilot.commit({'type': 'PILOT_ENTRY', 'data': {'pilot': 'still-alive'}})


def test_restart_refuses_inconsistent_state_missing_replay_and_wrong_keys(pilot):
    pilot.commit(ENTRY)
    leader, _ = pilot.leader()
    target = followers(leader)[0]
    pilot.stop(target)
    state = pilot.root / f'{target}.json'
    good = state.read_bytes()
    doc = json.loads(good)
    state.write_text(json.dumps({**doc, 'commit_index': len(doc['log']) + 3}), encoding='utf-8')
    with pytest.raises(PilotError, match='inconsistent state'):
        pilot.start(target)
    state.write_bytes(good)
    replay = pilot.root / f'{target}.replay.db'
    replay.rename(replay.with_suffix('.moved'))
    with pytest.raises(PilotError, match='replay state missing'):
        pilot.start(target)
    replay.with_suffix('.moved').rename(replay)
    keys = pilot.public_keys
    pilot.public_keys = {**keys, target: keys[leader]}
    with pytest.raises(PilotError, match='public keys|identities|local identity'):
        pilot.start(target)
    pilot.public_keys = keys
    moved = state.with_suffix('.moved')
    state.rename(moved)               # state lost, replay window already used: term and vote would regress
    with pytest.raises(PilotError, match='consensus state missing although messages were exchanged'):
        pilot.start(target)
    moved.rename(state)
    seed = pilot._secrets[target]['ed25519_seed']
    pilot._secrets[target]['ed25519_seed'] = pilot._secrets[leader]['ed25519_seed']
    with pytest.raises(PilotError, match='local identity does not match'):
        pilot.start(target)
    pilot._secrets[target]['ed25519_seed'] = seed
    manifest = pilot.root / 'cluster.json'
    signed = manifest.read_bytes()
    manifest.write_text(json.dumps({**json.loads(signed), 'generation': 7}), encoding='utf-8')
    with pytest.raises(PilotError, match='manifest signatures invalid'):
        pilot.start(target)
    manifest.write_bytes(signed)
    pilot.start(target)
    pilot.distribute()
    pilot.run(target)
    committed(pilot, 1)


def test_listener_and_peers_are_loopback_only(tmp_path):
    for bad in [('0.0.0.0', 5000), ('192.168.0.10', 5000), ('localhost', 5000), ('::1', 5000),
                ('127.0.0.1', 0), ('127.0.0.1', 70000), ('127.0.0.2', 5000)]:
        with pytest.raises(LoopbackError):
            check_loopback(bad)
    pc = PilotCluster(tmp_path).provision()
    try:
        ready = pc.start('NO-A')
        assert ready['address'][0] == LOOPBACK
        with pytest.raises(PilotError, match='127.0.0.1'):
            pc.call('NO-A', 'peers', addresses={'NO-B': ['0.0.0.0', 5000]})
        with pytest.raises(PilotError, match='other members'):
            pc.call('NO-A', 'peers', addresses={'NO-X': ['127.0.0.1', 5000]})
        # A second socket cannot share the listening port (exclusive address use).
        with socket.socket() as other:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                other.bind(pc.addresses['NO-A'])
    finally:
        pc.close()


def test_non_loopback_client_is_refused_by_the_listener():
    from nexus.compute.consensus_loopback import _Server

    class T:
        def __init__(self):
            self.events = []

        def record(self, what, detail):
            self.events.append((what, detail))

    server = _Server.__new__(_Server)
    server.transport = T()
    assert server.verify_request(None, ('10.1.2.3', 4000)) is False
    assert server.verify_request(None, ('127.0.0.1', 4000)) is True
    assert server.transport.events == [('rejected', 'non-loopback client')]
