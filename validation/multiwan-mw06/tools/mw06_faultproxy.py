"""MW06 controlled-interruption TCP proxy (LAB ONLY, loopback only).

Sits between the client and a REAL MW05E server and applies, per accepted connection, the next action of a fault
plan. Faults are injected on real TCP sockets; this is a local emulation of link failures, NOT physical evidence.

Actions:
  pass                 forward both directions
  refuse               close the client socket at once, nothing forwarded (request provably not delivered)
  drop_request         read the client's request, close without forwarding (request lost on the way)
  blackhole            accept and never answer nor forward until the client gives up (outage / stalled link)
  drop_response        forward the request, read the server's answer and close WITHOUT delivering it
                       (the critical case: executed on the server, answer lost on the way back)
  delay:<ms>           forward after <ms> on the response path (latency spike)
  outage:<s>           all connections during <s> seconds are blackholed (link down), then pass again
"""

import socket
import struct
import threading
import time


def _recv_frame(s):
    hdr = b""
    while len(hdr) < 4:
        c = s.recv(4 - len(hdr))
        if not c:
            raise ConnectionError("eof")
        hdr += c
    n = struct.unpack("!I", hdr)[0]
    if n > 16 * 1024 * 1024:
        raise ValueError("frame too large")
    body = b""
    while len(body) < n:
        c = s.recv(min(65536, n - len(body)))
        if not c:
            raise ConnectionError("eof")
        body += c
    return hdr + body


class FaultProxy:
    def __init__(self, upstream_port, plan=None, upstream_host="127.0.0.1", listen_host="127.0.0.1"):
        if listen_host not in ("127.0.0.1", "::1"):
            raise ValueError("the fault proxy listens on loopback only")
        self.up = (upstream_host, int(upstream_port))
        self.plan = list(plan or [])
        self.log = []
        self.lock = threading.Lock()
        self.outage_until = 0.0
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind((listen_host, 0))
        self.srv.listen(32)
        self.port = self.srv.getsockname()[1]
        self.stop_ev = threading.Event()
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def set_plan(self, plan):
        with self.lock:
            self.plan = list(plan)

    def start_outage(self, seconds):
        with self.lock:
            self.outage_until = time.monotonic() + seconds

    def _next(self):
        with self.lock:
            if time.monotonic() < self.outage_until:
                return "blackhole"
            act = self.plan.pop(0) if self.plan else "pass"
            if act.startswith("outage:"):
                self.outage_until = time.monotonic() + float(act.split(":", 1)[1])
                return "blackhole"
            return act

    def _loop(self):
        while not self.stop_ev.is_set():
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            act = self._next()
            with self.lock:
                self.log.append(act)
            threading.Thread(target=self._handle, args=(c, act), daemon=True).start()

    def _handle(self, c, act):
        u = None
        try:
            c.settimeout(120)
            if act == "refuse":
                c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # RST
                return
            req = _recv_frame(c)
            if act == "drop_request":
                return
            if act == "blackhole":
                self.stop_ev.wait(120)  # hold until the client times out and closes
                return
            u = socket.create_connection(self.up, timeout=10)
            u.settimeout(300)
            u.sendall(req)
            resp = _recv_frame(u)
            if act == "drop_response":
                return
            if act.startswith("delay:"):
                time.sleep(float(act.split(":", 1)[1]) / 1000.0)
            c.sendall(resp)
        except (OSError, ValueError, ConnectionError):
            pass
        finally:
            for s in (c, u):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass

    def close(self):
        self.stop_ev.set()
        try:
            self.srv.close()
        except OSError:
            pass
