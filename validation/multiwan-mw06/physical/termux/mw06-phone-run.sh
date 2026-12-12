#!/data/data/com.termux/files/usr/bin/bash
# MW06 - phone side of ONE experiment, fully automatic (LAB ONLY). Delivered by Taildrop from the Windows
# orchestrator; its SHA-256 is pinned in the operator's Termux block (physical/termux/BLOCO_UNICO_PT.txt).
# Reuses the VALIDATED package unchanged: pkg/physical/termux/run_server.sh (UNCHANGED MW05E server) and
# pkg/physical/termux/run_verify.sh.
#
# Android 15 denies netlink to apps ("Cannot bind netlink socket"), so `ip addr` cannot list tun* interfaces.
# Replacement check (no root, no ADB, never 0.0.0.0/::), recorded in BIND_CHECK.txt as a DOCUMENTED, WEAKER check:
#   * the address comes from the Windows node's `tailscale status` for this peer, inside mw06-config-<run>.json,
#     which is AUTHENTICATED: HMAC-SHA256 with this run's fresh secret (mw06-secret-<run>.txt) -> same sender, same
#     run, not stale, not mixed with leftovers
#   * it must be inside the Tailscale ranges (100.64.0.0/10 or fd7a:115c:a1e0::/48) and not unspecified
#   * bind() on exactly that address must succeed: only possible if the address is configured on THIS phone
#   * with mobile data OFF and Wi-Fi to the Starlink router (private LAN; Starlink's CGNAT sits on the router WAN),
#     the phone's only 100.64/10 address is the Tailscale one; the Windows client then reaches it through the
#     tailnet. Not proven by an interface listing (impossible without netlink).
# Secret: never printed; deleted from Download (trap) before the server starts; lives only in the server's env.
set -u
D="$HOME/storage/downloads"
PKG="$HOME/mw06/pkg"
T0="$HOME/mw06/.mw06-t0"
mkdir -p "$HOME/mw06" && touch "$T0"
SRV=""
REF=""   # once this run's pair is chosen: a reference file carrying the chosen config's mtime
PERR="$HOME/mw06/.mw06-purge.err"
# Secret/config cleanup, SCOPED (Codex r4 concurrency finding): before a pair is chosen, every pair is removed
# (with one orchestrator at a time - enforced by a lock on Windows - none can belong to a later run); after the
# choice, only THIS run's pair and OLDER (superseded) pairs are removed: a NEWER pair (e.g. the next phase arriving
# while this script exits) is never touched. find/rm errors are reported, never hidden.
purge_secrets() {
  local scope=() rc=0 left
  [ -n "$REF" ] && [ -e "$REF" ] && scope=( ! -newer "$REF" )
  find -L "$D" -maxdepth 2 \( -name 'mw06-secret-*.txt' -o -name 'mw06-config-*.json' \) "${scope[@]}" \
    -exec rm -f {} + 2>"$PERR" || rc=$?
  left="$(find -L "$D" -maxdepth 2 -name 'mw06-secret-*.txt' "${scope[@]}" 2>>"$PERR")" || rc=$?
  if [ "$rc" -ne 0 ] || [ -n "$left" ]; then
    echo "ATENCAO: a limpeza do segredo nao pode ser confirmada (erro=$rc): confira a pasta Download (app Arquivos)"
  fi
  rm -f "$PERR"
}
stop_server() {
  [ -n "$SRV" ] && kill -0 "$SRV" 2>/dev/null || return 0
  kill -INT -- "-$SRV" 2>/dev/null   # only THIS run's process group
  for _ in $(seq 1 20); do kill -0 "$SRV" 2>/dev/null || break; sleep 1; done
  if kill -0 "$SRV" 2>/dev/null; then echo "parada forcada"; kill -KILL -- "-$SRV" 2>/dev/null; fi
  wait "$SRV" 2>/dev/null
}
on_exit() { purge_secrets; stop_server; }
trap on_exit EXIT
trap 'echo; echo "interrompido"; exit 130' INT TERM   # terminate -> EXIT trap cleans up
die() { echo "PARADO: $*"; exit 2; }
[ -d "$D" ] || die "sem acesso a Download (rode termux-setup-storage)"
[ -f "$PKG/physical/termux/run_server.sh" ] || die "pacote MW06 ausente em ~/mw06/pkg (Bloco A)"
# stale leftovers (> 30 min) are never eligible: remove them before waiting (Codex netlink r2)
find -L "$D" -maxdepth 2 \( -name 'mw06-secret-*.txt' -o -name 'mw06-config-*.json' \) -mmin +30 -exec rm -f {} + 2>/dev/null

echo "== 1. aguardando configuracao e segredo DESTA execucao (Taildrop do PC; se o Android pedir, aceite)"
CF=""; S=""; RUN=""
for _ in $(seq 1 300); do   # up to 15 min
  # NEWEST complete pair first (mtime; on equal mtime, sort falls back to the reversed path, and run ids start
  # with their UTC time, so the later run wins); older pairs are superseded
  while IFS= read -r -d '' c; do
    c="${c#* }"
    r="$(basename "$c" .json)"; r="${r#mw06-config-}"
    s="$(dirname "$c")/mw06-secret-$r.txt"
    if [ -f "$s" ]; then CF="$c"; S="$s"; RUN="$r"; break; fi
  done < <(find -L "$D" -maxdepth 2 -name 'mw06-config-*.json' -mmin -30 -printf '%T@ %p\0' 2>/dev/null | sort -z -rn)
  [ -n "$RUN" ] && break
  sleep 3
