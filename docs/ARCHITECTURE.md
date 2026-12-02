# Repository Repair architecture

This is the retained v1 architecture. See [the current v3 architecture and agent flow](V3_GUIDE.md#what-happens) for public GitHub imports, adapter preparation, Agentic RAG, independent alternatives and fork publication.

```mermaid
flowchart TB
  G[GitHub App: installed repositories] --> I[Polling / signed webhook reconciliation]
  I --> S[(SQLite jobs and audit)]
  S --> W[Single worker / LangGraph]
  W --> R[Immutable commit archive]
  R --> E[Repository-scoped FTS / optional Chroma]
  W --> A[Triage / Investigator / Reproducer / Author / Reviewer]
  A <--> E
  A --> M[Budgeted Ollama / explicitly enabled Gemini]
  A --> C[Python / Node package profiles]
  C --> P[Podman: no network, credentials or host write mounts]
  P --> V[Regression and full configured checks]
  V --> H[Checkpointed approval: base SHA + candidate hash]
  D[Streamlit] <--> API[Local FastAPI]
  API <--> S
  API --> H
  H --> B[Restricted publisher: branch + draft PR]
  B --> G
```

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> RUNNING
  RUNNING --> AWAITING_APPROVAL: reproduced, checks pass, review accepts
  RUNNING --> BLOCKED: runtime / provider / permission failure
  RUNNING --> NEEDS_HUMAN: unsupported or exhausted candidates
  RUNNING --> BASELINE_FAILING: unrelated baseline failure
  AWAITING_APPROVAL --> DECISION_QUEUED
  DECISION_QUEUED --> REJECTED
  DECISION_QUEUED --> APPROVED
  APPROVED --> STALE: changed commit / issue
  APPROVED --> PUBLICATION_BLOCKED
  APPROVED --> PR_OPEN
  PR_OPEN --> MERGED
  PR_OPEN --> PR_CLOSED
  MERGED --> POST_MERGE_VERIFIED: configured workflows pass
```

## Boundaries

SQLite checkpoints are durable; a worker process lock enforces one executor. API requests enqueue decisions rather than running the agent graph. Repository profiles are operator-owned execution policy. Models cannot select images, obtain credentials, change workflow files, or publish directly.

Snapshot extraction rejects traversal, symlinks and excessive expanded archives. Evidence searches are restricted to one repository and commit. Retrieved content is untrusted; deterministic enforcement remains outside model prompts.

Tests execute in a copied container filesystem with no host repository mount. Podman is mandatory. Containers share a kernel and are not an absolute security boundary; use a dedicated Podman VM for untrusted repositories.

Private repository cloud processing is opt-in. Redaction is defense in depth and cannot guarantee recognition of every application-specific secret.

## Extension contract

`Package` selects an approved image, argv checks, package root and test paths. Python and Node reproduction command policies are enforced by the coordinator. All configured packages run full checks, including mixed repositories. Extend the language enum, reproduction command policy and source extensions to support another toolchain; no GitHub or publication changes are needed.

Full check logs are kept in the candidate report (bounded to 30,000 characters per command). The reviewer sees the original objective and evidence, independently from the author's explanation. The author cannot change reproducer tests.

If an existing pytest/npm regression already fails with an assertion or application error, the coordinator reproduces it unchanged and records that evidence. Otherwise the reproducer proposes a new test file. This avoids weakening or replacing existing tests. New tests must not modify existing test files.
