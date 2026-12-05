"""Experimental consensus member hosted in its own process, over loopback TCP.

One process runs exactly one member. Nothing new is invented for consensus:

* engine: ``load_engine_class()`` checked by ``require_commit_safety()``;
* RPC: the original ``ConsensusRPC`` bound with ``bind_rpc()`` to a
  ``PairwiseWire`` and a durable ``ReplayGuard`` (pairwise HMAC, config digest,
  per-peer sequence surviving restarts);
* timers: the original ``ConsensusCoordinator`` (manual ticks, failures never
  imply an ACK);
* framing: the original ``nexus_consensus_tcp`` length prefix and 1 MiB limit.

Transport rules: the listener binds 127.0.0.1 only, with an OS-chosen port and
exclusive address use (no ``SO_REUSEADDR``); clients connect from 127.0.0.1;
peers are an explicit directory of loopback addresses; one request per
connection; bounded frame size, connection count and per-connection deadline.
Invalid frames get no reply and never stop the process.

Startup (``open_member``) verifies the cluster manifest (with Ed25519, the
signed manifest against the caller's public keys), checks this member's pair
keys against the manifest and audits its own persisted state: INCONSISTENTE is
refused, an unproven commit index is limited (volatile in Raft). The node then
starts as FOLLOWER.

Not provided: execution, effects, authority or certificates adoption. Commit
signatures (``sign_commit``) are historical evidence only. Run as
``python -m nexus.compute.consensus_loopback``: a JSON configuration line,
which carries this member's keys only, is read from stdin (never from a file),
then one JSON command per line; one JSON reply per line on stdout.
"""
from __future__ import annotations

from collections import Counter, deque
from contextlib import closing
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import socketserver
import sqlite3
import struct
import sys
import threading
import time

from nexus.compute.consensus_auth import (
    Keyring, PairwiseWire, ReplayGuard, bind_rpc, config_id, key_fingerprint,
)
from nexus.compute.consensus_bootstrap import (
    FORMAT, MANIFEST, BootstrapError, _no_bytecode, _sha256, _verify_signed_manifest, load_rpc_modules,
)
from nexus.compute.consensus_engine import DEFAULT_SOURCE, load_engine_class, require_commit_safety
from nexus.compute.consensus_state_audit import INCONSISTENT, VERIFIED, audit_cluster

LOOPBACK = '127.0.0.1'
MAX_CONNECTIONS = 16


class LoopbackError(RuntimeError):
    pass


def load_transport_modules(engine_source=DEFAULT_SOURCE):
    """Original ConsensusCoordinator and TCP framing module, imported read only."""
    load_rpc_modules(engine_source)  # the framing module imports the same RPC module
    directory = str(Path(engine_source).resolve().parent)
    with _no_bytecode():
        sys.path.insert(0, directory)
        try:
            coordinator = importlib.import_module('nexus_consensus_coordinator')
            tcp = importlib.import_module('nexus_consensus_tcp')
        finally:
            sys.path.remove(directory)
    return coordinator.ConsensusCoordinator, tcp


def check_loopback(address):
    if (not isinstance(address, (tuple, list)) or len(address) != 2 or address[0] != LOOPBACK
            or type(address[1]) is not int or not 0 < address[1] < 65536):
        raise LoopbackError('only explicit 127.0.0.1 endpoints are allowed')
    return (LOOPBACK, address[1])


def read_frame(sock, deadline, max_frame):
    """Original framing (4-byte big-endian length), with one deadline for the whole frame."""
    def exact(length):
        chunks = []
        while length:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('frame deadline exceeded')
            sock.settimeout(remaining)
            data = sock.recv(min(length, 65536))
            if not data:
                raise ConnectionError('truncated frame')
            chunks.append(data)
            length -= len(data)
        return b''.join(chunks)
    (length,) = struct.unpack('!I', exact(4))
    if not 0 < length <= max_frame:
        raise ValueError('invalid frame length')
    return exact(length)


def _kind(raw):
    """Kind of a frame this process sealed or already authenticated (never of an unchecked one)."""
    try:
        packet = json.loads(raw)
        return packet['kind'], packet['sender'], packet['recipient'], packet['seq'], packet['body']
    except (ValueError, KeyError, TypeError):
        return None, None, None, None, {}


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows SO_REUSEADDR would let another socket share the port

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def verify_request(self, request, client_address):
        if client_address[0] != LOOPBACK:
            self.transport.record('rejected', 'non-loopback client')
            return False
        return True

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.transport.record('rejected', 'too many connections')
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.transport.serve(self.request)


