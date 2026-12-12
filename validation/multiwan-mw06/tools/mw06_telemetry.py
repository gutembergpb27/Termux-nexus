"""MW06 network telemetry (LAB ONLY).

Probe = one authenticated COMPUTE_STATUS for a random, never-submitted task id, sent with the unchanged MW05E
SafeClient. It exercises the real path (Tailscale -> TCP -> framing -> HMAC verify -> signed, correlated answer) and
never executes anything: the server only journals the accepted message id (replay protection) and answers
unknown_task. A probe counts as delivered ONLY when the answer is signed, verified and correlated (NOT_RECEIVED).

Metrics (per window and overall):
  latency   min / p50 / p95 / max / mean of connect+wait (ms) of delivered probes
  jitter    RTT variation, NOT RFC 3550 interarrival jitter (that needs one-way transit times): the RFC 3550
            smoothing J += (|D| - J)/16 applied to successive RTT differences of delivered probes, plus the mean
            absolute successive RTT difference
  loss      1 - delivered/sent (a probe without a verified answer is lost, whatever the cause)
  avail     fraction of fixed windows over the WHOLE observation span (first to last probe, windows without any
            probe count as down) that contain at least one delivered probe; plus the longest interval between
            deliveries, observation boundaries included (an outage bound at probe resolution, which also contains
            the normal probe spacing)

Also: Tailscale path classification (direct vs DERP relay) from `tailscale status --json` (passive) and, optionally,
`tailscale ping` (active, disco-level). Peer addresses are never written; only path class, DERP region code and
latency.
"""

import json
import os
import re
import shutil
import statistics
import subprocess
import time
import uuid


