"""Single experimental entry point to start a local consensus cluster safely.

Every engine comes from ``load_engine_class()`` and passes
``require_commit_safety()``; every RPC is bound with ``bind_rpc()`` (one lock
order, authenticated wire); persisted states are validated with
``audit_cluster()`` before reuse. In-process only: no sockets.

New cluster: the directory must hold no consensus state and no manifest; a
manifest (cluster id, members, configuration digest) is created exclusively.

Existing cluster: the source directory is never written. The manifest must
match the cluster, members and pairwise key fingerprints (rotation must
change every pair key); a shutdown checkpoint, if present, must match the
files' hashes; every member's state must be present unless the checkpoint
attests that the member never persisted one; any INCONSISTENTE state rejects
the recovery. Verified bytes are copied into a new generation directory
(built under ``.partial`` and renamed) and the nodes run on the copy.

Commits not proven by in-term majority evidence are not asserted: the log is
kept, but the commit index is limited to the proven index when loading (Raft
treats it as volatile; a new leader re-commits through a majority). The
limited value reaches the copy on the node's next write; the source keeps the
original. This is safe only because every member's durable log and vote are
present (enforced above). Recovered nodes start as followers: a VERIFICADO
state is not authority.

Ed25519 identities (optional, then mandatory for that cluster): the manifest
(version 2) carries each member's public key and a proof of possession, binds
cluster, members, configuration, key fingerprints, generation and the parent
generation's manifest/checkpoint hashes, and is signed by every member. The
checkpoint is signed by a majority and bound to its generation's manifest.
The caller's expected public keys are the trust anchor; downgrades to
unsigned manifests are refused. Signatures do not prevent rolling back to an
older, validly signed generation: ``min_generation`` rejects that only if the
caller keeps the latest generation number somewhere trustworthy.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sys

from nexus.compute.consensus_auth import (
    PairwiseWire, ReplayGuard, bind_rpc, canonical, config_id, key_fingerprint,
)
from nexus.compute.consensus_engine import DEFAULT_SOURCE, load_engine_class, require_commit_safety
from nexus.compute.consensus_state_audit import (
    INCONSISTENT, INSUFFICIENT, RECOVERABLE, VERIFIED, audit_cluster, is_state, read_state,
)
from nexus.compute.quorum_certificate import AuthError, Ed25519Scheme, Manifest as IdentityManifest

MANIFEST, CHECKPOINT = 'cluster.json', 'checkpoint.json'
FORMAT = 'nexus-v2700/cluster-manifest'
POSSESSION = b'nexus-v2700/identity-possession/v1\0'
DOCUMENT = b'nexus-v2700/cluster-document/v1\0'


class BootstrapError(RuntimeError):
    pass


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json_exclusive(path, value):
    with open(path, 'x', encoding='utf-8') as out:
        json.dump(value, out, sort_keys=True, indent=1)
        out.flush()
        os.fsync(out.fileno())


@contextmanager
def _no_bytecode():
    saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        yield
    finally:
        sys.dont_write_bytecode = saved


def load_rpc_modules(engine_source=DEFAULT_SOURCE):
    """Existing ConsensusRPC and LocalConsensusLink, imported read only."""
    directory = str(Path(engine_source).resolve().parent)
    with _no_bytecode():
        sys.path.insert(0, directory)
        try:
            rpc = importlib.import_module('nexus_consensus_rpc')
            link = importlib.import_module('nexus_consensus_link')
        finally:
            sys.path.remove(directory)
    return rpc.ConsensusRPC, link.LocalConsensusLink


@dataclass
class LocalCluster:
    root: Path
    cluster: str
    members: tuple
    nodes: dict
    rpc: dict
    link: object
    recovery: dict = field(default_factory=dict)  # member -> audit summary (existing clusters)
    identities: dict = field(default=None, repr=False)  # member -> (signer, public key); in memory only
    generation: int = 1

    def close(self):
        """Record a shutdown checkpoint: hashes of every state and replay database.

        With identities, the checkpoint is signed by every member present here
        and bound to this generation's manifest.
        """
        if (self.root / CHECKPOINT).exists():
            # One checkpoint per generation: an older checkpoint of the same
            # generation can then never exist to be restored. Continue by
            # recovering into a new generation.
            raise BootstrapError('generation already closed')
        files = {}
        for m in self.members:
            for name in (f'{m}.json', f'{m}.replay.db'):
                path = self.root / name
                if path.is_file():
                    files[name] = _sha256(path)
        doc = {'cluster': self.cluster, 'members': list(self.members), 'files': files}
        if self.identities:
            doc = _sign_document('checkpoint', {**doc, 'generation': self.generation,
                                                'manifest_sha256': _sha256(self.root / MANIFEST)}, self.identities)
        tmp = self.root / (CHECKPOINT + '.tmp')
        tmp.write_text(json.dumps(doc, sort_keys=True, indent=1), encoding='utf-8')
        os.replace(tmp, self.root / CHECKPOINT)
        return files


def _manifest(cluster, members, rings, parent=None):
    config = config_id(cluster, members)
    if set(rings) != set(members) or any(r.node != m or r.config != config for m, r in rings.items()):
        raise BootstrapError('keyrings must match each member, the cluster and the membership')
    pair_keys = sorted({key_fingerprint(k) for r in rings.values() for k in r._peer.values()})
    return {'format': FORMAT, 'version': 1, 'cluster': cluster, 'members': list(members),
            'config': config, 'pair_keys': pair_keys, 'parent': parent}


def _identity(cluster, members, identities):
    """Ed25519 scheme and identity manifest pinned to the caller's expected public keys."""
    if not isinstance(identities, dict) or set(identities) != set(members) \
            or any(signer.node != m for m, (signer, _) in identities.items()):
        raise BootstrapError('one Ed25519 identity per member required')
    try:
        return Ed25519Scheme(), IdentityManifest(cluster, members, 'ed25519',
                                                 {m: pub for m, (_, pub) in identities.items()})
    except AuthError as exc:
        raise BootstrapError(f'invalid identities: {exc}') from exc


