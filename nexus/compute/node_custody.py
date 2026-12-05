"""Per-node custody of consensus identities (experimental, Windows).

Each node generates its own Ed25519 identity and X25519 transport key, keeps
the private parts in a keystore protected by Windows DPAPI (CurrentUser
scope, entropy bound to cluster, node and purpose) and publishes only public
keys. Nothing here is custom cryptography: DPAPI (OS), Ed25519, X25519 and
HKDF-SHA256 (audited ``cryptography`` package).

Enrollment: an operator (its own Ed25519 key, also DPAPI-protected) issues a
signed invitation per node; the node answers with its public keys, proof of
possession and a signed request; the operator verifies and then approves
explicitly (a separate signature bound to the whole membership). Generating
a key grants nothing. The manifest keeps the existing v2 format (every member
signs it, ``open_member`` verifies it unchanged) and adds the approvals, the
operator key and the X25519 keys.

Transport keys: each pair key is HKDF(X25519(own, peer), config) computed on
both sides; it is never transmitted, the operator sees only fingerprints.
Static-static agreement: no forward secrecy; authentication only, no
confidentiality.

Revocation: an operator-signed, cumulative, hash-chained registry. Revoked
identities cannot start, their messages are rejected and their keys cannot
re-enroll. Membership stays fixed: a revoked member still counts in the
quorum size (it behaves as a failed node). Replacing a key needs a new
configuration generation, which is not implemented.

Limits: DPAPI CurrentUser protects against other accounts and offline disk
copies, not against code running as the same Windows user (every pilot
process here runs as one user). Plaintext keys exist in process memory.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

from nexus.compute.consensus_auth import (
    AuthError, Keyring, PairwiseWire, ReplayGuard, bind_rpc, canonical, config_id, key_fingerprint,
)
from nexus.compute.consensus_bootstrap import (
    FORMAT, MANIFEST, BootstrapError, _document_statement, _possession_statement, _verify_signed_manifest,
)

KEYSTORE_FORMAT = 'nexus-v2700/node-keystore'
RECORD_FORMAT = 'nexus-v2700/node-custody-record'
REVOCATIONS = 'revocations.json'
REVOCATION_FORMAT = 'nexus-v2700/revocation-registry'
PROTECTION = 'windows-dpapi-currentuser'
CUSTODY = 'per-node/v1'
# Transport required by a manifest that declares it (signed by every member): no plaintext fallback.
SESSION_TRANSPORT = 'session-x25519-ed25519-chacha20poly1305/v1'
TRANSPORTS = (SESSION_TRANSPORT,)
_INVITE = b'nexus-v2700/enrollment-invitation/v1\0'
_REQUEST = b'nexus-v2700/enrollment-request/v1\0'
_APPROVAL = b'nexus-v2700/enrollment-approval/v1\0'
_REVOCATION = b'nexus-v2700/revocation-registry/v1\0'
_PAIR = b'nexus-v2700/pair-key/x25519-hkdf-sha256/v1\0'
_VERIFIER = b'nexus-v2700/local-verifier-key/v1\0'


class CustodyError(RuntimeError):
    pass


# --- Windows DPAPI (OS-provided, authenticated encryption bound to the user) ----

class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi():
    if sys.platform != 'win32':
        raise CustodyError('Windows DPAPI unavailable: protected storage blocked on this platform')
    return ctypes.WinDLL('crypt32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def dpapi_protect(data, entropy, description):
    crypt32, kernel32 = _dpapi()
    src, keep1 = _blob(data)
    ent, keep2 = _blob(entropy)
    out = _Blob()
    if not crypt32.CryptProtectData(ctypes.byref(src), description, ctypes.byref(ent), None, None,
                                    0x1, ctypes.byref(out)):  # CRYPTPROTECT_UI_FORBIDDEN
        raise CustodyError(f'DPAPI protect failed ({ctypes.get_last_error()})')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def dpapi_unprotect(blob, entropy):
    crypt32, kernel32 = _dpapi()
    src, keep1 = _blob(blob)
    ent, keep2 = _blob(entropy)
    out = _Blob()
    if not crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None,
                                      0x1, ctypes.byref(out)):
        # Wrong user, wrong node/cluster binding, or tampered blob.
        raise CustodyError(f'protected data refused by DPAPI ({ctypes.get_last_error()})')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _entropy(purpose, cluster, node):
    return canonical({'purpose': purpose, 'cluster': cluster, 'node': node, 'v': 1})


# --- keys ------------------------------------------------------------------------

def _crypto():
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return ed25519, x25519, HKDF, hashes, serialization, InvalidSignature


def _raw_public(key):
    _, _, _, _, ser, _ = _crypto()
    return key.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex()


def _hex32(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def verify_ed25519(public_hex, msg, sig_hex):
    from nexus.compute.quorum_certificate import acceptable_ed25519_key
    ed25519, _, _, _, _, invalid = _crypto()
    if not _hex32(public_hex) or not acceptable_ed25519_key(public_hex) or not isinstance(sig_hex, str) \
            or len(sig_hex) != 128:
        return False
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(bytes.fromhex(sig_hex), msg)
    except (invalid, ValueError):
        return False
    return True


class NodeIdentity:
    """A node's keys, recovered from its own keystore. Private parts never leave the object."""

    def __init__(self, cluster, node, admin_public_key, ed_seed, x_seed):
        from nexus.compute.quorum_certificate import Ed25519Scheme
        ed25519, x25519, *_ = _crypto()
        self.cluster, self.node, self.admin_public_key = cluster, node, admin_public_key
        self.signer, self.public_key = Ed25519Scheme().identity_from_private_bytes(node, ed_seed)
        self._x = x25519.X25519PrivateKey.from_private_bytes(x_seed)
        self.x25519_public_key = _raw_public(self._x.public_key())
        _, _, HKDF, hashes, _, _ = _crypto()
        self._verifier = HKDF(hashes.SHA256(), 32, salt=None, info=_VERIFIER).derive(x_seed)  # local only
        self._seeds = (ed_seed, x_seed)  # in memory only; used by the node's own leak self-scan

    def __repr__(self):
        return f'NodeIdentity(node={self.node!r}, public_key={self.public_key[:12]}...)'  # never print keys

    def sign(self, msg):
        return self.signer._sign(msg)

    def pair_key(self, config, peer, peer_x25519_hex):
        """HKDF-SHA256 over X25519(own, peer), bound to the configuration and both public keys."""
        _, x25519, HKDF, hashes, _, _ = _crypto()
        if not _hex32(peer_x25519_hex) or peer == self.node:
            raise CustodyError('invalid peer transport key')
        try:
            shared = self._x.exchange(x25519.X25519PublicKey.from_public_bytes(bytes.fromhex(peer_x25519_hex)))
        except ValueError as exc:  # low-order point: all-zero shared secret refused
            raise CustodyError('peer transport key rejected') from exc
        ends = sorted([(self.node, self.x25519_public_key), (peer, peer_x25519_hex)])
        info = _PAIR + canonical({'config': config, 'pair': [ends[0][0], ends[1][0]],
                                  'x25519': [ends[0][1], ends[1][1]]})
        return HKDF(hashes.SHA256(), 32, salt=bytes.fromhex(config), info=info).derive(shared)