class LoopbackTransport:
    """Listener plus client for one member's ConsensusRPC."""

    def __init__(self, rpc, tcp, *, timeout=0.8, on_contact=None, log=None):
        if type(timeout) not in (int, float) or not 0 < timeout <= 30:
            raise LoopbackError('invalid timeout')
        self.rpc, self.tcp, self.timeout = rpc, tcp, timeout
        self.node = rpc.engine.node_id
        self.on_contact = on_contact
        self.reply_delay = 0.0
        self.disconnected = False
        self.counters = Counter()
        self.captured = deque(maxlen=16)  # outbound sealed requests (no key material), for replay tests
        self._peers = {}
        self._server = self._thread = None
        self._lock = threading.Lock()
        self._log = log

    # --- bookkeeping -----------------------------------------------------------
    def record(self, what, detail, **fields):
        with self._lock:
            self.counters[f'{what}:{detail}'] += 1
        if self._log is not None:
            self._log({'event': what, 'detail': detail, **fields})

    # --- listener ----------------------------------------------------------------
    def start(self):
        if self._server is not None:
            raise LoopbackError('already listening')
        server = _Server((LOOPBACK, 0), _Handler, bind_and_activate=True)
        if server.server_address[0] != LOOPBACK:
            server.server_close()
            raise LoopbackError('listener not bound to loopback')
        server.transport, server.slots = self, threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self._thread.start()
        self.disconnected = False
        return self.address

    @property
    def address(self):
        return None if self._server is None else tuple(self._server.server_address)

    def stop(self):
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
            self._thread.join(timeout=5)

    def disconnect(self):
        """Close the listener and refuse outbound traffic: a real loss of connectivity."""
        self.disconnected = True
        self.stop()

    def configure_peers(self, addresses):
        expected = set(self.rpc.engine.members) - {self.node}
        if not isinstance(addresses, dict) or not set(addresses) <= expected:
            raise LoopbackError('peer directory must name only other members')
        verified = {peer: check_loopback(addr) for peer, addr in addresses.items()}
        with self._lock:
            self._peers = verified  # an absent peer is unreachable, never acknowledged

    def serve(self, conn):
        deadline = time.monotonic() + self.timeout
        try:
            raw = read_frame(conn, deadline, self.tcp.MAX_FRAME)
        except (OSError, ValueError) as exc:
            self.record('rejected', f'frame: {type(exc).__name__}')
            return
        reply = self.process(raw)
        if reply is not None:
            self.respond(conn, reply)

    def process(self, raw):
        """Hand an inbound consensus frame to the RPC; its reply, or None (never an unauthenticated reply)."""
        if self.disconnected:
            return None
        try:
            reply = self.rpc.receive_request(raw)
        except Exception as exc:  # fail closed: no reply to anything not authenticated and accepted
            self.record('rejected', f'{type(exc).__name__}: {exc}')
            return None
        kind, sender, _, seq, request = _kind(raw)  # authenticated by receive_request
        rkind, _, _, _, body = _kind(reply)
        self.record('received', kind, sender=sender, seq=seq, term=self.rpc.engine.state['term'])
        # Raft resets the election timer on any AppendEntries from the current
        # term's leader (also when its log check fails, so a lagging follower
        # can catch up) and on a granted vote.
        if (rkind == 'append_response' and body.get('term') == request.get('term'))                 or (rkind == 'vote_response' and body.get('granted')):
            if self.on_contact is not None:
                self.on_contact()
        if self.reply_delay:
            time.sleep(self.reply_delay)
        return reply

    def respond(self, conn, reply):
        try:
            conn.settimeout(self.timeout)
            self.tcp.send_frame(conn, reply)
            self.record('replied', _kind(reply)[0])
        except (OSError, ValueError) as exc:
            self.record('reply-failed', type(exc).__name__)

    # --- client --------------------------------------------------------------------
    def exchange(self, peer, raw):
        """Coordinator callback. Any failure returns None or raises: never an ACK."""
        kind, _, _, seq, _ = _kind(raw)
        with self._lock:
            addr = self._peers.get(peer)
        if self.disconnected or addr is None:
            self.record('not-sent', 'disconnected' if self.disconnected else 'unknown peer address', peer=peer)
            return None
        self.captured.append((peer, raw))
        try:
            with socket.create_connection(addr, timeout=self.timeout, source_address=(LOOPBACK, 0)) as conn:
                self.tcp.send_frame(conn, raw)
                self.record('sent', kind, peer=peer, seq=seq)
                return read_frame(conn, time.monotonic() + self.timeout, self.tcp.MAX_FRAME)
        except (OSError, ValueError) as exc:
            self.record('exchange-failed', f'{kind}: {type(exc).__name__}', peer=peer)
            raise


