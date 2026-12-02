# Local CI demonstration

Run the app from the project folder:

```powershell
python -m src.repair run
```

Open http://127.0.0.1:8501 and select **CI Demo** in the sidebar's **Workspace** navigation. **Repository Analyser** keeps the original application separate.

## Presentation steps

1. Click **Start demo**. Wait for the healthy baseline to pass in Podman. The first run can prepare the trusted Python image.
2. Click **Submit Developer A contribution**. Expand **View code changes** to show a shipping helper and its tests. Explain the green test result, then click **Merge Developer A**.
3. Click **Submit Developer B contribution**. Show the prepared change that removes the default tax rate. Actual checkout tests now fail. **Merge Developer B** is disabled, and the server also rejects attempts to merge this contribution.
4. Optionally click **Investigate with agents**. Ollama runs locally. Groq/Gemini require configured credentials, free-tier confirmation, and the page's explicit permission checkbox. No model provider is switched automatically.
5. Expand **Agent timeline and tool results**, **Competing hypotheses**, and **Shared frozen test bundle**. Repair authors A/B are separate AI roles; they are different from the simulated developer roles. Model calls run sequentially by default.
6. If the agents produce an eligible repair, examine its diff and click **Approve repair and retest**. This applies an exact approved patch to the local developer branch, then runs the full suite again. It does not merge into main yet.
7. Once the checks pass, click **Merge Developer B**. Developer A's shipping feature remains present.
8. Click **Reset demo** to start another presentation. Old demo artifacts remain under the app data directory; active work for the old session is cancelled at a safe boundary.

Active work refreshes automatically every two seconds when its state changes. **Refresh now** is also available. Agent errors, quota exhaustion, missing Podman or an ineligible repair remain visible; they never produce a scripted success. **Retry agent investigation** starts another actual attempt and consumes the normal model allowance.

## What is real and what is simulated?

The code, local Git repository and branches, commits, test commands, Podman output, agent calls, repair verification and application-level merge gate are real. The defect is deliberately prepared for this educational scenario.

The developer identities and PR-style presentation are simulated roles. This mode creates no GitHub repository or remote PR, performs no push, and configures no GitHub branch protection. It demonstrates the CI principle locally; it does not prove enforcement on GitHub or detection of every possible defect.

The baseline suite checks guest checkout, explicit tax, zero orders and invalid subtotals. Developer A adds shipping threshold and invalid-subtotal checks. The agents cannot weaken those existing tests. A green result is tied to the tested source, test suite and main commit; stale results do not permit merging.

## Storage and interfaces

Disposable sessions live in `data/repair/ci-demo/<session-id>` with metadata in the existing SQLite store. The worker processes checks asynchronously using its existing durable job queue. Repair investigations use the existing checkpointed v3 agent graph and a frozen local source copy.

Authenticated local API routes are `GET /ci-demo`, `POST /ci-demo`, `POST /ci-demo/reset` and `POST /ci-demo/{session-id}/actions`. The browser submits a named action; it cannot supply a shell command, filesystem destination or claimed test result.