def create_keystore(path, cluster, node, admin_public_key=None):
    """Generate a new identity locally and protect it. Never overwrites an existing keystore."""
    path = Path(path)
    ed_seed, x_seed = secrets.token_bytes(32), secrets.token_bytes(32)
    identity = NodeIdentity(cluster, node, admin_public_key, ed_seed, x_seed)
    if admin_public_key is None:   # an operator anchors on itself
        identity.admin_public_key = identity.public_key
    payload = canonical({'cluster': cluster, 'node': node, 'admin_public_key': identity.admin_public_key,
                         'ed25519_seed': ed_seed.hex(), 'x25519_seed': x_seed.hex()})
    blob = dpapi_protect(payload, _entropy('keystore', cluster, node), 'nexus-v2700 node identity')
    doc = {'format': KEYSTORE_FORMAT, 'version': 1, 'cluster': cluster, 'node': node,
           'public_key': identity.public_key, 'x25519_public_key': identity.x25519_public_key,
           'admin_public_key': identity.admin_public_key, 'protection': PROTECTION,
           'blob': base64.b64encode(blob).decode('ascii')}
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, 'x', encoding='utf-8') as out:   # exclusive: no silent key replacement
            json.dump(doc, out, sort_keys=True, indent=1)
            out.flush()
            os.fsync(out.fileno())
    except FileExistsError as exc:
        raise CustodyError('an identity already exists for this node: not replaced') from exc
    return identity


