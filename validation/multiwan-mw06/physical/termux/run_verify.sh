#!/data/data/com.termux/files/usr/bin/bash
# MW06 - verifies the server journal against the copied client ledgers ON THE PHONE. LAB ONLY.
# Run it AFTER stopping the server (Ctrl+C); it refuses while the server still holds the journal lock.
# Usage: bash run_verify.sh <mw06-client-evidence-<UTC>.zip>
#   The zip comes from the Windows side (run_client.ps1 writes it next to a .sha256 file); copy BOTH files.
#   Experiment root: $MW06_RUNROOT if set, else the one in ~/mw06-runs/CURRENT (written by run_server.sh new).
set -eu
set -o pipefail  # Codex r3 M2: a failing check inside a pipeline must stop the verification
PKG="$(cd "$(dirname "$0")/../.." && pwd)"
RUNS="$HOME/mw06-runs"
RUNROOT="${MW06_RUNROOT:-$(cat "$RUNS/CURRENT" 2>/dev/null || true)}"
ZIP="$(cd "$(dirname "${1:?usage: bash run_verify.sh <mw06-client-evidence-....zip>}")" && pwd)/$(basename "$1")"
short() { printf '%s' "${1/#$HOME/\~}"; }
[ -n "$RUNROOT" ] && [ -f "$RUNROOT/state/journal.jsonl" ] || { echo "no experiment journal (MW06_RUNROOT / ~/mw06-runs/CURRENT)"; exit 2; }
[ -f "$ZIP" ] && [ -f "$ZIP.sha256" ] || { echo "need $(basename "$ZIP") and its .sha256"; exit 2; }

echo "== 0. the server must be stopped (single-writer lock on the state dir must be free)"
python -I -B -c '
import fcntl, sys
f = open(sys.argv[1], "a+")
try:
    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit("REFUSED: the MW05E server is still running on this state dir: stop it with Ctrl+C first")
' "$RUNROOT/state/writer.lock"

echo "== 1. integrity of the transferred client evidence (sha256 computed on Windows)"
( cd "$(dirname "$ZIP")" && sha256sum -c "$(basename "$ZIP").sha256" ) || { echo "SHA256 MISMATCH: stop"; exit 3; }

UTC="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$RUNROOT/verify-$UTC"
mkdir "$OUT" "$OUT/server" "$OUT/client-binding"
TMPX="$(mktemp -d)"
trap 'rm -rf "$TMPX"' EXIT
python -I -B -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$ZIP" "$TMPX"
CL="$(dirname "$(find "$TMPX" -name RUN_INFO.json -print -quit)")"
echo "== 2. client manifest (SHA256SUMS written by the client at the end of the run)"
python -I -B "$PKG/vendor/mw05e-tools-v3/mw05e_manifest.py" verify "$CL" | sed "s#$TMPX#<client>#g"

echo "== 3. binding of this verification to the client evidence (audit M2)"
cp "$ZIP.sha256" "$OUT/client-binding/"
cp "$CL/RUN_INFO.json" "$CL/SHA256SUMS" "$OUT/client-binding/"
cp "$RUNROOT/BIND_CHECK.txt" "$OUT/client-binding/" 2>/dev/null || echo "bind check record missing" > "$OUT/client-binding/BIND_CHECK.txt"
( cd "$CL" && sha256sum client-state/ledger.jsonl client-state-baseline/ledger.jsonl ) > "$OUT/client-binding/ledgers.sha256"
cat "$OUT/client-binding/ledgers.sha256"

echo "== 4. snapshot of the server journal and server evidence (audit L4)"
cp "$RUNROOT/state/journal.jsonl" "$OUT/server/journal.jsonl"
cp "$RUNROOT"/evidence/server-*.jsonl "$OUT/server/"
( cd "$RUNROOT" && sha256sum state/journal.jsonl ) ; ( cd "$OUT" && sha256sum server/journal.jsonl )

PB="$(python -I -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["task_id_prefixes"]["base"])' "$CL/RUN_INFO.json")"
PA="$(python -I -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["task_id_prefixes"]["adap"])' "$CL/RUN_INFO.json")"
RC=0
echo "== 5a. ADAPTIVE ledger vs journal (prefix $PA)"
python -I -B "$PKG/tools/mw06_verify.py" --journal "$OUT/server/journal.jsonl" \
  --ledger "$CL/client-state/ledger.jsonl" --prefix "$PA" --out "$OUT/verify-adaptive.json" || RC=1
echo "== 5b. BASELINE ledger vs journal (prefix $PB)"
python -I -B "$PKG/tools/mw06_verify.py" --journal "$OUT/server/journal.jsonl" \
  --ledger "$CL/client-state-baseline/ledger.jsonl" --prefix "$PB" --out "$OUT/verify-baseline.json" || RC=1

echo "== 6. manifest of this verification"
python -I -B "$PKG/vendor/mw05e-tools-v3/mw05e_manifest.py" write "$OUT"
( cd "$OUT" && sha256sum SHA256SUMS verify-adaptive.json verify-baseline.json )

echo "== 7. copy for retrieval (Termux home is not visible from the PC)"
DL="$HOME/storage/downloads"
if [ -d "$DL" ]; then
  python -I -B -c '
import os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
base = os.path.dirname(src)
with zipfile.ZipFile(dst, "x", zipfile.ZIP_DEFLATED) as z:
    for r, ds, fs in os.walk(src):
        ds.sort()
        for f in sorted(fs):
            p = os.path.join(r, f); z.write(p, os.path.relpath(p, base))
' "$OUT" "$DL/mw06-verify-$UTC.zip"
  ( cd "$DL" && sha256sum "mw06-verify-$UTC.zip" > "mw06-verify-$UTC.zip.sha256" && cat "mw06-verify-$UTC.zip.sha256" )
  echo "copied to Download/: mw06-verify-$UTC.zip (+ .sha256)"
else
  echo "~/storage/downloads missing: run termux-setup-storage, then copy $(short "$OUT") manually"
fi
echo "verify exit: $RC  (0 = both verdicts PASS: NO_DUPLICATE_EFFECTS_PASS or PASS_WITH_DECLARED_REPEATS)"
exit $RC
