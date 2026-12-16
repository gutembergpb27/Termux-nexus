<p align="center"><img src="assets/brand/nexus-v2700-banner.svg" alt="Nexus Runtime Platform V2700 — From vision to engineering. From engineering to evidence." width="100%"></p>

<p align="center"><strong>English</strong> · <a href="README.pt-BR.md">Português (Brasil)</a></p>

<p align="center">
  <a href="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/ci.yml"><img src="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/ci.yml/badge.svg" alt="Nexus Runtime CI"></a>
  <a href="https://github.com/gutembergpb27/Termux-nexus/releases"><img src="https://img.shields.io/github/v/release/gutembergpb27/Termux-nexus?include_prereleases&label=release" alt="Release (including pre-releases)"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gutembergpb27/Termux-nexus" alt="License"></a>
  <img src="https://img.shields.io/badge/python-3.14%20%7C%20CI-3776ab" alt="Python 3.14 in CI">
  <a href="https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724"><img src="https://img.shields.io/badge/tests-1103%20passed%20%C2%B7%201%20xfailed%20%40%20d783a86-16a34a" alt="Tests: 1103 passed, 1 xfailed at d783a86"></a>
  <a href="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/consensus-lab.yml"><img src="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/consensus-lab.yml/badge.svg" alt="consensus-lab"></a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#status-at-a-glance">Status</a> ·
  <a href="#capabilities-and-limitations">Capabilities</a> ·
  <a href="#multi-wan-physical-experiments">Multi-WAN</a> ·
  <a href="#m07-physical-closed-mesh">M07</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#milestone-timeline">Timeline</a> ·
  <a href="#validation-and-evidence">Evidence</a> ·
  <a href="#installation-usage-and-tests">Quick start</a> ·
  <a href="#documentation-and-next-objectives">Docs</a>
</p>