def load_keystore(path, cluster, node):
    """Recover this node's identity; the protected payload is authoritative."""
    try:
        doc = json.loads(Path(path).read_text(encoding='utf-8'))
        blob = base64.b64decode(doc['blob'], validate=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CustodyError('no readable keystore for this node') from exc
    if not isinstance(doc, dict) or (doc.get('format'), doc.get('version'), doc.get('protection')) \
            != (KEYSTORE_FORMAT, 1, PROTECTION):
        raise CustodyError('unsupported keystore')
    if (doc.get('cluster'), doc.get('node')) != (cluster, node):
        raise CustodyError('keystore belongs to another cluster or node')
    inner = json.loads(dpapi_unprotect(blob, _entropy('keystore', cluster, node)))
    if (inner['cluster'], inner['node']) != (cluster, node):
        raise CustodyError('protected identity belongs to another cluster or node')
    identity = NodeIdentity(cluster, node, inner['admin_public_key'],
                            bytes.fromhex(inner['ed25519_seed']), bytes.fromhex(inner['x25519_seed']))
    if (identity.public_key, identity.x25519_public_key, identity.admin_public_key) != \
            (doc.get('public_key'), doc.get('x25519_public_key'), doc.get('admin_public_key')):
        raise CustodyError('keystore public fields do not match the protected keys')
    return identity


# --- custody record: what this node has accepted (monotonic) ------------------------

EMPTY_RECORD = {'manifest_sha256': None, 'signed_body_sha256': None, 'revocation_sequence': 0,
                'revocation_sha256': None, 'revoked': []}


def read_record(path, cluster, node, *, required=False):
    """What this node accepted. Created at enrollment; once an identity exists, a missing
    record is refused (it would make the node forget revocations and its configuration).
    A record restored from an older copy cannot be told apart: no trusted monotonic counter."""
    path = Path(path)
    if not path.exists():
        if required:
            raise CustodyError('custody record missing for an enrolled identity: refused')
        return dict(EMPTY_RECORD)
    doc = json.loads(path.read_text(encoding='utf-8'))
    if doc.get('format') != RECORD_FORMAT:
        raise CustodyError('unsupported custody record')
    return json.loads(dpapi_unprotect(base64.b64decode(doc['blob'], validate=True), _entropy('record', cluster, node)))


def write_record(path, cluster, node, record):
    blob = dpapi_protect(canonical(record), _entropy('record', cluster, node), 'nexus-v2700 custody record')
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as out:
        out.write(json.dumps({'format': RECORD_FORMAT, 'blob': base64.b64encode(blob).decode('ascii')}))
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)


# --- enrollment ----------------------------------------------------------------------

