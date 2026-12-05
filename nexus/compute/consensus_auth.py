"""Experimental pairwise-authenticated consensus messages and quorum evidence.

Primitives: HMAC-SHA256 (stdlib ``hmac``) and ``secrets`` only.

* ``PairwiseWire`` is a drop-in ``wire`` for the existing ConsensusRPC. Each
  pair of members shares its own key (sender and recipient are inside the
  MAC, so direction is bound), and a member cannot forge a message attributed
  to another member. Envelopes bind the cluster configuration, and a durable
  per-peer, per-key sequence rejects replays, including after restart. A node
  that loses its replay database must be given new keys: that opens a fresh
  window without re-accepting anything sent under the old keys.
* ``attest`` lets a node vouch, with a key shared only with the verifier, that
  it holds a log entry while still in that entry's term. ``CertificateVerifier``
  accepts an entry only with such attestations from a majority of distinct
  members: Raft in-term replication on a majority, not a bare set of MACs.

Limits: HMAC evidence is designated-verifier only (the verifier holds the keys
and could forge it); it is neither publicly verifiable nor non-repudiable.
Members are assumed honest (no Byzantine tolerance). Certificates prove that
an entry was committed, not that its leader is still current. Nothing here
authorizes execution or opens sockets.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sqlite3

from nexus.compute.consensus_engine import require_commit_safety
from nexus.compute.quorum_authority import CommittedEntry

_MESSAGE = b'nexus-v2700/consensus-message/v1\0'
_ATTEST = b'nexus-v2700/commit-attestation/v1\0'
MIN_KEY = 32


class AuthError(ValueError):
    pass


def canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, RecursionError) as exc:
        raise AuthError('invalid JSON value') from exc


def _is_mac(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def key_fingerprint(key):
    return hashlib.sha256(b'nexus-v2700/key-fingerprint/v1\0' + key).hexdigest()[:32]


def config_id(cluster, members):
    """Digest binding messages and evidence to one fixed membership."""
    members = sorted(set(members))
    if not isinstance(cluster, str) or not cluster or not members or any(not isinstance(m, str) or not m for m in members):
        raise AuthError('invalid configuration')
    return hashlib.sha256(canonical({'cluster': cluster, 'members': members})).hexdigest()


def entry_digest(entry):
    return hashlib.sha256(canonical(entry)).hexdigest()


def _mac(key, domain, value):
    return hmac.new(key, domain + canonical(value), hashlib.sha256).hexdigest()


def _check_key(key):
    if not isinstance(key, bytes) or len(key) < MIN_KEY:
        raise AuthError('key must be at least 32 bytes')
    return key


class Keyring:
    """Keys held by one node: one per peer channel, one shared with the verifier."""

    def __init__(self, node, cluster, members, peer_keys, verifier_key):
        self.members = tuple(sorted(set(members)))
        self.config = config_id(cluster, self.members)
        if node not in self.members or set(peer_keys) != set(self.members) - {node}:
            raise AuthError('keyring does not match membership')
        self.node = node
        self._peer = {p: _check_key(k) for p, k in peer_keys.items()}
        self._verifier = _check_key(verifier_key)

    def __repr__(self):
        return f'Keyring(node={self.node!r}, config={self.config[:12]}...)'  # never print keys


def provision(cluster, members):
    """Generate fresh keys in memory: ({node: Keyring}, {node: verifier key})."""
    members = tuple(sorted(set(members)))
    pair = {}
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            pair[a, b] = pair[b, a] = secrets.token_bytes(MIN_KEY)
    verifier = {m: secrets.token_bytes(MIN_KEY) for m in members}
    rings = {m: Keyring(m, cluster, members, {p: pair[m, p] for p in members if p != m}, verifier[m])
             for m in members}
    return rings, verifier


MAX_SEQ = 2 ** 62


class ReplayGuard:
    """Durable sequence numbers per (peer, key fingerprint), surviving restarts."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute('CREATE TABLE IF NOT EXISTS seq (direction TEXT NOT NULL, peer TEXT NOT NULL, '
                       'key TEXT NOT NULL, last INTEGER NOT NULL, PRIMARY KEY (direction, peer, key))')

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.execute('PRAGMA synchronous=FULL')
        return db

    def _bump(self, direction, peer, key, seq=None):
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT last FROM seq WHERE direction=? AND peer=? AND key=?',
                             (direction, peer, key)).fetchone()
            last = 0 if row is None else row[0]
            if seq is None:
                seq = last + 1
            elif type(seq) is not int or seq <= last:
                raise AuthError('replayed or out-of-order message')
            if seq > MAX_SEQ:
                raise AuthError('sequence exhausted: rotate keys')
            db.execute('INSERT OR REPLACE INTO seq VALUES (?, ?, ?, ?)', (direction, peer, key, seq))
            db.commit()
            return seq

    def next_outbound(self, peer, key):
        return self._bump('out', peer, key)

    def accept_inbound(self, peer, key, seq):
        self._bump('in', peer, key, seq)


