"""Single lab entry point for the experimental consensus engine.

The original engine (outside the lab, read only) lacks two Raft commit rules;
``load_engine_class`` returns it wrapped with both. Lab components that read
or sign consensus state call ``require_commit_safety`` and refuse anything
else. ``load_original_engine_class`` exists only to reproduce the defects.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import threading

DEFAULT_SOURCE = Path(r'C:\Nexus-v31-auditoria\nexus_consensus_engine.py')

_modules = {}
_lock = threading.Lock()


class UnsafeEngineError(RuntimeError):
    pass


def load_original_module(source=DEFAULT_SOURCE):
    """Load the original module once per path, without writing bytecode next to it."""
    source = Path(source).resolve()
    with _lock:
        if source not in _modules:
            if not source.is_file():
                raise FileNotFoundError(source)
            saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True
            try:
                spec = importlib.util.spec_from_file_location('nexus_v2700_consensus_engine_original', source)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = saved
            module.SafeConsensusEngine = with_commit_safety_fixes(module.ConsensusEngine)
            _modules[source] = module
        return _modules[source]


def load_engine_class(source=DEFAULT_SOURCE):
    """The engine class every lab path must use."""
    return load_original_module(source).SafeConsensusEngine


def load_original_engine_class(source=DEFAULT_SOURCE):
    """Defective original, for defect reproduction only; rejected by lab components."""
    return load_original_module(source).ConsensusEngine


_FIXED_METHODS = ('start_election', 'append_entries', '_step_down')


def require_commit_safety(engine_or_cls):
    """Refuse engines lacking the fixes, including subclasses that override them.

    Guards against accidental misuse, not against deliberately malicious code.
    """
    cls = engine_or_cls if isinstance(engine_or_cls, type) else type(engine_or_cls)
    if not getattr(cls, 'COMMIT_SAFETY', False) or not all(
            getattr(getattr(cls, name, None), '_commit_safety', False) for name in _FIXED_METHODS):
        raise UnsafeEngineError('consensus engine without commit safety fixes: use load_engine_class()')
    return engine_or_cls


def with_commit_safety_fixes(engine_cls):
    """Subclass of an engine class applying two Raft commit rules it lacks.

    1. Leader: ``match_index`` is reset whenever a new term is started. The
       original keeps acknowledgements from earlier terms, so a re-elected
       leader can count them and over-commit.
    2. Follower: commit index advances to at most the last entry carried by
       this AppendEntries (``prev_index + len(entries)``), not the follower's
       whole log, which may hold unshared stale entries.

    Callers must still acknowledge ``prev_index + len(entries)`` (as the
    existing ConsensusRPC does); ``acknowledge`` trusts the index it is given.
    """
    class CommitSafety(engine_cls):
        COMMIT_SAFETY = True

        def append_entries(self, *, term, leader, prev_index, prev_term, entries, leader_commit):
            if type(prev_index) is int and type(leader_commit) is int and isinstance(entries, list):
                leader_commit = min(leader_commit, prev_index + len(entries))
            return super().append_entries(term=term, leader=leader, prev_index=prev_index,
                                          prev_term=prev_term, entries=entries, leader_commit=leader_commit)

        def _step_down(self, term):
            # The original RPC calls _step_down without the engine lock; its
            # read-modify-write of ``state`` could then interleave with a locked
            # operation and persist an older term. The lock is reentrant, so
            # engine-internal callers that already hold it are unaffected.
            with self._lock:
                return super()._step_down(term)

        def start_election(self):
            # Every leadership begins here, and acknowledge() ignores candidates,
            # so resetting once per new term voids all earlier acknowledgements.
            with self._lock:
                result = super().start_election()
                self.match_index = {self.node_id: len(self.state['log'])}
                return result

    for name in _FIXED_METHODS:
        getattr(CommitSafety, name)._commit_safety = True
    CommitSafety.__name__ = f'{engine_cls.__name__}WithCommitSafety'
    CommitSafety.__qualname__ = CommitSafety.__name__
    return CommitSafety
