"""MW06 package builder (LAB ONLY): deterministic zips for the physical pilot.

  physical/dist/mw06-termux-package.zip   (+ .sha256)  phone side: unchanged MW05E server tools v3, mw06_verify.py,
                                                        the MINIMAL V2700 file set the server imports (relative paths
                                                        preserved under base/v2700), Termux scripts and docs
  physical/dist/mw06-windows-package.zip  (+ .sha256)  PC side: MW06 client tools, unchanged MW05E tools v3, the two
                                                        V2700 protocol files the client imports, Windows scripts, docs

Deterministic: sorted entries, fixed timestamp (1980-01-01), fixed permissions, DEFLATE level 9, raw file bytes.
Each zip carries a SHA256SUMS at its root (format of mw05e_common.write_manifest, so that
`python mw05e_manifest.py verify <extracted dir>` checks it after extraction).

The V2700 set is DERIVED, not hand-written: the server's own imports are executed in an isolated interpreter
(python -I -B) and every module loaded from base/v2700 is packaged. --selftest (default) then extracts the Termux zip
into a temp dir, starts the extracted vendor server there on 127.0.0.1 (fresh random secret, temp state), and sends
one status probe and one echo task with the extracted client library; the server is stopped afterwards.

Usage: python -I -B tools/mw06_package.py [--no-selftest]
"""

import argparse
import hashlib
import io
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BASE = os.path.join(ROOT, "base", "v2700")
VENDOR_REL = "vendor/mw05e-tools-v3"
DIST = os.path.join(ROOT, "physical", "dist")
FIXED_DT = (1980, 1, 1, 0, 0, 0)

SERVER_IMPORTS = """
import os, sys
repo = os.path.abspath(sys.argv[1]); sys.path.insert(0, repo)
import logging; logging.disable(logging.CRITICAL)
from nexus_distributed_core import NexusDistributedCore
from nexus.compute import TaskQueue, TaskWorker
from nexus.compute.handlers import build_default_task_registry
from nexus.compute.task import ComputeTask
from nexus.compute.task_completion import TaskCompletionRegistry
from nexus_protocol import NexusProtocol, ProtocolError, ReplayCache
from nexus_transport import recv_message, send_message
std = set(sys.stdlib_module_names)
for name, m in sorted(sys.modules.items()):
    f = getattr(m, "__file__", None)
    if f and os.path.abspath(f).startswith(repo + os.sep):
        print("REPO", os.path.relpath(os.path.abspath(f), repo).replace(os.sep, "/"))
    elif name.split(".")[0] not in std and f:
        print("THIRDPARTY", name)
"""

SELFTEST_CLIENT = """
import os, sys, time
pkg = sys.argv[1]; port = int(sys.argv[2])
sys.path[:0] = [os.path.join(pkg, "base", "v2700"), os.path.join(pkg, "vendor", "mw05e-tools-v3")]
import mw05e_common as C
from nexus_protocol import NexusProtocol
from mw05e_client_lib import SafeClient
sc = SafeClient(NexusProtocol(C.read_secret()), "127.0.0.1", port, timeout=10.0)
r1 = sc.status("mw06-selftest-probe")
r2 = sc.submit("echo", {"selftest": 1}, task_id="mw06-selftest-echo")
r3 = sc.submit("matrix_multiply", {"left": [[1, 2], [3, 4]], "right": [[5, 6], [7, 8]]}, task_id="mw06-selftest-mm")
print("SELFTEST", r1.get("cls"), r2.get("cls"), r3.get("cls"))
sys.exit(0 if (r1.get("cls"), r2.get("cls"), r3.get("cls")) == ("NOT_RECEIVED", "CONFIRMED", "CONFIRMED") else 1)
"""


def clean_env(secret=None):
    """Minimal environment: interpreter dir + system dir only (no git on PATH: provenance() then records None)."""
    env = {"PATH": os.path.dirname(sys.executable) + os.pathsep + (os.path.join(os.environ.get("SystemRoot", ""), "System32")
                                                                   if os.name == "nt" else "/usr/bin:/bin"),
           "PYTHONUTF8": "1"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    if secret:
        env["MW05E_SECRET"] = secret
    return env


def server_v2700_files():
    cp = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", SERVER_IMPORTS, BASE], capture_output=True, text=True,
                        env=clean_env(), cwd=tempfile.gettempdir())
    if cp.returncode != 0:
        sys.exit("server import trace failed:\n" + cp.stderr[-2000:])
    third = [ln.split()[1] for ln in cp.stdout.splitlines() if ln.startswith("THIRDPARTY")]
    if third:
        sys.exit(f"server imports third-party modules (not available on Termux by default): {third}")
    return sorted(ln.split(None, 1)[1] for ln in cp.stdout.splitlines() if ln.startswith("REPO"))


def vendor_files():
    d = os.path.join(ROOT, *VENDOR_REL.split("/"))
    return sorted(f"{VENDOR_REL}/{f}" for f in os.listdir(d) if f.endswith(".py"))


