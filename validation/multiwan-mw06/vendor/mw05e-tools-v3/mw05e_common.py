"""MW05E shared helpers (LAB ONLY, never part of the Nexus runtime). Standard library only; runs on Windows and Termux.

Secrets: read from the environment variable MW05E_SECRET (removed from the environment right after reading) or typed
at a hidden prompt. Never written, never printed (only a one-way 16-hex fingerprint, so both devices can confirm they
hold the same secret).
"""

import getpass
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time

SCHEMA = "nexus-mw05e/1"
COMPONENTS = ["nexus_protocol.py", "nexus_transport.py", "nexus_distributed_core.py",
              "nexus/compute/transport_executor.py", "nexus/compute/task_worker.py",
              "nexus/compute/task_completion.py", "nexus/compute/handlers.py", "nexus/compute/task_queue.py",
              "nexus/compute/task.py"]
EXPECTED_COMMIT = "d783a863d7b1ac5db88922726606e75c5d17c4fb"
_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b|\[?[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){3,}\]?(?::\d+)?")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_json(obj):
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def read_secret(env="MW05E_SECRET"):
    s = os.environ.pop(env, None)
    if s is None:
        s = getpass.getpass("MW05E HMAC secret (hidden input): ")
    s = s.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", s):
        sys.exit("secret must be 64 lowercase hex characters (generate one with mw05e_secret.py new)")
    if len(set(s)) < 10:  # audit v3 #16: refuse obviously low-entropy values such as 000...0
        sys.exit("secret looks low-entropy: generate a new one with mw05e_secret.py new")
    return s


def payload_sha(name, task_payload):
    return sha256_json({"name": name, "task_payload": task_payload})


def fingerprint(secret):
    return hmac.new(secret.encode("utf-8"), b"mw05e-fingerprint-v1", hashlib.sha256).hexdigest()[:16]


def redact(text):
    return _IP_RE.sub("<redacted>", str(text))


def free_mib():
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                                                                               ("t", "a", "tp", "ap", "tv", "av", "x")]
            m = MS(); m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.a // (1024 * 1024)
        with open("/proc/meminfo") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1]) // 1024
    except Exception:  # noqa: BLE001
        return None
    return None


def provenance(repo):
    def git(*a):
        try:
            return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, timeout=30).stdout.strip()
        except Exception:  # noqa: BLE001
            return None
    blobs = {}
    ls = git("ls-files", "-s", *COMPONENTS) or ""
    for ln in ls.splitlines():
        if "\t" in ln:
            blobs[ln.split("\t")[1]] = ln.split()[1]
    comps = {}
    for c in COMPONENTS:
        raw = open(os.path.join(repo, c), "rb").read()
        lf = raw.replace(b"\r\n", b"\n")
        comps[c] = {"sha256_raw": hashlib.sha256(raw).hexdigest(), "sha256_lf": hashlib.sha256(lf).hexdigest(),
                    "git_blob_index": blobs.get(c),
                    "git_blob_of_lf": hashlib.sha1(b"blob %d\x00" % len(lf) + lf).hexdigest(), "crlf_lines": raw.count(b"\r\n")}
    return {"commit": git("rev-parse", "HEAD"), "git_status_porcelain": git("status", "--porcelain"),
            "core_autocrlf": git("config", "--get", "core.autocrlf"), "components": comps,
            "python": sys.version.split()[0], "platform": sys.platform}


class Evidence:
    """Append-only JSONL evidence file, created exclusively, flushed and fsynced per record."""

    def __init__(self, path):
        import threading
        self.f = open(path, "x", encoding="utf-8", newline="\n")  # LF on every platform (audit v3 #6)
        self.t0 = time.perf_counter_ns()
        self.path = path
        self.lock = threading.Lock()  # several server threads write (audit v1 N3)

    def write(self, rec):
        rec = dict(rec)
        rec.setdefault("t_mono_ms", round((time.perf_counter_ns() - self.t0) / 1e6, 3))
        rec.setdefault("utc", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        line = json.dumps(rec, sort_keys=True, default=str) + "\n"
        with self.lock:
            self.f.write(line)
            self.f.flush()
            os.fsync(self.f.fileno())

    def close(self):
        self.f.close()


def write_manifest(directory):
    """SHA256SUMS (LF, relative paths) for every file under directory except the manifest itself; returns its sha."""
    lines = []
    for root, _, files in os.walk(directory):
        for name in files:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, directory).replace(os.sep, "/")
            if rel == "SHA256SUMS":
                continue
            with open(p, "rb") as f:
                lines.append(f"{hashlib.sha256(f.read()).hexdigest()} *{rel}")
    path = os.path.join(directory, "SHA256SUMS")
    with open(path, "x", encoding="ascii", newline="\n") as f:
        f.write("\n".join(sorted(lines, key=lambda s: s.split("*", 1)[1])) + "\n")
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