done
[ -n "$RUN" ] || die "o par configuracao+segredo desta execucao nao chegou em 15 min"
sleep 1
# validate the pair (HMAC of the config with the secret) and extract fields; the secret goes only through stdin
OUTV="$(python -I -B -c '
import hashlib, hmac, json, re, sys
sec = sys.stdin.read().strip()
if not re.fullmatch(r"[0-9a-f]{64}", sec):
    sys.exit("segredo invalido")
cfg = json.load(open(sys.argv[1], encoding="ascii"))
body = json.dumps({k: cfg[k] for k in ("tailscale_ip", "port", "run", "issued")}, sort_keys=True, separators=(",", ":"))
if not hmac.compare_digest(hmac.new(sec.encode(), body.encode(), hashlib.sha256).hexdigest(), cfg.get("mac", "")):
    sys.exit("configuracao NAO autenticada por este segredo")
if cfg["run"] != sys.argv[2]:
    sys.exit("run id divergente")
import time
if abs(time.time() - float(cfg["issued"])) > 1800:   # authenticated freshness: 30 min (clocks NTP-synced)
    sys.exit("configuracao antiga (mais de 30 min): descartada")
print(cfg["tailscale_ip"], int(cfg["port"]))
' "$CF" "$RUN" < "$S")" || die "par configuracao/segredo invalido"
K="$(head -c 64 "$S")"
IP="${OUTV% *}"; PORT="${OUTV#* }"
REF="$HOME/mw06/.mw06-chosen"
touch -r "$CF" "$REF" || die "nao consegui registrar a referencia da execucao"
rm -f -- "$S" "$CF" || die "nao consegui apagar o segredo"
[ ! -e "$S" ] && [ ! -e "$CF" ] || die "o segredo ainda existe na pasta Download"
purge_secrets   # superseded pairs of aborted attempts are useless: remove them too
echo "   execucao $RUN: configuracao autenticada; segredo lido e APAGADO da pasta Download"

echo "== 2. verificacao do endereco (sem netlink): faixa Tailscale + bind exclusivo nesse endereco"
python -I -B -c '
import ipaddress, socket, sys
ip = ipaddress.ip_address(sys.argv[1])
if ip.is_unspecified or not (ip in ipaddress.ip_network("100.64.0.0/10") or ip in ipaddress.ip_network("fd7a:115c:a1e0::/48")):
    sys.exit("fora da faixa Tailscale")
s = socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
try:
    s.bind((str(ip), 0))   # fails with EADDRNOTAVAIL unless the address is configured on THIS phone
finally:
    s.close()
' "$IP" || { unset K; die "o endereco Tailscale informado pelo PC nao pertence a este telefone (Tailscale ligado?)"; }
echo "   bind probe: PASSED"
RUNROOT="$HOME/mw06-runs/exp-$RUN"
[ -e "$RUNROOT" ] && { unset K; die "experimento $RUN ja existe"; }
mkdir -p "$RUNROOT/state" "$RUNROOT/evidence"
printf 'run=%s netlink=unavailable(android) bind_probe=PASSED address_source=windows_tailscale_status config_auth=HMAC_OK range=tailscale check_strength=weaker_than_tun_listing utc=%s\n' \
  "$RUN" "$(date -u +%Y%m%dT%H%M%SZ)" > "$RUNROOT/BIND_CHECK.txt"

echo "== 3. servidor MW05E inalterado"
set -m   # own process group for this run's server; SIGINT stays effective (clean stop event in its evidence)
MW05E_SECRET="$K" MW06_RUNROOT="$RUNROOT" MW06_ALLOW_NO_TUN_CHECK=1 bash "$PKG/physical/termux/run_server.sh" new "$IP" "$PORT" &
SRV=$!
set +m
unset K IP OUTV
sleep 4
kill -0 "$SRV" 2>/dev/null || die "o servidor nao iniciou"
echo "   servidor no ar. Nao feche o Termux. O PC conduz o experimento sozinho."

echo "== 4. aguardando a evidencia do cliente desta execucao (o PC envia ao terminar)"
Z=""
while kill -0 "$SRV" 2>/dev/null; do
  while IFS= read -r -d '' z; do
    [ -f "$z.sha256" ] && { Z="$z"; break; }
  done < <(find -L "$D" -maxdepth 2 -name 'mw06-client-evidence-*.zip' -newer "$T0" -print0 2>/dev/null)
  [ -n "$Z" ] && break
  sleep 5
done
[ -n "$Z" ] || echo "ANOMALIA: o servidor parou antes de chegar a evidencia do cliente (anote o horario)"
stop_server
[ -n "$Z" ] || exit 2

echo "== 5. verificacao automatica no telefone"
sleep 2
cd "$HOME/mw06" && cp "$Z" . && cp "$Z.sha256" . \
  && MW06_RUNROOT="$RUNROOT" bash "$PKG/physical/termux/run_verify.sh" "$(basename "$Z")"
RC=$?
echo
echo "ULTIMO PASSO: no app Arquivos > Download, selecione mw06-verify-*.zip e o .sha256 mais recentes"
echo "             > Compartilhar > Tailscale > o PC Windows. O PC confere e gera o resultado sozinho."
exit $RC