def read(rel):
    with open(os.path.join(ROOT, *rel.split("/")), "rb") as f:
        data = f.read()
    if rel.endswith(".sh") and b"\r" in data:
        sys.exit(f"{rel} contains CR characters: Termux bash needs LF line endings")
    return data


def build(name, rels):
    rels = sorted(set(rels))
    blobs = {r: read(r) for r in rels}
    sums = "".join(f"{hashlib.sha256(blobs[r]).hexdigest()} *{r}\n" for r in rels).encode("ascii")
    blobs["SHA256SUMS"] = sums
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for r in sorted(blobs):
            zi = zipfile.ZipInfo(r, date_time=FIXED_DT)
            zi.create_system = 3
            zi.external_attr = ((0o100755 if r.endswith(".sh") else 0o100644) & 0xFFFF) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, blobs[r], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    data = buf.getvalue()
    os.makedirs(DIST, exist_ok=True)
    path = os.path.join(DIST, name)
    with open(path, "wb") as f:
        f.write(data)
    h = hashlib.sha256(data).hexdigest()
    with open(path + ".sha256", "w", encoding="ascii", newline="\n") as f:
        f.write(f"{h}  {name}\n")
    return path, h, len(rels)


def selftest(zpath):
    tmp = tempfile.mkdtemp(prefix="mw06-pkgtest-")
    pkg, state = os.path.join(tmp, "pkg"), os.path.join(tmp, "state")
    srv = None
    try:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(pkg)
        chk = subprocess.run([sys.executable, "-I", "-B", os.path.join(pkg, *VENDOR_REL.split("/"), "mw05e_manifest.py"),
                              "verify", pkg], capture_output=True, text=True, env=clean_env())
        print("  extracted manifest:", chk.stdout.strip())
        if chk.returncode:
            return False
        secret = secrets.token_hex(32)
        srv = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(pkg, *VENDOR_REL.split("/"), "mw05e_server.py"),
                                "--repo", os.path.join(pkg, "base", "v2700"), "--bind", "127.0.0.1", "--port", "0",
                                "--state-dir", state, "--evidence", os.path.join(tmp, "server.jsonl"),
                                "--label", "pkg-selftest"],
                               env=clean_env(secret), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp)
        line = srv.stdout.readline().strip()
        if not line.startswith("PORT "):
            print("  server did not start:", srv.stderr.read()[-1500:] if srv.poll() is not None else line)
            return False
        cl = subprocess.run([sys.executable, "-I", "-B", "-c", SELFTEST_CLIENT, pkg, line.split()[1]],
                            env=clean_env(secret), capture_output=True, text=True, timeout=120, cwd=tmp)
        del secret
        print("  loopback start from the extracted package:", (cl.stdout.strip() or cl.stderr[-800:]))
        sm = subprocess.run([sys.executable, "-I", "-B", os.path.join(pkg, "physical", "termux", "smoke_test.py"), "60"],
                            env=clean_env(), capture_output=True, text=True, timeout=180, cwd=tmp)
        print("  extracted smoke_test.py:", sm.stdout.strip().splitlines()[-1] if sm.stdout.strip() else sm.stderr[-800:])
        if sm.returncode:
            return False
        # the extracted tree must still match its manifest (no __pycache__ or other files written into it)
        chk2 = subprocess.run([sys.executable, "-I", "-B", os.path.join(pkg, *VENDOR_REL.split("/"), "mw05e_manifest.py"),
                               "verify", pkg], capture_output=True, text=True, env=clean_env())
        print("  manifest after the run:", chk2.stdout.strip())
        return cl.returncode == 0 and chk2.returncode == 0
    finally:
        if srv is not None:
            srv.terminate()
            try:
                srv.wait(timeout=15)
            except subprocess.TimeoutExpired:
                srv.kill()
                srv.wait()
            for s in (srv.stdout, srv.stderr):
                s.close()
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-selftest", action="store_true")
    a = ap.parse_args()
    v27 = server_v2700_files()
    termux = (vendor_files() + ["tools/mw06_verify.py"] + [f"base/v2700/{r}" for r in v27] +
              ["physical/termux/README_TERMUX_PT.md", "physical/termux/run_server.sh", "physical/termux/run_verify.sh",
               "physical/termux/smoke_test.py", "physical/OPERADOR_MW06_PT.md"])
    windows = (vendor_files() + [f"tools/{f}" for f in ("mw06_physical_client.py", "mw06_adaptive.py",
                                                         "mw06_telemetry.py", "mw06_faultproxy.py", "mw06_verify.py")] +
               ["base/v2700/nexus_protocol.py", "base/v2700/nexus_transport.py",
                "physical/windows/README_WINDOWS_PT.md", "physical/windows/run_client.ps1",
                "physical/windows/zip_evidence.py", "physical/OPERADOR_MW06_PT.md"])
    print(f"V2700 files imported by the server: {len(v27)}")
    ok = True
    for name, rels in (("mw06-termux-package.zip", termux), ("mw06-windows-package.zip", windows)):
        path, h, n = build(name, rels)
        print(f"{name}: {n} files + SHA256SUMS  sha256 {h}")
        if name.startswith("mw06-termux") and not a.no_selftest:
            ok = selftest(path) and ok
            print("  selftest:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
