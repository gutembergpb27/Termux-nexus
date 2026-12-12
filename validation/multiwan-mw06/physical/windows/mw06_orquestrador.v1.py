"""MW06 - Windows orchestrator of the PHYSICAL run (LAB ONLY). Run it in YOUR OWN PowerShell window (P4 needs a console):

    python -I -B physical\\windows\\mw06_orquestrador.py [--cut-method airplane] [--cut-seconds 30] [--k 10]

What it automates (Windows side), in order, stopping at the first failure:
  1. package integrity (.sha256 files + global manifest MW06-SHA256SUMS)
  2. finds the Motorola in `tailscale status --json` (by OS android / host name); its address is used in memory only,
     never printed nor written
  3. Taildrop of the Termux package (+ .sha256) to the phone
  4. a NEW temporary HMAC secret, generated in memory. It is sent to the phone by Taildrop (end-to-end encrypted,
     private tailnet) as a short-lived file that Termux block B reads and deletes before the server starts; the
     Windows copy is overwritten and deleted right after sending. The secret is never printed, never put in argv,
     never written to evidence; only its 16-hex fingerprint is shown so both sides can be compared.
  5. runs tools\\mw06_physical_client.py (P0..P6) with the secret in the child's environment (the client pops it)
  6. zips the evidence (+ .sha256) and Taildrops it to the phone for run_verify.sh
  7. receives mw06-verify-<UTC>.zip back (Taildrop inbox or Downloads), checks its SHA-256 and prints the verdicts
The retry after INTERRUPTED stays DISABLED (the physical client never sets allow_retry_interrupted).
Nothing here changes the Windows network, firewall or antivirus, opens a listener, or touches git.
"""

import argparse
import glob
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIST = os.path.join(ROOT, "physical", "dist")
TS = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
sys.path.insert(0, os.path.join(ROOT, "vendor", "mw05e-tools-v3"))
import mw05e_common as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--peer-host", default="motorola", help="substring of the phone's Tailscale host name")
ap.add_argument("--port", type=int, default=47006)
ap.add_argument("--k", type=int, default=10)
ap.add_argument("--cut-seconds", type=float, default=30)
ap.add_argument("--pre-cut", type=float, default=15)
ap.add_argument("--post-cut", type=float, default=30)
ap.add_argument("--cut-method", choices=("airplane", "starlink-wan", "wifi-off", "other"), default="airplane")
ap.add_argument("--p4-order", choices=("base-first", "adap-first"), default="base-first")
ap.add_argument("--probe-count", type=int, default=30)
ap.add_argument("--active-pings", type=int, default=5)
ap.add_argument("--crash-matrix-n", type=int, default=150)
ap.add_argument("--skip-package-send", action="store_true", help="the phone already has this exact package")
ap.add_argument("--check-only", action="store_true", help="steps 1-2 only (integrity + peer); sends nothing")
a = ap.parse_args()


def step(n, msg):
    print(f"\n=== {n}. {msg}", flush=True)


def ask(msg):
    return input(f"\n>>> {msg} ")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ts(*args, timeout=120):
    return subprocess.run([TS, *args], capture_output=True, text=True, timeout=timeout)


def taildrop(path, ip):
    r = ts("file", "cp", path, f"{ip}:", timeout=600)
    if r.returncode != 0:
        sys.exit(f"Taildrop failed for {os.path.basename(path)}: {C.redact(r.stderr.strip())[:200]}")


# ------------------------------------------------------------------------------------------------ 1. integrity
step(1, "integridade dos pacotes")
manifest = {}
with open(os.path.join(ROOT, "MW06-SHA256SUMS"), encoding="ascii") as f:
    for ln in f:
        h, p = ln.rstrip("\n").split(" *", 1)
        manifest[p] = h
