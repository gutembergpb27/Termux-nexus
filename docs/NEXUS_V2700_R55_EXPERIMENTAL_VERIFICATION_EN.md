# Nexus V2700 â€” Recovery R5.5 Experimental Verification Milestone

**Report date:** 2026-11-29
**Classification:** experimental engineering status; documentation of operator-provided local audit transcripts
**Scope:** separate Windows laboratory; **not integrated into the runtime on `main`**
**Release status:** not frozen, not certified, not production-ready

## Executive summary

Recovery R5.5 is an isolated experimental investigation of authority fencing, process supervision, persistence, recovery behavior and evidence-based verification. Read-only Codex audit sessions identified an experimental `impl-v4-r10` candidate and examined its relation to prior candidates. The purpose of this note is to make the engineering status and limitations visible, not to assert that the candidate has been released or incorporated into the public repository.

## Reported observations from the local audit transcripts

- **Candidate identity and integrity:** the AG01-B read-only review reported historical code-manifest matches for r4â€“r9 and a match of the r10 code-at-run manifest with 118 files. This is a report of the observed local evidence, **not** a GitHub-hosted or independently reproducible public attestation.
- **Targeted validation correction:** the H2.8 material and audits describe a change to the U7a/U7b negative-control rules, removing an inappropriate permission to ignore safety invariant **I9**. Review identified changes to `g9harness/evaluate.py` and `g9harness/harness_tests.py` between r9 and r10.
- **Experiment evidence:** targeted laboratory DEV reports for U7a/U7b and synthetic regression checks were reviewed. They do not amount to the complete G9 acceptance campaign.
- **Normative conflict:** read-only DN01/DN02 reviews identified a conflict among **G4, U10b and I10** under the extant v5 acceptance criteria. A prospective separation of safety acceptance tests and diagnostic negative controls was proposed for human review; it **has not been approved** and does not change historical results.
- **Evaluator risk:** DN02 flagged a possible verdict-precedence weakness where a blocked/refused result may be classified before a security violation is considered. This requires targeted testing and correction prior to enabling an official classification.

## Outstanding gates and unresolved risks

| Area | Status at this milestone |
|---|---|
| Normative governance (G4 / U10b / I10) | Decision and independent review pending; v5 remains in force |
| G8.9 storage-observer interference | Proposed experiment; not executed in these read-only audits |
| Harness hardening and provenance | Incomplete; investigate mandatory events, causal injection evidence and FAIL precedence |
| U1 / Q3t negative controls, DT14 / Q4t | Remaining validation work |
| G5/G6 resource envelope | Windows RAM/process constraints may block multi-process scenarios |
| G9 complete acceptance campaign | Not executed for the proposed stabilized candidate |
| Production readiness | Not demonstrated |

## Evidence boundary

These findings come from local audit transcripts and experimental laboratory records provided by the project operator. The underlying r10 candidate, raw logs and complete manifests are **not published in this documentation-only update**. A public reader cannot independently reproduce every reported local outcome from this repository. No private paths, device identifiers, tokens, credentials, raw logs or network addresses are published here.

The existing `main` branch remains the authoritative source for its implemented runtime capabilities and CI. In particular, this experimental work **does not establish distributed consensus, persistent voting, majority commit, partition safety or safe multi-node writes** for `main`. No release tag, source change, workflow change or merge is implied.

## Next engineering decisions

1. Independently review and formally decide the prospective G4/U10b/I10 protocol without retroactive PASS reclassification.
2. Characterize G8.9 observer effects before relying on storage-observation claims.
3. Harden validation precedence, evidence provenance and required negative controls in an isolated future stabilization candidate.
4. Run complete DEV and then authorized G9 evaluation under one identified code hash, with preserved evidence and an independent closing review.

**Engineering principle:** From implementation to evidence. From evidence to verification.