def _possession_statement(cluster, node, public_key):
    return POSSESSION + canonical({'cluster': cluster, 'node': node, 'public_key': public_key})


def _document_statement(kind, body):
    return DOCUMENT + canonical({'kind': kind, 'body': body})


def _sign_document(kind, body, identities):
    msg = _document_statement(kind, body)
    return {**body, 'signatures': {m: signer._sign(msg) for m, (signer, _) in sorted(identities.items())}}


def _verify_document(kind, doc, scheme, idm, required):
    """Every signature present must be valid, from a distinct member, at least ``required`` of them."""
    if not isinstance(doc, dict) or not isinstance(doc.get('signatures'), dict):
        raise BootstrapError(f'{kind} is not signed')
    body = {k: v for k, v in doc.items() if k != 'signatures'}
    msg = _document_statement(kind, body)
    valid = [m for m, sig in doc['signatures'].items() if m in idm.members and scheme.verify(idm, m, msg, sig)]
    if len(valid) != len(doc['signatures']) or len(valid) < required:
        raise BootstrapError(f'{kind} signatures invalid or insufficient')
    return body


def _signed_manifest(base, cluster, identities, idm, generation, parent):
    possession = {m: signer._sign(_possession_statement(cluster, m, pub))
                  for m, (signer, pub) in sorted(identities.items())}
    body = {**base, 'version': 2, 'generation': generation, 'parent': parent,
            'identity_config': idm.digest, 'public_keys': idm.public_keys, 'possession': possession}
    doc = _sign_document('manifest', body, identities)
    # Signers whose keys do not match the declared public keys would produce a
    # manifest that can never be recovered: refuse before writing anything.
    _verify_signed_manifest(doc, cluster, Ed25519Scheme(), idm)
    return doc


def _verify_signed_manifest(manifest, cluster, scheme, idm):
    body = _verify_document('manifest', manifest, scheme, idm, len(idm.members))  # every member
    if body.get('identity_config') != idm.digest or body.get('public_keys') != idm.public_keys:
        raise BootstrapError('manifest identities differ from the expected public keys')
    pos = body.get('possession')
    if not isinstance(pos, dict) or set(pos) != set(idm.members) or not all(
            scheme.verify(idm, m, _possession_statement(cluster, m, idm.public_keys[m]), pos[m])
            for m in idm.members):
        raise BootstrapError('proof of possession missing or invalid')
    if type(body.get('generation')) is not int or body['generation'] < 1:
        raise BootstrapError('invalid manifest generation')
    return body


