#!/data/data/com.termux/files/usr/bin/bash
# MW06 - starts the UNCHANGED MW05E server (vendor/mw05e-tools-v3/mw05e_server.py) on Termux. LAB ONLY.
# Usage: bash run_server.sh new    [TAILSCALE_IP] [PORT]   first start of a NEW experiment (new state dir)
#        bash run_server.sh resume [TAILSCALE_IP] [PORT]   restart WITHIN the current experiment (same state dir)
#   TAILSCALE_IP: this phone's Tailscale address, read ONLY in the Tailscale app. If omitted, it is asked.
#                 It must be configured on a tun* interface (the Tailscale VPN); it is never written to a file.
#   PORT:         default 47006
# The experiment root is $MW06_RUNROOT if set, else ~/mw06-runs/exp-<UTC> (new) / the one in ~/mw06-runs/CURRENT
# (resume). The HMAC secret is typed at the server's hidden prompt (never an argument, never a file).
set -eu
PKG="$(cd "$(dirname "$0")/../.." && pwd)"
RUNS="$HOME/mw06-runs"
MODE="${1:-}"
IP="${2:-}"
PORT="${3:-47006}"
short() { printf '%s' "${1/#$HOME/\~}"; }   # never print full device paths (audit L2)

case "$MODE" in
  new)
    if [ -n "${MW06_RUNROOT:-}" ]; then RUNROOT="$MW06_RUNROOT"; else RUNROOT="$RUNS/exp-$(date -u +%Y%m%dT%H%M%SZ)"; fi
    [ -e "$RUNROOT/state/journal.jsonl" ] && { echo "REFUSED: $(short "$RUNROOT") already has a journal; use 'resume' or a new root"; exit 2; }
    mkdir -p "$RUNS" "$RUNROOT/state" "$RUNROOT/evidence"
    printf '%s\n' "$RUNROOT" > "$RUNS/CURRENT" ;;
  resume)
    RUNROOT="${MW06_RUNROOT:-$(cat "$RUNS/CURRENT" 2>/dev/null || true)}"
    [ -n "$RUNROOT" ] && [ -d "$RUNROOT/state" ] || { echo "no current experiment: start with 'new'"; exit 2; } ;;
  *) echo "usage: bash run_server.sh new|resume [TAILSCALE_IP] [PORT]"; exit 2 ;;
esac

if [ -z "$IP" ]; then
  read -r -p "Tailscale IP of THIS phone (copy it from the Tailscale app): " IP
fi
# 1) literal IP inside the Tailscale ranges (or loopback); never 0.0.0.0/::
python -I -B -c '
import ipaddress, sys
ip = ipaddress.ip_address(sys.argv[1].strip("[]"))
ok = ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10") or ip in ipaddress.ip_network("fd7a:115c:a1e0::/48")
sys.exit(0 if ok and not ip.is_unspecified else "refused: not a Tailscale (or loopback) address")
' "$IP" || { echo "REFUSED: --bind must be the phone's Tailscale address"; exit 2; }
# 2) 100.64.0.0/10 is also carrier/Starlink CGNAT space: require the address on a tun* (VPN) interface (audit M4)
if [ "$IP" != "127.0.0.1" ] && [ "$IP" != "::1" ]; then
  TUNADDRS="$(ip -o addr show 2>/dev/null | awk '$2 ~ /^tun/ {split($4, x, "/"); print x[1]}' || true)"
  if [ -z "$TUNADDRS" ]; then
    if [ "${MW06_ALLOW_NO_TUN_CHECK:-0}" = "1" ]; then
      echo "WARNING: 'ip -o addr show' gave no tun* address; continuing ONLY because MW06_ALLOW_NO_TUN_CHECK=1"
      echo "tun_check=BYPASSED_BY_OPERATOR utc=$(date -u +%Y%m%dT%H%M%SZ)" >> "$RUNROOT/BIND_CHECK.txt"  # Codex r3 M4: recorded
    else
      echo "REFUSED: cannot list tun* interfaces (pkg install iproute2; Tailscale connected?)."
      echo "Only if you are sure the IP came from the Tailscale app: MW06_ALLOW_NO_TUN_CHECK=1 bash run_server.sh ..."
      exit 2
    fi
  elif ! printf '%s\n' "$TUNADDRS" | grep -Fxq "$IP"; then
    echo "REFUSED: that address is not on a tun* (Tailscale) interface of this phone"; exit 2
  else
    echo "tun_check=PASSED utc=$(date -u +%Y%m%dT%H%M%SZ)" >> "$RUNROOT/BIND_CHECK.txt"
  fi
fi
case "$PORT" in (*[!0-9]*|"") echo "invalid port"; exit 2;; esac

EVF="$RUNROOT/evidence/server-$(date -u +%Y%m%dT%H%M%SZ).jsonl"   # NEW evidence file on every start
[ -e "$EVF" ] && { echo "evidence file exists, wait 1 s and retry"; exit 2; }
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock
  trap 'termux-wake-unlock 2>/dev/null || true' EXIT   # released when the server stops (audit L5)
fi
echo "experiment: $(short "$RUNROOT")   (restart within it: bash run_server.sh resume)"
echo "evidence  : $(short "$EVF")"
echo "Type the HMAC secret at the hidden prompt; compare the fingerprint with the Windows side. Ctrl+C stops."
python -I -B "$PKG/vendor/mw05e-tools-v3/mw05e_server.py" \
  --repo "$PKG/base/v2700" --bind "$IP" --port "$PORT" \
  --state-dir "$RUNROOT/state" --evidence "$EVF" --label mw06-physical || true
echo "server stopped."
