"""Launcher for the localhost three-process consensus pilot (experimental).

Provisioning happens here, in memory: pairwise HMAC keys (``provision``),
Ed25519 seeds and the signed manifest (``bootstrap_new``). Each member then
runs in its own Python process (``nexus.compute.consensus_loopback``) and
receives only its own keys, through stdin; keys never reach disk, logs or
reports. Members talk to each other over TCP on 127.0.0.1 only; the launcher
talks to them through their stdin/stdout pipes (no extra port).

The launcher never votes, acknowledges or signs on a member's behalf: it
reads status replies and persisted states, and drives tests (disconnects,
delays, restarts, injected frames). Not a service: everything stops with
``close()``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from nexus.compute.consensus_auth import provision
from nexus.compute.consensus_bootstrap import bootstrap_new
from nexus.compute.consensus_engine import load_engine_class
from nexus.compute.consensus_loopback import LOOPBACK, check_loopback, load_transport_modules, read_frame
from nexus.compute.consensus_state_audit import audit_cluster
from nexus.compute.quorum_certificate import Ed25519Scheme, Manifest

RUNTIME = Path(__file__).resolve().parents[2]
MEMBERS = ('NO-A', 'NO-B', 'NO-C')
CLUSTER = 'nexus-v2700-localhost-pilot'
TIMING = {'timeout': 0.8, 'election_timeout': (1.0, 2.0), 'heartbeat': 0.25}


class PilotError(RuntimeError):
    pass


class PilotCluster:
    def __init__(self, workdir, *, members=MEMBERS, cluster=CLUSTER, python=None, timing=None):
        self.workdir = Path(workdir).resolve()  # children run with another working directory
        self.root, self.logs = self.workdir / 'cluster', self.workdir / 'logs'
        self.members, self.cluster = tuple(sorted(members)), cluster
        self.python = python or sys.executable
        self.timing = {**TIMING, **(timing or {})}
        self.procs, self.addresses, self._out = {}, {}, {}
        self._secrets = {}
        self.public_keys = None
        self.starts = []  # (node, pid, address, recovery) for the report

    # --- provisioning --------------------------------------------------------------
    def provision(self):
        rings, verifier = provision(self.cluster, self.members)
        scheme = Ed25519Scheme()
        seeds = {m: secrets.token_bytes(32) for m in self.members}
        identities = {m: scheme.identity_from_private_bytes(m, seeds[m]) for m in self.members}
        self.public_keys = {m: pub for m, (_, pub) in identities.items()}
        self.logs.mkdir(parents=True, exist_ok=True)
        bootstrap_new(self.root, self.cluster, self.members, rings, identities=identities)  # signed manifest
        self._secrets = {m: {'peer_keys': {p: k.hex() for p, k in rings[m]._peer.items()},
                             'verifier_key': verifier[m].hex(), 'ed25519_seed': seeds[m].hex()}
                         for m in self.members}
        return self

    def identity_manifest(self):
        return Manifest(self.cluster, self.members, 'ed25519', self.public_keys)

    # --- processes -----------------------------------------------------------------
    def start(self, node, *, ready_timeout=60):
        cfg = {'node': node, 'cluster': self.cluster, 'members': list(self.members), 'root': str(self.root),
               'public_keys': self.public_keys, 'log': str(self.logs / f'{node}.log'), 'timing': self.timing,
               **self._secrets[node]}
        return self._started(node, self._spawn(node, cfg, ready_timeout))

    def _started(self, node, ready):
        if not ready.get('ok'):
            self._reap(node)
            raise PilotError(f'{node} refused to start: {ready.get("error")}')
        self.addresses[node] = check_loopback(tuple(ready['address']))
        self.starts.append({'node': node, 'pid': ready['pid'], 'address': list(self.addresses[node]),
                            'generation': ready['generation'], 'recovery': ready['recovery']})
        return ready

    def _spawn(self, node, cfg, ready_timeout):
        """Start a member process, send its configuration line, return its first reply."""
        if node in self.procs and self.procs[node].poll() is None:
            raise PilotError(f'{node} already running')
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': str(RUNTIME)}
        stderr = open(self.logs / f'{node}.stderr', 'a', encoding='utf-8')
        proc = subprocess.Popen([self.python, '-m', 'nexus.compute.consensus_loopback'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                                text=True, encoding='utf-8', env=env, cwd=str(RUNTIME), bufsize=1)
        stderr.close()
        out = queue.Queue()
        threading.Thread(target=lambda: [out.put(line) for line in proc.stdout], daemon=True).start()
        self.procs[node], self._out[node] = proc, out
        proc.stdin.write(json.dumps(cfg) + '\n')
        proc.stdin.flush()
        return self._read(node, ready_timeout)

    def _read(self, node, timeout):
        try:
            line = self._out[node].get(timeout=timeout)
        except queue.Empty:
            raise PilotError(f'{node}: no reply within {timeout}s') from None
        return json.loads(line)

    def call(self, node, op, *, timeout=30, **kwargs):
        proc = self.procs[node]
        if proc.poll() is not None:
            raise PilotError(f'{node} is not running')
        proc.stdin.write(json.dumps({'op': op, **kwargs}) + '\n')
        proc.stdin.flush()
        reply = self._read(node, timeout)
        if not reply.get('ok'):
            raise PilotError(f'{node} {op}: {reply.get("error")}')
        return reply['result']

    def running(self):
        return [m for m in self.members if m in self.procs and self.procs[m].poll() is None]

    def distribute(self):
        """Give every running member the loopback addresses of the other reachable members."""
        for m in self.running():
            self.call(m, 'peers', addresses={p: list(a) for p, a in self.addresses.items() if p != m})

    def run(self, *nodes):
        for m in nodes or self.running():
            self.call(m, 'run')

    def disconnect(self, node):
        self.call(node, 'disconnect')
        self.addresses.pop(node, None)
        self.distribute()

    def reconnect(self, node):
        self.addresses[node] = check_loopback(tuple(self.call(node, 'reconnect')))
        self.distribute()

    def stop(self, node, *, hard=False):
        """Graceful shutdown, or a hard kill (TerminateProcess) to emulate a crash."""
        proc = self.procs[node]
        if proc.poll() is None:
            if hard:
                proc.kill()
            else:
                try:
                    self.call(node, 'shutdown', timeout=20)
                except PilotError:
                    proc.kill()
        self._reap(node)
        self.addresses.pop(node, None)

    def _reap(self, node):
        proc = self.procs[node]
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=20)
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass

    def close(self):
        for m in list(self.procs):
            self.stop(m)
        if any(p.poll() is None for p in self.procs.values()):
            raise PilotError('a pilot process is still running')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- observation ---------------------------------------------------------------
    def status(self):
        return {m: self.call(m, 'status') for m in self.running()}

    def wait(self, predicate, timeout=30, interval=0.1):
        deadline = time.monotonic() + timeout
        while True:
            status = self.status()
            if predicate(status):
                return status
            if time.monotonic() > deadline:
                raise PilotError(f'condition not reached within {timeout}s: '
                                 + json.dumps({m: (s['role'], s['term'], s['commit_index'], len(s['log']))
                                               for m, s in status.items()}))
            time.sleep(interval)

    def leader(self, timeout=30, among=None):
        """The single LEADER whose term no other running member exceeds."""
        def single(st):
            nodes = [m for m in (among or st) if m in st]
            leaders = [m for m in nodes if st[m]['role'] == 'LEADER']
            return len(leaders) == 1 and all(st[m]['term'] <= st[leaders[0]]['term'] for m in nodes)
        status = self.wait(single, timeout)
        return next(m for m in (among or status) if m in status and status[m]['role'] == 'LEADER'), status

    def commit(self, command, *, among=None, timeout=60):
        """Client retry until ``command`` is committed on every member of ``among``.

        A leader change can discard an uncommitted proposal (Raft); a client
        then proposes again. Returns (index, leader, status).
        """
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PilotError(f'command not committed within {timeout}s')
            leader, _ = self.leader(timeout=remaining, among=among)
            try:
                index = self.call(leader, 'propose', command=command)
            except PilotError:
                continue  # leadership lost between status and proposal
            nodes = among or self.running()
            try:
                status = self.wait(lambda st: all(
                    m in st and st[m]['commit_index'] >= index and st[m]['log'][index - 1]['command'] == command
                    for m in nodes), timeout=min(15, max(1, deadline - time.monotonic())))
                return index, leader, status
            except PilotError:
                continue

    @staticmethod
    def _read_live(path):
        # Read only. On Windows, opening the file while the member atomically
        # replaces it raises PermissionError: retry briefly, never guess.
        for attempt in range(50):
            try:
                with open(path, 'rb') as f:
                    return f.read()
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.02)

    def state(self, node):
        return json.loads(self._read_live(self.root / f'{node}.json').decode('utf-8'))

    def audit(self):
        """Audit one snapshot: each live state file is read exactly once, then audited as a copy.

        The auditor reads each file several times (document, engine, evidence);
        on files that members are rewriting, those reads see different moments
        and a consistent cluster can be mislabelled INCONSISTENTE.
        """
        Engine = load_engine_class()
        snap = Path(tempfile.mkdtemp(prefix='audit-snapshot-', dir=self.workdir))
        try:
            paths = {}
            for m in self.members:
                live = self.root / f'{m}.json'
                if live.is_file():
                    (snap / f'{m}.json').write_bytes(self._read_live(live))
                    paths[m] = snap / f'{m}.json'
            return audit_cluster(Engine, self.members, paths)
        finally:
            shutil.rmtree(snap, ignore_errors=True)

    def send_raw(self, node, raw, *, timeout=2.0):
        """Deliver bytes to a member's listener as any local process could; reply bytes or None."""
        _, tcp = load_transport_modules()
        with socket.create_connection(self.addresses[node], timeout=timeout, source_address=(LOOPBACK, 0)) as conn:
            conn.sendall(bytes(raw) if isinstance(raw, Framed) else len(raw).to_bytes(4, 'big') + bytes(raw))
            try:
                return read_frame(conn, time.monotonic() + timeout, tcp.MAX_FRAME)
            except (OSError, ValueError):
                return None


