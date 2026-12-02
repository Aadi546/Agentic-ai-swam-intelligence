"""Version-two agent and tool contracts."""
from typing import Literal

from pydantic import Field, model_validator

from .models import Contract, Edit, Reproduction


class EvidenceRecord(Contract):
    id: str
    source: str
    kind: Literal["code", "documentation", "history", "incident", "experiment", "runtime"]
    content: str
    commit: str
    url: str | None = None
    timestamp: str | None = None
    line_start: int | None = None
    line_end: int | None = None


class Hypothesis(Contract):
    id: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    status: Literal["open", "supported", "rejected"] = "open"
    supporting: list[str] = Field(default_factory=list)
    contradicting: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class HypothesisAssessment(Contract):
    hypotheses: list[Hypothesis] = Field(min_length=2, max_length=3)
    next_action: Literal["evidence", "experiment", "ready", "unresolved"]
    selected_hypothesis: str | None = None
    brief: str

    @model_validator(mode='after')
    def valid(self):
        identifiers = [h.id for h in self.hypotheses]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError('Competing hypotheses need unique IDs')
        if self.next_action == 'ready' and self.selected_hypothesis not in identifiers:
            raise ValueError('A ready assessment must select an existing hypothesis')
        return self


class ToolAction(Contract):
    action: Literal["search_code", "search_docs", "search_history", "search_incidents", "read_source", "inspect_commit", "read_discussion", "run_check", "run_diagnostic"]
    query: str = ""
    path: str = ""
    line: int = Field(default=1, ge=1)
    commit: str = ""
    package_index: int = Field(default=0, ge=0)
    check_index: int = Field(default=0, ge=0)
    explanation: str
    test_code: str = Field(default='', max_length=8000)


class ToolObservation(Contract):
    action: ToolAction
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    error: str | None = None


class HypothesisVerdict(Contract):
    selected_hypothesis: str | None
    next_action: Literal['test', 'retrieve', 'unresolved']
    cause: str = Field(min_length=8, max_length=1500)
    supporting: list[str] = Field(max_length=8)
    contradicting: list[str] = Field(max_length=8)
    contradicted_hypotheses: list[str] = Field(max_length=3)
    reason: str = Field(min_length=8, max_length=1500)


class TestPlan(Contract):
    reproduction: Reproduction | None = None
    challenge_edits: list[Edit] = Field(min_length=1, max_length=3)
    preservation_edits: list[Edit] = Field(default_factory=list, max_length=2)
    explanation: str


class ReviewFinding(Contract):
    severity: Literal["low", "medium", "high"]
    blocking: bool
    explanation: str


class CandidateReview(Contract):
    decision: Literal["accept", "revise", "evidence"]
    findings: list[ReviewFinding] = Field(default_factory=list, max_length=8)
    explanation: str


class RuntimeEvent(Contract):
    event_id: str = Field(min_length=1, max_length=128)
    deployment_id: str = Field(min_length=1, max_length=128)
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    error_type: str = Field(min_length=1, max_length=100)
    message: str = Field(max_length=4000)
    stack_trace: str = Field(default="", max_length=12000)
    location: str = Field(default="", max_length=300)
    timestamp: str = Field(min_length=1, max_length=100)
