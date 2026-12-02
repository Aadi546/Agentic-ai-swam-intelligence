# Phase 0: System Design & Architecture Specification
**Project:** Autonomous AI SRE Swarm (Agentic RAG)  
**Author / Role:** Senior AI/ML Engineer & Agentic AI Architect  
**Status:** Under Review (Phase 0 Deliverable)

---

## 1. Executive Summary & Project Understanding

The **Autonomous AI SRE Swarm** is an autonomous multi-agent engineering platform designed to automate the incident diagnosis and software remediation lifecycle. Unlike linear pipelines or simple question-answering RAG systems, this project implements a **closed-loop feedback system**:

$$\text{Error Detection} \longrightarrow \text{Multi-Hypothesis Reasoning} \longleftrightarrow \text{Iterative Multi-Hop RAG} \longrightarrow \text{Patch Generation} \longrightarrow \text{Isolated Sandboxed Verification} \longrightarrow \text{HITL Approval}$$

If the sandboxed verification fails (e.g., unit test failure, syntax errors, or regression), the system does not give up or crash; it feeds the raw compiler/test trace back into the swarm's state memory to formulate new hypotheses, refine queries, and generate an updated patch up to a predefined retry threshold.

---

## 2. Feasibility & Architecture Assessment

### 2.1 Core Strengths
- **Decoupled Roles:** Breaking tasks into single-responsibility agents prevents prompt bloat and hallucination drift.
- **Stateful Checkpointing:** LangGraph's state machine enables true human-in-the-loop (HITL) execution pauses without losing conversation or trace memory.
- **Closed-Loop Verification:** Using isolated environments (Docker/restricted sandbox) turns speculative LLM patch proposals into verified code diffs before any human touches them.

### 2.2 Critical Nuances & Architectural Adjustments
1. **Windows Host Environment vs. Docker Testing:**
   - *Nuance:* Running nested Docker containers on Windows requires Docker Desktop (WSL2 backend). 
   - *Adjustment:* Build a dual-mode verification engine: a **Docker Execution Runner** (primary, isolated) with an automated fallback to a **Restricted Subprocess Runner** (using isolated temporary worktrees (`tempfile`), strict environment limits, and execution timeouts) so the system remains operable even if Docker is temporarily unreachable or disabled.
2. **Deterministic Diff & Patch Application:**
   - *Nuance:* LLMs frequently struggle with line offsets in raw unified diffs (`@@ -15,4 +15,6 @@`).
   - *Adjustment:* The Remediation Agent will output structured search-and-replace blocks or file-targeted JSON structures, validated against the abstract syntax tree (AST) or dry-run regex replacements before compiling the final patch.
3. **Iterative vs. Single-Hop RAG:**
   - *Nuance:* Standard RAG looks up the error string once. However, runtime errors often require code-context lookup followed by documentation/historical fix lookup.
   - *Adjustment:* Retrieval Agent uses an agentic tool-calling loop (Query Generation $\to$ Vector Search $\to$ Sufficiency Assessment $\to$ Refined Search).

---

## 3. High-Level Architecture & Component Interaction

```mermaid
flowchart TD
    subgraph TargetApp["Target Software Environment"]
        App[Sample Microservice / App]
        Logs[Application Logs / Events]
        App -->|Crashes / Errors| Logs
    end

    subgraph Swarm["Autonomous AI SRE Swarm (LangGraph)"]
        direction TB
        MA["1. Monitor Agent\n(Log Ingestion & Context Extraction)"]
        HA["2. Hypothesis Agent\n(Chain-of-Thought Diagnostics)"]
        RA["3. Retrieval Agent\n(ChromaDB Multi-Hop Agentic RAG)"]
        CA["Root Cause Synthesis\n(Convergence Node)"]
        RemA["4. Remediation Agent\n(Structured Patch Generation)"]
        VA["5. Verification Agent\n(Isolated Sandbox Execution)"]
        
        Logs -->|Raw Log Stream| MA
        MA -->|Incident State| HA
        HA <-->|Iterative Inquiry & Evidence| RA
        HA -->|Top Hypotheses| CA
        RA -->|Relevant Code/History| CA
        CA -->|Synthesized Diagnostic| RemA
        RemA -->|Generated Patch| VA
    end

    subgraph Isolation["Execution Sandbox"]
        Docker["Docker Container / Isolated Worktree"]
        Pytest["Test Suite Runner / pytest"]
        VA <-->|Mount Code & Run Tests| Docker
        Docker --- Pytest
    end

    subgraph Decision["Control Flow & Human In The Loop"]
        Eval{"Tests Pass?"}
        Retry{"Retry < MaxLimit?"}
        HITL["Streamlit Dashboard / HITL Approval"]
        Apply["Controlled Patch Application"]
        Close["Incident Closed / Documented"]
    end

    VA --> Eval
    Eval -- No --> Retry
    Retry -- Yes -->|Inject Test Trace| HA
    Retry -- No -->|Mark Unresolved| HITL
    Eval -- Yes --> HITL
    HITL -- Approved --> Apply
    HITL -- Rejected --> Close
    Apply --> Close
```