def pctl(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(samples, window_s=10.0):
    """samples: list of {"t": monotonic seconds, "ok": bool, "rtt_ms": float|None}. Pure function (unit-tested)."""
    n = len(samples)
    ok = [s for s in samples if s["ok"]]
    rtts = [s["rtt_ms"] for s in ok]
    j, diffs = 0.0, []
    for a, b in zip(rtts, rtts[1:]):
        d = abs(b - a)
        diffs.append(d)
        j += (d - j) / 16.0
    windows, outage, longest, prev_ok_t = {}, 0.0, 0.0, None
    if samples:
        t0 = samples[0]["t"]
        windows = {w: False for w in range(int((samples[-1]["t"] - t0) // window_s) + 1)}
        for s in samples:
            w = int((s["t"] - t0) // window_s)
            windows[w] = windows[w] or s["ok"]
        for s in samples:
            if s["ok"]:
                if prev_ok_t is not None:
                    longest = max(longest, s["t"] - prev_ok_t)
                prev_ok_t = s["t"]
        first_ok = next((s["t"] for s in samples if s["ok"]), None)
        if prev_ok_t is None:
            longest = samples[-1]["t"] - samples[0]["t"]
        else:
            longest = max(longest, samples[-1]["t"] - prev_ok_t, first_ok - samples[0]["t"])
    r = lambda v: None if v is None else round(v, 3)  # noqa: E731
    return {"sent": n, "delivered": len(ok), "loss": r(1 - len(ok) / n) if n else None,
            "latency_ms": {"min": r(min(rtts)) if rtts else None, "p50": r(pctl(rtts, .5)), "p95": r(pctl(rtts, .95)),
                           "max": r(max(rtts)) if rtts else None, "mean": r(statistics.fmean(rtts)) if rtts else None},
            "jitter_ms": {"rtt_variation_rfc3550_estimator": r(j) if len(rtts) > 1 else None,
                          "mean_abs_successive_diff": r(statistics.fmean(diffs)) if diffs else None},
            "availability": {"window_s": window_s, "windows": len(windows),
                             "windows_up": sum(1 for v in windows.values() if v),
                             "ratio_windows_with_delivery": r(sum(1 for v in windows.values() if v) / len(windows)) if windows else None,
                             "longest_interval_between_deliveries_s": r(longest)}}


def probe(safe_client, *, timeout=5.0):
    """One authenticated status probe. Returns the sample dict (rtt = connect+wait, network only)."""
    tid = "mw06-probe-" + uuid.uuid4().hex[:16]
    t = time.monotonic()
    r = safe_client.exchange(safe_client.status_envelope(tid), timeout=timeout, scenario="telemetry", kind="probe")
    r.pop("_response", None)
    ok = r.get("cls") == "NOT_RECEIVED" and r.get("correlated") is True
    rtt = (r.get("connect_ms", 0) + r.get("wait_ms", 0)) if ok else None
    return {"t": t, "ok": ok, "rtt_ms": rtt, "cls": r.get("cls"), "detail": r.get("detail"),
            "connect_ms": r.get("connect_ms"), "wait_ms": r.get("wait_ms")}


def run_probes(safe_client, *, count=60, interval=1.0, timeout=5.0, evidence=None, label="telemetry", on_sample=None):
    samples = []
    for i in range(count):
        s = probe(safe_client, timeout=timeout)
        s["i"] = i
        samples.append(s)
        if evidence:
            evidence.write(dict(s, event="mw06_probe", label=label))
        if on_sample:
            on_sample(s)
        time.sleep(max(0.0, interval - (time.monotonic() - s["t"])))
    summ = summarize(samples)
    if evidence:
        evidence.write({"event": "mw06_telemetry_summary", "label": label, **summ})
    return samples, summ


# ---------------------------------------------------------------------------------------------- Tailscale path
TS_CANDIDATES = (r"C:\Program Files\Tailscale\tailscale.exe",)
_PING_RE = re.compile(r"pong from (?P<name>\S+) \((?P<ip>[^)]*)\)(?: via (?P<via>.+?))? in (?P<ms>[\d.]+)ms", re.I)


def tailscale_bin():
    return shutil.which("tailscale") or next((p for p in TS_CANDIDATES if os.path.exists(p)), None)


def _find_peer(status, peer):
    """peer: a Tailscale IP or a HostName/DNSName prefix. Returns the peer dict or None."""
    for p in (status.get("Peer") or {}).values():
        names = [p.get("HostName", ""), (p.get("DNSName") or "").split(".")[0]]
        if peer in (p.get("TailscaleIPs") or []) or peer.lower() in [n.lower() for n in names if n]:
            return p
    return None


def classify_status_peer(p):
    """Passive path classification from `tailscale status --json` (pure, unit-tested)."""
    if p is None:
        return {"observable": False}
    # Relay is the peer's HOME DERP region, not proof that traffic is relayed: only an online, active peer without
    # CurAddr is classified as relayed; an idle or offline peer has no current path.
    cur = p.get("CurAddr") or ""
    if not p.get("Online"):
        path = "offline"
    elif cur:
        path = "direct"
    elif p.get("Active") and p.get("Relay"):
        path = "derp"
    else:
        path = "idle_no_current_path"
    return {"observable": True, "online": p.get("Online"), "active": p.get("Active"), "os": p.get("OS"),
            "path": path,
            "home_derp_region": p.get("Relay") or None,
            "rx_bytes": p.get("RxBytes"), "tx_bytes": p.get("TxBytes")}


def parse_ping(text):
    """Parse `tailscale ping` output lines into redacted records (pure, unit-tested)."""
    out = []
    for ln in text.splitlines():
        m = _PING_RE.search(ln)
        if not m:
            continue
        via = (m.group("via") or "").strip()
        derp = re.match(r"DERP\((?P<r>[^)]+)\)", via)
        out.append({"path": "derp" if derp else ("direct" if via else "unknown"),
                    "derp_region": derp.group("r") if derp else None, "ms": float(m.group("ms"))})
    return out


def tailscale_path(peer, *, active_pings=0, timeout=30):
    """Returns a redacted record: self info, passive class and (optionally) active ping classes."""
    ts = tailscale_bin()
    if not ts:
        return {"tailscale": "not_found"}
    rec = {"tailscale": "found"}
    try:
        st = json.loads(subprocess.run([ts, "status", "--json"], capture_output=True, text=True, timeout=timeout).stdout)
        rec["backend_state"] = st.get("BackendState")
        rec["self_home_derp"] = (st.get("Self") or {}).get("Relay")
        rec["passive"] = classify_status_peer(_find_peer(st, peer)) if peer else {"observable": False}
    except Exception as e:  # noqa: BLE001
        rec["passive_error"] = type(e).__name__
    if active_pings and peer:
        try:
            cp = subprocess.run([ts, "ping", "--c", str(active_pings), "--until-direct=false", "--timeout", "5s", peer],
                                capture_output=True, text=True, timeout=timeout + 6 * active_pings)
            pings = parse_ping(cp.stdout + "\n" + cp.stderr)
            rec["active"] = {"sent": active_pings, "answered": len(pings),
                             "direct": sum(1 for p in pings if p["path"] == "direct"),
                             "derp": sum(1 for p in pings if p["path"] == "derp"),
                             "derp_regions": sorted({p["derp_region"] for p in pings if p["derp_region"]}),
                             "ms": [p["ms"] for p in pings]}
        except Exception as e:  # noqa: BLE001
            rec["active_error"] = type(e).__name__
    try:
        nc = subprocess.run([ts, "netcheck", "--format", "json"], capture_output=True, text=True, timeout=timeout)
        d = json.loads(nc.stdout)
        rec["netcheck"] = {"udp": d.get("UDP"), "mapping_varies_by_dest_ip": d.get("MappingVariesByDestIP"),
                           "preferred_derp": d.get("PreferredDERP"), "upnp": d.get("UPnP"), "pmp": d.get("PMP"),
                           "pcp": d.get("PCP"), "ipv6": d.get("IPv6")}
    except Exception as e:  # noqa: BLE001
        rec["netcheck_error"] = type(e).__name__
    return rec
