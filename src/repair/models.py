from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


def safe_path(value: str) -> str:
    p = PurePosixPath(value)
    if not value or p.is_absolute() or ".." in p.parts or "\\" in value or ":" in value:
        raise ValueError("Expected a repository-relative POSIX path")
    if any(part.startswith(".") for part in p.parts if part != "."):
        raise ValueError("Hidden and credential paths are protected")
    return value


class Package(Contract):
    path: str = "."
    language: Literal["python", "node", "cpp"]
    image: str = Field(min_length=1, description="Operator-approved image containing dependencies")
    checks: list[list[str]] = Field(min_length=1)
    test_paths: list[str] = Field(min_length=1)
    framework: str = ""
    manager: str = ""
    prepared: bool = False
    configuration_paths: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid(self):
        safe_path(self.path)
        for path in self.test_paths:
            safe_path(path)
        if any(not command or any(not arg or "\x00" in arg for arg in command) for command in self.checks):
            raise ValueError("Checks must be nonempty argv lists")
        if self.image.startswith("-"):
            raise ValueError("Invalid image")
        return self


class RepositoryProfile(Contract):
    source: Literal["github", "github_public", "demo", "local"] = "github"
    full_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    installation_id: int | None = Field(default=None, gt=0)
    branch: str = "main"
    packages: list[Package] = Field(min_length=1)
    allowed_paths: list[str] = Field(min_length=1)
    workflows: list[str] = Field(default_factory=list)
    enabled: bool = False
    cloud_allowed: bool = False
    publication_enabled: bool = False
    ci_spending_confirmed: bool = False
    proactive: bool = True
    local_root: str | None = None
    service_command: list[str] = Field(default_factory=list)
    service_port: int | None = Field(default=None, ge=1024, le=65535)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    policy_version: int = 2
    connection_id: str | None = None
    snapshot_sha: str | None = None
    evidence_cutoff: str | None = None
    model_provider: Literal['ollama', 'gemini', 'groq'] | None = None
    model_name: str | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.source == "local" and not self.local_root:
            raise ValueError("Local repositories require an explicitly registered Git root")
        if self.source == "github" and self.installation_id is None:
            raise ValueError("Installed GitHub repositories require an installation ID")
        if not self.branch or self.branch.startswith("-"):
            raise ValueError("Invalid branch")
        for path in self.allowed_paths:
            safe_path(path)
        return self


class Edit(Contract):
    path: str
    before: str | None = None
    after: str


class Diagnosis(Contract):
    classification: Literal["application", "environment", "flaky", "unsupported"]
    summary: str
    queries: list[str] = Field(default_factory=list, max_length=4)
    evidence: list[str] = Field(default_factory=list)


class Reproduction(Contract):
    edits: list[Edit] = Field(default_factory=list, max_length=3)
    command: list[str] = Field(min_length=1)
    package: str = "."
    failure_marker: str = Field(min_length=3)
    explanation: str


class Repair(Contract):
    edits: list[Edit] = Field(min_length=1, max_length=5)
    explanation: str


class SourceEdit(Edit):
    before: str = Field(min_length=1)


class SourceRepair(Repair):
    edits: list[SourceEdit] = Field(min_length=1, max_length=5)


class Review(Contract):
    accepted: bool
    explanation: str


class Execution(Contract):
    command: list[str]
    code: int
    output: str


class ApprovalDecision(Contract):
    candidate_hash: str
    base_sha: str
    approved: bool


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()
