# Nexus Runtime Platform V2800 — Adaptive Multi-WAN (MW06)

## Technical report (repository edition)

**Author:** Gutemberg Procópio Barbosa · **Project:** Nexus Runtime Platform V2800 — Adaptive Multi-WAN ·
**Experimental completion:** 12 December 2026 · **Classification:** experimental pre-release `v2800.0.0-alpha.1` ·
Português: [NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md](NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md)

This is the repository edition of the MW06 final technical dossier. The numbers and findings are unchanged; only the
header, the integrity section, the reproduction instructions and the signature section were adapted to this
repository. Code, tests and operator scripts: [`validation/multiwan-mw06/`](../validation/multiwan-mw06/).

> **Scope and non-claims.** MW06 is an experimental client-side layer, built on top of the MW05E v3 laboratory
> server and the V2700 protocol, both unchanged. This dossier does **not** claim: certification or production
> readiness; physical distributed consensus; a universal exactly-once execution guarantee; simultaneous bandwidth
> aggregation across links; automatic failover between providers (each device used a single provider: Windows on
> fiber, the phone on Starlink). Each physical experiment was executed **once**: the results are documented
> observations, not statistics. The inconclusive results and the limitations are preserved.

## 1. Integrity binding to the evidence

The sealed technical package (implementation, tests, working documentation, reviews and complete evidence) was
generated **before** the final dossier, which cites the hashes below. The package does not contain the dossier, which
avoids a circular reference. The code, tests and operator scripts in
[`validation/multiwan-mw06/`](../validation/multiwan-mw06/) are byte-identical copies of package entries; see
[`PROVENANCE.md`](../validation/multiwan-mw06/PROVENANCE.md).

