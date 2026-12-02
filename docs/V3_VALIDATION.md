# v3 validation record

Prepared on 20 November 2026. These are measured checks, not a claim that arbitrary repositories can be repaired successfully.

## Real repository checks

| Repository and pinned commit | Measured result |
|---|---|
| `pypa/sampleproject` · `621e4974ca25ce531773def586ba3ed8e736b3fc` | Real dependency preparation through the restricted registry gateway; offline Python unittest passed. |
| `jonschlinkert/is-number` · `98e8ff1da1a89f93d1397a24d7413ed15421c139` | Actual npm dependency preparation; 111 existing Mocha tests passed offline. |
| `tanakh/cmdline` · `e4cd007fb8f0314002d9a5b4d82939106e4144e4` | Containerized GCC checks passed for both existing C++ translation units. This is syntax coverage, not proof of runtime correctness. |
| `lumbroso-commons/free-disk-space` · `cf1e78c50ca91e757bab3edc229027eebfc07871` | Real source/history import and model analysis. Unsupported execution environment correctly reported analysis only; speculative findings remain unconfirmed. |
| `babel/babel` · `4c1fb4be5d60c726f02694541c378000382006a8` | Bounded partial import detected 40 package plans. Coverage disclosed; execution and verified repair disabled for the partial snapshot. |
| `actions/setup-python` · `5043d30437de73e5e7500b5c41676e0c30aa54f2` | Watcher detected four actual failed workflow runs and one bug issue. Repeated polling retained five jobs, without duplicates. It did not trigger GitHub workflows. |

Artifacts are under `data/repair/v3-real-baselines`, `v3-node-baseline`, `v3-unsupported-analysis`, `v3-monorepo-import`, and `v3-watch-validation`.

## Real defects and inference

The historical `is-number` commit `222706136b9cae1d11aaf8173f5ce8fbaa32c70e` has seven failures in its unchanged original test suite. It is a genuine upstream commit, not a manufactured bundled demonstration. Later fixes and discussions are excluded from its pinned historical retrieval. Its source is older than the upstream head, so a repair of this commit cannot be published against today's upstream head without a new investigation and approval.

Local inference comparisons used already-installed Llama 3.2, Qwen 3.5 4B, and Qwen 2.5 Coder 7B. None passed this repair's original tests, including bounded revisions. Measurements are retained under `data/repair/v3-model-comparison*`. No correctness winner or improvement over single-agent repair is claimed.

Groq authentication and inference were verified server-side. The selected model is `openai/gpt-oss-120b`; the configured legacy Llama model is no longer available to this account. A short connection response took 0.7 seconds. Account response headers showed 1,000 requests/day and an 8,000-token rate limit. This is not an end-to-end repair latency measurement or a guarantee of future quota. The first full Groq attempt reached both authors and revisions but failed verification; it is retained under `data/repair/v3-groq-node`. Final context-prioritisation validation is recorded separately in the main application's incident history.

**Final real-repository run passed to human approval.** Main incident `634269c72bc743ba85cf4a7e9020388b` reached `AWAITING_APPROVAL` in **249.51 seconds**. The original failing suite changed from seven failures (exit 7) to **134 passing tests** (exit 0); the separate frozen challenge suite passed **four checks**. The independent reviewer accepted Author A, version 1. Author B's initial patch and one revision failed and were excluded. Both authors used bundle hash `a5e756cdefe1d5fd44960e8d78e88734f24d8e60ece1840fa2de00e7e81fd7f0`. There was one eligible distinct repair, not two successful alternatives. The run used 17 provider requests including quota retries, 36,574 input tokens and 3,051 output tokens. Chroma/Ollama semantic indexing completed on this run. The selected patch, checks, reviewer output and events are saved in `data/repair/artifacts/634269c72bc743ba85cf4a7e9020388b` and the main SQLite store. Nothing was approved or published. Validation used the prepared Node 22 container; it does not certify historical Node versions or every platform.

A separate C++ acceptance program also confirmed a real conditional compilation defect in `cmdline` involving a platform `max` macro. The attempted agent investigation did not produce an eligible repair. Private acceptance code remained outside retrieval.

## Monitoring and regression checks

`python -m src.repair.live_check node --directory data/repair/v3-runtime-validation` passed: a real Podman HTTP application returned 200 when healthy and 500 when faulty; the collector created an incident bound to the deployment commit. This managed application is explicitly a local monitoring example, separate from the upstream defect evidence.

The complete platform regression suite passed **135 tests in 64.72 seconds**. The final affected publication/context subset also passed **16 tests**. Added coverage checks cloud permission before import, bounded rate retries with persisted request accounting, credential isolation, and preservation of original source/test contracts when long logs exceed the context budget. Ruff passed for the repair package, current workbench and platform tests.

## Remaining acceptance work

- Live fork/draft-PR publication has not been performed. Transport tests cover hashes, stale commits, original file modes, retries and human branch preservation; these do not replace a live authorized-upstream test. No unsolicited third-party PR was created.
- Comparative evaluation against pinned defects is implemented but has not established a better repair rate. Use `src.repair.evaluate_real` and report private acceptance results, regressions, calls, tokens and elapsed time.
- Public source access does not provide remote production logs or recovery confirmation. Remote logs need an explicitly connected collector.
- Unsupported builds, external services, missing dependencies, quotas and partial snapshots can prevent verified repairs. Approval is never treated as production recovery.