def _digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class Operator:
    """Issues invitations and approves enrollments explicitly. Holds only its own private key."""

    def __init__(self, identity, cluster, members):
        self.identity, self.cluster = identity, cluster
        self.members = tuple(sorted(set(members)))
        self.config = config_id(cluster, self.members)
        self._issued, self._used = {}, set()
        self.approvals, self.requests = {}, {}
        self.revoked = []          # cumulative history
        self.registry_sha256 = None

    @classmethod
    def resume(cls, identity, cluster, members, root):
        """Rebuild operator state from its own signed manifest and registry (after a restart).

        Invitations issued before the restart are not carried over: they become unusable.
        """
        op = cls(identity, cluster, members)
        root = Path(root)
        if (root / MANIFEST).exists():
            doc = verify_custody_manifest(json.loads((root / MANIFEST).read_text(encoding='utf-8')),
                                          cluster, op.members, identity.public_key)
            op.approvals = dict(doc['approvals'])
        path = root / REVOCATIONS
        if path.exists():
            data = path.read_bytes()
            reg = json.loads(data.decode('utf-8'))
            body = {k: v for k, v in reg.items() if k != 'sig'}
            if not verify_ed25519(identity.public_key, _REVOCATION + canonical(body), reg.get('sig')) \
                    or (body.get('cluster'), body.get('config')) != (cluster, op.config) \
                    or body.get('sequence') != len(body.get('revoked') or ()):
                raise CustodyError('revocation registry on disk is not this operator\'s')
            op.revoked = list(body['revoked'])
            op.registry_sha256 = hashlib.sha256(data).hexdigest()
        return op

    @property
    def public_key(self):
        return self.identity.public_key

    def invite(self, node):
        if node not in self.members:
            raise CustodyError('not a member of this configuration')
        body = {'cluster': self.cluster, 'members': list(self.members), 'config': self.config, 'node': node,
                'nonce': secrets.token_hex(16), 'operator': self.public_key}
        self._issued[body['nonce']] = node
        return {**body, 'sig': self.identity.sign(_INVITE + canonical(body))}

    def verify_request(self, req):
        """Authenticity, invitation and possession. Does not approve."""
        fields = {'invitation', 'cluster', 'config', 'node', 'public_key', 'x25519_public_key', 'possession', 'sig'}
        if not isinstance(req, dict) or set(req) != fields:
            raise CustodyError('invalid enrollment request')
        inv = req['invitation']
        body = {k: v for k, v in inv.items() if k != 'sig'} if isinstance(inv, dict) else None
        if body is None or not verify_ed25519(self.public_key, _INVITE + canonical(body), inv.get('sig')):
            raise CustodyError('invitation not issued by this operator')
        if self._issued.get(body.get('nonce')) != req['node'] or body.get('node') != req['node']:
            raise CustodyError('invitation not issued for this node')
        if body['nonce'] in self._used:
            raise CustodyError('invitation already used')
        if (req['cluster'], req['config']) != (self.cluster, self.config):
            raise CustodyError('request for another cluster or configuration')
        if not _hex32(req['public_key']) or not _hex32(req['x25519_public_key']):
            raise CustodyError('invalid public keys')
        if req['public_key'] in {r['public_key'] for r in self.revoked} \
                or req['x25519_public_key'] in {r['x25519_public_key'] for r in self.revoked}:
            raise CustodyError('revoked identity cannot re-enroll')
        if not verify_ed25519(req['public_key'], _possession_statement(self.cluster, req['node'], req['public_key']),
                              req['possession']):
            raise CustodyError('proof of possession invalid')
        signed = {k: v for k, v in req.items() if k != 'sig'}
        if not verify_ed25519(req['public_key'], _REQUEST + canonical(signed), req['sig']):
            raise CustodyError('enrollment request signature invalid')
        if req['node'] in self.approvals and self.approvals[req['node']]['public_key'] != req['public_key']:
            raise CustodyError('member already enrolled with another key: replacement needs a new '
                               'configuration generation (not implemented)')
        return True

    def approve(self, req):
        """Explicit, authenticated decision to admit this identity into this configuration."""
        self.verify_request(req)
        self._used.add(req['invitation']['nonce'])
        body = {'cluster': self.cluster, 'config': self.config, 'node': req['node'],
                'public_key': req['public_key'], 'x25519_public_key': req['x25519_public_key'],
                'request_sha256': _digest(req)}
        self.approvals[req['node']], self.requests[req['node']] = {**body, 'sig': self.identity.sign(
            _APPROVAL + canonical(body))}, req
        return self.approvals[req['node']]

    def manifest_body(self, fingerprints, transport=None):
        """Generation-1 manifest body in the existing v2 format, once every member is approved."""
        from nexus.compute.quorum_certificate import Manifest as IdentityManifest
        if set(self.approvals) != set(self.members):
            raise CustodyError(f'members not approved: {sorted(set(self.members) - set(self.approvals))}')
        pairs = {}
        for node, fps in fingerprints.items():
            for peer, fp in fps.items():
                pairs.setdefault(tuple(sorted((node, peer))), set()).add(fp)
        expected = {tuple(sorted((a, b))) for a in self.members for b in self.members if a < b}
        if set(pairs) != expected or any(len(v) != 1 for v in pairs.values()):
            raise CustodyError('pair key fingerprints missing or inconsistent between members')
        keys = {m: self.approvals[m]['public_key'] for m in self.members}
        idm = IdentityManifest(self.cluster, self.members, 'ed25519', keys)
        if transport is not None and transport not in TRANSPORTS:
            raise CustodyError('unknown transport')
        extra = {} if transport is None else {'transport': transport}
        return {**extra, 'format': FORMAT, 'version': 2, 'cluster': self.cluster, 'members': list(self.members),
                'config': self.config, 'pair_keys': sorted(fp for v in pairs.values() for fp in v),
                'parent': None, 'generation': 1, 'identity_config': idm.digest, 'public_keys': idm.public_keys,
                'possession': {m: self.requests[m]['possession'] for m in self.members},
                'custody': CUSTODY, 'operator_public_key': self.public_key,
                'x25519_public_keys': {m: self.approvals[m]['x25519_public_key'] for m in self.members},
                'approvals': {m: self.approvals[m] for m in self.members}}

    def write_manifest(self, root, body, signatures):
        from nexus.compute.quorum_certificate import Ed25519Scheme, Manifest as IdentityManifest
        doc = {**body, 'signatures': dict(sorted(signatures.items()))}
        idm = IdentityManifest(self.cluster, self.members, 'ed25519', body['public_keys'])
        verify_custody_manifest(doc, self.cluster, self.members, self.public_key)
        _verify_signed_manifest(doc, self.cluster, Ed25519Scheme(), idm)   # every member signed
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        with open(root / MANIFEST, 'x', encoding='utf-8') as out:
            json.dump(doc, out, sort_keys=True, indent=1)
            out.flush()
            os.fsync(out.fileno())
        return doc

    def revoke(self, root, node, reason):
        """Append a revocation to the signed, hash-chained registry (history kept)."""
        approval = self.approvals.get(node)
        if approval is None:
            raise CustodyError('unknown member')
        path = Path(root) / REVOCATIONS
        current = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        if current != self.registry_sha256:
            raise CustodyError('revocation registry on disk differs from the last one issued: not overwritten')
        if approval['public_key'] in {r['public_key'] for r in self.revoked}:
            raise CustodyError('already revoked')
        self.revoked.append({'node': node, 'public_key': approval['public_key'],
                             'x25519_public_key': approval['x25519_public_key'], 'reason': reason,
                             'sequence': len(self.revoked) + 1})
        body = {'format': REVOCATION_FORMAT, 'cluster': self.cluster, 'config': self.config,
                'sequence': len(self.revoked), 'previous_sha256': self.registry_sha256,
                'revoked': list(self.revoked)}
        data = json.dumps({**body, 'sig': self.identity.sign(_REVOCATION + canonical(body))},
                          sort_keys=True, indent=1).encode('utf-8')
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, path)
        self.registry_sha256 = hashlib.sha256(data).hexdigest()
        return body


