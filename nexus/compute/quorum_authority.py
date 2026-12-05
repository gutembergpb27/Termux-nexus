"""Experimental binding of committed consensus grants to the local fenced sink.

Authority is never inferred from a role. A grant is accepted only when its log
entry is found in the durable state of a majority of the fixed membership while
those members are still in the grant's term, and the proposing leader persisted
a commit index covering it. The fence token is the grant's log index, which is
monotonic because committed entries are never lost. The sink rejects any token
that is not strictly newer, so an obsolete leader is fenced without leases.

Limits: durable states are read from local files (single host, no authenticated
transport); only effects written through the sink are fenced; silent quorum
loss does not revoke an adopted token, it only prevents any newer grant.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3

from nexus.compute.consensus_engine import require_commit_safety
from nexus.compute.local_fenced_sink import FenceRejected, LocalFencedSink
from nexus.compute.task_completion import TaskCompletionRegistry
from nexus.compute.task_worker import TaskWorker

GRANT = 'EXECUTION_GRANT'
REVOKE = 'EXECUTION_REVOKE'


class AuthorityRejected(FenceRejected):
    pass


@dataclass(frozen=True)
class CommittedEntry:
    index: int
    term: int
    command: dict
    witnesses: tuple


def check_grant_shape(command, term, members):
    """An EXECUTION_GRANT for its own term, naming a fixed member as leader."""
    data = command.get('data') if isinstance(command, dict) else None
    if not isinstance(command, dict) or command.get('event') != GRANT or not isinstance(data, dict) \
            or set(data) != {'leader', 'term'}:
        raise AuthorityRejected('entry is not an execution grant')
    if data['term'] != term or data['leader'] not in members:
        raise AuthorityRejected('grant identity mismatch')


def check_revoke_shape(command, index):
    data = command.get('data') if isinstance(command, dict) else None
    if not isinstance(command, dict) or command.get('event') != REVOKE or not isinstance(data, dict) \
            or set(data) != {'token'} or type(data['token']) is not int or not 0 < data['token'] < index:
        raise AuthorityRejected('entry is not a revocation')


def grant_command(engine):
    """Command a leader proposes to request execution authority for its term."""
    return {'event': GRANT, 'data': {'leader': engine.node_id, 'term': engine.state['term']}}


def revoke_command(token):
    return {'event': REVOKE, 'data': {'token': token}}


class QuorumAuthorityVerifier:
    """Verify commitment of an entry from members' durable consensus states.

    ``engine_cls`` reloads each state with schema, identity and membership
    validation; nothing is written. Callers supply only an index.
    """

    def __init__(self, engine_cls, members, state_paths):
        self.engine_cls = require_commit_safety(engine_cls)
        self.members = tuple(sorted(set(members)))
        if set(state_paths) != set(self.members):
            raise ValueError('state path required for every fixed member')
        self.state_paths = {m: Path(state_paths[m]) for m in self.members}
        self.majority = len(self.members) // 2 + 1

    def _load(self, member):
        try:
            return self.engine_cls(self.state_paths[member], member, self.members).state
        except Exception:
            return None  # unreadable or invalid state is not a witness

    def committed_entry(self, index):
        if type(index) is not int or index < 1:
            raise AuthorityRejected('invalid log index')
        states = {m: self._load(m) for m in self.members}
        candidates = []
        for s in states.values():
            if s and len(s['log']) >= index and s['log'][index - 1] not in candidates:
                candidates.append(s['log'][index - 1])
        for entry in candidates:
            # Replication in the entry's own term on a majority is Raft commitment;
            # members already in a later term cannot vouch (Raft figure 8).
            witnesses = tuple(m for m, s in states.items()
                              if s and s['term'] == entry['term'] and s['log'][index - 1:index] == [entry])
            if len(witnesses) >= self.majority:
                return CommittedEntry(index, entry['term'], entry['command'], witnesses)
        raise AuthorityRejected('no in-term majority for entry')

    def verify_grant(self, index):
        entry = self.committed_entry(index)
        check_grant_shape(entry.command, entry.term, self.members)
        leader = self._load(entry.command['data']['leader'])
        if leader is None or leader['commit_index'] < index or len(leader['log']) < index \
                or leader['log'][index - 1] != {'term': entry.term, 'command': entry.command}:
            raise AuthorityRejected('leader has not committed grant')
        # A revocation committed before adoption must not be lost.
        revoke = revoke_command(index)
        later = {j for s in map(self._load, self.members) if s
                 for j, e in enumerate(s['log'][index:], index + 1) if e['command'] == revoke}
        for j in sorted(later):
            try:
                self.verify_revoke(j)
            except AuthorityRejected:
                continue
            raise AuthorityRejected('grant revoked by committed entry')
        return entry

    def verify_revoke(self, index):
        entry = self.committed_entry(index)
        check_revoke_shape(entry.command, index)
        return entry


class QuorumFencedSink(LocalFencedSink):
    """Local fenced sink whose tokens come only from verified committed grants.

    Grants are proven either by ``verifier`` (durable member states on this
    host) or by Ed25519 commit certificates checked against the membership
    manifest pinned in the database at creation (``certificates=(manifest,
    scheme)``); callers cannot substitute keys later. A certificate proves
    that a grant was committed, not that its leader is still current:
    currentness comes only from the strictly increasing fence token.
    """

    def __init__(self, path, verifier, *, create=False, certificates=None):
        super().__init__(path, create=create)
        self.verifier = verifier
        self._certificates = None
        if certificates is not None:
            manifest, scheme = certificates
            if getattr(scheme, 'name', None) != 'ed25519' or manifest.scheme != 'ed25519':
                raise FenceRejected('certificate adoption requires the Ed25519 scheme')
            self._certificates = (manifest, scheme)
        with closing(self._connect()) as db:
            if create:
                db.execute('CREATE TABLE revoked_tokens (token INTEGER PRIMARY KEY)')
                db.execute('CREATE TABLE certificate_pin (id INTEGER PRIMARY KEY CHECK(id=1), digest TEXT NOT NULL)')
                if self._certificates:
                    db.execute('INSERT INTO certificate_pin VALUES (1, ?)', (self._certificates[0].digest,))
            if create:
                # The trigger also stops base-class issue() on this database:
                # the fence may only move to a token recorded as an adopted grant.
                db.executescript('''
                    CREATE TABLE authority (token INTEGER PRIMARY KEY, term INTEGER NOT NULL,
                                            leader TEXT NOT NULL, witnesses TEXT NOT NULL);
                    CREATE TRIGGER fence_requires_grant BEFORE UPDATE ON fence
                    WHEN NEW.token NOT IN (SELECT token FROM authority)
                    BEGIN SELECT RAISE(ABORT, 'fence token without adopted grant'); END;
                    CREATE TABLE task_completions (task_id TEXT PRIMARY KEY,
                                                   token INTEGER NOT NULL, result TEXT NOT NULL);
                ''')
            elif db.execute("SELECT count(*) FROM sqlite_master WHERE name IN "
                            "('authority', 'fence_requires_grant', 'task_completions')").fetchone()[0] != 3:
                raise FenceRejected('not a quorum-fenced sink')

    def issue(self):
        raise FenceRejected('administrative issue disabled; committed grant required')

    def adopt(self, index):
        """Activate the committed grant at ``index`` as the current fence token."""
        if self.verifier is None:
            raise FenceRejected('no state verifier configured')
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            # Verification runs under the write lock so adoption is serialized.
            entry = self.verifier.verify_grant(index)
            return self._activate(db, index, entry)

    def adopt_certificate(self, cert, entry):
        """Activate a grant proven by an Ed25519 commit certificate (pinned manifest)."""
        from nexus.compute.quorum_certificate import AuthError, verify_certificate
        manifest, scheme = self._require_certificates()
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_pin(db, manifest)
            try:
                proof = verify_certificate(manifest, scheme, cert, entry)
            except AuthError as exc:
                raise AuthorityRejected(f'invalid commit certificate: {exc}') from exc
            check_grant_shape(proof.command, proof.term, manifest.members)
            return self._activate(db, proof.index, proof)

    def revoke_certificate(self, cert, entry):
        """Apply a certified revocation; one for a grant not yet adopted is remembered."""
        from nexus.compute.quorum_certificate import AuthError, verify_certificate
        manifest, scheme = self._require_certificates()
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_pin(db, manifest)
            try:
                proof = verify_certificate(manifest, scheme, cert, entry)
            except AuthError as exc:
                raise AuthorityRejected(f'invalid commit certificate: {exc}') from exc
            check_revoke_shape(proof.command, proof.index)
            token = proof.command['data']['token']
            current = db.execute('SELECT token FROM fence WHERE id=1').fetchone()[0]
            if token == current:
                db.execute('UPDATE fence SET active=0 WHERE id=1')
            elif token > current:
                db.execute('CREATE TABLE IF NOT EXISTS revoked_tokens (token INTEGER PRIMARY KEY)')
                db.execute('INSERT OR IGNORE INTO revoked_tokens VALUES (?)', (token,))
            db.commit()  # a revocation of an already superseded token is moot

    def _require_certificates(self):
        if self._certificates is None:
            raise FenceRejected('no pinned membership manifest for certificates')
        return self._certificates

    @staticmethod
    def _check_pin(db, manifest):
        has = db.execute("SELECT 1 FROM sqlite_master WHERE name='certificate_pin'").fetchone()
        row = db.execute('SELECT digest FROM certificate_pin WHERE id=1').fetchone() if has else None
        if row is None or row[0] != manifest.digest:
            raise FenceRejected('certificate manifest differs from the one pinned at creation')

    @staticmethod
    def _revoked(db, token):
        has = db.execute("SELECT 1 FROM sqlite_master WHERE name='revoked_tokens'").fetchone()
        return bool(has) and db.execute('SELECT 1 FROM revoked_tokens WHERE token=?', (token,)).fetchone() is not None

    def _activate(self, db, index, entry):
        if self._revoked(db, index):
            raise AuthorityRejected('grant revoked before adoption')
        current = db.execute('SELECT token FROM fence WHERE id=1').fetchone()[0]
        if index <= current:
            raise FenceRejected('grant not newer than current token')
        db.execute('INSERT INTO authority VALUES (?, ?, ?, ?)',
                   (index, entry.term, entry.command['data']['leader'], ','.join(entry.witnesses)))
        db.execute('UPDATE fence SET token=?, active=1 WHERE id=1', (index,))
        db.commit()
        return index

    def revoke_committed(self, index):
        """Apply a committed revocation. One for a grant not yet adopted is also
        recorded, so the certificate path honours it; a superseded token is moot."""
        entry = self.verifier.verify_revoke(index)
        token = entry.command['data']['token']
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT token FROM fence WHERE id=1').fetchone()[0]
            if token == current:
                db.execute('UPDATE fence SET active=0 WHERE id=1')
            elif token > current:
                db.execute('CREATE TABLE IF NOT EXISTS revoked_tokens (token INTEGER PRIMARY KEY)')
                db.execute('INSERT OR IGNORE INTO revoked_tokens VALUES (?)', (token,))
            db.commit()

    @classmethod
    def _check_holder(cls, db, token, holder):
        cls._check(db, token)
        row = db.execute('SELECT leader FROM authority WHERE token=?', (token,)).fetchone()
        if row is None or row[0] != holder:
            raise FenceRejected('token not granted to this holder')

    def assert_current(self, token, holder):
        with closing(self._connect()) as db:
            self._check_holder(db, token, holder)

    def write_effect(self, token, effect_id, payload, *, holder):
        """Like the base write, but the token must be granted to ``holder``.

        ``holder`` is an unauthenticated claim; it stops honest stale callers
        from using another node's token, not a malicious local caller.
        """
        if not isinstance(effect_id, str) or not effect_id.strip():
            raise ValueError('effect_id required')
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_holder(db, token, holder)
            db.execute('INSERT INTO effects VALUES (?, ?, ?)', (effect_id, token, encoded))
            db.commit()

    def durable_completion(self, task_id):
        task_id = str(task_id).strip()
        with closing(self._connect()) as db:
            row = db.execute('SELECT token, result FROM task_completions WHERE task_id=?', (task_id,)).fetchone()
            return None if row is None else (row[0], json.loads(row[1]))

    def commit_completion(self, token, task_id, result, *, holder):
        """Write the effect and the completion of ``task_id`` in one transaction.

        Idempotent per task_id: if a completion is already durable, nothing is
        written and the durable result is returned, even to a holder whose
        token has since been superseded (it only reads committed state). Any
        write requires the current token. Only rows in this database are
        atomic; effects outside it are not covered.
        """
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError('task_id required')
        task_id = task_id.strip()
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT result FROM task_completions WHERE task_id=?', (task_id,)).fetchone()
            if row is not None:
                return json.loads(row[0])
            self._check_holder(db, token, holder)
            # A foreign effect under this id raises IntegrityError: never overwritten.
            db.execute('INSERT INTO effects VALUES (?, ?, ?)', (task_id, token, encoded))
            db.execute('INSERT INTO task_completions VALUES (?, ?, ?)', (task_id, token, encoded))
            db.commit()
            return json.loads(encoded)


class ProtectedExecutionRejected(FenceRejected):
    pass


class FencedCompletionRegistry(TaskCompletionRegistry):
    """Completion registry that gates TaskWorker through the fenced sink.

    ``start`` refuses to run a handler without the current token; ``complete``
    commits effect and completion atomically in the sink before recording the
    result in memory. The fenced write is the guarantee; the pre-checks only
    avoid starting stale work. Use with ``FencedHandlerRegistry``.
    """

    def __init__(self, sink, token, holder):
        super().__init__()
        self._sink = sink
        self._token = token
        self._holder = holder

    def start(self, task_id):
        try:
            self._sink.assert_current(self._token, self._holder)
        except FenceRejected as exc:
            self.fail(task_id, f'fence rejected: {exc}')
            raise
        return super().start(task_id)

    def complete(self, task_id, result):
        # Hold the registry lock so a concurrent cancel cannot interleave
        # between the durable commit and the in-memory completion.
        with self._condition:
            durable = self.commit(task_id, result)
            return super().complete(task_id, durable)

    def commit(self, task_id, result):
        """Durably commit ``result`` for a live task; return the durable result."""
        with self._condition:
            current = self.get(task_id)
            if current is None or current.status not in {'pending', 'running'}:
                raise ValueError('task completion already terminal')
            try:
                durable = self._sink.commit_completion(self._token, str(task_id).strip(), result,
                                                       holder=self._holder)
            except (FenceRejected, sqlite3.IntegrityError) as exc:
                self.fail(task_id, f'fence rejected: {exc}')
                raise
            except Exception as exc:
                self.fail(task_id, f'durable completion failed: {exc}')
                raise
            return durable

    def fail(self, task_id, error):
        # The gate may already have failed the task; TaskWorker then fails it
        # again and must not mask the original exception with "terminal".
        with self._condition:
            current = self.get(task_id)
            if current is not None and current.status == 'failed':
                return current
            return super().fail(task_id, error)

    def authorize_execution(self, task_id):
        """Final gate before a handler runs; returns a durable result if any."""
        task_id = str(task_id).strip()
        current = self.get(task_id)
        if current is None or current.status != 'running':
            raise ProtectedExecutionRejected('task not started through the fenced registry')
        try:
            self._sink.assert_current(self._token, self._holder)
        except FenceRejected as exc:
            self.fail(task_id, f'fence rejected: {exc}')
            raise ProtectedExecutionRejected(str(exc)) from exc
        return self._sink.durable_completion(task_id)


class FencedHandlerRegistry:
    """Handler registry for the protected path; ``execute`` never runs a handler ungated.

    Requires the CancellationToken that TaskWorker builds from the bound
    ``FencedCompletionRegistry``. A task without a completion record, a worker
    with another or no completion registry, or a stale, revoked or unknown
    token is rejected before the handler. The result is committed durably here
    and the committed result is returned, so TaskWorker reports what was
    actually persisted. Legacy registries are unaffected.
    """

    def __init__(self, inner, completions):
        if not isinstance(completions, FencedCompletionRegistry):
            raise TypeError('fenced completion registry required')
        self._inner = inner
        self._completions = completions

    def execute(self, name, payload, *, cancellation_token=None):
        if cancellation_token is None or getattr(cancellation_token, 'completions', None) is not self._completions:
            raise ProtectedExecutionRejected('protected execution requires the bound completion registry')
        task_id = str(cancellation_token.task_id).strip()
        durable = self._completions.authorize_execution(task_id)
        if durable is not None:
            return durable[1]  # already committed: replay, never re-run the handler
        result = self._inner.execute(name, payload, cancellation_token=cancellation_token)
        # TaskWorker then calls complete(), which finds this row and is idempotent.
        return self._completions.commit(task_id, result)

    def get(self, name):
        raise ProtectedExecutionRejected('raw handlers are not exposed on the protected path')

    def __getattr__(self, attr):
        return getattr(self._inner, attr)


def protected_worker(*, queue, registry, sink, token, holder):
    """TaskWorker wired so every handler call passes the fenced gate."""
    completions = FencedCompletionRegistry(sink, token, holder)
    worker = TaskWorker(queue=queue, registry=FencedHandlerRegistry(registry, completions),
                        completions=completions)
    return worker, completions
