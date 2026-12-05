"""Opt-in, in-process transport harness for experimental consensus RPC.

This is NOT a production network adapter. It deliberately has no sockets,
background threads, or access to Nexus runtime state.
"""
from dataclasses import dataclass

from nexus_consensus_rpc import ConsensusRPC, RPCError
from nexus_consensus_wire import WireError


@dataclass(frozen=True)
class Exchange:
    delivered: bool
    accepted: bool
    response: bool | None


class LocalConsensusLink:
    """Exercise authenticated RPC exchanges across distinct engines.

    Drop policies model packet loss. A retry creates a new authenticated
    request; the engine's vote/append operations are idempotent where needed.
    """

    def __init__(self, peers):
        if not isinstance(peers, dict) or not peers:
            raise ValueError('peers required')
        self.peers = dict(peers)
        members = set(self.peers)
        for node_id, rpc in self.peers.items():
            if not isinstance(rpc, ConsensusRPC) or rpc.engine.node_id != node_id:
                raise ValueError('invalid node mapping')
            if set(rpc.engine.members) != members:
                raise ValueError('membership mismatch')

    def exchange(self, sender, receiver, kind, *, prev_index=0,
                 drop_request=False, drop_response=False):
        if sender not in self.peers or receiver not in self.peers or sender == receiver:
            raise ValueError('invalid exchange endpoints')
        source, target = self.peers[sender], self.peers[receiver]
        if kind == 'vote':
            raw = source.vote_request(receiver)
        elif kind == 'append':
            raw = source.append_request(receiver, prev_index=prev_index)
        else:
            raise ValueError('unknown exchange kind')
        if drop_request:
            return Exchange(False, False, None)
        reply = target.receive_request(raw)
        if drop_response:
            return Exchange(True, False, None)
        result = source.receive_response(reply)
        return Exchange(True, True, result)