def check_invitation(invitation, cluster, node, operator_public_key):
    body = {k: v for k, v in invitation.items() if k != 'sig'} if isinstance(invitation, dict) else {}
    if body.get('operator') != operator_public_key \
            or not verify_ed25519(operator_public_key, _INVITE + canonical(body), invitation.get('sig')):
        raise CustodyError('invitation not signed by the pinned operator')
    if (body.get('cluster'), body.get('node')) != (cluster, node) \
            or body.get('config') != config_id(cluster, body.get('members') or ['?']):
        raise CustodyError('invitation for another cluster, node or configuration')
    return body


def enrollment_request(identity, invitation):
    """Node side: answer a genuine invitation from the pinned operator for this node only."""
    body = check_invitation(invitation, identity.cluster, identity.node, identity.admin_public_key)
    req = {'invitation': invitation, 'cluster': identity.cluster, 'config': body['config'], 'node': identity.node,
           'public_key': identity.public_key, 'x25519_public_key': identity.x25519_public_key,
           'possession': identity.sign(_possession_statement(identity.cluster, identity.node, identity.public_key))}
    return {**req, 'sig': identity.sign(_REQUEST + canonical(req))}


def verify_custody_manifest(doc, cluster, members, operator_public_key):
    """Operator approvals for every member, bound to this configuration and to the manifest keys."""
    members = tuple(sorted(set(members)))
    config = config_id(cluster, members)
    if not isinstance(doc, dict) or doc.get('custody') != CUSTODY or doc.get('operator_public_key') != operator_public_key:
        raise CustodyError('manifest not issued under this operator')
    if (doc.get('cluster'), doc.get('members'), doc.get('config')) != (cluster, list(members), config):
        raise CustodyError('manifest for another cluster or configuration')
    if 'transport' in doc and doc['transport'] not in TRANSPORTS:
        raise CustodyError('manifest requires an unknown transport')
    approvals, xkeys, keys = doc.get('approvals') or {}, doc.get('x25519_public_keys') or {}, doc.get('public_keys') or {}
    if set(approvals) != set(members) or set(xkeys) != set(members) or set(keys) != set(members):
        raise CustodyError('every member needs an operator approval')
    for m in members:
        a = approvals[m]
        body = {k: v for k, v in a.items() if k != 'sig'} if isinstance(a, dict) else {}
        if (body.get('cluster'), body.get('config'), body.get('node'), body.get('public_key'),
                body.get('x25519_public_key')) != (cluster, config, m, keys[m], xkeys[m]) \
                or not verify_ed25519(operator_public_key, _APPROVAL + canonical(body), a.get('sig')):
            raise CustodyError(f'approval for {m} missing, invalid or for other keys')
    if len(set(xkeys.values())) != len(members):
        raise CustodyError('members must not share a transport key')
    return doc


