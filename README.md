# Agentic AI Swarm Intelligence

The current default is the [GitHub-first v3 analyser and agent workbench](docs/V3_GUIDE.md). Paste a public repository URL to import an exact commit, inspect its source/history, prepare supported runtimes, and investigate real findings. Separate agents form hypotheses, retrieve evidence, freeze tests, author alternatives and review them before exact-patch human approval. Existing v1/v2 incidents keep their original workflows.

A local multi-agent system that monitors registered applications, investigates failures using source and retrieved evidence, compares independently authored repairs, and publishes an exact patch after human approval. Local Git repositories work without GitHub credentials; installed GitHub repositories are an optional integration.

**Execution adapters:** Python/pytest/unittest; JavaScript/TypeScript with npm, pnpm or Yarn and detected test frameworks; C++ with CMake/CTest or standalone GCC checks. Other ecosystems and partial large-repository snapshots receive analysis-only reports. Importing a repository does not guarantee a defect or a validated repair.

**CI Demo:** The website's Workspace navigation also opens a [guided local collaboration demonstration](docs/CI_DEMO.md). Two developer roles submit actual code, real Podman tests block a failing contribution from merging, and the existing agents can attempt a human-approved repair. This educational mode performs no GitHub pushes or remote PR actions.

## Architecture

```mermaid
flowchart TD
  Monitor[Running service logs / optional GitHub events] --> Queue[(Commit-bound durable incidents)]
  Queue --> Hypothesis[Hypothesis agent]
  Hypothesis <--> Retrieval[Retrieval agent and approved evidence tools]
  Retrieval <--> Index[Code / docs / Git history / approved incident memory]
  Hypothesis --> Tests[Test agent: freeze shared challenge tests]
  Tests --> A[Independent author A]
  Tests --> B[Independent author B]
  A --> Checks[Podman verification and separate review]
  B --> Checks
  Checks --> Compare[Compare eligible repairs]
  Compare --> Approval[Exact patch human approval]
  Approval --> Publish[Local branch / optional GitHub draft PR]
```

See the [current architecture, flow and demo guide](docs/V3_GUIDE.md), [operations](docs/OPERATIONS.md), and [validation](docs/V3_VALIDATION.md). The [v2 guide](docs/AGENT_TEAM_V2.md) and older reports describe retained historical milestones.

## Start

```powershell
pip install -r requirements-platform.txt
python -m src.repair doctor
python -m src.repair run
```

The run command starts the API, worker, runtime log collector and dashboard together; Ctrl+C stops them. It creates a local API token if missing without printing it. The primary workflow is **Public GitHub repository URL → Analyse repository**. Examples are separate from real repository analysis. See the [professor demonstration](docs/PROFESSOR_DEMO.md).

On the prepared Windows PC, double-click `Run-App.cmd` for the same launcher.

The prepared Windows PC uses local Ollama and Podman. V3 uses a local coding model and registry-restricted automatic environment preparation. GitHub CLI sign-in supports authenticated public reading and approved fork publication; an upstream App installation is not required. The original GitHub App transport remains available. Do not overwrite an existing `.env` when using `.env.example`.

The default model gateway uses local Ollama. Cloud processing is opt-in per repository. There is no paid fallback. Free-tier eligibility and account spending controls remain operator responsibilities.

## Behavior

- Collects structured runtime events from managed deployments and groups repeated failures against their exact commit. Optional GitHub integration watches configured CI failures, labeled issues and changed code.
- Uses immutable local/GitHub commit snapshots and version-scoped lexical/semantic retrieval.
- Gives separate agents bounded hypothesis, retrieval, testing, authoring and review responsibilities. Authors receive independent contexts; execution is sequential on this PC.
- Requires a failing reproduction, frozen shared challenge tests, passing regression checks and separate review before selection. Identical author proposals are reported as convergence.
- Runs all configured packages in restricted Podman containers without host checkout mounts or credentials.
- Persists investigation checkpoints and resumes the exact candidate after approval.
- Rejects stale approvals, protected edits, changed repair branches, and duplicate publication.
- Publishes local Git branches without changing the working checkout, or optional GitHub draft PRs. Never merges or deploys a generated fix automatically.

## Validation

```powershell
python -m pytest
python -m src.repair.fixtures data/repair/fixtures
```

Tests cover controlled model/GitHub/container boundaries and authored defect fixtures. See [v3 validation and limitations](docs/V3_VALIDATION.md) for real repository checks. `python -m src.repair.evaluate_real --cases configs/real-cases.example.json --output data/repair/evaluation-real-01` compares unpublished trials against pinned upstream defects, with private acceptance checks kept outside indexed source. No repair-success improvement is claimed before measured trials.

The earlier local-source mutation demo is retired. Its old modules/tests and design reports are retained as historical material; they are not the new application's execution path or evidence of production readiness. Default test discovery targets `tests/platform` because the legacy suite requires live APIs and assumes mutable demo bugs. `SRESwarmEngine` now gives a migration error rather than editing local application files.

## Current limits

One repair worker, unlimited registered public repositories and three active watches by default. Runtime logs require a connected instrumented service or trusted collector; public source access cannot expose private remote logs. Large repositories receive bounded, explicitly partial source analysis with execution disabled. Custom build systems, unavailable dependencies and external databases can block validation. Generated fixes are never merged or deployed automatically. A small controlled corpus does not establish general repair effectiveness.