def _assemble(root, cluster, members, rings, engine_source, recovery=None, clamp=None,
              identities=None, generation=1):
    Engine = require_commit_safety(load_engine_class(engine_source))
    RPC, Link = load_rpc_modules(engine_source)
    nodes, rpcs = {}, {}
    for m in members:
        engine = Engine(root / f'{m}.json', m, members)
        if clamp and m in clamp and engine.state['commit_index'] > clamp[m]:
            # Volatile in Raft: the claim is limited, the log kept intact. The copy
            # receives the limited value on the next write; the source never does.
            engine.state = {**engine.state, 'commit_index': clamp[m]}
        rpc = RPC(engine, os.urandom(32))  # its shared-key wire is replaced by bind_rpc
        bind_rpc(rpc, PairwiseWire(rings[m], ReplayGuard(root / f'{m}.replay.db')))
        nodes[m], rpcs[m] = engine, rpc
    return LocalCluster(root, cluster, members, nodes, rpcs, Link(rpcs), recovery or {}, identities, generation)


def bootstrap_new(root, cluster, members, rings, *, identities=None, engine_source=DEFAULT_SOURCE):
    root, members = Path(root), tuple(sorted(set(members)))
    manifest = _manifest(cluster, members, rings)
    if identities is not None:
        _, idm = _identity(cluster, members, identities)
        manifest = _signed_manifest(manifest, cluster, identities, idm, 1, None)
    if root.exists():
        if (root / MANIFEST).exists() or any(_is_state_file(p) for p in root.glob('*.json')):
            raise BootstrapError('directory already holds a cluster or consensus states: not a new cluster')
    root.mkdir(parents=True, exist_ok=True)
    _write_json_exclusive(root / MANIFEST, manifest)
    return _assemble(root, cluster, members, rings, engine_source, identities=identities)


def _is_state_file(path):
    try:
        return is_state(read_state(path)[1])
    except OSError:
        return True  # unreadable: never assume it is safe to overwrite