def pair_fingerprints(identity, members, x25519_public_keys):
    config = config_id(identity.cluster, members)
    return {p: key_fingerprint(identity.pair_key(config, p, x25519_public_keys[p]))
            for p in sorted(set(members)) if p != identity.node}


def sign_manifest_body(identity, members, body, record_path=None):
    """Node side: sign only a manifest that admits exactly our own keys under our pinned operator."""
    verify_custody_manifest(body, identity.cluster, members, identity.admin_public_key)
    if body['public_keys'].get(identity.node) != identity.public_key \
            or body['x25519_public_keys'].get(identity.node) != identity.x25519_public_key:
        raise CustodyError('manifest does not carry this node\'s keys')
    if not verify_ed25519(identity.public_key, _possession_statement(identity.cluster, identity.node,
                                                                     identity.public_key),
                          body['possession'].get(identity.node)):
        raise CustodyError('manifest possession entry is not ours')
    record = None
    if record_path is not None:
        record = read_record(record_path, identity.cluster, identity.node, required=True)
        if record['manifest_sha256'] or record.get('signed_body_sha256') not in (None, _digest(body)):
            raise CustodyError('this node already signed or accepted a configuration: no second one signed')
    fps = pair_fingerprints(identity, members, body['x25519_public_keys'])
    if not set(fps.values()) <= set(body['pair_keys']):
        raise CustodyError('manifest pair keys do not match our derivation')
    if record is not None:
        write_record(record_path, identity.cluster, identity.node, {**record, 'signed_body_sha256': _digest(body)})
    return identity.sign(_document_statement('manifest', body))


# --- revocations ---------------------------------------------------------------------

def load_revocations(root, identity, members, record):
    """Verify the registry against the pinned operator and the node's record (never backwards)."""
    path = Path(root) / REVOCATIONS
    if not path.exists():
        if record['revocation_sequence']:
            raise CustodyError('revocation registry missing although revocations were seen: rollback refused')
        return [], record
    data = path.read_bytes()
    doc = json.loads(data.decode('utf-8'))
    body = {k: v for k, v in doc.items() if k != 'sig'}
    if not verify_ed25519(identity.admin_public_key, _REVOCATION + canonical(body), doc.get('sig')):
        raise CustodyError('revocation registry not signed by the pinned operator')
    if (body.get('format'), body.get('cluster'), body.get('config')) != \
            (REVOCATION_FORMAT, identity.cluster, config_id(identity.cluster, members)):
        raise CustodyError('revocation registry for another cluster or configuration')
    revoked = body.get('revoked')
    if type(body.get('sequence')) is not int or not isinstance(revoked, list) or body['sequence'] != len(revoked) \
            or [r.get('sequence') for r in revoked] != list(range(1, len(revoked) + 1)):
        raise CustodyError('malformed revocation registry')
    sha = hashlib.sha256(data).hexdigest()
    if body['sequence'] < record['revocation_sequence'] or \
            (body['sequence'] == record['revocation_sequence'] and sha != record['revocation_sha256']):
        raise CustodyError('older or different revocation registry: rollback refused')
    if not set(record['revoked']) <= {r['public_key'] for r in revoked}:
        raise CustodyError('revocation history shortened: refused')
    if body['sequence'] == record['revocation_sequence'] + 1 and record['revocation_sha256'] \
            and body.get('previous_sha256') != record['revocation_sha256']:
        raise CustodyError('revocation registry does not chain to the one this node saw')
    return revoked, {**record, 'revocation_sequence': body['sequence'], 'revocation_sha256': sha,
                     'revoked': sorted({r['public_key'] for r in revoked})}


class RevocationAwareWire(PairwiseWire):
    """PairwiseWire that identifies and refuses revoked peers."""

    def __init__(self, keyring, guard, revoked_nodes):
        super().__init__(keyring, guard)
        self.revoked_nodes = set(revoked_nodes)

    pending = None  # the RPC's pending table, so a refused request is not left in it

    def seal(self, recipient, kind, body):
        if recipient in self.revoked_nodes:
            if self.pending is not None and isinstance(body, dict):
                self.pending.pop(body.get('request_id'), None)
            raise AuthError('revoked identity: not sending')
        return super().seal(recipient, kind, body)

    def open(self, raw, *, expected_kind=None):
        packet = super().open(raw, expected_kind=expected_kind)
        if packet['sender'] in self.revoked_nodes:
            raise AuthError(f'revoked identity: {packet["sender"]}')
        return packet


