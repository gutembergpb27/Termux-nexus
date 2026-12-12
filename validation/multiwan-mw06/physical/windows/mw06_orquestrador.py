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
ap.add_argument("--fase", type=int, choices=(1, 2), default=1,
                help="1 = communication + remote computation, NO deliberate cuts (P0-P3, P6); 2 = adds P4 cuts and P5")
ap.add_argument("--somente-p4", action="store_true",
                help="complementary P4 only (requires --fase 2): skips P0-P3, P5, P6; the END of each cut is declared "
                     "while the link is still cut, followed by a guard (--end-edge before-restore)")
ap.add_argument("--wait-server-min", type=float, default=15.0, help="bounded wait for the phone server")
ap.add_argument("--check-only", action="store_true", help="steps 1-2 only (integrity + peer); sends nothing")
a = ap.parse_args()


# ONE orchestrator at a time (Codex r4 concurrency finding): exclusive lock, released when this process exits
import msvcrt  # noqa: E402

_LOCKF = open(os.path.join(ROOT, "evidence", ".mw06-orquestrador.lock"), "a+")
try:
    _LOCKF.seek(0)
    msvcrt.locking(_LOCKF.fileno(), msvcrt.LK_NBLCK, 1)
except OSError:
    sys.exit("outro orquestrador MW06 ja esta em execucao: feche-o antes (um por vez)")
if a.fase == 2:  # Phase 2 only after an approved Phase 1 run (orchestrator record with fase 1 and verify results)
    ok1 = False
    for rp in glob.glob(os.path.join(ROOT, "evidence", "physical-*-orchestrator.json")):
        try:
            r1 = json.load(open(rp, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not (r1.get("fase") == 1 and r1.get("client_exit") == 0 and r1.get("verify_zip_sha256")):
            continue
        # the VERDICTS must pass, read from that run's verification inbox (Codex concurrency review: a recorded
        # zip hash alone does not prove an approved Phase 1)
        inbox1 = os.path.join(ROOT, "evidence", f"verify-inbox-{r1.get('utc')}")
        zp1 = os.path.join(inbox1, r1.get("verify_zip") or "-")
        if not (os.path.isfile(zp1) and hashlib.sha256(open(zp1, "rb").read()).hexdigest() == r1["verify_zip_sha256"]):
            continue
        verdicts = {}
        with zipfile.ZipFile(zp1) as zf1:
            for n1 in zf1.namelist():
                b1 = n1.rsplit("/", 1)[-1]
                if b1 in ("verify-adaptive.json", "verify-baseline.json"):
                    verdicts[b1] = json.loads(zf1.read(n1)).get("verdict")
        ok1 = ok1 or (len(verdicts) == 2 and set(verdicts.values()) == {"NO_DUPLICATE_EFFECTS_PASS"})
    if not ok1:
        sys.exit("Fase 2 bloqueada: nenhuma Fase 1 aprovada registrada em evidence\\")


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

# ------------------------------------------------------------------------------------------------ 3b. phone script
step("3b", "enviando o script automatico do telefone (Android sem netlink)")
PR = os.path.join(ROOT, "physical", "termux", "mw06-phone-run.sh")
PRH = sha(PR)
taildrop(PR, IP)
print(f"  enviado: mw06-phone-run.sh  sha256 {PRH}")
print("  Cole no Termux o BLOCO UNICO (physical\\termux\\BLOCO_UNICO_PT.txt); ele confere este hash.")

# ------------------------------------------------------------------------------------------------ 4. secret
step(4, "segredo temporario novo (nunca exibido)")
SECRET = secrets.token_hex(32)
FP = C.fingerprint(SECRET)
RUN = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)  # pairs secret+config files
tmpd = tempfile.mkdtemp(prefix="mw06s-")
sp = os.path.join(tmpd, f"mw06-secret-{RUN}.txt")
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
print(f"  enviado por Taildrop e apagado neste PC.  FINGERPRINT: {FP}")
# the phone's Tailscale address goes by the same private channel (Android 15 denies netlink in Termux)
cfd = tempfile.mkdtemp(prefix="mw06c-")
cfp = os.path.join(cfd, f"mw06-config-{RUN}.json")
try:
    import hmac as _hmac
    body = {"tailscale_ip": IP, "port": a.port, "run": RUN, "issued": int(time.time())}
    # authenticated with THIS run's secret: the phone accepts only the matching, fresh pair (Codex netlink review)
    mac = _hmac.new(SECRET.encode(), json.dumps(body, sort_keys=True, separators=(",", ":")).encode(),
                    hashlib.sha256).hexdigest()
    with open(cfp, "x", encoding="ascii", newline="\n") as f:
        json.dump(dict(body, mac=mac), f)
    taildrop(cfp, IP)
finally:
    shutil.rmtree(cfd, ignore_errors=True)
print("  configuracao (endereco Tailscale do telefone + porta) enviada por Taildrop; nao exibida")

step("4b", f"aguardando o servidor do telefone (sonda autenticada, ate {a.wait_server_min:g} min, sem ENTER)")
sys.path[:0] = [os.path.join(ROOT, "base", "v2700"), os.path.join(ROOT, "tools")]
from nexus_protocol import NexusProtocol  # noqa: E402
from mw05e_client_lib import SafeClient  # noqa: E402
import mw06_telemetry as T  # noqa: E402
probe_sc = SafeClient(NexusProtocol(SECRET), IP, a.port, timeout=5.0, connect_timeout=5.0)
t_wait = time.monotonic()
up = False
while time.monotonic() - t_wait < a.wait_server_min * 60:
    smp = T.probe(probe_sc, timeout=5.0)
    if smp["ok"]:
        up = True
        break
    print(f"  ... ainda nao ({smp.get('detail') or smp.get('cls')}); o Termux deve estar com o BLOCO UNICO rodando",
          flush=True)
    time.sleep(5)
if not up:
    sys.exit("o servidor do telefone nao respondeu autenticado no prazo; nada foi executado")
print(f"  servidor do telefone no ar e autenticado (mesmo segredo; rtt {smp['rtt_ms']:.0f} ms)")

# ------------------------------------------------------------------------------------------------ 5. client
step(5, "cliente fisico " + ("FASE 1: P0-P3 + P6, sem cortes (nenhuma acao sua)" if a.fase == 1
                              else "FASE 2: P0-P6 com cortes (siga as instrucoes de corte na tela)"))
utc = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
EVROOT = os.path.join(ROOT, "evidence")
OUT = os.path.join(EVROOT, f"physical-{utc}")
cmd = [sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "mw06_physical_client.py"), "--host", IP,
       "--port", str(a.port), "--out", OUT, "--authorized-remote-run", "--k", str(a.k),
       "--cut-seconds", str(a.cut_seconds), "--pre-cut", str(a.pre_cut), "--post-cut", str(a.post_cut),
       "--cut-method", a.cut_method, "--p4-order", a.p4_order, "--probe-count", str(a.probe_count),
       "--active-pings", str(a.active_pings), "--crash-matrix-n", str(a.crash_matrix_n)]
