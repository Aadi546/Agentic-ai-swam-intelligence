# Implementation validation — 2026-11-16

Executed on Windows with Python 3.13 and Node available:

- Latest `python -m pytest -q`: **61 passed**, 26.69 seconds, including local setup and existing-regression reuse.
- `python -m pytest tests/platform/test_boundaries.py -q` after adding token accounting: **4 passed**.
- `python -m ruff check src/repair dashboard/app.py dashboard/repositories.py tests/platform`: **all checks passed**.
- `python -m compileall -q src/repair dashboard`: passed.
- `python -m src.repair doctor`: correctly reports missing Podman, GitHub App credentials, and local API token.

The suite includes 30 authored fixture checks (bug fails, known fix passes), Python and Node agent lifecycle tests, persistent approval/restart tests, rejection and stale-candidate protection, safe archive extraction and credential-free redirects, event deduplication, API authentication, webhook signatures, invalid model output, quota handling, private-cloud opt-in, protected paths, and sandbox timeout cleanup.

GitHub, model and container interfaces are replaced with controlled fakes in integration tests. The fixture checks run only trusted authored code using local interpreters. Agent-generated repository code has no host execution fallback.

The initial sandboxed API test hung in Windows asyncio socket-pair initialization. Running the same suite outside that filesystem/network restriction passed. No application endpoint was bypassed or skipped to obtain the final result.

## Local setup follow-up

Installed Podman 5.8.10 and initialized/started a rootless WSL machine (2 CPUs, 3 GB RAM). Built `localhost/repair-python:approved` and `localhost/repair-node:approved`. Downloaded `qwen3.5:4b` into the existing Ollama installation. Created a local API token without printing it and preserved existing `.env` settings.

`python -m src.repair.launch --smoke` successfully started the API, worker and dashboard, received HTTP 200 health responses, and stopped its children. `python -m src.repair.readiness --model` ran both actual container environments through healthy exit 0 → injected failure exit 1 → restored exit 0 and received a schema-valid local-model response.

Initial real repair rehearsals stopped with invalid model-output errors rather than accepting fabricated diagnoses. Role instructions, GPU context sizing, validation feedback and diagnostic events were improved in response. A connectivity check alone is not evidence of successful model-driven repair.

The subsequent real Node rehearsal succeeded with four model calls and one candidate: incident `3c18377e8636428ea065877d24ab5257` reached `AWAITING_APPROVAL`. The local model repaired missing-stock handling, the existing assertion failure reproduced the defect, all four Node tests passed in an actual Podman container afterward, and the reviewer accepted the change. Its candidate and test evidence remain in `data/repair` for dashboard inspection. This is one controlled educational success, not a general repair-success benchmark.

The final Python rehearsal also reached `AWAITING_APPROVAL`: incident `52e000265f1b435d870dce9225629dea`, five model calls, one candidate. Its checkout fix passed actual container verification and independent review. Earlier failed/rejected rehearsals remain in the audit history. Reviewer policy now explicitly accepts meaningful unchanged existing regression tests and is given the reproduction metadata.

Not executed: real GitHub App installation/token exchange, live GitHub repository polling, PR creation, dashboard browser interaction, or comparative model-quality evaluation. GitHub connection requires account-specific setup and a chosen repository. Chrome access was not approved during setup. There is no claim of a production deployment or a measured agent repair-success rate.

The legacy demo tests are retained but excluded from default discovery; they assume live model APIs and intentionally mutable bugs. The replacement suite targets the new application. Historical benchmark reports do not describe the new platform.