# --- startup -------------------------------------------------------------------------

def open_custody_member(root, keystore, record_path, cluster, members, node, engine_source=None):
    """Recover this node's own identity, verify manifest, approvals and revocations, then open."""
    from nexus.compute.consensus_engine import DEFAULT_SOURCE
    from nexus.compute.consensus_loopback import open_member
    root, members = Path(root), tuple(sorted(set(members)))
    identity = load_keystore(keystore, cluster, node)
    try:
        manifest_bytes = (root / MANIFEST).read_bytes()
        manifest = json.loads(manifest_bytes.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise CustodyError('no valid cluster manifest') from exc
    verify_custody_manifest(manifest, cluster, members, identity.admin_public_key)
    record = read_record(record_path, cluster, node, required=True)
    sha = hashlib.sha256(manifest_bytes).hexdigest()
    if record['manifest_sha256'] not in (None, sha):
        raise CustodyError('manifest differs from the one this node accepted: substitute keys refused')
    body = {k: v for k, v in manifest.items() if k != 'signatures'}
    if record.get('signed_body_sha256') not in (None, _digest(body)):
        raise CustodyError('manifest differs from the configuration this node signed')
    revoked, record = load_revocations(root, identity, members, record)
    revoked_keys = {r['public_key'] for r in revoked}
    if identity.public_key in revoked_keys:
        raise CustodyError('this node\'s identity is revoked')
    if manifest['public_keys'].get(node) != identity.public_key:
        raise CustodyError('local identity is not the enrolled identity of this node')
    config = config_id(cluster, members)
    ring = Keyring(node, cluster, members,
                   {p: identity.pair_key(config, p, manifest['x25519_public_keys'][p]) for p in members if p != node},
                   identity._verifier)
    engine, rpc, idm, info = open_member(root, cluster, members, ring, public_keys=manifest['public_keys'],
                                         identity=(identity.signer, identity.public_key),
                                         engine_source=engine_source or DEFAULT_SOURCE)
    if info['manifest_sha256'] != sha:
        raise CustodyError('manifest changed during startup')
    revoked_nodes = {m for m in members if manifest['public_keys'][m] in revoked_keys}
    wire = RevocationAwareWire(ring, ReplayGuard(root / f'{node}.replay.db'), revoked_nodes)
    bind_rpc(rpc, wire)
    wire.pending = rpc._pending
    write_record(record_path, cluster, node, {**record, 'manifest_sha256': sha})
    info = {**info, 'transport': manifest.get('transport', 'pairwise-hmac/plaintext'),
            'public_key': identity.public_key, 'x25519_public_key': identity.x25519_public_key,
            'revoked_members': sorted(revoked_nodes), 'revocation_sequence': record['revocation_sequence']}
    return identity, engine, rpc, idm, wire, info


# --- member process (stdin/stdout) ------------------------------------------------------

def secret_forms(identity, extra=()):
    forms = []
    for seed in (*identity._seeds, identity._verifier, *extra):
        forms += [seed, seed.hex().encode(), seed.hex().upper().encode(), base64.b64encode(seed)]
    return forms


def scan_for_secrets(identity, paths, retries=40, extra=()):
    """Files holding any form of this node's private keys; nothing unread is silently passed.

    On Windows a file being replaced or a SQLite journal can be briefly locked:
    such reads are retried; a file that disappears no longer holds anything;
    a file still unreadable is reported in ``unreadable``.
    """
    import time
    forms, found, unreadable = secret_forms(identity, extra), [], []
    for path in paths:
        path = Path(path)
        for f in ([path] if path.is_file() else sorted(path.rglob('*'))):
            for attempt in range(retries):
                try:
                    if f.is_file() and any(x in f.read_bytes() for x in forms):
                        found.append(str(f))
                    break
                except FileNotFoundError:
                    break
                except PermissionError:
                    if attempt == retries - 1:
                        unreadable.append(str(f))
                    time.sleep(0.05)
    return {'found': found, 'unreadable': unreadable}


def custody_setup(cfg, stdin, reply):
    """Setup phase of a custody member: enroll, report fingerprints, sign the manifest, open.

    The configuration line carries no key. Returns (member, info, log) after
    ``open``, or (None, None, None) if the launcher goes away.
    """
    from nexus.compute.consensus_loopback import MemberProcess, make_log
    cluster, node, members = cfg['cluster'], cfg['node'], tuple(sorted(cfg['members']))
    keystore, record_path, root = Path(cfg['keystore']), Path(cfg['record']), Path(cfg['root'])
    log = make_log(cfg['log'], node)
    reply({'ok': True, 'stage': 'setup', 'pid': os.getpid(), 'has_identity': keystore.exists()})
    for line in stdin:
        cmd = json.loads(line)
        op = cmd.get('op')
        try:
            if op == 'enroll':
                check_invitation(cmd['invitation'], cluster, node, cmd['operator_public_key'])  # before any key
                if record_path.exists():
                    # Never reset what this node accepted (manifest pin, revocations seen).
                    raise CustodyError('custody record already exists for this node: no new identity')
                identity = create_keystore(keystore, cluster, node, cmd['operator_public_key'])
                write_record(record_path, cluster, node, dict(EMPTY_RECORD))
                log({'event': 'identity', 'detail': 'generated locally', 'public_key': identity.public_key})
                result = enrollment_request(identity, cmd['invitation'])
            elif op == 'request':
                # New request from an existing identity that has not joined any configuration yet.
                identity = load_keystore(keystore, cluster, node)
                record = read_record(record_path, cluster, node, required=True)
                if record['manifest_sha256'] or record.get('signed_body_sha256'):
                    raise CustodyError('identity already bound to a configuration')
                result = enrollment_request(identity, cmd['invitation'])
            elif op == 'identity':
                identity = load_keystore(keystore, cluster, node)
                result = {'public_key': identity.public_key, 'x25519_public_key': identity.x25519_public_key}
            elif op == 'pair_fingerprints':
                result = pair_fingerprints(load_keystore(keystore, cluster, node), members, cmd['x25519_public_keys'])
            elif op == 'sign_manifest':
                result = sign_manifest_body(load_keystore(keystore, cluster, node), members, cmd['body'], record_path)
            elif op == 'open':
                identity, engine, rpc, idm, wire, info = open_custody_member(root, keystore, record_path,
                                                                             cluster, members, node)
                timing = cfg.get('timing', {})
                encrypted = info['transport'] == SESSION_TRANSPORT
                transport_cls = None
                if encrypted:
                    from nexus.compute.encrypted_transport import EncryptedTransport
                    transport_cls = EncryptedTransport
                member = MemberProcess(engine, rpc, idm, signer=identity.signer, log=log,
                                       timeout=timing.get('timeout', 0.8),
                                       election_timeout=tuple(timing.get('election_timeout', (1.0, 2.0))),
                                       heartbeat=timing.get('heartbeat', 0.25), transport=transport_cls)
                if encrypted:
                    # Session identities are the manifest's Ed25519 keys; revoked members are refused.
                    member.transport.configure_session(identity.signer, config_id(cluster, members),
                                                       idm.public_keys, lambda: frozenset(wire.revoked_nodes))
                    member.extra_ops['wire_log'] = lambda _cmd: [[d, p, raw.hex()] for d, p, raw
                                                                 in member.transport.wire_log]

                def reload_revocations(_cmd):
                    record = read_record(record_path, cluster, node)
                    revoked, record = load_revocations(root, identity, members, record)
                    keys = {r['public_key'] for r in revoked}
                    write_record(record_path, cluster, node, record)
                    if identity.public_key in keys:
                        # Our own identity was revoked: stop taking part at once.
                        wire.revoked_nodes = set(members) - {node}
                        member.transport.disconnect()
                        log({'event': 'revoked', 'detail': 'own identity revoked: stopped'})
                    else:
                        wire.revoked_nodes = {m for m in members if idm.public_keys[m] in keys}
                    return {'revoked_members': sorted(wire.revoked_nodes),
                            'sequence': record['revocation_sequence'], 'self_revoked': identity.public_key in keys}

                def scan(cmd_):  # seeds, verifier key and the derived pair keys
                    return scan_for_secrets(identity, cmd_['paths'], extra=wire.keyring._peer.values())

                member.extra_ops.update({'revocations': reload_revocations, 'scan_secret': scan})
                log({'event': 'identity', 'detail': 'recovered from protected keystore',
                     'public_key': identity.public_key})
                return member, info, log
            elif op == 'shutdown':
                reply({'ok': True, 'result': True})
                return None, None, None
            else:
                raise CustodyError(f'unknown setup op {op!r}')
            reply({'ok': True, 'result': result})
        except Exception as exc:
            if op == 'open':
                raise
            reply({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
    return None, None, None
