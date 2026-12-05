"""Opt-in, manually ticked consensus coordination; not wired to Nexus runtime.

Caller owns scheduling and transport. Failures cannot imply an ACK. The
coordinator only calls authenticated ConsensusRPC methods, never applies jobs.
"""
import random
import threading
import time


class ConsensusCoordinator:
    def __init__(self, rpc, exchange, *, election_timeout=(0.6, 1.2), heartbeat_interval=0.15,
                 clock=None, random_source=None):
        if not callable(exchange):
            raise TypeError('exchange must be callable')
        if (len(election_timeout) != 2 or not all(type(x) in (int, float) and x > 0 for x in election_timeout)
                or election_timeout[0] > election_timeout[1]):
            raise ValueError('invalid election timeout')
        if type(heartbeat_interval) not in (int, float) or not 0 < heartbeat_interval < election_timeout[0]:
            raise ValueError('invalid heartbeat interval')
        self.rpc = rpc
        self.engine = rpc.engine
        self.exchange = exchange
        self.clock = clock or time.monotonic
        self.random_source = random_source or random.uniform
        self.election_timeout = election_timeout
        self.heartbeat_interval = heartbeat_interval
        self._lock = threading.RLock()
        self._next_index = {peer: len(self.engine.state['log']) + 1 for peer in self.engine.members if peer != self.engine.node_id}
        self._last_heartbeat = self.clock()
        self._deadline = 0
        self._reset_deadline()

    def _reset_deadline(self):
        self._deadline = self.clock() + self.random_source(*self.election_timeout)

    def observe_leader_contact(self):
        """Only call after authenticated, accepted AppendEntries at the receiver."""
        with self._lock:
            self._reset_deadline()

    def _send(self, peer, kind, *, prev_index=0):
        try:
            raw = (self.rpc.vote_request(peer) if kind == 'vote'
                   else self.rpc.append_request(peer, prev_index=prev_index))
            response = self.exchange(peer, raw)
            if response is None:
                return None
            return self.rpc.receive_response(response)
        except (OSError, ConnectionError, TimeoutError, ValueError):
            return None

    def tick(self):
        """Perform one bounded coordination round. No threads are spawned."""
        with self._lock:
            now = self.clock()
            if self.engine.role == 'LEADER':
                if now - self._last_heartbeat < self.heartbeat_interval:
                    return self.engine.role
                self._last_heartbeat = now
                self.replicate_once()
            elif now >= self._deadline:
                self.engine.start_election()
                self._reset_deadline()
                if self.engine.role == 'CANDIDATE':
                    for peer in self._next_index:
                        self._send(peer, 'vote')
                        if self.engine.role != 'CANDIDATE':
                            break
                if self.engine.role == 'LEADER':
                    self._next_index = {peer: len(self.engine.state['log']) + 1 for peer in self._next_index}
                    self._last_heartbeat = now - self.heartbeat_interval
            return self.engine.role

    def replicate_once(self):
        """One bounded round; back off conflicting follower log indices."""
        with self._lock:
            if self.engine.role != 'LEADER':
                return False
            for peer in self._next_index:
                if self.engine.role != 'LEADER':
                    break
                prev = self._next_index[peer] - 1
                before = self.engine.match_index.get(peer, 0)
                outcome = self._send(peer, 'append', prev_index=prev)
                after = self.engine.match_index.get(peer, 0)
                if after > before:
                    self._next_index[peer] = after + 1
                elif outcome is False and self.engine.role == 'LEADER':
                    # Conservative backoff. Timeouts also back off, at most one
                    # position per tick, and can only cost extra retransmits.
                    self._next_index[peer] = max(1, self._next_index[peer] - 1)
            return self.engine.role == 'LEADER'
