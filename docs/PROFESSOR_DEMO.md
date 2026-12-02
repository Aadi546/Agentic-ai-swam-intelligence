# Professor demonstration: real GitHub SRE agent team

Start by double-clicking `Run-App.cmd` and opening http://127.0.0.1:8501/.
GitHub is already connected as `ayk7115`. Groq is configured server-side; the key never belongs in a screenshot or repository.

## Prepared genuine upstream investigation

Select `jonschlinkert/is-number` in **Investigation**, with incident prefix `634269c7`.
This uses the genuine historical commit `222706136b9cae1d11aaf8173f5ce8fbaa32c70e`, not an injected failure. Seven unchanged original tests fail on that version. It is deliberately pinned so the case remains reproducible; later upstream fixes are excluded from agent retrieval.

1. In **Repositories**, show the commit, actual Mocha framework, prepared container image and disclosed indexing coverage.
2. In **Investigation**, show triage, competing hypotheses, the Retrieval Agent's actual tool request and cited result, the updated hypothesis, and the independent Test Agent. Model requests and quota waits are recorded. These are real outputs, not a simulated agent conversation.
3. In **Repair comparison**, show both authors, the same frozen test-bundle hash, before/after checks, revisions when needed, and separate reviewer decisions. An author that fails does not become eligible. Identical repairs are counted as one distinct solution.
4. In **Approval**, show the selected exact diff and its hash. Stop before publishing this historical fix: today's upstream head differs, and publication correctly requires revalidation at the new head. The patch remains downloadable. No demonstration PR should be sent to this upstream maintainer.

Explain the roles: the Watcher collects and deduplicates failures; the Hypothesis Agent compares causes; the Retrieval Agent chooses evidence/tools; the Test Agent establishes frozen checks; two independent Remediation Agents propose patches; the Review Agent challenges verified candidates. Podman executes the checks; the deterministic selector chooses an eligible repair. Human approval is the final publication gate. Roles use separate model calls and contexts; they can share one hosted model and run sequentially.

## Analyse a fresh public repository

Paste a GitHub URL, optionally select a branch/tag/SHA, choose **groq**, and check permission to send the public code to the selected API provider. Select **Analyse repository**. Choose **ollama** to keep model inference local instead. New dependency preparation and free API quotas can take time.

Useful honest contrasts:

- `https://github.com/pypa/sampleproject`: Python baseline.
- `https://github.com/jonschlinkert/is-number`: current healthy Node baseline; use the historical SHA above to reproduce the known defective version.
- `https://github.com/tanakh/cmdline`: C++ GCC coverage; a conditional macro defect needs its specific reproduction.
- `https://github.com/lumbroso-commons/free-disk-space`: unsupported ecosystem, reported as analysis only.
- `https://github.com/babel/babel`: large monorepo; bounded partial coverage, execution disabled.

The analyser accepts accessible public GitHub repositories. Executable repair depends on supported Python, JavaScript/TypeScript or C++ adapters and successful environment preparation. No confirmed bug is a valid result; arbitrary repositories are not guaranteed to contain a reproducible defect or receive a correct fix.

## Show real monitoring separately

The **Examples and connected local service monitoring** area runs explicitly labelled local services. Prepare a faulty service, start monitoring, trigger its displayed endpoint and show the resulting commit-bound runtime incident. This is separate from the genuine upstream code case. A public URL does not expose a remote application's private logs.

The real GitHub watcher can follow new commits, failed workflow runs and labelled bug reports for selected repositories. Prior measured checks are in [V3_VALIDATION.md](V3_VALIDATION.md). Do not promise a live third-party failure during a timed talk.

## Limits to state

The project proposes and tests repairs; it never automatically merges or deploys them. Approval does not prove production recovery. Fork/PR transport is tested, but a live authorized test-upstream publication has not yet been demonstrated. Comparative repair superiority has not been established.

See [V3_GUIDE.md](V3_GUIDE.md) for architecture and flow, and [V3_VALIDATION.md](V3_VALIDATION.md) for measured results and remaining acceptance work.
