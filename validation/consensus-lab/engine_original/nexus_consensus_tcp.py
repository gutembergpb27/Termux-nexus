"""Loopback-only, opt-in TCP adapter for experimental consensus RPC.

One request per connection; no production runtime integration or scheduling.
Transport authentication is provided by ConsensusRPC's HMAC envelope, NOT TLS.
"""
import socket
import socketserver
import struct
import threading

from nexus_consensus_rpc import ConsensusRPC

MAX_FRAME = 1024 * 1024


class TCPLinkError(ValueError):
    pass


def _read_exact(sock, length):
    chunks = []
    while length:
        data = sock.recv(length)
        if not data:
            raise TCPLinkError('truncated TCP frame')
        chunks.append(data)
        length -= len(data)
    return b''.join(chunks)


def receive_frame(sock):
    (length,) = struct.unpack('!I', _read_exact(sock, 4))
    if not 0 < length <= MAX_FRAME:
        raise TCPLinkError('invalid frame length')
    return _read_exact(sock, length)


def send_frame(sock, data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_FRAME:
        raise TCPLinkError('invalid frame size')
    sock.sendall(struct.pack('!I', len(data)) + data)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(self.server.request_timeout)
        try:
            raw = receive_frame(self.request)
            reply = self.server.rpc.receive_request(raw)
            send_frame(self.request, reply)
        except (OSError, ValueError):
            # Fail closed: never issue an unauthenticated success response.
            return


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class LoopbackConsensusTCP:
    """Explicitly starts/stops a loopback-only experimental listener."""

    def __init__(self, rpc, *, timeout=2.0):
        if not isinstance(rpc, ConsensusRPC):
            raise TypeError('ConsensusRPC required')
        if not isinstance(timeout, (float, int)) or timeout <= 0:
            raise ValueError('invalid timeout')
        self.rpc = rpc
        self.timeout = timeout
        self._server = None
        self._thread = None

    def __enter__(self):
        if self._server is not None:
            raise RuntimeError('already started')
        self._server = _Server(('127.0.0.1', 0), _Handler)
        self._server.rpc = self.rpc
        self._server.request_timeout = self.timeout
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def address(self):
        if self._server is None:
            raise RuntimeError('not running')
        return self._server.server_address

    def exchange(self, request, *, timeout=None):
        host, port = self.address
        with socket.create_connection((host, port), timeout=timeout or self.timeout) as sock:
            sock.settimeout(timeout or self.timeout)
            send_frame(sock, request)
            return receive_frame(sock)

    def __exit__(self, exc_type, exc, tb):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join(timeout=5)
            self._server = None
            self._thread = None
