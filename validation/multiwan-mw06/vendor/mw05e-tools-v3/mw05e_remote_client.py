"""MW05E remote client (Windows side; LAB ONLY). Drives an mw05e_server.py started BY THE OPERATOR on the Android
device (Termux). It never starts anything by itself on the network unless invoked with --authorized-remote-run and a
non-loopback --host; with --host 127.0.0.1 it is a local dry run against a local server.

Records (all in a NEW --out dir; the host address is never written, only "remote"/"loopback"):
  header (provenance, secret fingerprint, RAM), redacted Tailscale path before/after each block (Windows CLI, if any),
  every attempt with connect/wait/total times, outcome class, correlation result, server instance and exec time.
Blocks: warmup (5, excluded), latency (n per kind, interleaved, 1-2 s pacing with jitter), consecutive vs spaced,
negative controls (5 each), timeout->status resolution, duplicate/conflict, optional idle series and optional
operator-driven server restart (interactive prompt; the operator stops/starts the Termux PROCESS, never the network).

Usage: python -I -B mw05e_remote_client.py --repo <worktree> --host <addr> --port N --out <NEW dir>
           [--n 100] [--slow-n 150] [--with-idle] [--with-restart] [--authorized-remote-run]
       The secret is typed at a hidden prompt (or MW05E_SECRET for automated local dry runs).
"""