> [!IMPORTANT]
> **Nexus Runtime Platform V2700.0.0 — Final Reference Release** · MIT License
>
> [Release v2700.0.0](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0) · [Download the public package (.zip)](https://github.com/gutembergpb27/Termux-nexus/releases/download/v2700.0.0/Nexus-V2700.0.0-reference.zip) · [SHA-256 file](https://github.com/gutembergpb27/Termux-nexus/releases/download/v2700.0.0/Nexus-V2700.0.0-reference.sha256) · [Release notes](RELEASE_NOTES_v2700.0.0.md)
>
> Validated operational scope: the consensus-authorized execution reference implementation on **one Windows host, loopback only (127.0.0.1)**. Functional stability is demonstrated within that scope. **Not a production certification.**

---

## Overview

Nexus Runtime Platform is an **experimental distributed runtime** for research
and validation of resilient computing infrastructure. It combines runtime
lifecycle management, HMAC-authenticated compute and liveness messages (the
unauthenticated legacy sync path is disabled), hash-chained persistence, a
compute task pipeline, diagnostics and observability in a modular Python code
base.

The project follows one idea: **From vision to engineering. From engineering
to evidence.** It is developed **evidence-first**. A capability is described
as implemented only when code, tests and recorded evidence support it, and
every known gap is stated explicitly.

Since **v2700.0.0** the repository holds two separate technology paths:

| Path | What it is | Status |
|---|---|---|
| **Legacy runtime** | `NexusDistributedCore`, rendezvous hub, CLI, HTTP endpoints, hash-chained persistence and compute pipeline | **No consensus.** Fail-closed cluster mode (QS-C01, W08-B): distributed writes stay blocked in every mode. All restrictions below still apply |
| **V2700.0.0 consensus reference implementation** | Consensus-authorized execution in `nexus/compute/` (`consensus_*`, `quorum_*`, `loopback_pilot`, `local_fenced_sink`) with tests in [`validation/consensus-lab`](validation/consensus-lab/README.md) | Majority consensus between 3 processes, leader election, quorum-certified Ed25519 grants, token fencing, protected execution, persistence and recovery, demonstrated on **one Windows host over loopback**. **Not wired into the legacy runtime** |

---

<!-- NEXUS_R55_MILESTONE_BEGIN -->
## Recovery R5.5 — experimental verification milestone (2026-11-29)

**From implementation to evidence. From evidence to verification.**

Independent read-only reviews of a **separate Windows laboratory** examined the experimental r10 candidate, its recorded code integrity and targeted U7/I9 validation-harness corrections. DN01/DN02 also documented a G4/U10b/I10 acceptance-criteria conflict and a possible verdict-precedence weakness that require follow-up. These are **local, operator-provided experimental findings**, not new capabilities of `main` or a production-safety certification.

The r10 implementation and raw evidence are **not included in this public repository update**. Formal normative approval, G8.9, required controls and the full G9 campaign remain pending. See the [experimental verification report](docs/NEXUS_V2700_R55_EXPERIMENTAL_VERIFICATION_EN.md) and [Portuguese version](docs/NEXUS_V2700_R55_VERIFICACAO_EXPERIMENTAL_PT.md).

---
<!-- NEXUS_R55_MILESTONE_END -->
## Status at a glance

State of `main` at `42fc04c` (2026-12-04, release `v2700.0.0`).

| Area | Current state |
|---|---|
| Nature | Experimental research runtime. **Not production software.** |
| Consensus | **Legacy runtime: none.** No election term, vote, leader fencing or majority commit. **V2700.0.0 reference implementation:** majority consensus between 3 processes with election, quorum-certified grants and token fencing, demonstrated on one Windows host over loopback; not wired into the legacy runtime. |
| Cluster mode | **Fail-closed by default** (W08-B, PR #104). Local writes require an explicit `NEXUS_CLUSTER_MODE=single`. Without a cluster mode, writes, peer sync and promotion are blocked. Distributed mode never writes, and an invalid configuration refuses to start. See the [migration guide](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md). |
| CI on `main` | At `42fc04c`: all **4 checks passed**. The three required checks report **1,103 passed, 1 xfailed** ([run 47462934364](https://github.com/gutembergpb27/Termux-nexus/actions/runs/47462934364)), the same counts as at `d783a86` on 2026-11-23 ([run 45092228724](https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724)). `consensus-lab` reports **40 passed, 0 failed, 0 errors, 0 skipped** ([run 47462934394](https://github.com/gutembergpb27/Termux-nexus/actions/runs/47462934394)). |
| Releases | Final reference release [`v2700.0.0`](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0), with a **limited operational scope**: one Windows host, loopback only. It closes the V2700 line (`rc1`, `rc2`) and adds the consensus-authorized execution path; see the [release notes](RELEASE_NOTES_v2700.0.0.md). It is the GitHub "Latest" release; earlier releases are preserved. Published evidence supports the documented contracts and scenarios; it is not a production-readiness certification. |
| Experimental pre-release | `v2800.0.0-alpha.1`: MW06 Adaptive Multi-WAN laboratory, outside the runtime; see the [release notes](RELEASE_NOTES_v2800.0.0-alpha.1.md). It is a **pre-release** and does not replace `v2700.0.0` as "Latest". |
| Cross-device labs | Physical Multi-WAN experiments between Windows and Android are **experimental and outside the runtime on `main`**; see [Multi-WAN physical experiments](#multi-wan-physical-experiments). |
| M07 closed mesh (separate lab) | Physical pilot on two devices, three consensus members: **10/10** acceptance criteria reported by the laboratory verifier. [M07 report](docs/NEXUS_V2800_M07_CLOSED_MESH_EN.md). Not a new runtime release. |

---

## Capabilities and limitations

### ✅ V2700.0.0 consensus reference implementation (separate from the legacy runtime)

Demonstrated on 2026-12-04 on **one Windows host, loopback only** (Windows 11, Python 3.14.6, `cryptography` 51.0.0). Details: [release notes](RELEASE_NOTES_v2700.0.0.md) · [consensus lab](validation/consensus-lab/README.md).

| Capability | Demonstrated behavior |
|---|---|
| Consensus between three processes | Three node processes, each with its own state, over loopback TCP. Raft-style engine with two commit-safety fixes |
| Leader election | A leader is elected; after a hard kill of the leader and a restart of all nodes, a new term and leader follow |
| Quorum authorization | An `EXECUTION_GRANT` is committed by majority before any execution is authorized |
| Ed25519 signatures | Signed cluster manifest; commit certificates signed by the nodes and verified before adoption |
| Operational fencing | A stale token is rejected after a newer grant (`FenceRejected`): the handler does not run and nothing is written |
| Protected execution | A worker in its own process runs the task exactly once; effect and completion are written atomically under the certified token |
| Persistence and recovery | Grant and completion survive restart; the unproven commit index is limited (fail-closed); a replay does not re-run the task |

Limits of this path: single host, no channel encryption, the launcher holds all node keys, only the grant (not the task) is replicated, and the original engine path is fixed at `C:\Nexus-v31-auditoria`. It is **not** wired into the legacy runtime and is **not** a production certification.

### ✅ Legacy runtime on `main`

| Capability | Notes |
|---|---|
| Hash-chained append log | Checkpoint and optional external anchor |
| HMAC message envelopes | TTL and replay protection; one cluster-wide shared secret |
| Fail-closed cluster mode (QS-C01 + W08-B) | Local writes only with explicit `NEXUS_CLUSTER_MODE=single`. Legacy peer sync is disabled in every mode. Missing configuration blocks writes, sync and promotion, and invalid configuration refuses to start. Not yet physically revalidated |
| Authenticated MASTER liveness probe | `MASTER_PROBE` / `MASTER_PROBE_ACK`. Not yet physically revalidated |
| Compute task pipeline | Task queue, worker and completion registry |
| CLI | `version`, `doctor`, `status`, `peers`, `cluster` |
| Runtime HTTP endpoints | `/liveness`, `/readiness`, `/health`, `/status`, `/cluster`, `/metrics` |

### 🧪 Experimental (in the repository, not wired into the runtime)

| Component | Status |
|---|---|
| S1–S5 validation harness | Validation tooling, see [`validation/s1-s5-harness`](validation/s1-s5-harness/README.md) |
| Hardened rendezvous hub prototype | Not wired into the runtime, see [`validation/hub-hardening`](validation/hub-hardening/README.md) |
| Distributed compute dispatcher / transport executor | Not wired to the live runtime |
| In-memory cluster manager / replicator | `nexus/cluster/`, in-memory only |

### ⛔ Not yet demonstrated in the legacy runtime

| Property | Status |
|---|---|
| Distributed consensus | Absent in the legacy runtime. Demonstrated on loopback by the V2700.0.0 reference implementation, not wired in |
| Persistent election term and vote | Absent in the legacy runtime. Present in the V2700.0.0 reference implementation |
| Leader fencing | Absent in the legacy runtime. Token fencing demonstrated by the V2700.0.0 reference implementation |
| Majority commit | Absent in the legacy runtime. Demonstrated by the V2700.0.0 reference implementation |
| Partition safety | Not demonstrated |
| Exactly-once execution | Not demonstrated |
| Per-node cryptographic identity / TLS | Absent |
| Data durability across leader change | Not demonstrated |
| Safe replication for N > 1 | Not demonstrated. Distributed writes are blocked in every mode |

### Known limitations

Details are in [PROJECT_STATE](docs/PROJECT_STATE.md) and the
[W08-A consensus safety audit](docs/NEXUS_V2700_W08A_CONSENSUS_SAFETY_AUDIT.md).

- **No distributed consensus in the legacy runtime.** There is no election
  term, vote, leader fencing or majority commit in `NexusDistributedCore`. The
  V2700.0.0 reference implementation is separate, runs on one host over
  loopback, and is not wired into the runtime.
- **Quorum is a hub-visible count.** Promotion counts the peers listed by the
  rendezvous hub's unauthenticated `GET /peers`. It is not a vote.
- **Dual MASTER is possible** under an asymmetric partition, where all nodes
  reach the hub but a follower cannot reach the master. It is resolved
  afterwards by lexicographic id.
- **`single` mode is an operator assertion, not a safety mechanism.** The
  runtime cannot prove that no other node exists: the hub peer list is
  unauthenticated and an empty list proves nothing. Running `single` on more
  than one node creates independent, divergent writers. (PR #104 removed the
  earlier unsafe `NEXUS_CLUSTER_SIZE=1` default.)
- **Log rotation loses history.** Each rotation deletes the previously rotated
  file.
- **Axis 10/11 predate QS-C01.** See the warning under
  [Validation and evidence](#validation-and-evidence).
- **Network hardening is incomplete.** The core TCP server lacks accept-side
  timeouts. The web panel is unauthenticated and binds `0.0.0.0`.

---

## Multi-WAN physical experiments

Experimental cross-device laboratories on physical devices, run separately from the runtime on `main`:

- **Links:** Starlink and fiber, **as declared by the operator** (not measured by the tooling).
- **Devices:** a Windows computer and a **Motorola Edge 40 Neo** running Android/Termux.
- **Transport:** TCP over **Tailscale**.

| Highlight | Result | Evidence class |
|---|---|---|
| MW05E physical remote compute pilot | **66/66** completed-task identifiers correlated across Windows, the Android server and its journal | Client side independently re-verified; server and journal side operator-reported |
| MW05F · MW05G · MW05J later audit | **65/65** retained output hashes recomputed and matched (the 66th output was not retained; it was reconstructed with a matching hash) | Operator-reported |
| MW05K-2 physical pilot | **20/20** invalid requests individually correlated with server rejections; **no invalid task admitted or completed** | Verifier-reported; client side independently re-checked |
| MW06 Adaptive Multi-WAN (fiber ↔ Starlink, real cuts) | Complementary P4, 2 cuts observed: adaptive **42/42** vs baseline 20/42; tasks overlapping the outage **19/19** vs 2/24; 0 duplicates. Phase 2 formal comparison **inconclusive** (cuts not observed) | Verified on the phone and re-verified independently on Windows; one execution per phase |

Reports: [Multi-WAN 01–03](docs/NEXUS_V2700_MULTIWAN_01_03_EN.md) · [Multi-WAN 04C](docs/NEXUS_V2700_MULTIWAN_04C_EN.md) · [Multi-WAN 05E](docs/NEXUS_V2700_MULTIWAN_05E_EN.md) · [Multi-WAN 05 series](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) · [MW05K-2 physical pilot](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md) · [MW06 Adaptive Multi-WAN](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md).

> [!IMPORTANT]
> These experiments show authenticated cross-device communication, remote
> compute correlation and rejection of invalid requests. They are **not**
> validation of consensus between physical machines: the V2700.0.0 consensus
> reference release was validated on a single Windows host over loopback.
> M07 below is a separate closed-mesh laboratory, not part of MW06.

---

## M07 physical closed mesh

**2026-12-16 — experimental milestone (separate laboratory).** Three consensus
members on two physical devices (Windows and Android), private encrypted
transport over a fiber ↔ Starlink topology declared by the operator.

- Original laboratory verifier: **10/10 physical acceptance criteria**.
- Four synthetic tasks executed on Android; four signed results; no duplicate effects.
- Controlled physical cut, refusal of a new permit without majority, recovery and reconciliation.
- Six distinct certificates (eight verification operations); private dossier signed by the author.

The majority is concentrated on the Windows device. This is not three
independent failure domains, automatic provider failover, universal
exactly-once execution or a production certification. The public reference
release and MW06 pre-release are unchanged. Raw evidence remains under
controlled custody; figures are from the signed dossier, not new CI runs.

[Technical summary (EN)](docs/NEXUS_V2800_M07_CLOSED_MESH_EN.md) ·
[Português](docs/NEXUS_V2800_M07_MALHA_FECHADA_PT.md).

---

## Architecture

The first diagram shows the **legacy runtime** components on `main` and how they connect. Solid
links are wired into the runtime. Dashed links are experimental components
that exist in the repository but are **not** wired into the live runtime.

```mermaid
flowchart TB
    subgraph OPS["Operator side"]
        CLI["nexus CLI"]
        CLIENT["RuntimeClient / NexusClient"]
    end

    subgraph NODE["Runtime node · NexusDistributedCore"]
        WEB["Web panel HTTP · /liveness /readiness /health /status /cluster /metrics"]
        POLL["Polling loop"]
        TCP["TCP server · HMAC for COMPUTE_TASK and MASTER_PROBE · legacy sync refused"]
        INTAKE["Message intake and dispatch"]
        GATE{"Cluster-mode gate · explicit single and no other node visible ?"}
        BLOCKED["Distributed sync and writes refused · fail-closed"]
        subgraph STORE["Persistence"]
            LOG["Hash-chained append log"]
            CKPT["Checkpoint"]
            ANCHOR["External anchor · optional"]
        end
        subgraph COMPUTE["Compute"]
            QUEUE["Task queue"]
            WORKER["Task worker"]
            DONE["Completion registry"]
        end
    end

    HUB["Rendezvous hub · nexus_rendezvous.py · POST /register /heartbeat · GET /peers"]
    PEER["Advertised MASTER peer"]

    CLI --> CLIENT
    CLIENT -->|"HTTP GET"| WEB
    CLI -->|"GET /peers"| HUB
    POLL -->|"register and heartbeat"| HUB
    HUB -->|"peer list · discovery only"| POLL
    POLL -->|"MASTER_PROBE / MASTER_PROBE_ACK · HMAC"| PEER
    TCP --> INTAKE
    INTAKE --> GATE
    GATE -->|"yes · NEXUS_CLUSTER_MODE=single"| LOG
    GATE -->|"no · unconfigured or distributed"| BLOCKED
    LOG --> CKPT
    CKPT -.-> ANCHOR
    INTAKE --> QUEUE
    QUEUE --> WORKER
    WORKER --> DONE

    subgraph EXP["Experimental · not wired into the runtime"]
        HHUB["Hardened hub prototype · validation/hub-hardening"]
        DISP["Compute dispatcher and transport executor"]
        CMGR["In-memory cluster manager and replicator · nexus/cluster"]
        HARN["S1–S5 validation harness"]
    end

    HHUB -.->|"proposed replacement"| HUB
    DISP -.->|"not wired"| QUEUE
    CMGR -.->|"not wired"| NODE
    HARN -.->|"observes"| NODE

    classDef core fill:#111827,stroke:#3B82F6,color:#E5E7EB
    classDef gate fill:#0B1220,stroke:#22D3EE,color:#E5E7EB
    classDef stop fill:#0B1220,stroke:#94A3B8,color:#94A3B8,stroke-dasharray:4 3
    classDef exp fill:#0B1220,stroke:#06B6D4,color:#94A3B8,stroke-dasharray:5 4
    class WEB,POLL,TCP,INTAKE,LOG,CKPT,QUEUE,WORKER,DONE,HUB,CLI,CLIENT core
    class GATE gate
    class BLOCKED,ANCHOR stop
    class HHUB,DISP,CMGR,HARN exp
```

**How MASTER liveness and promotion work in the legacy runtime, and why this is not consensus:**

```mermaid
flowchart TB
    F["Follower polling loop"] --> D["Discover advertised MASTER via hub GET /peers"]
    D --> P{"Authenticated MASTER_PROBE acknowledged?"}
    P -->|"yes"| R["Refresh MASTER liveness timestamp"]
    P -->|"no, until timeout"| Q{"This node is the highest-id candidate and the hub-visible peer count reaches the configured majority?"}
    Q -->|"yes"| M["Promote to MASTER · no term, no vote, no fencing"]
    Q -->|"no"| W["Stay FOLLOWER"]
    M --> C["Dual MASTER resolved afterwards by lexicographic node id"]

    classDef warn fill:#0B1220,stroke:#94A3B8,color:#E5E7EB,stroke-dasharray:4 3
    class M,C warn
```

Hub advertisement is treated as discovery, not as proof of liveness. The
"quorum" used for promotion is a count of peers in the hub's
**unauthenticated** `GET /peers` response, not a vote.

**V2700.0.0 consensus reference implementation** (separate path, one Windows host, loopback only, not wired into the legacy runtime):

```mermaid
flowchart LR
    subgraph HOST["One Windows host · 127.0.0.1 only"]
        A["Node NO-A · own process"]
        B["Node NO-B · own process"]
        C["Node NO-C · own process"]
        G["EXECUTION_GRANT · majority commit · Ed25519 certificate"]
        S["Fenced effects sink · SQLite · token check"]
        W["Protected worker · own process"]
    end
    A <-->|"pairwise HMAC · loopback TCP"| B
    B <-->|"pairwise HMAC"| C
    A <-->|"pairwise HMAC"| C
    A --> G
    B --> G
    C --> G
    G -->|"certificate adopted → token"| S
    W -->|"execute once · commit with token"| S
    S -.->|"stale token → FenceRejected"| W

    classDef core fill:#111827,stroke:#3B82F6,color:#E5E7EB
    classDef gate fill:#0B1220,stroke:#22D3EE,color:#E5E7EB
    class A,B,C,W core
    class G,S gate
```

<p align="center"><img src="assets/brand/nexus-evidence-pipeline.svg" alt="Evidence pipeline: Vision → Engineering → Evidence" width="100%"></p>

---

## Milestone timeline

### Releases and merges on `main`

Selected milestones from the repository tags and merged pull requests.

| Date | Milestone |
|---|---|
| 2026-07-07 | `v1900` |
| 2026-07-08 | `v1950`, `v2000`, `v2100-catchup`, `v2100-failover` |
| 2026-07-11 | `runtime-v1-beta`, `runtime-v1.1-rc1` |
| 2026-07-16 | `v2300-alpha1` |
| 2026-07-19 | `v2300.0.0a1` |
| 2026-07-23 | `v2400.0.0` |
| 2026-07-25 | `v2500.0.0-rc1` |
| 2026-07-29 | `v2500.0.0-rc2` … `rc4`, `v2500.0.0` (GitHub "Latest" until 2026-12-04) |
| 2026-08-19 | `v2600.0.0-alpha.1` |
| 2026-08-28 | `v2700.0.0-rc1` |
| 2026-08-31 | `nirt-01-external-candidate` |
| 2026-09-02 | `nirt-02-audited-integration` |
| 2026-09-17 | `v2700.0.0-rc2` (pre-release) |
| 2026-11-04 | PR #101: QS-C01 fail-closed gate and MASTER liveness probe |
| 2026-11-04 | PR #102: W05–W07 validation harness and experimental hub hardening |
| 2026-11-05 | PR #103: W08-A consensus safety audit and post-RC2 status (documentation) |
| 2026-11-05 | PR #104: W08-B explicit fail-closed cluster mode |
| 2026-11-05 | PR #105: W09 bilingual presentation and brand identity |
| 2026-11-05 | PR #106: W08-B follow-up documentation |
| 2026-11-05 | PR #107: W11 hub fix, drains unread request bodies before closing rejected POSTs |
| 2026-11-23 | PR #108: Multi-WAN 01–03 cross-device documentation |
| 2026-12-04 | [PR #116](https://github.com/gutembergpb27/Termux-nexus/pull/116): V2700.0.0 consensus reference implementation and `consensus-lab` workflow |
| 2026-12-04 | [`v2700.0.0`](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0): **Final Reference Release** (GitHub "Latest") |

Pull requests merged before PR #116, including #101 to #108 above, are part of the `v2700.0.0` tag.

Release focus, as recorded in the original roadmap:

- early versions: persistence and runtime experiments;
- v2200: distributed nodes and the rendezvous hub;
- v2300: operational CLI and diagnostics;
- v2400: runtime integration and observability;
- v2500 RC1: unified runtime and cluster architecture;
- v2600 Alpha 1: compute lifecycle, durable state and startup recovery;
- v2700 RC1: durable execution, coordination, readiness and transport hardening;
- v2700.0.0: consensus-authorized execution reference implementation, single host, loopback only.

### Experimental milestones (laboratories, not on `main`'s runtime)

| Date | Milestone | Status |
|---|---|---|
| 2026-11-22 | Multi-WAN 01–03: authenticated messaging, Windows ↔ Android | Documented on `main`, with erratum ([EN](docs/NEXUS_V2700_MULTIWAN_01_03_EN.md#8-erratum-2026-11-23)) |
| 2026-11-22 | Multi-WAN 04C: authenticated remote compute | Documented ([EN](docs/NEXUS_V2700_MULTIWAN_04C_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_04C_PT.md)); Android-side figures from an operator transcript |
| 2026-11-23 | Multi-WAN 05E: physical remote compute pilot | Documented ([EN](docs/NEXUS_V2700_MULTIWAN_05E_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_05E_PT.md)) |
| 2026-11-23 | MW05F, MW05G, MW05J: private evidence audit | [Consolidated report](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) |
| 2026-11-23 | MW05K-2: local negative controls with simulated transport | [Consolidated report](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) |
| 2026-11-23 | MW05K-2: physical Windows–Motorola pilot of the negative controls | Executed; passed within the defined experimental limits ([EN](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md)) |
| 2026-12-12 | MW06: Adaptive Multi-WAN client layer, physical fiber ↔ Starlink validation with real cuts | Phase 1 passed; Phase 2 inconclusive (preserved); complementary P4 passed ([EN](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) · [PT](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md)); pre-release `v2800.0.0-alpha.1` |
| 2026-12-16 | M07: physical closed mesh, Windows ↔ Android | 10/10 physical criteria reported; separate lab ([EN](docs/NEXUS_V2800_M07_CLOSED_MESH_EN.md) · [PT](docs/NEXUS_V2800_M07_MALHA_FECHADA_PT.md)) |

---

## Validation and evidence

Evidence is grouped by how much it says about `main` today.

### 1 · Continuous integration on `main` (current)

On the merge commit `42fc04c` of [PR #116](https://github.com/gutembergpb27/Termux-nexus/pull/116) (2026-12-04), all four checks
passed, as they did on the PR head `4c63dac`. Workflow **"Nexus Runtime CI"**
([`.github/workflows/ci.yml`](.github/workflows/ci.yml), [run 47462934364](https://github.com/gutembergpb27/Termux-nexus/actions/runs/47462934364));
its three jobs are required checks in the `main-protection-v2700` ruleset.
Workflow **`consensus-lab`** ([`.github/workflows/consensus-lab.yml`](.github/workflows/consensus-lab.yml),
[run 47462934394](https://github.com/gutembergpb27/Termux-nexus/actions/runs/47462934394)) runs when the consensus code or its lab changes.

| Check | Result at `42fc04c` |
|---|---|
| `test-and-build` (`tests/`) | 926 passed, 1 xfailed |
| `W05/W06 S1-S5 harness tests` | 107 passed (90 + 17) |
| `W07 experimental hub hardening tests` | 70 passed |
| `consensus-lab` (V2700.0.0 reference implementation) | **40 passed, 0 failed, 0 errors, 0 skipped** |
| **Total** | **1,143 passed, 1 xfailed** |

**Previous figure:** run [45092228724](https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724)
on `main` at `d783a86` (2026-11-23) reported **1,103 passed, 1 xfailed** across
the three required checks, before `consensus-lab` existed.

> [!NOTE]
> CI runs only on `windows-latest` with Python 3.14. `pyproject.toml`
> declares `requires-python >= 3.10`, but other versions and Linux are not
> exercised in CI. The single expected failure is `tests/test_integrity.py:411`
> (coordinated log and checkpoint rollback requires an external anchor). It is
> unrelated to consensus. The W07 count rose from 60 to 70 with the W11 drain
> fix (PR #107).

**Historical figure:** the V2700 RC2 certification baseline completed the
repository regression suite with `810 passed, 1 xfailed`. The resilience
evidence below is maintained separately from the regression count.

### 2 · V2700.0.0 consensus reference implementation (current)

| Evidence | Result |
|---|---|
| Consensus integration tests (`consensus-lab`) | **40/40 passed**, 0 failed, 0 errors, 0 skipped, on PR #116 and on the merge commit |
| Integrated flow A–H: startup, election, quorum grant, execution, confirmation, persistence, recovery, shutdown | PASS 7/7 in 3 runs on the laboratory Windows host, one of them from the relocated package |
| Public package integrity | `MANIFEST.sha256`: **208/208** files verified; SHA-256 of the zip and manifest published with the [release](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0) |

Scope: one Windows host, loopback only. This is not evidence about physical
networks or multiple machines.

### 3 · Recorded physical resilience evidence (pre-QS-C01)

V2700 includes a controlled three-node MASTER-loss statistical campaign
(Axis 11). Its population contains **29 physical samples
(run011–run039)**: **29 valid, 29 converged, 0 operational split-brain
observations and 29 NODE-C promotions** under the documented experiment
contract.

| T0 -> T4 metric | Result |
| --- | ---: |
| Mean | 31492.270 ms |
| Median | 31491.374 ms |
| p95 | 31584.133 ms |
| p99 | 31607.337 ms |
| Minimum | 31367.022 ms |
| Maximum | 31614.804 ms |

`run010` is preserved as incomplete and is not counted as a physical sample.
No `run040` was created.

> [!WARNING]
> The Axis 10/11 results were measured **before** the QS-C01 fail-closed change
> and the `MASTER_PROBE` liveness check (PR #101). "0 operational split-brain
> observations" is an observation in a controlled scenario, **not a safety
> property**. These results apply to the documented experiment contract only.
> They are not production certification, a universal fault-tolerance claim or
> a performance comparison with etcd, Consul, Raft implementations or other
> distributed systems.

Methodology and reproducibility:
[Resilience Case Study](docs/NEXUS_V2700_RESILIENCE_CASE_STUDY.md) ·
[Axis 11 Statistical Resilience](docs/validation/NEXUS-V2700-AXIS-11-STATISTICAL-RESILIENCE.md) ·
[Axis 10 Quorum Timing](docs/validation/NEXUS-V2700-AXIS-10-QUORUM-TIMING.md) ·
[Windows + Android validation](docs/windows_android_validation.md).

### 4 · Multi-WAN cross-device laboratories (experimental)

These experiments connect a Windows computer and an Android device over
Tailscale, on links declared by the operator as fiber and Starlink. They use
isolated laboratory tools and, in some milestones, existing Nexus components, but they do **not** run the distributed
runtime and do not exercise distributed writes.

| Milestone | Headline result | Evidence class | Report |
|---|---|---|---|
| Multi-WAN 01–03 | MW03: 5/5 authenticated messages accepted; 2/2 negative controls rejected per device; median RTT 153.998 ms. The published run is the 4th attempt; 3 earlier attempts failed (see erratum) | Published; lab files re-checked by a later audit | [EN](docs/NEXUS_V2700_MULTIWAN_01_03_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_01_03_PT.md) |
| Multi-WAN 04C | Authenticated remote compute: 4/4 results and 2/2 negative controls (client); median RTT 165.659 ms (n=4) | Operator-reported. Android side: **operator transcript**, no raw device log | [EN](docs/NEXUS_V2700_MULTIWAN_04C_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_04C_PT.md) |
| Multi-WAN 05E | Physical remote compute pilot; 66 completed-task IDs correlated across devices | Client side independently re-verified; server-side match operator-reported | [EN](docs/NEXUS_V2700_MULTIWAN_05E_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_05E_PT.md) · [series report](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) |
| MW05F · MW05G · MW05J | 65/65 retained output hashes recomputed; 55 `echo` outputs bound to inputs; 5/5 matrix products and 5/5 sums recomputed; 1 non-retained output reconstructed; 20 historical authentication rejections | Operator-reported | [Series report](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) |
| MW05K-2 | 20/20 local negative controls passed; 0 executor calls observed | Operator-reported, **local, simulated transport** | [Series report](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) |
| MW05K-2 physical pilot | 20/20 invalid requests (10 invalid signature, 5 replay, 5 expired) each matched one-to-one to a server rejection; 0 responses; 0 negative tasks submitted or completed | Verifier-reported; client side independently re-checked. Executed and passed **within the defined experimental limits** | [EN](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md) · [PT](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md) |
| MW06 Adaptive Multi-WAN | Unit tests 76/76; emulation r4: intents with a final result 71/71 vs 46/71 (confirmed 70 vs 45); physical: Phase 1 10/10 + 10/10, Phase 2 54/54 vs 41/54 (inconclusive: cuts not observed), complementary P4 42/42 vs 20/42 with `comparable: true`; 0 duplicates; 2/2 intents reconciled after an abrupt client termination | Verified on the phone and re-verified independently on Windows; sealed evidence package with SHA-256 manifest; one execution per phase, unequal outages | [EN](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) · [PT](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md) · [lab](validation/multiwan-mw06/README.md) |

> [!IMPORTANT]
> The Multi-WAN results show experimental cross-device communication,
> authentication and compute correlation. Per-request correlation of
> rejections is shown only for the MW05K-2 physical pilot; the 20 historical
> MW05E rejections remain matched by count only. They do **not** show distributed
> consensus, certified exactly-once execution, universal partition tolerance
> or production readiness.

---

## Installation, usage and tests

These steps install the package and run the test suite locally. They do
**not** describe a multi-node deployment.

### Requirements

- Python 3.14 (the only version validated in CI; `pyproject.toml` declares `>= 3.10`)
- Git
- PowerShell, Bash or Termux

### Clone and install

```bash
git clone https://github.com/gutembergpb27/Termux-nexus.git
cd Termux-nexus
```

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Linux or Termux:

```bash
python -m venv .venv
source .venv/bin/activate
```

Install for development. The package has no runtime dependencies; `pytest`
is installed separately, as in CI:

```bash
python -m pip install --upgrade pip pytest
python -m pip install -e .
```

### Validate the installation

```bash
python -m pytest -q
nexus version
nexus doctor
```

### Safety notes

- Do not expose the rendezvous hub (port 8500), the web panel or the core TCP
  port beyond a trusted network. The web panel is unauthenticated and the
  servers bind `0.0.0.0`.
- `NEXUS_SECRET_KEY` must be set for the runtime and kept private. It is a
  single shared secret for the whole cluster.
- Do not run multi-node deployments expecting safe replicated writes. The
  legacy runtime has no consensus, and distributed writes are blocked in every
  mode. The V2700.0.0 reference implementation is single-host only and must
  not be exposed to a network.
- Without `NEXUS_CLUSTER_MODE` a node starts fail-closed: no writes, no peer
  sync, no promotion. Set `NEXUS_CLUSTER_MODE=single` only on a node that is
  truly alone, and read the [migration guide](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md) first.

### Command-line interface

```text
usage: nexus [-h] {version,status,peers,cluster,doctor} ...

Nexus Runtime Platform CLI
```

| Command | Purpose | Default target |
|---|---|---|
| `nexus version` | Display the installed platform version | — |
| `nexus doctor` | Diagnose the local environment or a remote runtime | local; `--url` optional |
| `nexus status` | Query the state of a Nexus node | `http://127.0.0.1:8081/status` |
| `nexus peers` | List peers registered in the hub | `http://127.0.0.1:8500/peers` |
| `nexus cluster` | Display the cluster summary | `http://127.0.0.1:8081/cluster` |

```powershell
nexus version                                   # Nexus Runtime Platform v2700.0.0
nexus doctor                                    # local diagnostics
nexus doctor --url http://127.0.0.1:8081/status # remote runtime diagnostics
nexus doctor --json                             # JSON output (also: status, cluster, peers)
nexus doctor --url http://127.0.0.1:8081/status --watch --interval 2 --clear
```

`nexus doctor` reports CLI and Python versions, operating system, Python
executable and working-directory permissions. When a runtime URL is given, it
also reports runtime connectivity, health, storage integrity, and cluster
leadership and membership.

### Runtime endpoints

Web panel served by each runtime node (`web_panel.py`, HTTP `GET`, JSON):

| Endpoint | Purpose |
|---|---|
| `/liveness` | Process liveness and node id |
| `/readiness` | Readiness report (`503` when not ready) |
| `/health` | Runtime and storage-integrity health (`503` when unhealthy) |
| `/status` | Node identity, role, ports and persistence summary |
| `/cluster` | Leader, followers and peer membership as seen by the node |
| `/metrics` | Role, log height, tip hash and a `term` field (always `0`; no election term exists) |

Rendezvous hub (`nexus_rendezvous.py`, port 8500):

| Endpoint | Purpose |
|---|---|
| `POST /register` | HMAC-authenticated peer registration |
| `POST /heartbeat` | HMAC-authenticated peer heartbeat |
| `GET /peers` | Active peer list: **unauthenticated**, discovery only |

```powershell
nexus status  --url http://127.0.0.1:8081/status
nexus cluster --url http://127.0.0.1:8081/cluster
nexus peers   --url http://127.0.0.1:8500/peers
```

### Package structure

```text
nexus/                      # installable package (CLI entry: nexus = nexus.cli:main)
├── cli.py · client.py · exceptions.py · __main__.py
├── runtime_client.py · runtime_lifecycle.py · runtime_observability.py
├── commands/               # version, doctor, status, peers, cluster
├── cluster/                # manager, orchestrator, replicator (in-memory, experimental)
├── compute/                # task queue/worker/completion, scheduler, dispatcher,
│                           # transport executor, capabilities, retry, metrics, ...
│                           # V2700.0.0: consensus_*, quorum_*, loopback_pilot, local_fenced_sink
└── runtime/                # config, engine, state, events, health, readiness,
                            # diagnostics, cluster, logger, metrics, telemetry, tracing

nexus_distributed_core.py   # NexusDistributedCore: polling loop, TCP server, QS-C01, MASTER_PROBE
nexus_protocol.py           # HMAC envelopes, TTL, replay cache
nexus_transport.py          # node-to-node transport
nexus_rendezvous.py         # rendezvous hub (discovery)
persistence.py              # hash-chained log and checkpoint
web_panel.py                # runtime HTTP endpoints
tests/                      # regression suite (test-and-build)
validation/                 # S1–S5 harness, hub hardening, consensus lab (V2700.0.0), physical campaign evidence
docs/                       # technical documentation (index: docs/README.md)
```

---

## Documentation and next objectives

### Documentation

The full, categorized list is in the **[documentation index](docs/README.md)**.
It separates the current state of `main`, validation evidence, experimental
laboratories and historical records.

| Start with | Purpose |
|---|---|
| [Project State](docs/PROJECT_STATE.md) | Detailed current state and integration history |
| [W08-A Consensus Safety Audit](docs/NEXUS_V2700_W08A_CONSENSUS_SAFETY_AUDIT.md) | Authority, quorum and fencing findings (F1–F10, INV-01..INV-07) |
| [W08-B Cluster Mode Migration](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md) | `NEXUS_CLUSTER_MODE` behavior and the limits of `single` |
| [Security Trust Boundary](docs/NEXUS_V2700_SECURITY_TRUST_BOUNDARY.md) | Security and trust boundaries |
| [Multi-WAN 05 series](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) | MW05E–MW05K-2 consolidated report |
| [MW05K-2 physical pilot](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md) | Per-request correlation of 20 rejected requests, Windows ↔ Motorola |
| [MW06 Adaptive Multi-WAN](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) | Adaptive client layer across real fiber ↔ Starlink cuts; [lab code and tests](validation/multiwan-mw06/README.md); [release notes](RELEASE_NOTES_v2800.0.0-alpha.1.md) |
| [V2700.0.0 Release Notes](RELEASE_NOTES_v2700.0.0.md) | Final reference release, limited operational scope |
| [Consensus lab](validation/consensus-lab/README.md) | V2700.0.0 reference implementation: tests, original engine, how to run |
| [V2700 RC2 Release Notes](RELEASE_NOTES_v2700.0.0-rc2.md) | Release-candidate record |

**Independent technical evaluation of V2700.0.0, in order:**

1. [Release notes](RELEASE_NOTES_v2700.0.0.md) and the [GitHub release](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0): scope, results and limits.
2. Source code: [`nexus/compute/`](nexus/compute) (`consensus_*`, `quorum_*`, `loopback_pilot`, `local_fenced_sink`).
3. [Consensus lab documentation](validation/consensus-lab/README.md): tests, original engine and installer.
4. Functional package: [Nexus-V2700.0.0-reference.zip](https://github.com/gutembergpb27/Termux-nexus/releases/download/v2700.0.0/Nexus-V2700.0.0-reference.zip) with its [SHA-256 file](https://github.com/gutembergpb27/Termux-nexus/releases/download/v2700.0.0/Nexus-V2700.0.0-reference.sha256); `bin\executar.ps1` runs the A–H flow.
5. Multi-WAN reports: [05 series](docs/NEXUS_V2700_MULTIWAN_05_SERIES_EN.md) and [MW05K-2 physical pilot](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md).
6. Tests and workflows: [`validation/consensus-lab/tests`](validation/consensus-lab/tests), [`consensus-lab.yml`](.github/workflows/consensus-lab.yml), [`ci.yml`](.github/workflows/ci.yml).

**Legacy runtime and resilience evidence:**

1. [Executive Technical Brief](docs/NEXUS_V2700_EXECUTIVE_TECHNICAL_BRIEF.md): architecture, capabilities, boundaries and evidence map. It was written before PR #101 and #104.
2. [Resilience Case Study](docs/NEXUS_V2700_RESILIENCE_CASE_STUDY.md): controlled three-node MASTER-loss scenario.
3. [Technical Positioning](docs/NEXUS_V2700_TECHNICAL_POSITIONING.md): neutral scope comparison with established distributed-system technologies.
4. [External Resilience Demonstration](docs/NEXUS_V2700_EXTERNAL_RESILIENCE_DEMO.md): navigation layer over the resilience evidence.
5. [Axis 11 Statistical Resilience](docs/validation/NEXUS-V2700-AXIS-11-STATISTICAL-RESILIENCE.md): statistical record and methodology.
6. [Known limitations](#known-limitations): read these before drawing conclusions.

### Roadmap

W08-B sequence for the **legacy runtime**, in order, with no dates promised.
**Distributed writes stay blocked until the corresponding invariants are
demonstrated in the runtime.** The V2700.0.0 reference implementation already
demonstrates election terms, votes, majority commit, stale-token fencing and
signed certificates on one host, outside the runtime; integrating it into the
runtime is not scheduled.

- [x] Explicit fail-closed cluster mode (`NEXUS_CLUSTER_MODE=single|distributed`), PR #104
- [ ] Log persistence without history loss
- [ ] Quarantine of stale runtime copies
- [ ] TCP timeouts and concurrency fixes
- [ ] Test hygiene and Linux CI
- [ ] Persistent election term and vote
- [ ] Pure authority state machine and deterministic partition simulator
- [ ] Term in log blocks and stale-leader rejection
- [ ] Signed node-to-node messages; hub as discovery only
- [ ] Experimental integration behind a default-off flag

Multi-WAN laboratory:

- [x] Physical Windows–Motorola pilot of the MW05K-2 negative controls ([report](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md))
- [x] MW06 Adaptive Multi-WAN: adaptive timeout, intent ledger and reconciliation across real fiber ↔ Starlink cuts ([report](docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md))
- [ ] Repeat the MW06 cut experiments to obtain statistics, and add server-side retry fencing
- [ ] Per-request identifiers in server rejection records, for one-to-one negative-control correlation (so far only as a pre-authentication trace hash in the isolated MW05K-2 lab copy)
- [ ] Publishable, hash-listed audit summaries so that operator-reported figures can be checked independently

Beyond W08-B (unscheduled): TLS and per-node identity (HMAC envelope
authentication already exists), expanded multi-node and network-failure
testing, packaged releases, additional operating-system validation and formal
production-readiness criteria.

---

## Project principles

1. Evidence before claims.
2. Explicit technical limitations.
3. Reproducible validation.
4. Modular architecture.
5. Runtime observability.
6. Integrity-aware state management.
7. Incremental evolution with preserved history.

## Contributing

Issues and pull requests are welcome through GitHub. Changes to `main` go
through pull requests, and the three required CI checks above must pass.
Changes to the consensus reference implementation also run `consensus-lab`.
See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE).

## Creator

Created and maintained by **Gutemberg Procópio Barbosa** ([@gutembergpb27](https://github.com/gutembergpb27)).

---

<p align="center"><img src="assets/brand/nexus-mark.svg" alt="Nexus mark" width="64"></p>
<p align="center"><strong>Nexus Runtime Platform</strong><br><em>From vision to engineering. From engineering to evidence.</em></p>
<p align="center"><strong>English</strong> · <a href="README.pt-BR.md">Português (Brasil)</a></p>
