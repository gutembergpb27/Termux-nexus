"""Versioned, scheme-agnostic commit certificates (experimental).

A certificate binds format, version, signature scheme, cluster, a membership
manifest digest (members and, for Ed25519, each member's public key), term,
index and entry digest. Each member signs only after checking, on its own real
engine state, the Raft commit precondition: it holds the entry while its
current term equals the entry's term. Signatures from distinct members of a
majority are then required; duplicates and unknown members are rejected.

A certificate is historical evidence of a commit. It is not current authority
and never authorizes execution.

Schemes:
* ``hmac-sha256-dv``: stdlib HMAC, designated verifier (the verifier holds the
  keys and could forge). Used to exercise the format now.
* ``ed25519``: requires the audited ``cryptography`` package. It fails closed
  when the package is unavailable; nothing is reimplemented here.
"""
from __future__ import annotations

import hashlib
import hmac

from nexus.compute.consensus_auth import AuthError, canonical, entry_digest
from nexus.compute.consensus_engine import require_commit_safety, with_commit_safety_fixes  # noqa: F401
from nexus.compute.quorum_authority import CommittedEntry

FORMAT = 'nexus-v2700/commit-certificate'
VERSION = 1
_DOMAIN = b'nexus-v2700/commit-certificate/v1\0'
_HEX = frozenset('0123456789abcdef')


def _hex(value, length):
    return isinstance(value, str) and len(value) == length and set(value) <= _HEX


def _int(value):
    return type(value) is int and 0 < value < 2 ** 62


# Canonical encodings of the eight small-order Edwards25519 points, plus the
# x=0 encodings with the sign bit set (same list as libsodium's blocklist).
# With cofactorless verification such a public key accepts trivial forgeries.
SMALL_ORDER_KEYS = frozenset({
    '0100000000000000000000000000000000000000000000000000000000000000',
    '0100000000000000000000000000000000000000000000000000000000000080',
    'ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f',
    'ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000000000000000000000000000000000000000000000000000000000000080',
    'c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a',
    'c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa',
    '26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05',
    '26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85',
})
_P25519 = 2 ** 255 - 19


def acceptable_ed25519_key(hex_key):
    """Input validation only (no curve arithmetic): canonical y and not small order."""
    if not _hex(hex_key, 64) or hex_key in SMALL_ORDER_KEYS:
        return False
    return int.from_bytes(bytes.fromhex(hex_key), 'little') & ((1 << 255) - 1) < _P25519


class Manifest:
    """Fixed membership; for Ed25519 it pins each identity to its public key."""

    def __init__(self, cluster, members, scheme, public_keys=None):
        self.members = tuple(sorted(set(members)))
        if not isinstance(cluster, str) or not cluster or not self.members \
                or any(not isinstance(m, str) or not m for m in self.members):
            raise AuthError('invalid manifest')
        if public_keys is not None:
            if set(public_keys) != set(self.members) or any(not _hex(k, 64) for k in public_keys.values()):
                raise AuthError('one 32-byte public key (hex) per member required')
            if scheme == 'ed25519' and not all(acceptable_ed25519_key(k) for k in public_keys.values()):
                raise AuthError('non-canonical or small-order Ed25519 public key')
            if len(set(public_keys.values())) != len(self.members):
                raise AuthError('members must not share a public key')
        self.cluster, self.scheme = cluster, scheme
        self.public_keys = dict(public_keys) if public_keys else None
        self.majority = len(self.members) // 2 + 1
        self.digest = hashlib.sha256(canonical({
            'cluster': cluster, 'members': list(self.members), 'scheme': scheme,
            'public_keys': self.public_keys})).hexdigest()


def statement(manifest, node, term, index, digest):
    return _DOMAIN + canonical({'format': FORMAT, 'version': VERSION, 'scheme': manifest.scheme,
                                'cluster': manifest.cluster, 'config': manifest.digest, 'node': node,
                                'term': term, 'index': index, 'entry': digest})


# --- schemes ------------------------------------------------------------------

class HmacScheme:
    name = 'hmac-sha256-dv'
    sig_hex = 64

    def __init__(self, keys):
        if any(not isinstance(k, bytes) or len(k) < 32 for k in keys.values()):
            raise AuthError('keys must be at least 32 bytes')
        self._keys = dict(keys)

    def manifest(self, cluster):
        return Manifest(cluster, self._keys, self.name)

    def signer(self, node):
        key = self._keys[node]
        return _Signer(node, lambda msg: hmac.new(key, msg, hashlib.sha256).hexdigest())

    def verify(self, manifest, node, msg, sig):
        key = self._keys.get(node)
        return key is not None and hmac.compare_digest(hmac.new(key, msg, hashlib.sha256).hexdigest(), sig)


def _ed25519():
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric import ed25519
        from cryptography.hazmat.primitives import serialization
    except ImportError as exc:
        raise AuthError('ed25519 unavailable: audited package "cryptography" is not installed') from exc
    return ed25519, serialization, InvalidSignature


