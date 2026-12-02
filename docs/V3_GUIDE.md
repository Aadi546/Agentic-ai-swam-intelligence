# Real GitHub analyser and SRE agent team

Presentation diagrams: [website journey and states](diagrams/website-flow.png), [tech stack and purpose](diagrams/tech-stack.png), and [simplified architecture](diagrams/simple-architecture.png). [Download all diagrams](diagrams/presentation-diagrams.zip) as PNG, SVG and editable Mermaid sources. Regenerate with `python docs/diagrams/render_guide.py` on the prepared Windows installation.

## Run the prepared application

Double-click `Run-App.cmd`, or run `python -m src.repair run` from the project directory. Open http://127.0.0.1:8501/. The supervisor starts API, repair worker, log collector and Streamlit. Logs are in `data/repair/logs`.

Paste a public GitHub URL and select **Analyse repository**. A branch/tag/commit is optional; the actual default branch is discovered. GitHub CLI sign-in increases the API allowance and enables human-approved fork publication. It is not required to read public source, subject to GitHub limits.

For the prepared faster API option, select **groq** in the import form and check permission to send this public repository to that provider. The backend reads `GROQ_API_KEY` from `.env`; never paste it into the dashboard or commit it. The selected hosted model is `openai/gpt-oss-120b`, with bounded output and low reasoning effort. Its weights do not run on this PC. Free-tier rate waits appear in the event timeline; longer quota exhaustion pauses work. Ollama remains available locally. Provider billing eligibility is controlled by your Groq account, not by this application's confirmation flag.

On this Windows installation, sign in once with `data\tools\github-cli\gh.exe auth login --hostname github.com --web --git-protocol https`. GitHub CLI keeps the credential; the dashboard receives connection status and account name only.

Local embeddings use `REPAIR_EMBEDDING_DEVICE=auto`: Ollama may accelerate the small embedding model on the GPU. Explicit GPU-memory allocation failures retry on CPU, with a warning in the worker log; missing models and unrelated failures remain errors. Set the value to `cpu` to force CPU embeddings. This setting does not change the reasoning model or its context size. Restart the app after changing it.

## What happens

```mermaid
flowchart TD
  URL[Public GitHub URL] --> Import[Immutable source snapshot and capability detection]
  Import --> RAG[(Code, docs, history, PRs, issues and incident outcomes)]
  Import --> Prepare[Registry-restricted dependency preparation]
  Prepare --> Baseline[Offline baseline checks]
  Baseline --> Discover[Evidence-based source discovery]
  Github[Watched GitHub failures, bug reports and changes] --> Queue[(Durable incidents)]
  Runtime[Connected application error stream] --> Queue
  Discover --> Queue
  Queue --> H[Hypothesis Agent]
  H --> R[Retrieval Agent: decide next evidence tool]
  R <--> RAG
  R --> Experiment[Approved diagnostic check]
  R --> H
  Experiment --> H
  H --> T[Test Agent: reproduce and freeze shared tests]
  T --> A[Independent Remediation Agent A]
  T --> B[Independent Remediation Agent B]
  A --> Verify[Offline sandbox checks and separate review]
  B --> Verify
  Verify -->|More evidence needed| H
  Verify -->|Revise A| A
  Verify -->|Revise B| B
  Verify --> Select[Compare eligible repairs]
  Select --> Human[Human approves exact candidate]
  Human --> Fork[Branch in your fork and draft upstream PR]
```

The Watcher, verifier and selector are deterministic services. The reasoning roles perform separate actual model calls and have independent responsibilities and bounded tool access. They run sequentially by default; calling them a team does not imply parallel inference or multiple different base models.

An imported repository is not treated as broken by definition. Discovery can report no confirmed defect, unconfirmed findings, or environment limitations. An authoritative issue or failing CI run goes directly to hypothesis-led investigation after source/environment preparation, without an additional discovery decision. A repair is eligible only after failing reproduction, passing verification and reviewer acceptance.

The Retrieval Agent can choose a bounded diagnostic program when an unchanged baseline does not exercise a suspected condition. It supplies only new test code and a registered package index; the adapter selects the command. This runs offline in a copied snapshot, preserves original files, and records the program and result as experimental evidence. It is separate from the independent Test Agent's final frozen bundle.

New v3 incidents allow six investigation rounds, two repair authors, one revision per author and 64 model requests. The Test Agent can correct one failed test plan before its bundle is frozen. The default daily allowance remains 100. Repeated unchanged failures are checked for stability. Passing tests alone do not override reviewer rejection. Identical author patches are reported as one distinct repair.

## Workbench views

- **Repositories:** imports, exact commits, languages, detected frameworks, environment readiness, coverage, watch controls, selected issue/CI investigation and inference preference.
- **Investigation:** automatic two-second refresh, discovery events, agent turn status, hypotheses with support/contradiction, tool requests, citations and execution output. Event reads resume from their sequence cursor.
- **Repair comparison:** source diffs, candidate versions, shared test hash, checks, reviewer findings and selection rationale.
- **Approval:** exact root-cause summary, source/test patch, verification limitations and destination. Approval queues publication of the already verified candidate; it does not regenerate the repair.

