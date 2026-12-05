"""Isolated authenticated request/response bridge for the experimental engine.

No sockets, background timers, or production runtime integration. A caller
must transport returned bytes to the named peer without altering them.
"""
import secrets
import threading
from dataclasses import dataclass

from nexus_consensus_wire import ConsensusWire, WireError


class RPCError(ValueError):
    pass


@dataclass(frozen=True)
class Pending:
    peer: str
    request_kind: str
    term: int
    maximum_index: int


class ConsensusRPC:
    REQUESTS = {'vote_request': 'vote_response', 'append_request': 'append_response'}

    def __init__(self, engine, secret):
        self.engine = engine
        self.wire = ConsensusWire(engine.node_id, engine.members, secret)
        self._pending = {}
        self._lock = threading.RLock()

    def _request(self, peer, kind, payload, maximum_index=0):
        if peer == self.engine.node_id or peer not in self.engine.members:
            raise RPCError('invalid remote peer')
        with self._lock:
            rid = secrets.token_hex(16)
            term = payload['term']
            if type(term) is not int or term < 0:
                raise RPCError('invalid term')
            self._pending[rid] = Pending(peer, kind, term, maximum_index)
            return self.wire.seal(peer, kind, {'request_id': rid, **payload})

    def vote_request(self, peer):
        with self.engine._lock:
            if self.engine.role != 'CANDIDATE':
                raise RPCError('not a candidate')
            index, last_term = self.engine.last_position()
            payload = dict(term=self.engine.state['term'], candidate=self.engine.node_id,
                           last_index=index, last_term=last_term)
            return self._request(peer, 'vote_request', payload)

    def append_request(self, peer, prev_index=0):
        with self.engine._lock:
            if self.engine.role != 'LEADER':
                raise RPCError('not a leader')
            log = self.engine.state['log']
            if type(prev_index) is not int or not 0 <= prev_index <= len(log):
                raise RPCError('invalid previous index')
            payload = dict(term=self.engine.state['term'], leader=self.engine.node_id,
                           prev_index=prev_index,
                           prev_term=log[prev_index-1]['term'] if prev_index else 0,
                           entries=log[prev_index:], leader_commit=self.engine.state['commit_index'])
            return self._request(peer, 'append_request', payload, len(log))

    def receive_request(self, raw):
        packet = self.wire.open(raw)
        kind, sender, body = packet['kind'], packet['sender'], packet['body']
        if kind not in self.REQUESTS:
            raise RPCError('not a request')
        if not isinstance(body.get('request_id'), str) or len(body['request_id']) != 32:
            raise RPCError('invalid request id')
        rid = body['request_id']
        if kind == 'vote_request':
            if set(body) != {'request_id', 'term', 'candidate', 'last_index', 'last_term'} or body['candidate'] != sender:
                raise RPCError('invalid vote request identity or schema')
            granted = self.engine.request_vote(term=body['term'], candidate=sender,
                                               last_index=body['last_index'], last_term=body['last_term'])
            result = {'granted': granted}
        else:
            if set(body) != {'request_id', 'term', 'leader', 'prev_index', 'prev_term', 'entries', 'leader_commit'} or body['leader'] != sender:
                raise RPCError('invalid append request identity or schema')
            granted = self.engine.append_entries(term=body['term'], leader=sender,
                                                 prev_index=body['prev_index'], prev_term=body['prev_term'],
                                                 entries=body['entries'], leader_commit=body['leader_commit'])
            result = {'success': granted, 'index': body['prev_index'] + len(body['entries']) if granted else 0}
        return self.wire.seal(sender, self.REQUESTS[kind],
                              {'request_id': rid, 'term': self.engine.state['term'], **result})

    def receive_response(self, raw):
        packet = self.wire.open(raw)
        kind, sender, body = packet['kind'], packet['sender'], packet['body']
        rid = body.get('request_id')
        if not isinstance(rid, str):
            raise RPCError('missing correlation id')
        with self._lock:
            pending = self._pending.get(rid)
            if pending is None or pending.peer != sender or self.REQUESTS[pending.request_kind] != kind:
                raise RPCError('unsolicited or mismatched response')
            if pending.request_kind == 'vote_request':
                if set(body) != {'request_id', 'term', 'granted'} or type(body['granted']) is not bool:
                    raise RPCError('invalid vote response')
            else:
                if (set(body) != {'request_id', 'term', 'success', 'index'}
                        or type(body['success']) is not bool or type(body['index']) is not int
                        or not 0 <= body['index'] <= pending.maximum_index):
                    raise RPCError('invalid append response')
            if type(body['term']) is not int or body['term'] < 0:
                raise RPCError('invalid response term')
            del self._pending[rid]
            if body['term'] > self.engine.state['term']:
                self.engine._step_down(body['term'])
                return False
            if body['term'] != pending.term or body['term'] != self.engine.state['term']:
                return False
            if pending.request_kind == 'vote_request':
                return self.engine.record_vote(voter=sender, term=body['term'], granted=body['granted'])
            if not body['success']:
                return False
            return self.engine.acknowledge(follower=sender, term=body['term'], index=body['index'])
