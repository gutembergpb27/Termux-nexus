"""Authenticated, encrypted sessions for the loopback consensus transport (experimental).

One fresh session per TCP connection (the transport carries one request and
its reply per connection). SIGMA-style handshake:

    I -> R  hello : {config, sender I, recipient R, ephemeral X25519 e_I, nonce_I}
    R -> I  accept: {config, sender R, recipient I, ephemeral X25519 e_R, nonce_R,
                     sig_R = Ed25519_R(domain || "responder" || th)}
    I -> R  data  : {sig_I = Ed25519_I(domain || "initiator" || th), ct = AEAD(k_IR, request)}
    R -> I  reply : {ct = AEAD(k_RI, reply)}

    th          = SHA-256(domain || canonical(hello) || canonical(accept without sig))
    k_IR, k_RI  = HKDF-SHA256(X25519(e_I, e_R), salt = config digest, info = domain || th)

Identities are the Ed25519 keys pinned in the signed cluster manifest. Each
session key encrypts exactly one message (nonce 0 is never reused); the
transcript hash is the associated data. Ephemeral private keys live only for
the connection, so recorded traffic stays confidential if long-term keys are
later exposed (forward secrecy). Primitives come from the audited
``cryptography`` package: X25519, Ed25519, HKDF-SHA256, ChaCha20-Poly1305.

Inside the session the existing PairwiseWire frame is unchanged (pairwise
HMAC, configuration digest, durable replay window): consensus and replay
protection are exactly those of the plaintext pilot. When the manifest
requires this transport there is no negotiation and no plaintext fallback:
anything that is not a valid session gets no reply. Identities are visible
on the wire (no identity hiding); message sizes and timing are not hidden.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import time

from nexus.compute.consensus_auth import canonical
from nexus.compute.consensus_loopback import LOOPBACK, LoopbackTransport, read_frame
from nexus.compute.node_custody import SESSION_TRANSPORT, verify_ed25519  # noqa: F401 (re-exported)
_DOMAIN = b'nexus-v2700/transport-session/v1\0'
_SIG_R = b'responder\0'
_SIG_I = b'initiator\0'
_NONCE = bytes(12)          # each key is used for exactly one message
HELLO = {'v', 'type', 'config', 'sender', 'recipient', 'ephemeral', 'nonce'}
ACCEPT = HELLO | {'sig'}


class SessionError(ValueError):
    pass


def _prims():
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return x25519, ChaCha20Poly1305, HKDF, hashes, serialization, InvalidTag


def _hex(value, chars):
    return isinstance(value, str) and len(value) == chars and all(c in '0123456789abcdef' for c in value)


def _parse(raw, fields, kind):
    try:
        msg = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise SessionError(f'malformed {kind}') from exc
    if not isinstance(msg, dict) or set(msg) != fields or msg.get('type') != kind or msg.get('v') != 1:
        raise SessionError(f'not a session {kind}')
    if raw != canonical(msg):
        raise SessionError(f'non-canonical {kind}')
    return msg


def _ephemeral():
    x25519, _, _, _, ser, _ = _prims()
    private = x25519.X25519PrivateKey.generate()
    return private, private.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex()


def _keys(private, peer_hex, config, th):
    x25519, _, HKDF, hashes, _, _ = _prims()
    try:
        shared = private.exchange(x25519.X25519PublicKey.from_public_bytes(bytes.fromhex(peer_hex)))
    except ValueError as exc:  # low-order point: all-zero shared secret refused
        raise SessionError('ephemeral key rejected') from exc
    okm = HKDF(hashes.SHA256(), 64, salt=bytes.fromhex(config), info=_DOMAIN + th).derive(shared)
    return okm[:32], okm[32:]


def _transcript(hello, accept_body):
    return hashlib.sha256(_DOMAIN + canonical(hello) + canonical(accept_body)).digest()


def _seal(key, plaintext, th):
    _, AEAD, *_ = _prims()
    return base64.b64encode(AEAD(key).encrypt(_NONCE, plaintext, th)).decode('ascii')


def _open(key, ct, th):
    _, AEAD, _, _, _, InvalidTag = _prims()
    try:
        return AEAD(key).decrypt(_NONCE, base64.b64decode(ct, validate=True), th)
    except (InvalidTag, ValueError, TypeError) as exc:
        raise SessionError('ciphertext authentication failed') from exc


class Initiator:
    """Client side of one session: hello -> finish(accept, request) -> open_reply(reply)."""

    def __init__(self, signer, node, peer, config, public_keys):
        if peer == node or peer not in public_keys:
            raise SessionError('unknown peer')
        self.signer, self.node, self.peer, self.config, self.public_keys = signer, node, peer, config, public_keys
        self._eph, eph_pub = _ephemeral()
        self.hello_msg = {'v': 1, 'type': 'hello', 'config': config, 'sender': node, 'recipient': peer,
                          'ephemeral': eph_pub, 'nonce': os.urandom(16).hex()}
        self._k_ir = self._k_ri = self._th = None
        self._state = 'hello'

    def hello(self):
        return canonical(self.hello_msg)

    def finish(self, accept_raw, request):
        if self._state != 'hello':
            raise SessionError('session already used')
        self._state = 'sent'
        acc = _parse(accept_raw, ACCEPT, 'accept')
        if (acc['config'], acc['sender'], acc['recipient']) != (self.config, self.peer, self.node) \
                or not _hex(acc['ephemeral'], 64) or not _hex(acc['nonce'], 32):
            raise SessionError('accept for another session, peer or configuration')
        body = {k: v for k, v in acc.items() if k != 'sig'}
        th = _transcript(self.hello_msg, body)
        if not verify_ed25519(self.public_keys[self.peer], _DOMAIN + _SIG_R + th, acc['sig']):
            raise SessionError('responder authentication failed')
        self._k_ir, self._k_ri = _keys(self._eph, acc['ephemeral'], self.config, th)
        self._eph, self._th = None, th   # the ephemeral private key is dropped as soon as it is used
        return canonical({'v': 1, 'type': 'data', 'sig': self.signer._sign(_DOMAIN + _SIG_I + th),
                          'ct': _seal(self._k_ir, request, th)})

    def open_reply(self, reply_raw):
        if self._state != 'sent':
            raise SessionError('no request sent')
        self._state = 'done'
        msg = _parse(reply_raw, {'v', 'type', 'ct'}, 'reply')
        return _open(self._k_ri, msg['ct'], self._th)


class Responder:
    """Server side of one session: accept(hello) -> open_data(data) -> seal_reply(reply)."""

    def __init__(self, signer, node, config, public_keys, refused=frozenset()):
        self.signer, self.node, self.config, self.public_keys = signer, node, config, public_keys
        self.refused = refused
        self.peer = None
        self._state = 'new'

    def accept(self, hello_raw):
        if self._state != 'new':
            raise SessionError('session already used')
        self._state = 'accepted'
        hello = _parse(hello_raw, HELLO, 'hello')
        if hello['config'] != self.config or hello['recipient'] != self.node:
            raise SessionError('hello for another node or configuration')
        if hello['sender'] not in self.public_keys or hello['sender'] == self.node:
            raise SessionError('hello from an unknown identity')
        if hello['sender'] in self.refused:
            raise SessionError(f'revoked identity: {hello["sender"]}')
        if not _hex(hello['ephemeral'], 64) or not _hex(hello['nonce'], 32):
            raise SessionError('invalid hello fields')
        eph, eph_pub = _ephemeral()
        body = {'v': 1, 'type': 'accept', 'config': self.config, 'sender': self.node, 'recipient': hello['sender'],
                'ephemeral': eph_pub, 'nonce': os.urandom(16).hex()}
        self._th = _transcript(hello, body)
        self._k_ir, self._k_ri = _keys(eph, hello['ephemeral'], self.config, self._th)
        self.peer = hello['sender']
        return canonical({**body, 'sig': self.signer._sign(_DOMAIN + _SIG_R + self._th)})

    def open_data(self, data_raw):
        if self._state != 'accepted':
            raise SessionError('no session accepted')
        self._state = 'opened'
        msg = _parse(data_raw, {'v', 'type', 'sig', 'ct'}, 'data')
        if not verify_ed25519(self.public_keys[self.peer], _DOMAIN + _SIG_I + self._th, msg['sig']):
            raise SessionError('initiator authentication failed')
        return _open(self._k_ir, msg['ct'], self._th)

    def seal_reply(self, reply):
        if self._state != 'opened':
            raise SessionError('no request opened')
        self._state = 'done'
        return canonical({'v': 1, 'type': 'reply', 'ct': _seal(self._k_ri, reply, self._th)})


class EncryptedTransport(LoopbackTransport):
    """LoopbackTransport whose every connection is an authenticated, encrypted session.

    Mandatory: plaintext consensus frames are never sent nor accepted.
    """

    session_config = None  # (signer, config, public_keys, refused_nodes callable), set by ``configure_session``

    def configure_session(self, signer, config, public_keys, refused):
        self.session_config = (signer, config, dict(public_keys), refused)
        self.wire_log = []   # bytes written to sockets (bounded), for evidence that payloads are encrypted

    def _note(self, direction, peer, data):
        self.wire_log.append((direction, peer, data))
        del self.wire_log[:-64]

    def serve(self, conn):
        signer, config, keys, refused = self.session_config
        deadline = time.monotonic() + 2 * self.timeout
        responder = Responder(signer, self.node, config, keys, refused())
        try:
            hello = read_frame(conn, deadline, self.tcp.MAX_FRAME)
            accept = responder.accept(hello)
            conn.settimeout(self.timeout)
            self.tcp.send_frame(conn, accept)
            self._note('out', responder.peer, accept)
            request = responder.open_data(read_frame(conn, deadline, self.tcp.MAX_FRAME))
        except SessionError as exc:
            self.record('rejected', f'session: {exc}')
            return
        except (OSError, ValueError) as exc:
            self.record('rejected', f'frame: {type(exc).__name__}')
            return
        self.record('session', 'established', peer=responder.peer)
        reply = self.process(request)          # the unchanged PairwiseWire + RPC path
        if reply is None:
            return
        try:
            sealed = responder.seal_reply(reply)
            conn.settimeout(self.timeout)
            self.tcp.send_frame(conn, sealed)
            self._note('out', responder.peer, sealed)
            self.record('replied', 'encrypted')
        except (OSError, ValueError) as exc:
            self.record('reply-failed', type(exc).__name__)

    def exchange(self, peer, raw):
        """Coordinator callback over an encrypted session. Any failure: None or an exception, never an ACK."""
        signer, config, keys, refused = self.session_config
        with self._lock:
            addr = self._peers.get(peer)
        if self.disconnected or addr is None:
            self.record('not-sent', 'disconnected' if self.disconnected else 'unknown peer address', peer=peer)
            return None
        if peer in refused():
            self.record('not-sent', 'revoked identity', peer=peer)
            return None
        self.captured.append((peer, raw))
        initiator = Initiator(signer, self.node, peer, config, keys)
        try:
            with socket.create_connection(addr, timeout=self.timeout, source_address=(LOOPBACK, 0)) as conn:
                deadline = time.monotonic() + 2 * self.timeout
                hello = initiator.hello()
                self.tcp.send_frame(conn, hello)
                self._note('out', peer, hello)
                data = initiator.finish(read_frame(conn, deadline, self.tcp.MAX_FRAME), raw)
                self.tcp.send_frame(conn, data)
                self._note('out', peer, data)
                self.record('sent', 'encrypted', peer=peer)
                return initiator.open_reply(read_frame(conn, deadline, self.tcp.MAX_FRAME))
        except SessionError as exc:
            self.record('exchange-failed', f'session: {exc}', peer=peer)
            raise
        except (OSError, ValueError) as exc:
            self.record('exchange-failed', f'encrypted: {type(exc).__name__}', peer=peer)
            raise
