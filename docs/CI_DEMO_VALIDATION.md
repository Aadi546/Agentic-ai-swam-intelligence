# Local CI acceptance record

Validated on 1 December 2026 in a disposable directory, separate from the user's repositories and the main application state.

## Actual execution

- Session: `864c2d1488f04ac5832f1416c0cdf261` under `data/ci-demo-validation`.
- Healthy baseline: 4 pytest tests passed inside Podman.
- Developer A shipping contribution: 6 tests passed and a real local Git fast-forward integrated it.
- Developer B prepared defect: checkout tests failed. The backend rejected a merge and preserved main.
- Initial local model investigation stopped on an invented citation. Citation requests now constrain identifiers and invalid citations enter the gateway's bounded validation retry; the graph's evidence checks remain strict.
- The subsequent actual Ollama run used `qwen2.5-coder:7b` and 9 model requests. Both authors produced eligible candidates; they converged on the same repair. The page must not claim distinct solutions when authors converge.
- Selected Author A version 1. Shared frozen test bundle: `958ec9ed5ea57e05e87d2faf31a8e35c75205c0a5e76067a0b5bab9bd15b46fc`.
- The exact patch was approved in this disposable validation session. Its local repair branch was applied to Developer B and the complete suite passed: 7 tests, including the new challenge check.
- An explicit final local merge completed the scenario. Developer A's shipping helper and tests remained present.

Containers reported a harmless pytest cache-directory permission warning; the recorded test exit codes and assertion results are real. No repository application code was executed on the Windows host. No GitHub mutation or cloud inference was used for this run.

## Automated checks

The final full platform regression suite passed 160 tests in 129.14 seconds. Boundary checks cover server-side merge blocking, stale main versions, repeat clicks, reset/cancellation, cloud consent, pinned failing source, exact approval, preservation of Developer A, API authentication, separate navigation, citation failures and the failure/approval/completion UI states. Static checks also passed.

This record establishes one successful educational defect repair. It does not establish arbitrary-repository correctness or GitHub-enforced CI protection. Future model calls can fail or exhaust their quota; the UI must report that outcome without manufacturing a fix.