class Ed25519Scheme:
    """Verification needs only the manifest's public keys; private keys stay with each node."""
    name = 'ed25519'
    sig_hex = 128

    def __init__(self):
        self._ed, self._ser, self._invalid = _ed25519()  # fail closed without the library

    def generate_identity(self, node):
        """New private key for ``node`` (keep local) and its public key (hex) for the manifest."""
        return self._identity(node, self._ed.Ed25519PrivateKey.generate())

    def identity_from_private_bytes(self, node, raw):
        """Rebuild an identity from a 32-byte seed held by the node (never from a report or log)."""
        if not isinstance(raw, bytes) or len(raw) != 32:
            raise AuthError('Ed25519 private seed must be 32 bytes')
        return self._identity(node, self._ed.Ed25519PrivateKey.from_private_bytes(raw))

    def _identity(self, node, private):
        public = private.public_key().public_bytes(self._ser.Encoding.Raw, self._ser.PublicFormat.Raw)
        return _Signer(node, lambda msg: private.sign(msg).hex()), public.hex()

    def verify(self, manifest, node, msg, sig):
        keys = getattr(manifest, 'public_keys', None)
        if not isinstance(keys, dict) or not isinstance(node, str) or node not in keys \
                or not isinstance(msg, bytes) or not _hex(sig, 128) or not acceptable_ed25519_key(keys[node]):
            return False
        try:
            key = self._ed.Ed25519PublicKey.from_public_bytes(bytes.fromhex(manifest.public_keys[node]))
            key.verify(bytes.fromhex(sig), msg)
        except (self._invalid, ValueError):
            return False
        return True


class _Signer:
    def __init__(self, node, sign):
        self.node, self._sign = node, sign

    def __repr__(self):
        return f'Signer(node={self.node!r})'  # never print key material


# --- signing and certificates -------------------------------------------------

def sign_commit(engine, manifest, signer, index):
    """Sign only if this node really holds ``index`` in its current term."""
    require_commit_safety(engine)
    if engine.node_id != signer.node or tuple(engine.members) != manifest.members:
        raise AuthError('engine does not match signer or manifest')
    if not _int(index):
        raise AuthError('invalid index')
    with engine._lock:
        if getattr(engine, '_poisoned', False):
            raise AuthError('uncertain consensus persistence')
        log, term = engine.state['log'], engine.state['term']
        if len(log) < index or log[index - 1]['term'] != term:
            raise AuthError('entry absent or not from the current term')
        digest = entry_digest(log[index - 1])
    return {'node': signer.node, 'term': term, 'index': index, 'entry': digest,
            'sig': signer._sign(statement(manifest, signer.node, term, index, digest))}


def build_certificate(manifest, signatures):
    """Assemble signatures that all refer to the same term, index and entry.

    Convenience only: verify_certificate re-checks everything independently.
    """
    if not isinstance(signatures, (list, tuple)) or not signatures:
        raise AuthError('no signatures')
    if any(not isinstance(s, dict) or set(s) != {'node', 'term', 'index', 'entry', 'sig'} for s in signatures):
        raise AuthError('invalid signature record')
    first = signatures[0]
    if any((s['term'], s['index'], s['entry']) != (first['term'], first['index'], first['entry']) for s in signatures):
        raise AuthError('signatures refer to different entries')
    return {'format': FORMAT, 'version': VERSION, 'scheme': manifest.scheme, 'cluster': manifest.cluster,
            'config': manifest.digest, 'term': first['term'], 'index': first['index'],
            'entry': first['entry'],
            'signatures': sorted(({'node': s['node'], 'sig': s['sig']} for s in signatures),
                                 key=lambda s: s['node'])}


CERT_FIELDS = {'format', 'version', 'scheme', 'cluster', 'config', 'term', 'index', 'entry', 'signatures'}


def verify_certificate(manifest, scheme, cert, entry):
    """Return CommittedEntry for ``entry`` or raise AuthError. Not authority."""
    if not isinstance(cert, dict) or set(cert) != CERT_FIELDS:
        raise AuthError('invalid certificate schema')
    if (cert['format'], cert['version']) != (FORMAT, VERSION) or type(cert['version']) is not int:
        raise AuthError('unsupported certificate format or version')
    if cert['scheme'] != manifest.scheme or scheme.name != manifest.scheme:
        raise AuthError('certificate scheme mismatch')
    if cert['cluster'] != manifest.cluster or cert['config'] != manifest.digest:
        raise AuthError('certificate for another cluster or membership configuration')
    if not _int(cert['term']) or not _int(cert['index']) or not _hex(cert['entry'], 64):
        raise AuthError('invalid term, index or entry digest')
    if not isinstance(entry, dict) or set(entry) != {'term', 'command'}:
        raise AuthError('invalid entry')
    if entry['term'] != cert['term'] or entry_digest(entry) != cert['entry']:
        raise AuthError('certificate does not match entry content or term')
    sigs = cert['signatures']
    if not isinstance(sigs, list) or len(sigs) > len(manifest.members):
        raise AuthError('invalid signatures or more signatures than members')
    seen = set()
    for item in sigs:
        if not isinstance(item, dict) or set(item) != {'node', 'sig'} or not _hex(item['sig'], scheme.sig_hex):
            raise AuthError('invalid signature entry')
        node = item['node']
        if not isinstance(node, str) or node not in manifest.members:
            raise AuthError('signature from unknown member')
        if node in seen:
            raise AuthError('duplicate signature from one member')
        seen.add(node)
        msg = statement(manifest, node, cert['term'], cert['index'], cert['entry'])
        if not scheme.verify(manifest, node, msg, item['sig']):
            raise AuthError('invalid signature')
    if len(seen) < manifest.majority:
        raise AuthError('insufficient distinct signers for majority')
    return CommittedEntry(cert['index'], entry['term'], entry['command'], tuple(sorted(seen)))


def authorize(*_args, **_kwargs):
    raise AuthError('a commit certificate is historical evidence, not current execution authority')