pk = {}
for name in ("mw06-termux-package.zip", "mw06-windows-package.zip"):
    p = os.path.join(DIST, name)
    h = sha(p)
    side = open(p + ".sha256", encoding="ascii").read().split()[0]
    in_manifest = manifest.get(f"physical/dist/{name}")
    if not (h == side == in_manifest):
        sys.exit(f"INTEGRITY FAIL: {name}")
    pk[name] = h
    print(f"  {name}: OK  {h}")

# ------------------------------------------------------------------------------------------------ 2. peer
step(2, "Motorola na tailnet (endereco usado so em memoria)")
st = json.loads(ts("status", "--json").stdout)
peers = [p for p in (st.get("Peer") or {}).values()
         if p.get("OS") == "android" and a.peer_host.lower() in (p.get("HostName") or "").lower()]
if len(peers) != 1:
    sys.exit(f"expected exactly one android peer matching '{a.peer_host}', found {len(peers)}")
peer = peers[0]
if not peer.get("Online"):
    sys.exit("the Motorola is OFFLINE on the tailnet: open the Tailscale app on the phone and retry")
IP = next(x for x in peer["TailscaleIPs"] if "." in x)
print(f"  peer: {peer.get('HostName')}  online={peer.get('Online')}  home DERP={peer.get('Relay')}")
if a.check_only:
    sys.exit(0)

# ------------------------------------------------------------------------------------------------ 3. package
if not a.skip_package_send:
    step(3, "enviando o pacote Termux por Taildrop")
    for name in ("mw06-termux-package.zip", "mw06-termux-package.zip.sha256"):
        taildrop(os.path.join(DIST, name), IP)
        print(f"  enviado: {name}")
    print("  No Motorola, se o app Tailscale pedir, aceite/salve os arquivos (vao para a pasta Download).")
    ask("Rode o BLOCO A no Termux (preparo + conferencia + smoke test). Ele deve terminar com 'SMOKE PASS'. ENTER quando terminar:")

# ------------------------------------------------------------------------------------------------ 4. secret
step(4, "segredo temporario novo (nunca exibido)")
SECRET = secrets.token_hex(32)
FP = C.fingerprint(SECRET)
tmpd = tempfile.mkdtemp(prefix="mw06s-")
sp = os.path.join(tmpd, "mw06-secret.txt")
try:
    with open(sp, "x", encoding="ascii", newline="\n") as f:
        f.write(SECRET + "\n")
    taildrop(sp, IP)
finally:
    if os.path.exists(sp):
        with open(sp, "r+b") as f:  # overwrite before deleting
            f.write(b"0" * 65)
            f.flush()
            os.fsync(f.fileno())
        os.remove(sp)
    shutil.rmtree(tmpd, ignore_errors=True)
print(f"  enviado por Taildrop e apagado neste PC.  FINGERPRINT esperado: {FP}")
ask("Rode o BLOCO B no Termux. Confira que o servidor imprime o MESMO fingerprint e 'PORT "
    f"{a.port}'. ENTER quando o servidor estiver no ar:")

# ------------------------------------------------------------------------------------------------ 5. client
step(5, "cliente fisico P0..P6 (siga as instrucoes de corte na tela)")
utc = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
EVROOT = os.path.join(ROOT, "evidence")
OUT = os.path.join(EVROOT, f"physical-{utc}")
cmd = [sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "mw06_physical_client.py"), "--host", IP,
       "--port", str(a.port), "--out", OUT, "--authorized-remote-run", "--k", str(a.k),
       "--cut-seconds", str(a.cut_seconds), "--pre-cut", str(a.pre_cut), "--post-cut", str(a.post_cut),
       "--cut-method", a.cut_method, "--p4-order", a.p4_order, "--probe-count", str(a.probe_count),
       "--active-pings", str(a.active_pings), "--crash-matrix-n", str(a.crash_matrix_n)]
env = dict(os.environ, MW05E_SECRET=SECRET, MW05E_WAN_DECLARATION=
           "PC Windows: fibra; Motorola: somente Starlink (dados moveis desligados); Tailscale")
