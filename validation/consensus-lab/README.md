# V2700 consensus lab (v2700.0.0 reference release)

This directory holds the integration tests and the original consensus engine for the consensus-authorized execution path released in **v2700.0.0**. The release is a final reference release with a **limited operational scope**: one Windows host, loopback only. **It is not a production certification.**

## Contents

| Path | Contents |
|---|---|
| `../../nexus/compute/` | The modules under test: `consensus_*`, `quorum_*`, `loopback_pilot`, `local_fenced_sink`, `node_custody` and `encrypted_transport`. Their content is identical to the validated candidate; git normalizes line endings |
| `tests/` | The 4 integration test files. The validated set is 40 tests |
| `engine_original/` | The 6 original consensus engine modules, with `ENGINE_SHA256.json`. They are MIT, by declaration of the copyright holder (2026-12-04) |
| `install_engine.py` | Installs the engine at the fixed path `C:\Nexus-v31-auditoria` that `nexus/compute/consensus_engine.py` loads. It checks hashes and never overwrites a differing file |

These tests are outside `tests/`, so `ci.yml` does not collect them. They run in a separate workflow, `.github/workflows/consensus-lab.yml`, which fails unless all 40 pass with 0 skipped.

## Running locally (Windows, PowerShell, Python 3.14)

```powershell
python -m pip install -e . cryptography==51.0.0 pytest==9.1.1
python validation/consensus-lab/install_engine.py
python -m pytest -p no:cacheprovider -q validation/consensus-lab/tests/test_localhost_pilot.py validation/consensus-lab/tests/test_protected_execution.py validation/consensus-lab/tests/test_quorum_authority.py "validation/consensus-lab/tests/test_ed25519_integration.py::test_three_nodes_two_processes_end_to_end" "validation/consensus-lab/tests/test_ed25519_integration.py::test_stale_leader_fenced_by_newer_certificate"
```

Expected: `40 passed`. Without `cryptography` or the engine, the tests skip, so a skip means the setup is incomplete. It is not a pass.

The end-to-end flow (startup, election, fencing, execution, persistence, recovery, shutdown) ships in the release asset `Nexus-V2700.0.0-reference.zip` as `bin\executar.ps1`.
