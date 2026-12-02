# Running the v3 GitHub analyser

The current product workflow and limits are documented in [V3_GUIDE.md](V3_GUIDE.md). On the prepared PC, double-click `Run-App.cmd` and open http://127.0.0.1:8501/. The four processes are API, worker, collector and dashboard. The local API credential is generated and read server-side; do not paste it into the dashboard.

## Fresh installation

Install Python 3.13, Podman with a working Linux machine, and Ollama. From this directory:

```powershell
pip install -r requirements-platform.txt
ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text
python -m src.repair.install_cli
python -m src.repair run
```

The portable CLI installer is Windows-specific and verifies the official archive checksum. An existing GitHub CLI installation is also supported. In another terminal, run `data\tools\github-cli\gh.exe auth login --hostname github.com --web --git-protocol https` and complete browser authorization. Keep CLI credential storage outside the repository; never use the CLI's insecure-storage option.

Trusted v3 toolchain images are built on demand. Public repository source is imported before runtime setup. Dependency preparation uses an isolated registry-only gateway; verification remains offline. Check environment errors in the workbench rather than granting repository scripts host access.

Model provider keys and model names belong in `.env`, which must not be committed. Ollama is the default. Groq/Gemini selection additionally requires free-tier confirmation and explicit per-repository cloud permission. Exhausted quotas block the affected task; no paid fallback exists. Provider account billing/eligibility are operator settings, not something this app can guarantee.

Data is in `data/repair`; logs are in `data/repair/logs`. Stop all four processes before making a whole-directory backup. Migration keeps SQLite backups and preserves old checkpoints. A blocked v3 analysis/agent turn can resume without resetting budgets. Source changes require new verification and approval.

## Historical v1/v2 configuration notes

The following documents the retained installed-App/manual-profile workflow, not the current public-URL onboarding. Historical dependency instructions and evaluation limits below are superseded by the v3 guide.

## Install and configure

Use Python 3.13. Install `pip install -r requirements-platform.txt`. Optional semantic search also needs `chromadb` and `sentence-transformers`, with `all-MiniLM-L6-v2` downloaded locally in advance. Set `REPAIR_SEMANTIC_SEARCH=true` only after that preparation; missing models block rather than silently using a cloud embedding API.

Copy `.env.example` to `.env` without overwriting existing secrets. Configure the new `REPAIR_*` and GitHub App variables. Generate a local API token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Create a GitHub App on your account. Select repository permissions: Metadata read, Contents read/write, Pull requests read/write, Issues read, Actions read, Checks read. Install on selected repositories. Store its downloaded private key outside this repository. Set `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY_PATH`, and the installation ID in each profile. Installation tokens are generated as needed and never passed to containers or models.

For polling-only operation, disable webhook delivery on the App. Optional webhook delivery requires an HTTPS endpoint reaching `/webhooks/github`, a strong `GITHUB_WEBHOOK_SECRET`, and subscription to push, issues, workflow_run and pull_request events. The dashboard remains localhost-only by default; expose only the webhook route through your chosen ingress.

## Podman and package environments

Install Podman and initialize/start its Linux machine on Windows. Verify `podman info`. The platform never falls back to host execution.

For dependency-free authored demos:

```powershell
podman build -t localhost/repair-python:approved -f containers/python.Containerfile .
podman build -t localhost/repair-node:approved -f containers/node.Containerfile .
```

For real projects, prepare an operator-reviewed image containing the project's dependencies and toolchain. Python dependencies should be installed system-wide so the unprivileged user can read them. For npm projects, put installed dependencies in `/opt/node_modules` and configure `NODE_PATH=/opt/node_modules`; ensure required build/test executables are on PATH. Do not bake credentials or a stale source checkout into the image. Include compilers and native libraries when needed. Preparation may need network access; verification is always offline. Review install scripts before building an image for an untrusted repository.

Use an immutable image digest in real repository profiles. Image updates require updating the approved profile. Source is copied into each container, without mounting the host checkout. Tests run as UID 65534; tests requiring source writes, browser services or external databases require additional environment support and currently block rather than receiving broader permissions.

## Register and start