class PairwiseWire:
    """Same ``seal``/``open`` interface as the existing ConsensusWire."""

    FIELDS = {'version', 'config', 'sender', 'recipient', 'seq', 'kind', 'body', 'mac'}

    def __init__(self, keyring, guard):
        self.keyring = keyring
        self.node_id = keyring.node
        self.members = frozenset(keyring.members)
        self._guard = guard

    def seal(self, recipient, kind, body):
        if recipient not in self.keyring._peer or not isinstance(kind, str) or not kind or not isinstance(body, dict):
            raise AuthError('invalid message')
        canonical(body)  # reject non-JSON bodies before consuming a sequence number
        key = self.keyring._peer[recipient]
        packet = {'version': 1, 'config': self.keyring.config, 'sender': self.node_id,
                  'recipient': recipient, 'seq': self._guard.next_outbound(recipient, key_fingerprint(key)),
                  'kind': kind, 'body': body}
        packet['mac'] = _mac(key, _MESSAGE, packet)
        return canonical(packet)

    def open(self, raw, *, expected_kind=None):
        if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
            raise AuthError('invalid frame')
        try:
            packet = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise AuthError('malformed frame') from exc
        if not isinstance(packet, dict) or set(packet) != self.FIELDS or not _is_mac(packet['mac']):
            raise AuthError('invalid envelope')
        # One accepted byte encoding per message: no duplicate keys, reordering or spacing variants.
        if raw != canonical(packet):
            raise AuthError('non-canonical frame')
        if packet['version'] != 1 or packet['config'] != self.keyring.config:
            raise AuthError('wrong protocol version or membership configuration')
        if packet['recipient'] != self.node_id:
            raise AuthError('message addressed to another member')
        key = self.keyring._peer.get(packet['sender']) if isinstance(packet['sender'], str) else None
        if key is None:
            raise AuthError('unknown sender identity')
        signed = {k: v for k, v in packet.items() if k != 'mac'}
        if not hmac.compare_digest(_mac(key, _MESSAGE, signed), packet['mac']):
            raise AuthError('authentication failed')
        if expected_kind is not None and packet['kind'] != expected_kind:
            raise AuthError('unexpected message type')
        # Only authenticated messages advance the durable replay window.
        self._guard.accept_inbound(packet['sender'], key_fingerprint(key), packet['seq'])
        return packet


def bind_rpc(rpc, wire):
    """Install ``wire`` on an existing ConsensusRPC and give it the engine's lock.

    The original RPC takes engine lock -> RPC lock when sending requests but
    RPC lock -> engine lock when receiving responses, which can deadlock under
    threads. Sharing the engine's reentrant lock gives one lock order.
    """
    if not hasattr(rpc, 'engine') or not hasattr(rpc.engine, '_lock'):
        raise AuthError('not a consensus RPC')
    rpc.wire = wire
    rpc._lock = rpc.engine._lock
    return rpc


def attest(engine, keyring, index):
    """Node-local statement that ``engine`` holds entry ``index`` in its own term.

    Refuses when the node has moved to a later term (Raft figure 8) or lacks
    the entry, so evidence cannot be produced for uncommitted prior-term data.
    """
    require_commit_safety(engine)
    if engine.node_id != keyring.node or tuple(engine.members) != keyring.members:
        raise AuthError('engine does not match keyring')
    if type(index) is not int or index < 1:
        raise AuthError('invalid index')
    with engine._lock:
        if getattr(engine, '_poisoned', False):
            raise AuthError('uncertain consensus persistence')
        log, term = engine.state['log'], engine.state['term']
        if len(log) < index or log[index - 1]['term'] != term:
            raise AuthError('entry absent or not from the current term')
        statement = {'version': 1, 'config': keyring.config, 'node': keyring.node,
                     'term': term, 'index': index, 'entry': entry_digest(log[index - 1])}
    return {**statement, 'mac': _mac(keyring._verifier, _ATTEST, statement)}


class CertificateVerifier:
    """Verifier-side check of a majority of in-term attestations."""

    def __init__(self, cluster, members, verifier_keys):
        self.members = tuple(sorted(set(members)))
        self.config = config_id(cluster, self.members)
        if set(verifier_keys) != set(self.members):
            raise AuthError('verifier key required for every member')
        self._keys = {m: _check_key(k) for m, k in verifier_keys.items()}
        self.majority = len(self.members) // 2 + 1

    def committed_entry(self, index, entry, attestations):
        """Return CommittedEntry if a majority attests ``entry`` at ``index``.

        ``entry`` is the full log entry ({'term', 'command'}); attestations
        must match its digest, term, index and this configuration exactly.
        """
        if type(index) is not int or index < 1 or not isinstance(entry, dict) or set(entry) != {'term', 'command'}:
            raise AuthError('invalid entry')
        if not isinstance(attestations, (list, tuple)):
            raise AuthError('attestations must be a list')
        digest, witnesses = entry_digest(entry), set()
        for att in attestations:
            if not isinstance(att, dict) or set(att) != {'version', 'config', 'node', 'term', 'index', 'entry', 'mac'}:
                raise AuthError('invalid attestation')
            key = self._keys.get(att['node']) if isinstance(att['node'], str) else None
            if key is None:
                raise AuthError('attestation from unknown member')
            if not _is_mac(att['mac']):
                raise AuthError('invalid attestation MAC')
            statement = {k: v for k, v in att.items() if k != 'mac'}
            if not hmac.compare_digest(_mac(key, _ATTEST, statement), att['mac']):
                raise AuthError('attestation authentication failed')
            if (att['version'], att['config'], att['term'], att['index'], att['entry']) != \
                    (1, self.config, entry['term'], index, digest):
                raise AuthError('attestation for another configuration, term, index or entry')
            witnesses.add(att['node'])  # duplicates of one member count once
        if len(witnesses) < self.majority:
            raise AuthError('no authenticated in-term majority')
        return CommittedEntry(index, entry['term'], entry['command'], tuple(sorted(witnesses)))

    def authorize(self, *_args, **_kwargs):
        raise AuthError('commit evidence is not execution authority: distributed authorization blocked')
