"""Public import and discovery contracts independent of executable profiles."""
from typing import Literal

from pydantic import Field

from .models import Contract


class ImportRequest(Contract):
    url: str = Field(min_length=3, max_length=500)
    ref: str | None = Field(default=None, max_length=200)
    watch: bool = False
    model_provider: Literal['ollama', 'gemini', 'groq'] | None = None
    cloud_allowed: bool = False


class AnalysisRequest(Contract):
    repository_id: str
    ref: str | None = Field(default=None, max_length=200)
    issue_number: int | None = Field(default=None, gt=0)
    workflow_run_id: int | None = Field(default=None, gt=0)


class Finding(Contract):
    summary: str = Field(min_length=5, max_length=2000)
    expected_behavior: str = Field(min_length=3, max_length=2000)
    evidence_refs: list[str] = Field(min_length=1, max_length=8)
    explanation: str = Field(max_length=3000)


class DiscoveryAssessment(Contract):
    summary: str
    findings: list[Finding] = Field(default_factory=list, max_length=3)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class DiscoveryQueries(Contract):
    queries: list[str] = Field(min_length=1, max_length=3)
    explanation: str


class WatchRequest(Contract):
    enabled: bool


class InferencePolicy(Contract):
    provider: Literal['ollama', 'gemini', 'groq']
    cloud_allowed: bool = False


class RuntimeSourceRequest(Contract):
    repository_id: str
    sha: str = Field(pattern=r'^[a-f0-9]{40}$')
    label: str = Field(min_length=1, max_length=120)