On this prepared PC, `python -m src.repair run` starts all three services with one command and opens the dashboard. Local demo buttons require no GitHub credentials; approval of these demonstrations produces a local artifact, not a PR. GitHub connection still requires the one-time App setup below. The original separate-process commands remain available for development.

Edit `configs/repository.example.json` or `configs/repository.node.example.json`. Confirm package paths, test paths, argv checks and required workflow names. Mixed repositories list both package profiles; verification executes **all** configured checks. The `image` must already exist in Podman; automatic image pulling is disabled. Enable the profile when ready.

```powershell
python -m src.repair doctor
python -m src.repair inspect --path C:/path/to/checkout
python -m src.repair register --profile configs/my-repository.json
python -m src.repair api
```

In two additional terminals:

```powershell
python -m src.repair worker
python -m streamlit run dashboard/app.py
```

Approve a verified candidate in the dashboard to publish a draft PR. Both `publication_enabled` and `ci_spending_confirmed` must be true. Set private-repository Actions spending limits through GitHub before confirming: pushing a branch may execute existing workflows. Public standard runners and local verification avoid a paid compute requirement, but free API quotas remain finite.

Default inference is Ollama at `http://127.0.0.1:11434`, with `qwen3.5:4b`. Download the model yourself and check hardware suitability. To use Gemini, set `REPAIR_MODEL_PROVIDER=gemini`, an available free-tier `GEMINI_MODEL`, `GEMINI_API_KEY`, `REPAIR_FREE_TIER_CONFIRMED=true`, and `cloud_allowed=true` on the repository. This is an operator assertion; the application cannot inspect your Google billing account or guarantee a configured model is free. Never enable billing to work around exhausted quotas.

## Recovery and inspection

Data lives in `data/repair` by default. Back up the entire directory while API and worker are stopped; checkpoints and incident state must be restored together. Only one worker can hold the OS process lock. Interrupted investigations resume from LangGraph checkpoints. Approval never regenerates the candidate.

`GET /incidents/{id}/events` returns audit events; `/artifacts` returns verification and candidate content. Every API route except health and signed webhooks requires `Authorization: Bearer <REPAIR_API_TOKEN>`. Local API-token ownership identifies the operator; multi-user attribution is not implemented.

The dashboard reads its backend token server-side from `.env`; it never puts that credential in an editable or revealable browser field. Its backend address is fixed to localhost, with redirect following and environment proxies disabled for authenticated dashboard requests. The sidebar shows only whether backend authentication is configured. This local token is separate from GitHub and model-provider credentials.

Use `POST /incidents/{id}/retry` after fixing a blocked condition. A publication retry retains the exact approval; a stale or failed investigation creates a new incident at the current default-branch SHA. Existing partial branches/PRs are reconciled, and unexpected human edits block publication.

## Tests and evaluation

```powershell
python -m pytest
python -m src.repair.fixtures data/repair/fixtures
```

The default suite is `tests/platform`. Older `tests/test_*.py` cover the retired demo, depend on live APIs and mutable application files, and are deliberately excluded from default collection. The old engine now raises a migration notice; its unsafe source-writing path is not used by the application.

The fixture corpus has 30 authored cases: five defect categories, two languages, three symbol variants each. Ten are development cases and twenty held out. Variants are closely related and do **not** constitute an independent real-world benchmark. Tests establish that each buggy fixture fails and its known correction passes. This is not a measured LLM repair success rate.

Real GitHub App calls, container runs, cloud/local model quality and a fair single-agent versus multi-agent comparison require configured external environments. No success percentages or latency improvements are claimed without those runs. Repository-wide arbitrary dependency preparation, non-npm Node package managers, automatic deployment and other language toolchains remain explicit extension work.

After configuring images and inference, run a comparison with `python -m src.repair.evaluate --output data/repair/evaluation-01 --split held_out --repeats 3`. It writes per-case measured JSON results and never publishes branches. The single-agent and RAG baselines use the same source corpus and fixed verification commands; multi-agent mode adds role separation and independent review. All modes have three candidate attempts and the same twenty-call ceiling, though actual call counts differ and are reported. This corpus is small and related variants make it unsuitable for broad production-quality claims.