---

## 4. Detailed Agent Specifications

| Agent | Responsibility | Inputs | Outputs | Key Toolset |
| :--- | :--- | :--- | :--- | :--- |
| **1. Monitor Agent** | Ingests continuous log records, filters noise, identifies exceptions/stack traces, extracts offending modules and functions. | Stream/File logs, Simulated error triggers | `IncidentRecord` (id, error_type, stack_trace, file, line) | Regex Log Parser, Log Watcher |
| **2. Hypothesis Agent** | Evaluates the incident state and formulates competing root-cause hypotheses with initial confidence levels. | `IncidentRecord`, current source code snippet | Ordered list of `Hypothesis` objects, missing-info questions | LLM reasoning prompt, AST extractor |
| **3. Retrieval Agent** | Orchestrates agentic RAG across ChromaDB. Formulates targeted vector queries for code snippets, historical issues, and docs. | Missing-info queries, error signature | Ranked list of `RetrievedDoc` with similarity metrics and metadata | ChromaDB Retriever, SentenceTransformer embeddings, Query Reformulator |
| **4. Remediation Agent** | Consumes verified root cause, surrounding code, and historical patches; outputs a structured, syntactically valid code patch. | Root cause synthesis, source file contents, retrieved fixes | Structured patch (Target file, search block, replacement block, rationale) | LLM code generator, AST syntax validator |
| **5. Verification Agent** | Clones source to a temporary sandbox, applies proposed patch, executes test suite in Docker/sandbox, captures stdout/stderr. | Source repository, Structured patch, Test cases | `TestResults` (status: pass/fail, exit_code, stderr, regressions) | Docker API, subprocess runner, pytest runner |

---

## 5. Technology Stack & Framework Synergy

```mermaid
graph LR
    subgraph LLM_Layer["LLM Orchestration"]
        LangChain["LangChain Core & Community"]
        LangGraph["LangGraph StateGraph"]
        LLM["Configurable LLM (Gemini / Groq)"]
    end

    subgraph Storage_Layer["Knowledge & Vector DB"]
        Chroma["ChromaDB (Local Vector Store)"]
        ST["Sentence-Transformers (all-MiniLM-L6-v2)"]
    end

    subgraph UI_Runtime["UI & Sandbox"]
        Streamlit["Streamlit Dashboard"]
        DockerEnv["Docker Engine / Isolated Worktree"]
    end

    LangGraph --> LangChain
    LangChain --> LLM
    LangChain --> Chroma
    Chroma --> ST
    LangGraph --> DockerEnv
    Streamlit --> LangGraph
```

- **LangChain:** Provides prompt templates, output parsers (Pydantic), document loaders (`DirectoryLoader`, `TextLoader`), and modular LLM abstractions (`ChatGoogleGenerativeAI`, `ChatGroq`).
- **LangGraph:** Coordinates state transitions, handles branching logic (re-investigation loop vs. human approval), and manages persistence via SQLite checkpointers.
- **ChromaDB + Sentence Transformers:** Generates 384-dimensional dense embeddings locally with `all-MiniLM-L6-v2`, requiring zero third-party vector DB subscriptions and zero embedding API costs.
- **Docker + Subprocess Runner:** Isolates patch execution, protecting host environments from unsafe script execution.
- **Streamlit:** Serves as the operator console, exposing graph execution state, incident timelines, and HITL interactive approval controls.

---

## 6. LangGraph Shared State Schema

The shared state maintains immutability where appropriate and tracks iterative evolution across agent passes:

