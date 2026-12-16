# Nexus Runtime Platform V2800 — M07 physical closed mesh

**Experimental completion:** 2026-12-16 · **Reference:** V2700.0.0 · **Classification:** experimental, separate laboratory; documentation only.

Português: [M07 — malha fechada física](NEXUS_V2800_M07_MALHA_FECHADA_PT.md)

> This repository edition summarizes the author's signed consolidated M07 dossier (v1.1). It describes an isolated physical pilot, not new behavior of the public runtime, a new release, or production certification. The raw evidence and laboratory adapters are not included. The figures are reported by the laboratory's verifier and dossier; this documentation update does not repeat the physical tests.

## 1. Scope and architecture

M07 extends earlier single-device M01–M06-B closed-mesh experiments to two physical devices and two access networks. It is a separate campaign from MW06 Adaptive Multi-WAN.

| Component | Placement and role |
|---|---|
| N1, N2 | Windows: two consensus members; DPAPI-protected identity custody |
| N3 | Android/Termux: third consensus member; app-sandbox file custody (0600) |
| Executor | Android/Termux: validates quorum proofs, performs synthetic tasks and records durable results |
| Controller | Windows: proposes grants and task-specific permits, dispatches and reconciles results |

The operator declared Windows connected to terrestrial fiber and Android to Starlink Wi-Fi (mobile data disabled). Both used a private Tailscale overlay; USB was used for evidence/file transfer, not the consensus data path. The devices were at the same physical site. The reference engine remained unchanged according to the laboratory preservation checks.

The fixed three-member manifest binds cryptographic identities. Application-layer sessions use authenticated X25519/Ed25519 key exchange and ChaCha20-Poly1305; permits use Ed25519 signatures by two distinct members. The task permit binds the task payload hash, holder, grant token and nonce. The local SQLite transaction binds permit consumption, effect and completion. The executor's highest adopted grant index acts as the fencing token.

## 2. Physical result

| Indicator | Reported result |
|---|---|
| Original acceptance verifier | 10/10, PHYSICAL, one valid run |
| Physical devices / consensus members | 2 / 3 |
| Common committed log | 7 entries, final commit index 7 |
| Certified authority | 2 grants and 4 task permits; 8 valid verification operations on 6 distinct certificates |
| Android computation | 4 synthetic tasks completed; 4/4 signed results verified |
| Durable records | 4 permits, 4 effects, 4 completions; 0 duplicate effect IDs |
| Replay/recovery | 3 durable replay responses; lost reply reconciled after controller restart |
| Encrypted sessions accepted by N3 | 410; 0 plaintext rejection events reported |
| Controlled physical cut | 3 consecutive failed probes; 147.1 s between N3 messages observed across the cut |
| Loss of quorum | New permit refused after N3 isolation and N2 stop |
| Recovery | Pending task reconciled; new grant token 6 reached N3; no open intents at completion |
| Shutdown | All four experimental processes exited normally |

Two physical negative controls (minority permit and no-quorum permit) and four certificate reverification controls were rejected. Local and emulated checks are separate and are not counted as physical acceptance results.

The first physical startup aborted because the phone won the election before Windows members started their election timers. The Windows orchestrator's startup order was corrected and the second physical run completed. Both attempts were preserved; the incomplete-run verifier has a documented robustness limitation.

## 3. Structural limitations

- Two members reside on the same Windows machine. Three processes do **not** provide three independent physical failure domains. During the phone's outage, the Windows pair could still certify a permit, but the remote executor was unreachable.
- An already certified permit remains consumable while its grant is current at the executor. Loss of network quorum alone does not revoke a previously issued permission. A task pending during the cut was reconciled before the newer grant was adopted.
- Atomicity is local to SQLite; consensus commit and the external effect are not one distributed atomic transaction. The experiment establishes neither universal exactly-once execution nor arbitrary external-effect safety.
- No PreVote; a rejoining member's increased term caused approximately 8.6 seconds without a leader. Mobile identity custody is software-based, not hardware-backed.
- One valid run, synthetic tasks, controlled cut, same site; no statistics, provider failover, production readiness, active-attack resilience or fault tolerance across three independently hosted members were established.
- An external independent evaluation remains pending. The M07 laboratory is not integrated into the legacy runtime on main.

## 4. Formalization and evidence integrity

The privately retained original evidence package is identified in the consolidated dossier by SHA-256:

- Original M07 evidence package: `ff4fdffa53a0bb6757765bc38b8f2fa7c83c0e36e597a0ed727c4662dab77c94`
- Author's signed consolidated dossier v1.1: `c93f23d88eedc9ca44f1037a60ede375f362de053dc3741f9fcc1f9c02950b14`

The author signed the consolidated PDF through Gov.br on 2026-12-16. The supplied offline conformity report recorded an approved signature and approved certification path. A local check verified the cryptographic signature and confirmed the signed PDF's hash matches the report; the pre-signature PDF bytes were preserved. The certificate chain was not independently revalidated online. The signature authenticates the dossier, not this derived Markdown document or the experimental claims as independently certified.

The signed PDF, conformity report, raw evidence, keystores, local infrastructure metadata and private addresses remain outside the public repository. The evidence package's bytes were not rehashed during this documentation preparation; its identifier is taken from the signed dossier. Evaluation materials may be considered for controlled access by agreement with the author.

## 5. Next milestone

Define and freeze acceptance criteria for a three-physical-device PoC with independent failure domains, hardware-backed custody where available, measurable recovery and independently reviewable evidence. This is a proposal, not a completed campaign. Preserve the public V2700 reference release and MW06 pre-release unchanged.