if a.fase == 1:
    cmd += ["--skip-p4", "--skip-p5"]
if a.somente_p4:
    if a.fase != 2:
        sys.exit("--somente-p4 exige --fase 2")
    cmd += ["--skip-p0", "--skip-p1", "--skip-p2", "--skip-p3", "--skip-p5", "--skip-p6", "--end-edge", "before-restore"]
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
t_zip = time.time() - 5  # a returned verification must be newer than this run's client evidence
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
print("  O telefone para o servidor e verifica sozinho. Depois, no Android: Arquivos > Download >\n"
      "  mw06-verify-*.zip + .sha256 > Compartilhar > Tailscale > este PC. Aguardando (ate 20 min)...", flush=True)

# ------------------------------------------------------------------------------------------------ 7. verify <- phone
step(7, "recebendo e conferindo o resultado da verificacao")
inbox = os.path.join(EVROOT, f"verify-inbox-{utc}")
os.makedirs(inbox)
def bound_to_this_run(zpath):
    """The verification must carry client-binding/<this client zip>.sha256 equal to the zip sent in step 6."""
    try:
        with zipfile.ZipFile(zpath) as zf:
            for n in zf.namelist():
                if n.endswith(f"client-binding/{zname}.sha256"):
                    return zf.read(n).decode("ascii").split()[0] == zh
    except (zipfile.BadZipFile, OSError, UnicodeDecodeError, IndexError):
        return False
    return False


found, got = None, None
deadline = time.monotonic() + 20 * 60  # bounded: 20 minutes, never an indefinite wait
while time.monotonic() < deadline and not found:
    try:
        ts("file", "get", "--conflict=rename", inbox, timeout=max(1, min(60, int(deadline - time.monotonic()))))
    except subprocess.TimeoutExpired:
        pass
    cands = glob.glob(os.path.join(inbox, "mw06-verify-*.zip")) + \
        glob.glob(os.path.join(os.path.expanduser("~"), "Downloads", "mw06-verify-*.zip"))
    for c in sorted(cands, key=os.path.getmtime, reverse=True):
        if os.path.getmtime(c) < t_zip or not os.path.exists(c + ".sha256"):
            continue
        h = sha(c)
        if open(c + ".sha256", encoding="ascii").read().split()[0] == h and bound_to_this_run(c):
            found, got = c, h
            break
    if not found:
        time.sleep(min(10, max(0, deadline - time.monotonic())))
if not found:
    sys.exit(f"resultado da verificacao DESTA execucao nao recebido; traga-o para {inbox} e confira com sha256")
if os.path.dirname(found) != inbox:
    for p in (found, found + ".sha256"):
        shutil.copy2(p, inbox)
dest = os.path.join(inbox, "extracted")
with zipfile.ZipFile(found) as zf:
    for n in zf.namelist():
        if n.startswith("/") or ".." in n.split("/"):
            sys.exit("unsafe zip entry")
    zf.extractall(dest)
print(f"  {os.path.basename(found)}: sha256 OK {got}; vinculado a evidencia do cliente desta execucao")
for vf in sorted(glob.glob(os.path.join(dest, "**", "verify-*.json"), recursive=True)):
    v = json.load(open(vf, encoding="utf-8"))
    print(f"  {os.path.basename(vf)}: {v.get('verdict')}  dup={v.get('D1_duplicate_executions')}  "
          f"orphans={v.get('L2_orphan_executions')}  exec_not_confirmed={v.get('executed_but_not_confirmed_by_client')}")
with open(os.path.join(OUT + "-orchestrator.json"), "x", encoding="utf-8", newline="\n") as f:
    json.dump({"utc": utc, "run": RUN, "fase": a.fase, "somente_p4": a.somente_p4, "phone_run_sh_sha256": PRH, "packages_sha256": pk, "secret_fingerprint": FP, "client_exit": rc,
               "client_evidence_zip_sha256": zh, "verify_zip": os.path.basename(found), "verify_zip_sha256": got,
               "note": "no address and no secret recorded"}, f, indent=1, sort_keys=True)
print("\nConcluido. Evidencias:", os.path.relpath(OUT, ROOT), "|", os.path.relpath(inbox, ROOT))
