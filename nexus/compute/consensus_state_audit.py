"""Read-only audit of persisted consensus states (experimental).

Never trusts a stored ``commit_index``. Evidence comes from the durable states
themselves: the highest index ``J`` whose entry is held by a majority of
members that are still in that entry's term (Raft commitment, as in
QuorumAuthorityVerifier). By log matching, the witnesses' prefix up to ``J``
is committed. Each node's claimed committed prefix is then compared with that
evidence and with every other node's claimed committed prefix.

States are only read (``open(..., 'rb')`` and the engine constructor, which
does not write). Classifications:

VERIFICADO                  claimed commits are covered by evidence (or none claimed)
RECUPERAVEL_COM_LIMITACOES  no conflict, but commits beyond what can be proven now
EVIDENCIA_INSUFICIENTE      commits claimed and no evidence at all
INCONSISTENTE               unreadable/incompatible, or a claimed commit conflicts
                            with evidence or with another node's committed prefix
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path

from nexus.compute.consensus_engine import require_commit_safety
from nexus.compute.quorum_authority import AuthorityRejected, QuorumAuthorityVerifier

STATE_KEYS = frozenset({'term', 'voted_for', 'log', 'commit_index', 'members', 'node_id'})
VERIFIED, RECOVERABLE, INSUFFICIENT, INCONSISTENT = (
    'VERIFICADO', 'RECUPERAVEL_COM_LIMITACOES', 'EVIDENCIA_INSUFICIENTE', 'INCONSISTENTE')


@dataclass
class StateRecord:
    path: Path
    sha256: str
    node_id: object = None
    members: tuple = ()
    term: object = None
    commit_index: object = None
    log_length: object = None
    classification: str = INCONSISTENT
    reason: str = ''
    evidence_index: int = 0
    witnesses: tuple = ()
    extra: dict = field(default_factory=dict)


def read_state(path):
    """Return (sha256, parsed document or None). Read only."""
    raw = Path(path).read_bytes()
    try:
        doc = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeError, ValueError):
        doc = None
    return hashlib.sha256(raw).hexdigest(), doc


def is_state(doc):
    return isinstance(doc, dict) and set(doc) == STATE_KEYS


def _evidence(verifier, states, max_len):
    """Highest index with in-term majority, its witnesses and committed prefix."""
    for j in range(max_len, 0, -1):
        try:
            entry = verifier.committed_entry(j)
        except AuthorityRejected:
            continue
        if any(w not in states for w in entry.witnesses):
            return j, entry.witnesses, None  # files changed between reads: no consistent snapshot
        logs = [states[w]['log'][:j] for w in entry.witnesses]
        if any(log != logs[0] for log in logs):
            return j, entry.witnesses, None  # witnesses disagree below j: log matching violated
        return j, entry.witnesses, logs[0]
    return 0, (), []


def audit_cluster(engine_cls, members, paths):
    """Audit one cluster. ``paths`` maps member -> state file (missing members allowed)."""
    require_commit_safety(engine_cls)
    members = tuple(sorted(set(members)))
    records, states = {}, {}
    for m in members:
        path = paths.get(m)
        if path is None or not Path(path).is_file():
            continue
        digest, doc = read_state(path)
        rec = records[m] = StateRecord(Path(path), digest)
        if not is_state(doc):
            rec.reason = 'not a consensus state document'
            continue
        rec.node_id, rec.members, rec.term = doc['node_id'], tuple(doc['members']), doc['term']
        rec.commit_index, rec.log_length = doc['commit_index'], len(doc['log'])
        try:
            states[m] = engine_cls(path, m, members).state  # validates schema, identity, membership
        except Exception as exc:
            rec.reason = f'rejected by corrected engine: {type(exc).__name__}: {exc}'
    # Absent members simply cannot witness: the verifier treats them as empty.
    verifier = QuorumAuthorityVerifier(engine_cls, members,
                                       {m: paths.get(m) or Path(f'<absent:{m}>') for m in members})
    max_len = max((len(s['log']) for s in states.values()), default=0)
    j, witnesses, prefix = _evidence(verifier, states, max_len)
    claimed = {m: s['log'][:s['commit_index']] for m, s in states.items()}
    for m, s in states.items():
        rec, mine = records[m], claimed[m]
        rec.evidence_index, rec.witnesses = j, witnesses
        rec.extra['members_present'] = sorted(states)
        if prefix is None:
            rec.classification, rec.reason = INCONSISTENT, 'evidence witnesses disagree (log matching violated)'
            continue
        k = min(len(mine), j)
        if mine[:k] != prefix[:k]:
            rec.classification, rec.reason = INCONSISTENT, f'committed prefix contradicts evidence at index <= {j}'
            continue
        # A claim fully covered by evidence stands; other nodes contradicting it
        # are flagged on their own turn. Conflicts beyond the evidence are
        # ambiguous: neither side can be trusted.
        clash = [] if len(mine) <= j else sorted(
            o for o, theirs in claimed.items() if o != m and
            mine[:min(len(mine), len(theirs))] != theirs[:min(len(mine), len(theirs))])
        if clash:
            rec.classification = INCONSISTENT
            rec.reason = f'committed prefix conflicts with committed prefix of {clash}'
        elif s['commit_index'] == 0:
            rec.classification, rec.reason = VERIFIED, 'no commit claimed'
        elif s['commit_index'] <= j:
            rec.classification, rec.reason = VERIFIED, f'commit {s["commit_index"]} covered by in-term majority at {j}'
        elif j == 0:
            rec.classification, rec.reason = INSUFFICIENT, f'commit {s["commit_index"]} claimed, no in-term majority found'
        else:
            rec.classification = RECOVERABLE
            rec.reason = f'commit {s["commit_index"]} claimed, only {j} provable; clamp to {j} to reuse'
    return list(records.values())


def discover(root):
    """Group state files by (directory, members). Read only.

    Returns (clusters, duplicates, skipped). When several files in one group
    claim the same node_id, none of them is used as evidence: they are
    returned in ``duplicates`` (to be classified INCONSISTENTE), never merged.
    """
    groups, skipped = {}, []
    for path in sorted(Path(root).rglob('*.json')):
        try:
            _, doc = read_state(path)
        except OSError as exc:
            skipped.append((str(path), str(exc)))
            continue
        if is_state(doc) and isinstance(doc['node_id'], str) and isinstance(doc['members'], list):
            key = (path.parent, tuple(sorted(map(str, doc['members']))))
            groups.setdefault(key, {}).setdefault(doc['node_id'], []).append(path)
    clusters, duplicates = {}, []
    for key, nodes in groups.items():
        clusters[key] = {n: ps[0] for n, ps in nodes.items() if len(ps) == 1}
        duplicates += [p for ps in nodes.values() if len(ps) > 1 for p in ps]
    return clusters, duplicates, skipped


def duplicate_record(path):
    digest, doc = read_state(path)
    return StateRecord(Path(path), digest, node_id=doc['node_id'], members=tuple(doc['members']),
                       term=doc['term'], commit_index=doc['commit_index'], log_length=len(doc['log']),
                       classification=INCONSISTENT,
                       reason='several files claim this node_id in one group; none used as evidence')