The sidebar's **Live updates** toggle pauses screen updates without stopping agents. While work is active, a background poll checks every two seconds and redraws the workbench only when its data changes. Idle, blocked and approval-only screens do not run an automatic refresh timer. Use **Refresh now** to check for newly collected work or refresh a paused screen.

Use **Cancel request** or **Cancel analysis** to stop queued/running work. Running work stops at a safe checkpoint; cancelled work stays cancelled after restart. **Hide repository and cancel its pending work** stops watching that repository and preserves its records in history. **Hide request**, **Hide analysis** and **Hide investigation** hide individual finished entries. Turn on **Show archived history** to view and restore them. Restoring visibility does not restart cancelled jobs, republish approvals or re-enable watching. Nothing is permanently deleted.

For the current focused run, select **Aadi546/chat-dashboard**. The import request is the download/onboarding step; its linked analysis is the inspection/checking step, not a second repository. Older repositories and the duplicate request are archived.

```mermaid
flowchart LR
  Repo["Aadi546/chat-dashboard"] --> Import["Import code"]
  Import --> Analyse["Index and run available checks"]
  Analyse --> Findings{"Evidence of a defect?"}
  Findings -->|Yes| Team["Agents investigate and test repairs"]
  Findings -->|No| Report["Findings and limitations report"]
  Team --> Compare["Compare eligible repairs"]
  Compare --> Human["Human reviews exact patch"]
```

Runtime collection uses bound deployment IDs and commit SHAs. Built-in managed services emit structured JSON. Trusted external collectors can register `/runtime-sources` and submit authenticated `/runtime/events`. Registration does not grant access to arbitrary remote logs. Credentials remain outside application containers and model contexts.

## Runtime and retrieval coverage

Python supports pytest/unittest and supported requirements/pyproject dependency installation. Node supports npm/pnpm/Yarn, common workspace discovery, Jest/Vitest/Mocha and independent Node challenge tests. C++ supports CMake/CTest and standalone GCC syntax/runtime challenge checks; the selected default standalone standard is C++17. Unrecognized/custom environments are reported rather than executed on the host.

Preparation uses trusted toolchain images and an isolated network whose only internet route is a registry-restricted HTTPS proxy. Repository install scripts run inside that container. Tests run unprivileged with networking disabled, copied source, no host checkout mounts and no GitHub/model credentials. Cached images are scoped to toolchain, source SHA, plan and preparation policy. Verification records immutable image IDs.

Source and historical retrieval combine lexical and local Chroma semantic rankings using reciprocal-rank fusion. History queries rank real records, and tools can inspect ancestor patches and follow issue/PR discussions. Initial history is bounded to 100 ancestors and windows of 50 closed PRs/issues; coverage is shown. Current-branch analysis can use available current discussion; pinned historical evaluation excludes later evidence by timestamp.

Archives are bounded to 50 MB compressed, 100 MB expanded and 10,000 entries. Oversized repositories fall back to a bounded tree/blob import (up to 120 selected text files and 3 MB), displaying incomplete coverage. Such snapshots never receive automatic execution or a verified-fix label. Credentials and unsafe paths are excluded; repository symlinks disable execution.

Application JSON/TOML configuration edits are supported only for explicitly detected safe configuration paths. Original tests, secrets, CI workflows and dependency policy remain protected from repair authors. Successful sandbox verification, human approval, publication, merge and confirmed recovery remain different outcomes.

## Evaluation and limitations

`python -m src.repair.real_check OWNER/REPO --output data/repair/check-01 --repair` runs a real unpublished rehearsal and stops before approval. Add `--baseline-only` to diagnose source/environment checks without model calls. `--lexical-only` is an explicit diagnostic option, not a silent replacement for enabled semantic retrieval.

`python -m src.repair.evaluate_real --cases configs/real-cases.example.json --output data/repair/evaluation-real-01` compares single-agent RAG with v3 on a pinned real upstream defect. Private tests are written only after a candidate is selected and never returned to agents. The original v1 mode is available where compatible; unsupported baseline frameworks are excluded rather than scored as equivalent trials. All measured modes have a 64-call/four-candidate ceiling. The case manifest is a starting case, not a representative benchmark.

Optional Groq/Gemini processing requires server-side keys, an explicitly configured free-tier model, free-tier confirmation and per-repository permission. Quota errors block/pause work; no paid model fallback occurs. Actual account billing and provider eligibility are external settings. The default remains local Ollama and local embeddings.

V1/v2 approvals retain their graphs and saved execution profiles. SQLite migrations are additive and keep backups. Firebase/Firestore, private repository onboarding, universal build-system support and generated-fix deployment are outside this release.
