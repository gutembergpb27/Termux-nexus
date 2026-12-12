"""MW06 loopback smoke test of the server ON THE PHONE (LAB ONLY; runs before the physical experiment).

Starts the extracted, unchanged vendor mw05e_server.py on 127.0.0.1 (random port, temporary state dir, a throw-away
random secret that is never shown or stored), then sends with the vendor SafeClient: one status probe, one echo task,
one 8x8 matrix and one NxN matrix (default 150, timed: tells whether --crash-matrix-n keeps P5 tasks in flight).
The server is always stopped and the temporary directory removed.

Usage: python -I -B physical/termux/smoke_test.py [N]
"""
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VENDOR = os.path.join(PKG, "vendor", "mw05e-tools-v3")
BASE = os.path.join(PKG, "base", "v2700")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 150

tmp = tempfile.mkdtemp(prefix="mw06-smoke-")
secret = secrets.token_hex(32)
env = dict(os.environ, MW05E_SECRET=secret)
srv = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(VENDOR, "mw05e_server.py"), "--repo", BASE,
                        "--bind", "127.0.0.1", "--port", "0", "--state-dir", os.path.join(tmp, "state"),
                        "--evidence", os.path.join(tmp, "server.jsonl"), "--label", "smoke"],
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp)
ok = False
try:
    line = srv.stdout.readline().strip()
    if not line.startswith("PORT "):
        print("SMOKE FAIL: server did not start:", (srv.stderr.read() if srv.poll() is not None else line)[-1500:])
        sys.exit(1)
    sys.path[:0] = [BASE, VENDOR]
    from nexus_protocol import NexusProtocol
    from mw05e_client_lib import SafeClient
    sc = SafeClient(NexusProtocol(secret), "127.0.0.1", int(line.split()[1]), timeout=120.0)
    del secret
    r1 = sc.status("mw06-smoke-probe")
    r2 = sc.submit("echo", {"smoke": 1}, task_id="mw06-smoke-echo")
    r3 = sc.submit("matrix_multiply", {"left": [[1] * 8] * 8, "right": [[2] * 8] * 8}, task_id="mw06-smoke-mm8")
    big = {"left": [[(i + j) % 7 for j in range(N)] for i in range(N)], "right": [[(i * j) % 5 for j in range(N)] for i in range(N)]}
    t = time.monotonic()
    r4 = sc.submit("matrix_multiply", big, task_id=f"mw06-smoke-mm{N}")
    dt = time.monotonic() - t
    got = (r1.get("cls"), r2.get("cls"), r3.get("cls"), r4.get("cls"))
    print("smoke classes:", got)
    print(f"matrix {N}x{N}: {dt:.2f} s on this phone (server_exec_ms={r4.get('server_exec_ms')})")
    if dt < 0.5:
        print(f"  hint: P5 tasks finish fast here; consider a larger -CrashMatrixN on Windows (<= 300)")
    ok = got == ("NOT_RECEIVED", "CONFIRMED", "CONFIRMED", "CONFIRMED")
finally:
    srv.terminate()
    try:
        srv.wait(timeout=15)
    except subprocess.TimeoutExpired:
        srv.kill()
        srv.wait()
    shutil.rmtree(tmp, ignore_errors=True)
print("SMOKE", "PASS" if ok else "FAIL", "(server stopped, temporary state removed)")
sys.exit(0 if ok else 1)