class Framed(bytes):
    """Bytes already carrying (or deliberately breaking) the length prefix."""


class CustodyPilotCluster(PilotCluster):
    """The same pilot with per-node custody: the launcher is only the operator.

    It holds the operator's own Ed25519 key (DPAPI keystore) and never any
    member private key: members generate, protect and recover their own keys;
    the launcher sees public keys, signatures and pair-key fingerprints only.
    Every reply received from a member is kept in ``transcript`` so that the
    members themselves can check it holds none of their secrets.
    """

    def __init__(self, workdir, *, encrypted=False, **kwargs):
        super().__init__(workdir, **kwargs)
        self.encrypted = encrypted  # the manifest then requires the encrypted session transport
        self.nodes_dir = self.workdir / 'nodes'
        self.operator = None
        self.transcript = []

    def provision(self):
        from nexus.compute.node_custody import Operator, create_keystore
        self.logs.mkdir(parents=True, exist_ok=True)
        identity = create_keystore(self.workdir / 'operator' / 'operator.keystore.json', self.cluster, '__operator__')
        self.operator = Operator(identity, self.cluster, self.members)
        return self

    def keystore(self, node):
        return self.nodes_dir / node / 'identity.keystore.json'

    def _cfg(self, node):
        # No key material: the member generates or recovers its own identity.
        return {'custody': True, 'node': node, 'cluster': self.cluster, 'members': list(self.members),
                'root': str(self.root), 'keystore': str(self.keystore(node)),
                'record': str(self.nodes_dir / node / 'custody.record.json'),
                'log': str(self.logs / f'{node}.log'), 'timing': self.timing}

    def _read(self, node, timeout):
        reply = super()._read(node, timeout)
        self.transcript.append({'node': node, 'reply': reply})
        return reply

    def spawn_setup(self, node, *, ready_timeout=60):
        ready = self._spawn(node, self._cfg(node), ready_timeout)
        if not ready.get('ok') or ready.get('stage') != 'setup':
            self._reap(node)
            raise PilotError(f'{node} setup failed: {ready.get("error")}')
        return ready

    def open(self, node, *, timeout=60):
        """Ask a member in setup to recover its identity and join; its reply carries its address."""
        proc = self.procs[node]
        proc.stdin.write(json.dumps({'op': 'open'}) + '\n')
        proc.stdin.flush()
        return self._started(node, self._read(node, timeout))

    def start(self, node, *, ready_timeout=60):
        """Restart path: the member recovers its own identity from its protected keystore."""
        self.spawn_setup(node, ready_timeout=ready_timeout)
        return self.open(node)

    def enroll_all(self):
        """Invitation -> local key generation -> request -> explicit approval -> signed manifest."""
        requests = {}
        for m in self.members:
            self.spawn_setup(m)
            requests[m] = self.call(m, 'enroll', invitation=self.operator.invite(m),
                                    operator_public_key=self.operator.public_key)
            self.operator.approve(requests[m])
        xkeys = {m: self.operator.approvals[m]['x25519_public_key'] for m in self.members}
        fps = {m: self.call(m, 'pair_fingerprints', x25519_public_keys=xkeys) for m in self.members}
        from nexus.compute.node_custody import SESSION_TRANSPORT
        body = self.operator.manifest_body(fps, transport=SESSION_TRANSPORT if self.encrypted else None)
        sigs = {m: self.call(m, 'sign_manifest', body=body) for m in self.members}
        self.manifest = self.operator.write_manifest(self.root, body, sigs)
        self.public_keys = dict(self.manifest['public_keys'])
        for m in self.members:
            self.open(m)
        return requests

    def revoke(self, node, reason, *, notify=None):
        """Publish a revocation; ``notify`` limits which running members reload it now."""
        body = self.operator.revoke(self.root, node, reason)
        return body, {m: self.call(m, 'revocations') for m in (self.running() if notify is None else notify)}
