"""Experimental authenticated consensus envelope; no network listeners.

Authenticates JSON messages with per-cluster shared key. Replay protection is
in-memory and MUST NOT be treated as crash-safe or production authorization.
"""
import hashlib
import hmac
import json
import secrets
import threading
from collections import deque


class WireError(ValueError):
    pass


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (TypeError, ValueError) as exc:
        raise WireError('invalid JSON payload') from exc


class ConsensusWire:
    """Authenticated messages for an isolated consensus simulation."""

    def __init__(self, node_id, members, secret, *, replay_capacity=4096):
        self.members = frozenset(members)
        if (not isinstance(node_id, str) or node_id not in self.members
                or not self.members or any(not isinstance(m, str) or not m for m in self.members)):
            raise WireError('invalid membership')
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise WireError('secret must be at least 32 bytes')
        if type(replay_capacity) is not int or replay_capacity < 1:
            raise WireError('invalid replay capacity')
        self.node_id = node_id
        self._secret = secret
        self._capacity = replay_capacity
        self._seen = set()
        self._order = deque()
        self._lock = threading.Lock()

    def seal(self, recipient, kind, body):
        if recipient not in self.members or not isinstance(kind, str) or not kind or not isinstance(body, dict):
            raise WireError('invalid message')
        packet = {'version': 1, 'sender': self.node_id, 'recipient': recipient,
                  'kind': kind, 'nonce': secrets.token_hex(16), 'body': body}
        packet['mac'] = hmac.new(self._secret, _canonical(packet), hashlib.sha256).hexdigest()
        return _canonical(packet)

    def open(self, raw, *, expected_kind=None):
        if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
            raise WireError('invalid frame')
        try:
            packet = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError) as exc:
            raise WireError('malformed frame') from exc
        if not isinstance(packet, dict) or set(packet) != {'version', 'sender', 'recipient', 'kind', 'nonce', 'body', 'mac'}:
            raise WireError('invalid envelope')
        if (type(packet['version']) is not int or packet['version'] != 1
                or packet['sender'] not in self.members or packet['recipient'] != self.node_id
                or not isinstance(packet['kind'], str) or not packet['kind']
                or not isinstance(packet['body'], dict)
                or not isinstance(packet['nonce'], str) or len(packet['nonce']) != 32
                or any(c not in '0123456789abcdef' for c in packet['nonce'])
                or not isinstance(packet['mac'], str) or len(packet['mac']) != 64):
            raise WireError('invalid envelope fields')
        if expected_kind is not None and packet['kind'] != expected_kind:
            raise WireError('unexpected message type')
        signed = {k: v for k, v in packet.items() if k != 'mac'}
        expected = hmac.new(self._secret, _canonical(signed), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, packet['mac']):
            raise WireError('authentication failed')
        key = (packet['sender'], packet['nonce'])
        with self._lock:
            if key in self._seen:
                raise WireError('replayed message')
            self._seen.add(key)
            self._order.append(key)
            if len(self._order) > self._capacity:
                self._seen.remove(self._order.popleft())
        return packet
