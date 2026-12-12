# MW06 — Adaptive Multi-WAN laboratory (experimental)

Português: [README.pt-BR.md](README.pt-BR.md) · Report: [EN](../../docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) ·
[PT](../../docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md) · Provenance: [PROVENANCE.md](PROVENANCE.md)

> **Laboratory code, outside the Nexus runtime.** Nothing here is imported by `nexus/`, the CLI or the wheel, and
> the V2700 implementation, contracts and safety mechanisms are unchanged. MW06 does **not** provide production
> readiness, physical distributed consensus, a universal exactly-once guarantee, bandwidth aggregation, or automatic
> failover between providers.

MW06 is a client-side layer that keeps authenticated compute tasks consistent across real link interruptions between
a Windows PC on optical fiber and an Android phone (Termux) on Starlink, over Tailscale. It is built on top of the
unchanged MW05E v3 laboratory server and the unchanged V2700 protocol.

## Contents

| Path | Content |
|---|---|
| `tools/mw06_adaptive.py` | AdaptiveClient: RFC 6298 timeout (floor 1 s, cap 10 s), jittered back-off, fail-closed intent ledger, status-first reconciliation |
| `tools/mw06_telemetry.py` | RTT, loss and availability; Tailscale path classification (direct/DERP) |
| `tools/mw06_verify.py` | Duplicate-effect verifier over the server journal and the client ledger |
| `tools/mw06_faultproxy.py`, `tools/mw06_local_compare.py` | Loopback fault proxy and the baseline-vs-adaptive emulation (not physical evidence) |
| `tools/mw06_physical_client.py`, `tools/mw06_package.py` | Physical pilot driver (Windows side) and field package builder |
| `vendor/mw05e-tools-v3/` | Frozen MW05E v3 server and client tools, used unchanged |
| `tests/` | 76 unit and regression tests |
| `physical/` | Operator scripts for Windows and Termux, including the historical versions that were executed (operator guides in Portuguese) |
| `results/mw06-figure-data.json` | Data behind the published figures, extracted from the raw evidence |

## Run the tests

```bash
cd validation/multiwan-mw06
mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700   # read-only V2700 export (git-ignored)
python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes         # 76 tests
```

The tests use a simulated client for the state machine: they are logic tests, not network evidence. They do not
run in the repository's default `pytest` job (`testpaths = ["tests"]`).

## Recorded results (one execution per phase)

| Execution | Baseline (MW05E SafeClient) | Adaptive (MW06) |
|---|---|---|
| Local emulation r4 (loopback, emulated faults): intents with a final result (confirmed: 45 vs 70; 1 `INTERRUPTED` each, S7) | 46/71 | **71/71** |
| Physical Phase 1 (no cuts) | 10/10 | 10/10 |
| Physical Phase 2 (cuts **not observed**: formal comparison **inconclusive**) | 41/54 | 54/54 |
| Complementary P4 (2 cuts observed, `comparable: true`) | 20/42 | **42/42** |
| Tasks overlapping the outage (complementary P4) | 2/24 | **19/19** |
| Duplicate executions | 0 | 0 |

Abrupt client termination: 2/2 physical (5/5 emulated) intents reconciled with their original identifiers. Each
phase was verified on the phone and re-verified independently on Windows. The outages in the complementary P4 were
unequal (71.0 s and 55.9 s), the Phase 2 result remains inconclusive, and there are no statistics. See the report for
all limitations.