def open_member(root, cluster, members, ring, *, public_keys=None, identity=None, engine_source=DEFAULT_SOURCE):
    """Verify the manifest and this member's own state, then build engine and bound RPC.

    ``public_keys`` (the caller's expected Ed25519 keys) is required exactly
    when the manifest is signed. Returns (engine, rpc, identity manifest or None, info).
    """
    from nexus.compute.quorum_certificate import AuthError, Ed25519Scheme, Manifest as IdentityManifest

    root, members = Path(root), tuple(sorted(set(members)))
    if not isinstance(ring, Keyring) or ring.members != members or ring.config != config_id(cluster, members):
        raise BootstrapError('keyring does not match cluster and membership')
    node = ring.node
    Engine = require_commit_safety(load_engine_class(engine_source))
    try:
        manifest_bytes = (root / MANIFEST).read_bytes()
        manifest = json.loads(manifest_bytes.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise BootstrapError('no valid cluster manifest') from exc
    expected = {'format': FORMAT, 'cluster': cluster, 'members': list(members), 'config': ring.config}
    if not isinstance(manifest, dict) or {k: manifest.get(k) for k in expected} != expected:
        raise BootstrapError('manifest does not match cluster or members')
    if not {key_fingerprint(k) for k in ring._peer.values()} <= set(manifest.get('pair_keys') or ()):
        raise BootstrapError('pair keys differ from the manifest')
    signed = manifest.get('version') == 2
    if manifest.get('version') not in (1, 2) or signed != (public_keys is not None):
        raise BootstrapError('manifest version does not match: signed clusters need public keys')
    idm, generation = None, 1
    if signed:
        try:
            scheme, idm = Ed25519Scheme(), IdentityManifest(cluster, members, 'ed25519', public_keys)
        except AuthError as exc:
            raise BootstrapError(f'invalid public keys: {exc}') from exc
        generation = _verify_signed_manifest(manifest, cluster, scheme, idm)['generation']
        if identity is None:
            raise BootstrapError('signed cluster: the local Ed25519 identity is required')
        if identity is not None:
            signer, public = identity
            probe = b'nexus-v2700/loopback-identity-probe\0' + os.urandom(16)
            if signer.node != node or public != public_keys[node] \
                    or not scheme.verify(idm, node, probe, signer._sign(probe)):
                raise BootstrapError('local identity does not match the manifest')
    state, replay = root / f'{node}.json', root / f'{node}.replay.db'
    recovery = {'classification': None, 'stored_commit': 0, 'proven_commit': 0, 'limited': False}
    if state.is_file():
        if not replay.is_file():
            raise BootstrapError('replay state missing: rotate keys to recover')
        [record] = audit_cluster(Engine, members, {node: state})
        if record.classification == INCONSISTENT:
            raise BootstrapError(f'inconsistent state, not reused: {record.reason}')
        engine = Engine(state, node, members)
        if _sha256(state) != record.sha256:
            raise BootstrapError('state changed during the audit')
        recovery.update(classification=record.classification, stored_commit=record.commit_index,
                        proven_commit=record.evidence_index)
        if record.classification != VERIFIED and engine.state['commit_index'] > record.evidence_index:
            # One state cannot prove a majority: the commit index (volatile in Raft)
            # is limited in memory; the current leader re-establishes it.
            engine.state = {**engine.state, 'commit_index': record.evidence_index}
            recovery['limited'] = True
    else:
        if replay.is_file() and _replay_used(replay):
            # Messages were exchanged, so a term (and maybe a vote) was persisted:
            # restarting empty would let the term and vote regress (double vote).
            raise BootstrapError('consensus state missing although messages were exchanged: not restarted empty')
        engine = Engine(state, node, members)
    RPC, _ = load_rpc_modules(engine_source)
    rpc = RPC(engine, os.urandom(32))  # its shared-key wire is replaced by bind_rpc
    bind_rpc(rpc, PairwiseWire(ring, ReplayGuard(replay)))
    info = {'generation': generation, 'manifest_sha256': _sha256(root / MANIFEST), 'signed': signed,
            'recovery': recovery}
    if hashlib.sha256(manifest_bytes).hexdigest() != info['manifest_sha256']:
        raise BootstrapError('manifest changed during startup')
    return engine, rpc, idm, info


def _replay_used(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        try:
            return db.execute('SELECT COUNT(*) FROM seq').fetchone()[0] > 0
        except sqlite3.DatabaseError:
            return True  # unreadable: never assume it was unused


class MemberProcess:
    """One member: transport, original coordinator and a ticking thread."""

    def __init__(self, engine, rpc, idm, *, signer=None, timeout=0.8, election_timeout=(1.0, 2.0),
                 heartbeat=0.25, tick=0.02, log=None, engine_source=DEFAULT_SOURCE, transport=None):
        Coordinator, tcp = load_transport_modules(engine_source)
        self.engine, self.rpc, self.idm, self.signer = engine, rpc, idm, signer
        self._contact = threading.Event()
        self.transport = (transport or LoopbackTransport)(rpc, tcp, timeout=timeout, on_contact=self._contact.set,
                                                          log=log)
        self.coordinator = Coordinator(rpc, self._exchange, election_timeout=election_timeout,
                                       heartbeat_interval=heartbeat)
        self._tick, self._stop, self._thread = tick, threading.Event(), None
        self._log = log
        self.errors = Counter()
        self.extra_ops = {}

    def _exchange(self, peer, raw):
        """Transport exchange; a request that got no answer is dropped from the RPC's pending table."""
        reply = None
        try:
            reply = self.transport.exchange(peer, raw)
            return reply
        finally:
            if reply is None:
                rid = _kind(raw)[4].get('request_id')
                with self.rpc._lock:
                    self.rpc._pending.pop(rid, None)

    def run(self):
        if self._thread is None:
            # The election timer starts when the member joins, not when it was built.
            self.coordinator.observe_leader_contact()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def _loop(self):
        role = None
        while not self._stop.wait(self._tick):
            # Leader contact is noted by the listener and applied here, so a
            # listener thread never waits for a tick blocked on the network.
            if self._contact.is_set():
                self._contact.clear()
                self.coordinator.observe_leader_contact()
            if role == 'LEADER' and self.engine.role != 'LEADER':
                # A leader runs no election timer and the coordinator keeps the
                # deadline it had before winning; Raft starts a fresh timer on
                # stepping down. Otherwise the node calls an immediate election.
                self.coordinator.observe_leader_contact()
                if self._log is not None:
                    self._log({'event': 'role', 'detail': 'stepped down', 'term': self.engine.state['term']})
            try:
                now = self.coordinator.tick()
            except Exception as exc:  # engine refusing a write etc.: keep serving, never assume success
                self.errors[type(exc).__name__] += 1
                continue
            if role == 'LEADER' and now != 'LEADER':
                self.coordinator.observe_leader_contact()  # stepped down during the tick
            if now != role and self._log is not None:
                self._log({'event': 'role', 'detail': now, 'term': self.engine.state['term']})
            role = now

    def halt(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self.transport.stop()

    def status(self):
        with self.engine._lock:
            s = self.engine.state
            out = {'node': self.engine.node_id, 'role': self.engine.role, 'term': s['term'],
                   'voted_for': s['voted_for'], 'commit_index': s['commit_index'], 'log': s['log'],
                   'match_index': dict(self.engine.match_index) if self.engine.role == 'LEADER' else None}
        return {**out, 'address': self.transport.address, 'counters': dict(self.transport.counters),
                'errors': dict(self.errors), 'pid': os.getpid()}

    def sign(self, index):
        from nexus.compute.quorum_certificate import sign_commit
        if self.signer is None or self.idm is None:
            raise LoopbackError('no Ed25519 identity')
        return sign_commit(self.engine, self.idm, self.signer, index)


def _member_from_config(cfg):
    from nexus.compute.quorum_certificate import Ed25519Scheme
    members = tuple(sorted(cfg['members']))
    node = cfg['node']
    ring = Keyring(node, cfg['cluster'], members, {p: bytes.fromhex(k) for p, k in cfg['peer_keys'].items()},
                   bytes.fromhex(cfg['verifier_key']))
    identity = None
    if cfg.get('ed25519_seed'):
        identity = Ed25519Scheme().identity_from_private_bytes(node, bytes.fromhex(cfg['ed25519_seed']))
    engine, rpc, idm, info = open_member(cfg['root'], cfg['cluster'], members, ring,
                                         public_keys=cfg.get('public_keys'), identity=identity)
    log = make_log(cfg['log'], node)
    timing = cfg.get('timing', {})
    member = MemberProcess(engine, rpc, idm, signer=identity[0] if identity else None, log=log,
                           timeout=timing.get('timeout', 0.8),
                           election_timeout=tuple(timing.get('election_timeout', (1.0, 2.0))),
                           heartbeat=timing.get('heartbeat', 0.25))
    return member, info, log


def make_log(path, node):
    log_path, log_lock = Path(path), threading.Lock()

    def log(event):
        line = json.dumps({'t': round(time.time(), 4), 'node': node, **event}, sort_keys=True, default=str)
        with log_lock, open(log_path, 'a', encoding='utf-8') as out:
            out.write(line + '\n')
    return log


def serve_stdio(stdin=sys.stdin, stdout=sys.stdout):
    def reply(value):
        stdout.write(json.dumps(value, sort_keys=True, default=str) + '\n')
        stdout.flush()

    cfg = json.loads(stdin.readline())
    try:
        if cfg.get('custody'):
            # Per-node custody: the configuration carries no key; the node
            # generates or recovers its own identity (nexus.compute.node_custody).
            from nexus.compute.node_custody import custody_setup
            member, info, log = custody_setup(cfg, stdin, reply)
            if member is None:
                return 0  # launcher went away during setup
        else:
            member, info, log = _member_from_config(cfg)
    except Exception as exc:
        reply({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
        return 2
    del cfg  # keys now live only inside the keyring and signer objects
    address = member.transport.start()
    log({'event': 'start', 'detail': 'listening', 'address': address, 'recovery': info['recovery']})
    reply({'ok': True, 'address': address, 'pid': os.getpid(), **info})
    return command_loop(member, log, reply, stdin)


def command_loop(member, log, reply, stdin):
    for line in stdin:
        try:
            cmd = json.loads(line)
            op = cmd.get('op')
            if op == 'peers':
                member.transport.configure_peers({p: tuple(a) for p, a in cmd['addresses'].items()})
                result = True
            elif op == 'run':
                member.run()
                result = True
            elif op == 'status':
                result = member.status()
            elif op == 'propose':
                result = member.engine.propose(cmd['command'])
                log({'event': 'propose', 'detail': result, 'term': member.engine.state['term']})
            elif op == 'sign':
                result = member.sign(cmd['index'])
            elif op == 'delay':
                member.transport.reply_delay = float(cmd['seconds'])
                result = True
            elif op == 'disconnect':
                member.transport.disconnect()
                log({'event': 'disconnect', 'detail': 'listener closed, outbound refused'})
                result = True
            elif op == 'reconnect':
                result = member.transport.start()
                log({'event': 'reconnect', 'detail': 'listening', 'address': result})
            elif op == 'captured':
                result = [[peer, raw.hex()] for peer, raw in member.transport.captured]
            elif op in member.extra_ops:
                result = member.extra_ops[op](cmd)
            elif op == 'shutdown':
                member.halt()
                log({'event': 'stop', 'detail': 'shutdown', 'term': member.engine.state['term']})
                reply({'ok': True, 'result': True})
                return 0
            else:
                raise LoopbackError(f'unknown op {op!r}')
            reply({'ok': True, 'result': result})
        except Exception as exc:
            reply({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
    member.halt()  # launcher went away: stop serving
    return 0


if __name__ == '__main__':
    sys.exit(serve_stdio())
