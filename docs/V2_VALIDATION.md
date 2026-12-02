# Version two validation 2026 11 19

## Automated checks

The final full regression run completed with **104 passed** in 58.92 seconds. It covers historical v1 approvals, v2 per-role checkpoints, validated tools, reviewer rejection, grouped runtime events, deployment mismatch rejection, shared frozen tests, candidate convergence reporting, local Git publication without checkout changes, schema backup, frontend credentials, and 50 authored defect fixtures. Twenty fixtures have distinct behaviors and private acceptance checks. Lint and compilation pass.

The launcher smoke check passed: API and dashboard returned healthy responses while the worker and independent collector remained running. Its supervisor stopped all four app processes afterward.

## Live checks

- A managed Node deployment returned HTTP 200 when healthy and HTTP 500 when faulty. Its container event automatically created commit-bound incident `3b1741ae61934bbabed99e946324e9c1` in the isolated rehearsal directory.
- Chroma and local Ollama `nomic-embed-text` embeddings returned relevant excerpts in a real semantic query.
- Real v2 repair rehearsal `13949cb0efde4b2a866eede41703d17d` in the main data directory reached `AWAITING_APPROVAL` using ten model requests, including failed schema attempts. The failed Test Agent turn resumed from its checkpoint without repeating completed investigation.
- Both independent authors passed the same Podman checks and frozen challenge bundle and received review acceptance. They converged on the **same** source change; A won the stable tie-break. This is one distinct successful repair, not two different repair strategies. The frontend now labels convergence and future runs can request one B revision to consider an alternative.

## Limits

Initial model attempts emitted invalid reference/tool/test JSON and were rejected. Known-reference canonicalization, exact approved-command resolution, tighter role examples and new-test-path constraints improved reliability without inventing evidence or allowing new commands.

Podman/WSL intermittently stopped/refused connections during combined HTTP-to-repair retries, including cleanup. The monitored failure path and completed v2 repair path have each been exercised live, separately; continuously successful combined operation is not claimed. GitHub App integration and PR publication remain untested live.

The full held-out comparative evaluation has not been run. No improvement percentage or production-readiness claim is made. Identical-model reviewers can share author errors, and tests only establish their specified behaviors.