import argparse
import json
import os
import random
import secrets
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mw05e_common as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--host", required=True)
ap.add_argument("--port", type=int, required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--n", type=int, default=100)
ap.add_argument("--slow-n", type=int, default=150, help="matrix size for the timeout block (Android CPU is slower)")
ap.add_argument("--pace", type=float, default=1.0, help="base seconds between latency samples (+ up to 1 s jitter)")
ap.add_argument("--with-idle", action="store_true")
ap.add_argument("--with-restart", action="store_true")
ap.add_argument("--authorized-remote-run", action="store_true")
ap.add_argument("--min-free-mib", type=int, default=300)
ap.add_argument("--restart-n", type=int, default=200, help="matrix size for the restart block (<= server --max-matrix-dim)")
a = ap.parse_args()
import ipaddress  # noqa: E402

try:
    LOOP = ipaddress.ip_address(a.host.strip("[]")).is_loopback  # audit v3 #9: a literal IP only, no DNS names
except ValueError:
    sys.exit("--host must be a literal IP address (loopback for dry runs, or the Tailscale address)")
if not LOOP and not a.authorized_remote_run:
    sys.exit("refusing a non-loopback host without --authorized-remote-run (requires the operator's specific authorization)")
OUT = os.path.abspath(a.out)
if os.path.exists(OUT):
    sys.exit(f"--out must be new: {OUT}")
fm = C.free_mib()
if fm is not None and fm < a.min_free_mib:
    sys.exit(f"BLOCKED_RAM: {fm} MiB free < {a.min_free_mib}")
SECRET = C.read_secret()
os.makedirs(OUT)
EV = C.Evidence(os.path.join(OUT, "client.jsonl"))
sys.path.insert(0, os.path.abspath(a.repo))
from nexus_protocol import NexusProtocol  # noqa: E402
from mw05e_client_lib import SafeClient  # noqa: E402

PROTO = NexusProtocol(SECRET)
EV.write({"event": "header", "schema": C.SCHEMA, "tools_version": "v3", "run": "remote-client",
          "target": "loopback" if LOOP else "remote", "secret_fingerprint": C.fingerprint(SECRET), "free_mib": fm,
          "args": {k: v for k, v in vars(a).items() if k not in ("host", "repo", "out", "port")},  # audit v1 N4 / v3 #10
          "tools_sha256": {f: __import__("hashlib").sha256(open(os.path.join(HERE, f), "rb").read()).hexdigest()
                           for f in sorted(os.listdir(HERE)) if f.endswith(".py")},
          "provenance": {k: v for k, v in C.provenance(os.path.abspath(a.repo)).items()},
          "operator_wan_declaration": C.redact(os.environ.get("MW05E_WAN_DECLARATION", "not declared"))[:200]})
del SECRET
cl = SafeClient(PROTO, a.host, a.port, evidence=EV, timeout=10.0)
TS = shutil.which("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe" if os.path.exists(r"C:\Program Files\Tailscale\tailscale.exe") else None)


def ts_path(label):
    """Redacted Tailscale path class of the peer that owns --host (status --json only: does not perturb the path)."""
    if LOOP or not TS:
        EV.write({"event": "tailscale_path", "label": label, "observable": False}); return
    try:
        d = json.loads(subprocess.run([TS, "status", "--json"], capture_output=True, text=True, timeout=20).stdout)
        peer = next((p for p in (d.get("Peer") or {}).values() if a.host in (p.get("TailscaleIPs") or [])), None)
        EV.write({"event": "tailscale_path", "label": label, "observable": peer is not None,
                  "path": None if peer is None else ("direct" if peer.get("CurAddr") else ("derp" if peer.get("Relay") else "none")),
                  "derp_region": None if peer is None else peer.get("Relay"), "peer_os": None if peer is None else peer.get("OS"),
                  "active": None if peer is None else peer.get("Active")})
    except Exception as e:  # noqa: BLE001
        EV.write({"event": "tailscale_path", "label": label, "observable": False, "error": C.redact(type(e).__name__)})


def matrix(n):
    return {"left": [[(i + j) % 7 for j in range(n)] for i in range(n)], "right": [[(i * j) % 5 for j in range(n)] for i in range(n)]}


summary = {}


def tally(block, r):
    summary.setdefault(block, {}).setdefault(r.get("cls"), 0)
    summary[block][r.get("cls")] += 1


ts_path("before-warmup")
for i in range(5):
    tally("warmup", cl.submit("echo", {"v": i}, scenario="R0-warmup", kind="echo_tiny"))
ts_path("before-latency")
kinds = [("echo_tiny", "echo", {"v": 1}), ("data_transform", "data_transform", {"operation": "sum", "values": list(range(8))}),
         ("matrix_8x8", "matrix_multiply", matrix(8))] * a.n
random.Random(secrets.randbits(32)).shuffle(kinds)
for kind, name, payload in kinds:
    tally("latency", cl.submit(name, payload, scenario="R1-latency", kind=kind))
    time.sleep(a.pace + random.random())
ts_path("after-latency")
for i in range(20):
    tally("consecutive", cl.submit("echo", {"v": i}, scenario="R2-consecutive", kind="echo_tiny"))
for i in range(20):
    time.sleep(1.0)
    tally("spaced", cl.submit("echo", {"v": i}, scenario="R2-spaced-1s", kind="echo_tiny"))
if a.with_idle:
    for gap in (5, 30, 120):
        for i in range(5):
            time.sleep(gap)
            tally(f"idle-{gap}s", cl.submit("echo", {"v": i}, scenario=f"R3-idle-{gap}s", kind="echo_tiny"))
other = NexusProtocol(secrets.token_hex(32))
for i in range(5):
    t = cl.task_envelope(f"r4-tamper-{secrets.token_hex(4)}", "echo", {"v": i}); t["payload"]["task_payload"] = {"v": "x"}
    tally("negative", cl.exchange(t, scenario="R4-negative", kind="tampered"))
    tally("negative", cl.exchange(SafeClient(other, a.host, a.port).task_envelope(f"r4-secret-{secrets.token_hex(4)}", "echo", {"v": i}),
                                  scenario="R4-negative", kind="wrong_secret"))
    tally("negative", cl.exchange(cl.task_envelope(f"r4-exp-{secrets.token_hex(4)}", "echo", {"v": i}, timestamp=time.time() - 120),
                                  scenario="R4-negative", kind="expired"))
    good = cl.task_envelope(f"r4-ok-{secrets.token_hex(4)}", "echo", {"v": i})
    tally("negative-originals", cl.exchange(good, scenario="R4-negative", kind="original"))
    tally("negative", cl.exchange(good, scenario="R4-negative", kind="identical_resend"))
SLOW = matrix(a.slow_n)
r = cl.submit("matrix_multiply", SLOW, scenario="R5-timeout", kind=f"matrix_{a.slow_n}", timeout=0.3)  # read timeout only
tally("timeout-first", r)
res = cl.resolve(r["task_id"], expected_payload_sha=C.payload_sha("matrix_multiply", SLOW), scenario="R5-timeout",
                 attempts=60, pause=1.0)
tally("timeout-resolved", res)
tally("duplicate", cl.submit("matrix_multiply", matrix(a.slow_n), task_id=r["task_id"], scenario="R6-duplicate", kind="resend_same_task_id"))
tally("conflict", cl.submit("echo", {"v": "other"}, task_id=r["task_id"], scenario="R6-duplicate", kind="conflict"))
if a.with_restart:
    BIG = matrix(a.restart_n)  # larger than the timeout block so the task is still running at Ctrl+C (audit v1 S7)
    pend = cl.submit("matrix_multiply", BIG, scenario="R7-restart", kind="pending_before_restart", timeout=0.3)
    input("\nOPERATOR: on Termux press Ctrl+C on the server NOW (stop the PROCESS only), then start it again with the SAME\n"
          "command and SAME --state-dir (new --evidence file name). Press Enter here when it prints PORT again... ")
    EV.write({"event": "operator_restart_confirmed"})
    tally("restart", cl.status(pend["task_id"], scenario="R7-restart", kind="status_after_restart",
                               expected_payload_sha=C.payload_sha("matrix_multiply", BIG)))
    tally("restart", cl.submit("matrix_multiply", BIG, task_id=pend["task_id"], scenario="R7-restart", kind="resend_no_retry"))
    tally("restart", cl.submit("echo", {"v": "after-restart"}, scenario="R7-restart", kind="reconnect"))
ts_path("end")
EV.write({"event": "summary", "classes_by_block": summary, "free_mib_end": C.free_mib()})
EV.close()
print(json.dumps(summary, indent=1, sort_keys=True))
print("manifest:", C.write_manifest(OUT), "out:", OUT)