def bootstrap_existing(source, target, cluster, members, rings, *, keys_rotated=False, identities=None,
                       min_generation=None, accept_unclean_shutdown=False, engine_source=DEFAULT_SOURCE):
    """Validate ``source`` read-only, copy it to the new ``target`` and start there."""
    source, target, members = Path(source), Path(target), tuple(sorted(set(members)))
    Engine = require_commit_safety(load_engine_class(engine_source))
    expected = _manifest(cluster, members, rings)
    try:
        manifest_bytes = (source / MANIFEST).read_bytes()
        manifest = json.loads(manifest_bytes.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise BootstrapError('no valid cluster manifest: states are not reused automatically') from exc
    fields = ('format', 'cluster', 'members', 'config')
    if not isinstance(manifest, dict) or {k: manifest.get(k) for k in fields} != {k: expected[k] for k in fields}:
        raise BootstrapError('manifest does not match cluster or members')
    signed = manifest.get('version') == 2
    if manifest.get('version') not in (1, 2) or signed != (identities is not None):
        raise BootstrapError('manifest version does not match: signed clusters need identities; '
                             'identities never accept an unsigned manifest')
    generation, scheme, idm = 1, None, None
    if signed:
        scheme, idm = _identity(cluster, members, identities)
        generation = _verify_signed_manifest(manifest, cluster, scheme, idm)['generation']
        if min_generation is not None and generation < min_generation:
            raise BootstrapError(f'generation {generation} is older than the last known {min_generation}: rollback')
    old_keys = set(manifest.get('pair_keys') or ())
    if keys_rotated:
        if old_keys & set(expected['pair_keys']):
            raise BootstrapError('keys_rotated claimed, but some pair keys are unchanged')
    elif old_keys != set(expected['pair_keys']):
        raise BootstrapError('keys differ from the manifest: pass keys_rotated only after rotating all pair keys')
    if target.exists() or target.with_name(target.name + '.partial').exists():
        raise BootstrapError('target generation directory must not exist')
    names = [f'{m}.{ext}' for m in members for ext in ('json', 'replay.db')]
    before = {n: _sha256(source / n) for n in names if (source / n).is_file()}
    checkpoint = source / CHECKPOINT
    checkpoint_bytes = checkpoint.read_bytes() if checkpoint.is_file() else None
    clean = checkpoint_bytes is not None
    checkpoint_sha = hashlib.sha256(checkpoint_bytes).hexdigest() if clean else None
    if signed and not clean and not accept_unclean_shutdown:
        # Deleting the checkpoint cannot be prevented by signatures; it must not
        # be accepted silently either (it would allow restoring older states).
        raise BootstrapError('signed checkpoint missing: unclean shutdown needs accept_unclean_shutdown=True')
    if clean:
        try:
            recorded = json.loads(checkpoint_bytes.decode('utf-8'))
        except ValueError as exc:
            raise BootstrapError('unreadable checkpoint') from exc
        if signed:
            recorded = _verify_document('checkpoint', recorded, scheme, idm, len(members) // 2 + 1)
            if recorded.get('manifest_sha256') != hashlib.sha256(manifest_bytes).hexdigest() \
                    or recorded.get('generation') != generation or recorded.get('cluster') != cluster:
                raise BootstrapError('checkpoint belongs to another manifest or generation')
        if recorded.get('files') != before:
            raise BootstrapError('files differ from the shutdown checkpoint: modified after shutdown')
    paths = {m: source / f'{m}.json' for m in members if (source / f'{m}.json').is_file()}
    # A missing member would restart empty (no log, no vote): that could hand a
    # stale node a majority and, with a limited commit index, overwrite committed
    # entries. Accept absence only when the checkpoint attests it.
    absent = [m for m in members if m not in paths]
    if absent and not clean:
        raise BootstrapError(f'state missing for {absent} without a shutdown checkpoint attesting it')
    if not keys_rotated:
        missing = [m for m in paths if not (source / f'{m}.replay.db').is_file()]
        if missing:
            raise BootstrapError(f'replay state missing for {missing}: rotate keys to recover')
    records = audit_cluster(Engine, members, paths)
    if any(r.sha256 != before[r.path.name] for r in records):
        raise BootstrapError('source changed during the audit')
    bad = {r.node_id: r.reason for r in records if r.classification == INCONSISTENT}
    if bad:
        raise BootstrapError(f'inconsistent states, not reused: {bad}')
    partial = target.with_name(target.name + '.partial')
    partial.mkdir(parents=True)
    for n in before:
        if n.endswith('.replay.db') and keys_rotated:
            continue  # new keys open a fresh replay window
        shutil.copy2(source / n, partial / n)
        if _sha256(partial / n) != before[n]:
            raise BootstrapError(f'copy of {n} differs from source')
    if {n: _sha256(source / n) for n in before} != before or (source / MANIFEST).read_bytes() != manifest_bytes \
            or (checkpoint.read_bytes() if checkpoint.is_file() else None) != checkpoint_bytes:
        raise BootstrapError('source changed during recovery')
    if signed:
        parent = {'path': str(source), 'generation': generation,
                  'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(), 'checkpoint_sha256': checkpoint_sha}
        _write_json_exclusive(partial / MANIFEST, _signed_manifest(
            {**expected, 'clean_shutdown': clean, 'unclean_accepted': not clean},
            cluster, identities, idm, generation + 1, parent))
    else:
        _write_json_exclusive(partial / MANIFEST, {**expected, 'parent': str(source), 'clean_shutdown': clean})
    os.replace(partial, target)
    clamp, recovery = {}, {}
    for r in records:
        recovery[r.node_id] = {'classification': r.classification, 'reason': r.reason,
                               'stored_commit': r.commit_index, 'proven_commit': r.evidence_index}
        if r.classification in (INSUFFICIENT, RECOVERABLE):
            clamp[r.node_id] = min(r.commit_index, r.evidence_index)
        elif r.classification != VERIFIED:
            raise BootstrapError(f'unexpected classification {r.classification}')
    return _assemble(target, cluster, members, rings, engine_source, recovery, clamp,
                     identities, generation + 1 if signed else 1)