```python
from typing import List, Dict, Optional, Literal, TypedDict
from pydantic import BaseModel, Field

class Hypothesis(BaseModel):
    id: str
    description: str
    confidence: float # 0.0 to 1.0
    reasoning: str
    supporting_evidence: List[str] = Field(default_factory=list)

class RetrievedEvidence(BaseModel):
    doc_id: str
    source_type: Literal["code", "documentation", "historical_bug", "commit"]
    content: str
    relevance_score: float
    metadata: Dict[str, str] = Field(default_factory=dict)

class CodePatch(BaseModel):
    target_file: str
    original_snippet: str
    replacement_snippet: str
    diff_unified: str
    explanation: str

class TestExecutionResult(BaseModel):
    passed: bool
    exit_code: int
    stdout: str
    stderr: str
    test_count: int
    failed_tests: List[str] = Field(default_factory=list)

class SRESwarmState(TypedDict):
    # Incident Identification
    incident_id: str
    status: Literal["DETECTED", "INVESTIGATING", "REMEDIATING", "VERIFYING", "AWAITING_APPROVAL", "RESOLVED", "FAILED"]
    error_type: str
    error_message: str
    stack_trace: str
    affected_file: Optional[str]
    affected_line: Optional[int]
    
    # Reasoning & RAG Loop
    hypotheses: List[Dict]
    retrieval_queries: List[str]
    retrieved_documents: List[Dict]
    root_cause: Optional[str]
    root_cause_confidence: float
    
    # Patch & Verification Loop
    proposed_patch: Optional[Dict]
    test_results: Optional[Dict]
    retry_count: int
    max_retries: int
    
    # Human-in-the-Loop & Audit
    human_approval: Optional[Literal["APPROVED", "REJECTED"]]
    audit_log: List[str]
```

---

## 7. Folder Structure

```
Agentic AI Swarm Intelligence/
│
├── .env.example                     # Sample API keys & environment configurations
├── .gitignore                       # Standard Python, Chroma, cache ignores
├── README.md                        # Master project documentation
├── requirements.txt                 # Pinned dependencies
├── pyproject.toml                   # Build and lint configurations
│
├── configs/
│   ├── app_config.yaml              # Swarm thresholds (max_retries, confidence limits)
│   └── llm_config.py                # Dynamic LLM provider factory (Gemini / Groq)
│
├── knowledge_base/                  # Raw and indexed RAG sources
│   ├── docs/                        # Architecture & framework troubleshooting docs
│   ├── historical_bugs/             # JSON/Markdown historical postmortems and fixes
│   └── code_corpus/                 # Monitored repository source snapshots
│
├── data/
│   ├── chromadb/                    # Persistent vector storage
│   └── incidents/                   # Local incident logs & traces
│
├── src/
│   ├── __init__.py
│   ├── state.py                     # SRESwarmState definition & Pydantic models
│   │
│   ├── agents/                      # Specialized Agent Implementations
│   │   ├── __init__.py
│   │   ├── monitor.py               # Agent 1: Log listener & anomaly parser
│   │   ├── hypothesis.py            # Agent 2: Diagnostic reasoning & hypothesis generator
│   │   ├── retrieval.py             # Agent 3: Agentic multi-hop RAG coordinator
│   │   ├── remediation.py           # Agent 4: AST-aware patch synthesizer
│   │   └── verification.py          # Agent 5: Sandbox runner & pytest executor
│   │
│   ├── rag/                         # RAG Subsystem
│   │   ├── __init__.py
│   │   ├── embeddings.py            # Local HuggingFace / SentenceTransformers setup
│   │   ├── vector_store.py          # ChromaDB collection management
│   │   └── indexer.py               # Ingestion pipeline for bugs, docs, & source code
│   │
│   ├── sandbox/                     # Isolation & Execution Environment
│   │   ├── __init__.py
│   │   ├── docker_runner.py         # Docker API integration
│   │   ├── subprocess_runner.py     # Fallback restricted worktree runner
│   │   └── Dockerfile.sandbox       # Minimal Python execution container
│   │
│   ├── workflow/                    # LangGraph Engine
│   │   ├── __init__.py
│   │   ├── graph.py                 # StateGraph assembly, nodes, conditional edges
│   │   └── checkpointer.py          # Persistent state checkpointing
│   │
│   └── utils/
│       ├── __init__.py
│       ├── diff_utils.py            # Unified diff generator & patch applicator
│       └── logger.py                # Swarm execution logging
│
├── target_app/                      # Monitored Sample Application
│   ├── app.py                       # Python service with intentional failure endpoints
│   ├── tests/                       # Unit & integration tests targeting app.py
│   └── logs/                        # Target app runtime logs
│
├── dashboard/                       # Streamlit Frontend
│   ├── app.py                       # Main UI entry point
│   ├── components/                  # UI panels (Timeline, Diff Viewer, RAG Inspector)
│   └── state_bridge.py              # LangGraph-to-Streamlit state adapter
│
└── tests/                           # Swarm Test Suite
    ├── test_rag.py                  # RAG retrieval quality tests
    ├── test_graph.py                # Workflow routing & loop unit tests
    └── test_agents.py               # Individual agent unit tests
```