| Item | SHA-256 |
|---|---|
| NEXUS-V2800-MW06-PACOTE-TECNICO-20261212.zip (1,252,075 bytes; 226 files + SHA256SUMS + LEIA-ME) | `90d71e4b7ca88afeccbb4e4fe8c2e509459b363323e2127367c1eb7e9af69983` |
| MANIFESTO-SHA256-PACOTE-TECNICO.txt (identical to the package's internal SHA256SUMS) | `6cefcf5ba9c7cf15c0116da2a8279e3723c08d34fa1f93fe8e205e0c2fd653d0` |

Historical manifests preserved inside the package:
- `MW06-SHA256SUMS` (original);
- `-UPDATE1` to `-UPDATE4`, with the `.NOTE` notes that record the documented divergences.

**Signed consolidated dossier.** The author reports that the consolidated MW06 dossier was electronically signed
through Gov.br on 12 December 2026 at 11:58:31 BRT and approved by the ITI validator at 11:59:58 BRT. The SHA-256
recorded in the ITI report is `7653e69f1affcc8b32416959136cd13e1a157b079d4cb6c9c7b090c6bcded34e`. A separate check performed with ChatGPT
found the signed file to match that hash. The signed PDF and the ITI report were **not** available to the preparation
of this repository edition, so that match was not re-checked here, and neither file is published. An electronic
signature attests authorship and document integrity; it is not a technical certification of the results.

## 2. History: from V2700 to V2800

| Milestone | Content (according to published or recorded documentation) |
|---|---|
| V2500 rc1 · V2600 alpha.1 | Earlier runtime lines |
| V2700 rc1 → rc2 | Architecture contracts; validation, coordination, failover, quorum safety and degraded states |
| **V2700** `v2700.0.0` (published base) | First consensus-authorized execution path (3 processes, loopback, one Windows host), with token fencing and a protected worker. It is **not** a production certification |
| Multi-WAN 01–03, 04C | External connectivity experiments (limited) |
| MW05E | Windows ↔ Android physical pilot: 66/66 correlation of completed task ids |
| MW05K-2 | Negative-control physical pilot: 20/20 rejections correlated per request |
| **V2800 — MW06** | **Adaptive Multi-WAN** layer on the client; fiber ↔ Starlink physical validation with real interruptions (this dossier) |

The published V2700 **was not modified**: MW06 uses it read-only, from an export of the tag
`v2700.0.0`.

## 3. Adaptive Multi-WAN architecture

![MW06 architecture](../assets/mw06/fig-arquitetura-en.png)

- **Windows side (fiber):** orchestrator → physical client (phases P0–P6) → **AdaptiveClient (MW06)** → SafeClient
  MW05E (unchanged) → V2700 protocol (HMAC, TTL, anti-replay).
- **Android/Termux side (Starlink):** one-block script → unchanged MW05E v3 server, with a persistent journal
  (fsync per record), idempotency per `task_id` bound to the payload hash, `COMPUTE_TASK` and `COMPUTE_STATUS`,
  and the V2700 TaskWorker.
- **Transport:** Tailscale (WireGuard), over a direct path or via a DERP relay; the server listens only on the phone's
  Tailscale address.
- **Files (package, ephemeral secret and evidence):** Taildrop, within the same private network.

### 3.1 Adaptive timeout
- RFC 6298 estimator over the network RTT: SRTT + 4·RTTVAR, **floor 1 s**, ceiling 10 s.
- Doubles (back-off) on each timeout.
- Adds an EWMA of the server-side execution time, per task class.
- Only uses samples from responses that are **verified and correlated** to a first transmission.

### 3.2 Persistence of intents (ledger)
- Each intent is written **before** sending, in JSONL with fsync per record and a single-writer lock.
- Internal damage makes opening **fail closed**. A truncated tail is cut off and preserved in `.torn`.
- Records: `intent`, `attempt`, `retry_auth` and `outcome`.

### 3.3 State machine and automatic reconciliation

![State machine](../assets/mw06/fig-maquina-estados-en.png)

- **Not sent** (refusal, connection timeout): back-off and resend of the **same** `task_id`.
- **UNKNOWN / PENDING:** status query **only**, never a blind resend.
- **NOT_RECEIVED:** resend of the same `task_id`. Server idempotency absorbs a delayed original.
- **INTERRUPTED:** terminal. The optional retry was **disabled** in all physical executions.
- **`task_id` already known:** answered from the ledger if terminal, resumed via status if open.

### 3.4 Recovery after abrupt client termination
`reconcile()` reopens the ledger and resumes all open intents with the **original identifiers**, querying the
status before any resend.

### 3.5 Baseline
Defaults of the **MW05E SafeClient**: fixed 10 s timeout, a single send, UNKNOWN resolution via status (20 × 0.5 s), no
ledger. The baseline is recorded in a ledger for verification only, without changing its behavior.

## 4. Unit tests and emulated experiments

**Unit tests:** 76/76 passed (record run of 12 December 2026, Python 3.14.6), and 76/76 again on this repository
layout when the publication candidate was prepared. The state-machine tests use a simulated client: they are **logic** tests,
not network evidence.

**Local emulation (final round r4):** real MW05E server and real TCP on 127.0.0.1, with failures emulated by a proxy.
**It is not physical evidence.**

![Emulation](../assets/mw06/fig-emulacao-en.png)

| Scenario (r4) | Baseline | Adaptive |
|---|---|---|
| S1 clean (20) · S2 response lost after execution (10) | 20 · 10 (cache) | 20 · 10 (cache) |
| S3 connection reset (10) · S4 5 s outage per task (10) | **0 · 0** | **10 · 10** |
| S5 1.5 s spike (10) | 10 | 10 (cache, after early timeout) |
| S6 client process crash (5 in flight) | **5 intents lost by the client** (1 of them executed on the server, with no outcome known to the client) | **5/5 reconciled**, ids preserved |
| S7 server restart with a task in execution | INTERRUPTED, no re-execution | INTERRUPTED, no re-execution |
| Intents without a final result / duplicates | 25/71 · 0 | **0/71 · 0** |

## 5. Starlink–fiber physical communication

**Environment (declared by the operator):**
- Windows on optical fiber;
- Motorola Edge 40 Neo with Android 15/Termux, on Starlink only, with mobile data turned off;
- Tailscale between the two.

**Procedure:**
- **Windows:** a single PowerShell command automates integrity, transfer, ephemeral secret, authenticated wait,
  collection and verification.
- **Android:** a single block in Termux.
- **No netlink:** Android 15 denies netlink. The Tailscale address comes from Windows in an HMAC-authenticated
  configuration and is verified by **bind probe**, a check recorded as **weaker** than interface listing.

![Latency](../assets/mw06/fig-latencia-en.png)

| Execution | Probes | Loss | p50 | p95 | Tailscale path |
|---|---|---|---|---|---|
| Phase 1 (12 Dec 03:42 UTC) | 30 | 0 % | 181.6 ms | 577.5 ms | 9 **direct** responses, 0 DERP |
| Phase 2 (12 Dec 04:30 UTC) | 30 | 0 % | 175.4 ms | 1165.8 ms | P0: 3 **DERP** (`sao`) → P6: 5 **direct** |

The direct/DERP path varied between executions. The latency tail was not attributed (instrumentation is lacking).

## 6. Physical phase 1 — no interruptions (PASSED)
- Baseline **10/10**; adaptive **10/10**, with 1 recovered from the journal **without re-execution** after an adaptive
  timeout caused by a latency spike.
- Duplicates 0, orphans 0, executed without confirmation 0.
- `NO_DUPLICATE_EFFECTS_PASS` on the phone and in the independent re-verification on Windows.

## 7. Physical phase 2 — interruptions via airplane mode and client crash

### 7.1 Formal result: inconclusive (preserved)
Both cut windows (P4) were classified **CUT_NOT_OBSERVED**, and the formal comparison was
**inconclusive**. The criterion was **not** changed and the windows were **not** reclassified.

### 7.2 Diagnosis of the inconclusive windows

![P4 timeline](../assets/mw06/fig-linha-do-tempo-p4-en.png)

| | Baseline | Adaptive |
|---|---|---|
| Link went down (1st probe failure) | −7.0 s before the cut ENTER | −5.9 s |
| Program requests restoration | +30.0 s | +30.0 s |
| Link came back (1st delivery) | ≈ +38 s | ≈ +39 s |
| "Restored" ENTER (end of the declared window) | +40.2 s | +40.5 s |
| Probes delivered within the window | **3** | **2** |

**Cause:** the protocol asked for the ENTER **after** restoration. Wi-Fi came back on and that ENTER came about 2 s later,
so legitimate deliveries occurred within the declared window. The count by probe start was correct: no
probe started before the cut was counted inside.

### 7.3 Descriptive observations (no formal comparison value)
- Tasks overlapping the measured outage (~46 s): baseline **2/15** (13 gave up and **were never executed**);
  adaptive **16/16**.
- Totals: baseline 41/54; adaptive 54/54.
- **P5, abrupt client crash** (200×200 matrix): 2/2 reconciled with the original ids, one execution per task
  in the journal.
- 0 duplicates, 0 orphans, 0 executed without confirmation.

## 8. Complementary P4 validation (PASSED, reported separately)

**What changed** (only the measurement protocol, decided **before** the execution based on the diagnosis in section 7.2):
- the Motorola's Wi-Fi **explicitly turned off**;
- end of the cut declared with Wi-Fi **still off**, followed by a 10 s margin.

**What did not change:**
- the `CUT_OBSERVED` criterion, **byte-for-byte identical**;
- P0–P3, P5 and P6 were not repeated.

| | Baseline | Adaptive |
|---|---|---|
| Cut | **CUT_OBSERVED** (7 probes, 0 delivered) | **CUT_OBSERVED** (7 probes, 0 delivered) |
| Schedule (1 task every 3 s) | 42 slots, 0 discarded | 42 slots, 0 discarded → `comparable: true` (the tool's criterion; not a statistical equivalence of the outages) |
| Measured outage (outer bounds) | 71.0 s | 55.9 s |
| Tasks overlapping the outage | **2/24** (22 gave up and **were never executed**) | **19/19** |
| Total | 20/42 | **42/42** |
| Duplicates / orphans / without confirmation | 0 / 0 / 0 | 0 / 0 / 0 |

Caveat: the baseline's Wi-Fi took 23.2 s to come back on after the instruction, and the adaptive one's 7.6 s. The outages
were therefore **unequal**.

## 9. Recovery times (extracted from the original records)

**Definition:** time between the **first probe delivered** after the outage and the confirmation of each task overlapping it.

![Recovery](../assets/mw06/fig-recuperacao-p4c-en.png)

| Execution | Baseline | Adaptive |
|---|---|---|
| Complementary P4 (cuts observed) | 3.3–4.2 s (only the 2 survivors) | **0.0–4.1 s; p50 1.6 s** (19 tasks) |
| Phase 2 (descriptive, cuts not observed) | 0.6–1.5 s (2 survivors) | 0.4–6.6 s; p50 1.3 s (**12 of the 16** overlapping; the other 4 were confirmed before the first delivered probe) |

## 10. Consolidated comparison

![Physical totals](../assets/mw06/fig-totais-fisicos-en.png)

| Physical execution | Baseline | Adaptive |
|---|---|---|
| Phase 1 | 10/10 | 10/10 |
| Phase 2 | 41/54 | 54/54 |
| Complementary P4 | 20/42 | 42/42 |
| **Total** | **71/106** | **106/106** |
| Duplicate executions (all phases) | 0 | 0 |

The baseline's 35 unconfirmed tasks **were not executed** on the server: they were lost, not duplicated.

## 11. Chain of custody of the evidence
1. **Execution and collection:** each physical execution generates the client evidence (JSONL, ledgers, `RUN_INFO.json`,
   `SHA256SUMS`), packaged with `.sha256` and sent to the phone.
2. **Verification on the phone:** checks the SHA-256 on arrival and the client manifest. Records the binding
   (`client-binding`: hash of the client zip, `RUN_INFO`, ledger hashes, `BIND_CHECK.txt`), copies the server
   journal, runs `mw06_verify` and writes its own manifest.
3. **Return to Windows:** the verification zip returns to Windows, where its hash and its binding to the client zip
   of **this** execution are checked.
4. **Independent re-verification:** Windows re-verifies over the exported journal. The verdicts were identical in
   all phases.
5. **Secret and privacy:**
   - new HMAC secret per execution, never displayed; temporary files deleted (Windows: 0; phone: 0, checked
     by the operator);
   - in the evidence: only 16-hex fingerprints and **no** real Tailscale address.
6. **Package and manifest:** consolidated with SHA-256 (section 1).

## 12. Independent reviews (Codex and audit)

| Track | Result |
|---|---|
| Core r1 | 7 findings (3 high, 3 medium, 1 low): fixed |
| Core r2 | 1 fixed, 6 partial and 1 new high (verifier scope): fixed |
| Independent audit of the physical experiment (AI agent) | READY_WITH_FIXES: 3 high, 6 medium, 8 low, all addressed |
| Physical experiment r3 → r4 (targeted) | NOT_READY (risk of misleading evidence) → fixed → **READY** |
| Netlink fix r1–r3 | Peer pinning, freshness, signals, NUL loops: fixed; r3 with no new high finding |
| Last netlink fixes (r4) | Verdict **NOT_READY** (individual findings PARTIAL; conditional concurrency risk) → concurrency fix |
| Concurrency fix r1 → r2 | 1 high (Phase 2 guard not reading verdicts) → fixed → **READY** |
| Complementary P4 | **READY**: legitimate correction of the measurement protocol, reported separately |
| Final documentation audit (Codex and AI agent) | Codex **ACCURATE** after 4 numeric corrections; AI-agent audit of the final documents: presentation and disclosure fixes, no numeric error |

Accepted and documented residuals:
- **Authorized-retry fencing:** the frozen server cannot fence a delayed authorized retry; the option
  was disabled in all physical executions.
- **Cleanup with identical mtime across executions:** non-blocking, with one orchestrator at a time (lock on Windows).

## 13. Technical and experimental limitations
- One execution per phase; no statistics or confidence intervals.
- Network environment and cuts declared and performed manually by the operator.
- Unequal outages in the complementary P4 (71.0 s vs. 55.9 s).
- The complementary P4 used an end-of-cut protocol different from that of Phase 2 (corrected and declared before the
  execution). The Phase 2 windows remain inconclusive.
- Latency tail not attributed; direct/DERP path unstable between executions.
- Address check by bind probe, weaker without netlink.
- The baseline is the SafeClient default, not the complete MW05E remote client.
- Accepted residuals: see section 12.
- **Out of scope:** production readiness; physical distributed consensus; universal exactly-once guarantee;
  simultaneous bandwidth aggregation; automatic failover between providers.

## 14. Reproduction instructions

**Environment:** Windows 11 with Python 3.14 and Tailscale; Android with Termux, Python 3.14 and authorized storage;
same tailnet. Run the commands from `validation/multiwan-mw06/`.

1. **Export V2700 read-only.** The tools expect it under `base/v2700`, which is git-ignored:
   `mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700`.
2. **Tests:** `python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes` (76 tests).
3. **Local emulation** (loopback only; **not** physical evidence):
   `python -B tools/mw06_local_compare.py --out evidence/<new> --outage 5`.
4. **Generate the field packages:** `python -I -B tools/mw06_package.py` (self-test included).
5. **Prepare Termux** (once): install the dependencies, transfer the package and run the smoke test. See
   `physical/OPERADOR_MW06_PT.md`, sections 2 to 4 (the operator guides are in Portuguese).
6. **Phase 1:** `python -I -B physical/windows/mw06_orquestrador.py --fase 1 --skip-package-send`, plus the Termux
   single block (`physical/termux/BLOCO_UNICO_PT.txt`, pinned hash).
7. **Complementary P4:** `... --fase 2 --somente-p4 --skip-package-send --cut-method wifi-off --cut-seconds 30
   --post-cut 60`, with the same block; cut protocol as in section 8.
8. **Verification:** automatic. Independent: `python -I -B tools/mw06_verify.py --journal <journal>
   --ledger <ledger> --prefix <prefix>`.

The physical procedure needs two devices on different providers in the same tailnet, and an operator who performs
the cuts. It never opens a public port: the server listens only on the phone's Tailscale address.
