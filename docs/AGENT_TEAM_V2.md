# Evidence driven multi agent SRE system

Version two extends the repair platform with monitored deployments, explicit hypothesis and retrieval turns, frozen test bundles, independently authored alternatives, and per-node persistence. New incidents use v2. Historical incidents without a workflow version and explicit v1 incidents use the original graph, preserving pending approvals.

## Run

Double-click `Run-App.cmd`, or run `python -m src.repair run`. The launcher starts API, worker, collector and dashboard. Model inference remains local Ollama by default. Hybrid retrieval uses SQLite FTS plus local `nomic-embed-text` embeddings and Chroma; `.env` has `REPAIR_SEMANTIC_SEARCH=true` on this prepared PC. Embedding requests do not use a paid API. Set the flag false explicitly for lexical-only operation; missing enabled dependencies or models produce a blocked incident rather than a silent fallback.

## Professor demonstration

1. In the dashboard, expand **Prepare a managed live demo**, select Python or Node and initially clear the faulty-version checkbox. Prepare the service and start its monitored deployment.
2. Open the running service. Python uses `/?subtotal=100`; Node uses `/?sku=unknown`. The healthy service returns HTTP 200.
3. Stop that deployment. Prepare the same service with the faulty-version checkbox selected and start its new deployment. This creates a separate Git commit in a disposable repository, preserving the original demo source.
4. Make the same request. It returns HTTP 500 and emits a structured event containing deployment ID and source commit. The independent collector groups repeated occurrences and creates an incident without a bug-description prompt.
5. Refresh the dashboard. Inspect hypothesis support/contradiction, tool observations, new test bundle, alternatives and review verdicts. Model speed and success depend on local hardware and evidence quality; an unresolved result is legitimate.
6. Inspect the selected exact patch and approve it. For the managed local repository, approval creates an `agent/fix/<incident>` Git branch without changing the working checkout or redeploying the service. Human-reviewed GitHub publication remains an optional installed-App path.

The quick demo buttons remain available for non-live rehearsal. Their source is `demo`, so approval produces a local patch artifact instead of a branch. Historical v1 demo approvals continue to work.

## Agent and control boundaries

```mermaid
flowchart TD
  S[Running service and deployment SHA] --> M[Independent collector]
  M --> Q[(Durable grouped incidents)]
  Q --> P[Prepare source snapshot and triage]
  P --> H[Hypothesis agent: competing explanations]
  H --> R[Retrieval agent: choose one evidence or experiment tool]
  R --> T[Validated tool execution]
  T --> H
  H --> F[Test agent: reproduce and freeze shared tests]
  F --> A[Author A: localized repair]
  A --> VA[Verify and review A]
  VA --> B[Author B: independent alternative]
  B --> VB[Verify and review B]
  VB --> C[Compare eligible candidates]
  C -->|One revision per unsuccessful author| A
  C --> U[Exact candidate human approval]
  U --> D[Local Git branch or optional draft PR]
```

Each role and tool turn has a LangGraph checkpoint. Task results and sandbox results are also keyed by context/content hashes so replay does not repeat completed work. The graph evaluates at most three investigation rounds, two initial proposals and one revision per author. The maximum is 32 model requests per v2 incident, with the configured daily allowance initially 100. Inference is sequential on this PC. Parallelism is not required for separate goals, bounded decisions and independent contexts.

The Retrieval Agent can search code/docs, inspect source ranges, search approved incident memory, inspect Git history/diffs, or run an operator-approved check. It cannot execute an arbitrary command. Tool errors return observations. The hypothesis ledger must cite existing evidence IDs/source locations. Contradictory evidence can reject or revise a hypothesis; reviewer requests for evidence can return to investigation within the same budget.

The Test Agent adds new challenge files and optional preservation files; it cannot rewrite existing tests. Preservation checks must pass before any repair. Existing unchanged failures can provide reproduction. Both candidates run against the same hashed test bundle and configured checks. Initial author contexts exclude the other author's proposal and challenge implementation. Revision feedback may expose failed test output, so final private evaluation checks remain a separate boundary.

The reviewer sees anonymous diffs and execution evidence. Passing tests does not override a blocking reviewer finding. Only eligible candidates participate in comparison; the tie-break is changed lines, changed files, then stable author ID. If both authors converge on an identical source change, B can use its revision to consider a genuine alternative. If they still converge, the report explicitly counts one distinct repair. A smaller patch is a heuristic after correctness gates, not proof of a better repair.

Historical memory contains successful repairs only after verification and human approval. Source snapshots and evidence records are repository/version scoped. A historical similarity is a clue, not proof of the present cause.

## Own repository onboarding

Use a repository profile with `source: "local"`, `local_root` pointing to an explicitly approved Git root, source/test allowlists, package image/checks, and optional `service_command`, `service_port`, and `host_port`. Commit tracked changes before deployment. The platform reads `git archive` snapshots; it does not operate on arbitrary unregistered directories.

Monitored application containers use the first registered package environment, no host source mounts or credentials, localhost-only published ports, and resource limits. They are separate from offline verification containers. Services needing databases or external dependencies require an approved environment extension; the platform does not provision them automatically.

Applications emit JSON stdout records with `kind: "runtime_event"`, `event_id`, `deployment_id`, `commit`, `error_type`, `message`, `stack_trace`, `location`, and `timestamp`. The launcher supplies deployment identity/commit; it never supplies the backend token to the application. The collector rejects events claiming another container's deployment. Direct `POST /runtime/events` is authenticated and intended for trusted collectors.

## Interfaces and data

New read routes: `/deployments`, `/incidents/{id}/hypotheses`, `/incidents/{id}/candidates`. Existing `/events` contains agent-start/completion and tool observations. `/artifacts` exposes evidence, test-bundle metadata, alternatives and selection. Setup routes prepare managed demos, start approved deployments and stop managed deployment IDs.

SQLite additions are additive: deployments, delivery deduplication and approved incident memory. Old checkpoint thread IDs remain owned by v1. Candidate artifacts include test-bundle, per-author/version reports, selection and the final approved diff. The dashboard still reads backend credentials server-side and cannot redirect those credentials to an editable URL.

## Evaluation

`python -m src.repair.evaluate --output data/repair/evaluation-v2 --modes rag v1 team --repeats 3` compares the single-agent baseline, original workflow and v2 team. The default corpus has twenty distinct behavior defects across Python and Node; final acceptance checks and known fixes remain outside indexed fixture source. All modes have a 32-request ceiling and up to four candidate versions. Actual requests, tokens, latency, public verification, private acceptance and detected regressions are recorded. Evaluation never publishes.

Run `python -m src.repair.live_check node --repair` for a real HTTP/log/incident/team rehearsal in an isolated data directory. Use `python -m src.repair.live_check python` to check Python monitoring without consuming repair requests. These checks stop their managed containers afterward.

No improvement percentage is claimed without completed measured comparisons. These authored tests are useful controlled evaluation, not proof of general production repair capability. C++, Firebase integration, arbitrary public repositories, automatic merging and generated-fix deployment remain outside this milestone.