---

## 8. Technical Risks & Mitigation Strategies

| Risk / Limitation | Severity | Mitigation Strategy |
| :--- | :---: | :--- |
| **Infinite Feedback Loop** (Patch fails $\to$ Re-investigate $\to$ Patch fails...) | **High** | LangGraph conditional edge enforces strict `max_retries` (default: 3). If exceeded, node automatically transitions to `FAILED` and summons human review. |
| **Hallucinated Unified Diffs** (Malformed line offsets crash `git apply`) | **High** | Remediation agent outputs precise search/replace blocks parsed by Python's `ast` or structured text replacers, generating diffs programmatically. |
| **Destructive Patch Execution** (Host contamination or data loss) | **Critical** | Patches are **never** applied directly to the master directory. They run exclusively on ephemeral temporary directories (`tempfile.mkdtemp`) inside an unprivileged Docker container. |
| **Context Window Saturation** (Large stack traces + historical docs) | **Medium** | Retrieval agent uses query-focused compression, passing only relevant chunks ($K=3$, chunk size $\approx 500$ tokens) with source identifiers. |
| **LLM Rate Limits / API Downtime** | **Medium** | Configurable LLM Factory with fallback support between Google Gemini and Groq API (e.g., Llama-3.3-70B). |

---

## 9. Evaluation Methodology & Comparison Framework

To empirically evaluate system performance, we will benchmark across a curated dataset of **10 distinct software error categories** (TypeErrors, NullPointers, Off-by-one errors, Missing dependency imports, Unhandled API timeouts, Database connection drops, Division by zero, Malformed JSON parsing, File I/O encoding errors, and Regressions).

### Comparison Matrix:
1. **Baseline A:** Manual human debugging (recorded time and verification passes).
2. **Baseline B:** Direct Zero-Shot LLM (Prompt with stack trace $\to$ patch output).
3. **Baseline C:** Standard Single-Hop RAG + Single LLM (Standard vector lookup).
4. **Autonomous AI SRE Swarm (Proposed System):** Multi-agent LangGraph closed loop with iterative retrieval and Docker verification.

### Evaluation Metrics:
- **Root Cause Accuracy (%):** Exact match against ground truth fault injection.
- **First-Pass Patch Success Rate (%):** Percentage of patches passing tests on iteration 0.
- **Closed-Loop Resolution Rate (%):** Percentage of patches passing tests within $\le 3$ retries.
- **Mean Time to Remediate (MTTR):** Wall-clock seconds from error detection to approved patch.

---

## 10. Phase-Wise Roadmap & MVP Scope

```mermaid
gantt
    title Development Roadmap: Autonomous AI SRE Swarm
    dateFormat  YYYY-MM-DD
    section Foundations
    Phase 0: Design & Approval       :done,    p0, 2026-11-14, 1d
    Phase 1: Environment & Config     :active,  p1, after p0, 1d
    Phase 2: Agentic RAG Pipeline    :         p2, after p1, 2d
    section Core Swarm
    Phase 3: LangGraph Skeleton      :         p3, after p2, 2d
    Phase 4: Monitor & Hypothesis    :         p4, after p3, 2d
    Phase 5: Retrieval Agent Wire-up :         p5, after p4, 1d
    Phase 6: Remediation Agent       :         p6, after p5, 2d
    Phase 7: Verification Sandbox    :         p7, after p6, 2d
    section Integration & Delivery
    Phase 8: Closed Loop & HITL      :         p8, after p7, 2d
    Phase 9: Streamlit Dashboard     :         p9, after p8, 2d
    Phase 10: Evaluation & Benchmarks:         p10, after p9, 2d
    Phase 11: Final Documentation    :         p11, after p10, 1d
```

### Proposed MVP Scope (Phases 1 to 8):
1. **Target App:** A Python service with 3 reproducible bug scenarios (e.g., TypeError, Key missing in dict, unhandled API None-type).
2. **Core Swarm:** All 5 agents running in LangGraph with local ChromaDB + `all-MiniLM-L6-v2`.
3. **Sandbox:** Docker or strict temporary worktree executing `pytest`.
4. **HITL:** Terminal / Python state pause verifying that approval gates function before applying the fix.
5. **Dashboard:** Streamlit UI visualizing incident progression and approving fixes.