rc = subprocess.call(cmd, env=env)
del env, SECRET
print(f"  codigo de saida do cliente: {rc}")
if rc == 3:
    sys.exit("preflight de autenticacao falhou: confira fingerprint/servidor; nada foi executado")
if not os.path.exists(os.path.join(OUT, "SHA256SUMS")):
    sys.exit("execucao incompleta: sem SHA256SUMS")

# ------------------------------------------------------------------------------------------------ 6. evidence -> phone
step(6, "empacotando a evidencia do cliente e enviando ao Motorola")
zname = f"mw06-client-evidence-{utc}.zip"
zp = os.path.join(EVROOT, zname)
if subprocess.call([sys.executable, "-I", "-B", os.path.join(ROOT, "physical", "windows", "zip_evidence.py"), OUT, zp]):
    sys.exit("zip failed")
zh = sha(zp)
with open(zp + ".sha256", "x", encoding="ascii", newline="\n") as f:
    f.write(f"{zh}  {zname}\n")
taildrop(zp, IP)
taildrop(zp + ".sha256", IP)
print(f"  {zname}  sha256 {zh}")
ask("No Termux: Ctrl+C no servidor e rode o BLOCO C (verificacao). Depois compartilhe o arquivo\n"
    "    Download/mw06-verify-<UTC>.zip E o .sha256 com este PC pelo app Tailscale (Compartilhar > Tailscale).\n"
    "    ENTER quando tiver enviado:")

# ------------------------------------------------------------------------------------------------ 7. verify <- phone
step(7, "recebendo e conferindo o resultado da verificacao")
inbox = os.path.join(EVROOT, f"verify-inbox-{utc}")
os.makedirs(inbox)
found = None
for attempt in range(12):  # bounded: about 2 minutes, never an indefinite wait
    ts("file", "get", "--conflict=rename", inbox, timeout=60)
    cands = glob.glob(os.path.join(inbox, "mw06-verify-*.zip")) + \
        glob.glob(os.path.join(os.path.expanduser("~"), "Downloads", "mw06-verify-*.zip"))
    cands = [c for c in cands if os.path.getmtime(c) > time.time() - 7200 and os.path.exists(c + ".sha256")]
    if cands:
        found = max(cands, key=os.path.getmtime)
        break
    time.sleep(10)
if not found:
    sys.exit(f"resultado da verificacao nao recebido; traga-o manualmente para {inbox} e confira com sha256")
want = open(found + ".sha256", encoding="ascii").read().split()[0]
got = sha(found)
if want != got:
    sys.exit("SHA-256 do resultado da verificacao NAO confere")
if os.path.dirname(found) != inbox:
    for p in (found, found + ".sha256"):
        shutil.copy2(p, inbox)
dest = os.path.join(inbox, "extracted")
with zipfile.ZipFile(found) as zf:
    for n in zf.namelist():
        if n.startswith("/") or ".." in n.split("/"):
            sys.exit("unsafe zip entry")
    zf.extractall(dest)
print(f"  {os.path.basename(found)}: sha256 OK {got}")
for vf in sorted(glob.glob(os.path.join(dest, "**", "verify-*.json"), recursive=True)):
    v = json.load(open(vf, encoding="utf-8"))
    print(f"  {os.path.basename(vf)}: {v.get('verdict')}  dup={v.get('D1_duplicate_executions')}  "
          f"orphans={v.get('L2_orphan_executions')}  exec_not_confirmed={v.get('executed_but_not_confirmed_by_client')}")
with open(os.path.join(OUT + "-orchestrator.json"), "x", encoding="utf-8", newline="\n") as f:
    json.dump({"utc": utc, "packages_sha256": pk, "secret_fingerprint": FP, "client_exit": rc,
               "client_evidence_zip_sha256": zh, "verify_zip": os.path.basename(found), "verify_zip_sha256": got,
               "note": "no address and no secret recorded"}, f, indent=1, sort_keys=True)
print("\nConcluido. Evidencias:", os.path.relpath(OUT, ROOT), "|", os.path.relpath(inbox, ROOT))
