# What the implemented system does

This document records the version-one architecture reviewed on 2026-11-17. New incidents now use the upgraded workflow documented in [AGENT_TEAM_V2.md](AGENT_TEAM_V2.md); historical approvals retain this original graph.

This is a human-supervised debugging and patch-review platform for explicitly configured repositories. Its purpose is to turn an observed failure into a reproduced, tested repair candidate that a person can inspect. It does not continuously repair arbitrary local files or deploy changes.

As checked on 2026-11-17, only `demo/python-service` and `demo/node-service` are enabled. GitHub App credentials are not configured. The local model is Ollama; semantic retrieval is disabled, so active evidence lookup uses SQLite FTS and exact source-path searches.

## Implemented flow

```mermaid
flowchart TD
    A[Demo failure / configured repository incident] --> B[Immutable source snapshot]
    B --> C[Triage role: classify failure]
    C --> D[Investigator role: cited diagnosis and search queries]
    E[SQLite source/documentation search] <--> D
    D --> F[Reproduction: unchanged failing test or new test from reproducer role]
    F --> G[Repair author role: structured source edits]
    G --> H[Deterministic path and syntax checks]
    H --> I[Podman: reproduction and full configured checks]
    I -->|Failed: next candidate, within budget| F
    I -->|Passed| J[Reviewer role: accept or request changes]
    J -->|Changes requested: next candidate| F
    J -->|Accepted| K[Persist candidate and pause for human approval]
    K --> L{Approved?}
    L -->|No| M[Rejected]
    L -->|Local demo| N[Local patch artifact ready]
    L -->|Connected GitHub repository| O[Recheck base SHA, publish draft PR]
```

## What multi-agent means here

Five logical roles use separate model calls with different instructions, output schemas and context: triage, investigator, reproducer, repair author and reviewer. One local model can serve all roles. Every call is stateless at the model API level; relevant previous outputs and verification feedback are passed explicitly by the coordinator.

Reproduction can be deterministic: if an unchanged existing test already fails, it is reused and no reproducer model call is necessary. Verification, retrieval, persistence and publication are deterministic services, not additional reasoning agents.

The reviewer can reject the author's patch. Test failures and review feedback feed the next candidate. Tools and permissions are enforced by coordinator code, not by a model promise.

The precise description is **a role-based multi-agent repair workflow with deterministic orchestration and human approval**. It is a prototype rather than a distributed autonomous swarm. Roles do not have independent long-term memories, freely select tools, negotiate tasks or run in parallel. The same model's separate review call is not equivalent to independent models or a human review.

## Actual orchestration boundaries

The LangGraph currently contains three coarse nodes: investigate, approval and publish. The specialized role calls execute inside investigate. Approval and its candidate are durably checkpointed. Interrupting investigate may cause that phase and its model calls to run again; there is no per-role checkpoint yet.

## Verification and current limits

The backend requires reproduction failure, passing candidate checks, reviewer acceptance and exact-candidate human approval. The source author cannot change tests, and generated tests must be new files. Existing meaningful regression tests can satisfy coverage without redundant new tests.

Passing tests establishes only the behavior exercised by configured checks. It does not establish correctness on unseen inputs. Controlled demo success and authored fixtures are not proof of broad real-world repair ability. GitHub polling/publication code has offline tests but still needs a live installed App demonstration.

Further improvements should prioritize per-role graph nodes and checkpoints, auditable tool-selection loops, broader independent evaluation, and a validated GitHub end-to-end run. These are extensions, not capabilities already delivered by additional agent labels.

During this review, manual incidents were corrected to allow repair when an existing failing test already reproduces the defect. Evidence gathering was also corrected to use its second round when the investigator returns an invalid citation.
