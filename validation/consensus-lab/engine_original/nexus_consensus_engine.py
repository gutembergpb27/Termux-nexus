"""V2700 experimental consensus engine. Not wired to production network.

Fixed membership, durable term/vote/log/commit, Raft-style vote and append
handlers. Authentication, timers, transport and application are external.
"""
import json
import os
import tempfile
import threading
from pathlib import Path


class ConsensusError(RuntimeError):
    pass


class ConsensusEngine:
    def __init__(self, path, node_id, members):
        self.path = Path(path)
        self.node_id = node_id
        self.members = tuple(sorted(set(members)))
        if not isinstance(node_id, str) or not node_id or not self.members or node_id not in self.members or any(not isinstance(x, str) or not x for x in self.members):
            raise ValueError('invalid fixed membership')
        self.majority = len(self.members) // 2 + 1
        self._lock = threading.RLock()
        self.state = dict(term=0, voted_for=None, log=[], commit_index=0, members=list(self.members), node_id=self.node_id)
        self.role = 'FOLLOWER'
        self.votes = set()
        self.match_index = {node_id: 0}
        self._poisoned = False
        if self.path.exists():
            with self.path.open(encoding='utf-8-sig') as f:
                self.state = json.load(f)
            self._validate(self.state)
            if self.state['members'] != list(self.members) or self.state['node_id'] != self.node_id:
                raise ConsensusError('persisted membership or node identity mismatch')
        self.match_index[node_id] = len(self.state['log'])

    def _validate(self, s):
        if not isinstance(s, dict) or set(s) != {'term', 'voted_for', 'log', 'commit_index', 'members', 'node_id'}:
            raise ConsensusError('invalid state schema')
        if s['members'] != list(self.members) or s['node_id'] != self.node_id:
            raise ConsensusError('membership or node identity mismatch')
        if type(s['term']) is not int or s['term'] < 0 or type(s['commit_index']) is not int:
            raise ConsensusError('invalid indices')
        if s['voted_for'] is not None and (not isinstance(s['voted_for'], str) or s['voted_for'] not in self.members):
            raise ConsensusError('invalid vote')
        if not isinstance(s['log'], list) or not 0 <= s['commit_index'] <= len(s['log']):
            raise ConsensusError('invalid log')
        prev = 0
        for e in s['log']:
            if not isinstance(e, dict) or set(e) != {'term', 'command'} or type(e['term']) is not int or not 0 <= e['term'] <= s['term'] or e['term'] < prev:
                raise ConsensusError('invalid entry')
            prev = e['term']
            if not isinstance(e['command'], dict):
                raise ConsensusError('command must be a JSON object')

    def _write(self, s):
        if self._poisoned:
            raise ConsensusError('state requires restart after uncertain write')
        self._validate(s)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix='.nexus-consensus-', dir=self.path.parent)
        replaced = False
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(s, f, sort_keys=True, separators=(',', ':'), allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)
            replaced = True
            if os.name != 'nt':
                dfd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            self.state = s
        except Exception:
            if replaced:
                self._poisoned = True
            raise
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _check_member(self, peer):
        if peer not in self.members:
            raise ConsensusError('peer outside fixed membership')

    def _step_down(self, term):
        if type(term) is not int or term < 0:
            raise ValueError('invalid term')
        if term > self.state['term']:
            self._write({**self.state, 'term': term, 'voted_for': None})
            self.role = 'FOLLOWER'
            self.votes.clear()

    def last_position(self):
        log = self.state['log']
        return len(log), (log[-1]['term'] if log else 0)

    def start_election(self):
        with self._lock:
            self._write({**self.state, 'term': self.state['term'] + 1, 'voted_for': self.node_id})
            self.role = 'CANDIDATE'
            self.votes = {self.node_id}
            if len(self.votes) >= self.majority:
                self.role = 'LEADER'
            index, term = self.last_position()
            return dict(term=self.state['term'], candidate=self.node_id, last_index=index, last_term=term)

    def request_vote(self, *, term, candidate, last_index, last_term):
        with self._lock:
            self._check_member(candidate)
            self._step_down(term)
            if term < self.state['term']:
                return False
            if any(type(v) is not int or v < 0 for v in (last_index, last_term)):
                raise ValueError('invalid log position')
            own_index, own_term = self.last_position()
            up_to_date = (last_term, last_index) >= (own_term, own_index)
            if not up_to_date or self.state['voted_for'] not in (None, candidate):
                return False
            if self.state['voted_for'] != candidate:
                self._write({**self.state, 'voted_for': candidate})
            return True

    def record_vote(self, *, voter, term, granted):
        with self._lock:
            self._check_member(voter)
            self._step_down(term)
            if type(granted) is not bool:
                raise ValueError('granted must be boolean')
            if voter == self.node_id:
                raise ConsensusError('self vote must be recorded by start_election')
            if term != self.state['term'] or self.role != 'CANDIDATE' or not granted:
                return False
            self.votes.add(voter)
            if len(self.votes) >= self.majority:
                self.role = 'LEADER'
            return self.role == 'LEADER'

    def propose(self, command):
        with self._lock:
            if self.role != 'LEADER' or not isinstance(command, dict):
                raise ConsensusError('leader and object command required')
            log = self.state['log'] + [dict(term=self.state['term'], command=command)]
            self._write({**self.state, 'log': log})
            self.match_index[self.node_id] = len(log)
            return len(log)

    def append_entries(self, *, term, leader, prev_index, prev_term, entries, leader_commit):
        with self._lock:
            self._check_member(leader)
            self._step_down(term)
            if term < self.state['term']:
                return False
            if any(type(x) is not int or x < 0 for x in (prev_index, prev_term, leader_commit)) or not isinstance(entries, list):
                raise ValueError('invalid append request')
            # A candidate must not remain leader/candidate after accepting a
            # valid AppendEntries from the leader in the same term.
            log = self.state['log']
            if prev_index > len(log) or (prev_index and log[prev_index - 1]['term'] != prev_term):
                return False
            if prev_index == 0 and prev_term != 0:
                return False
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {'term', 'command'}:
                    raise ValueError('invalid replicated entry')
                if type(entry['term']) is not int or not 0 <= entry['term'] <= term or not isinstance(entry['command'], dict):
                    raise ValueError('invalid replicated entry')
            # Keep the matching prefix, truncate only at the first conflict,
            # then append the leader's suffix. Do not truncate on heartbeats.
            candidate = list(log)
            for offset, entry in enumerate(entries):
                pos = prev_index + offset
                if pos < len(candidate):
                    if candidate[pos] == entry:
                        continue
                    if pos < self.state['commit_index']:
                        return False
                    candidate = candidate[:pos]
                candidate.extend(entries[offset:])
                break
            commit = max(self.state['commit_index'], min(leader_commit, len(candidate)))
            self._write({**self.state, 'log': candidate, 'commit_index': commit})
            self.role = 'FOLLOWER'
            self.votes.clear()
            return True

    def acknowledge(self, *, follower, term, index):
        with self._lock:
            self._check_member(follower)
            self._step_down(term)
            if self.role != 'LEADER' or term != self.state['term']:
                return False
            if type(index) is not int or not 0 <= index <= len(self.state['log']):
                raise ValueError('invalid acknowledgement index')
            self.match_index[follower] = max(index, self.match_index.get(follower, 0))
            # Raft: only commit entries from the leader's current term via majority.
            for n in range(len(self.state['log']), self.state['commit_index'], -1):
                if self.state['log'][n-1]['term'] != self.state['term']:
                    continue
                if sum(self.match_index.get(m, 0) >= n for m in self.members) >= self.majority:
                    self._write({**self.state, 'commit_index': n})
                    break
            return self.state['commit_index'] >= index

    def committed(self):
        with self._lock:
            return list(self.state['log'][:self.state['commit_index']])
