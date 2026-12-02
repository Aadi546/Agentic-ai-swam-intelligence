"""
SRE Swarm State Schema.
Defines the shared state dictionary and Pydantic models for LangGraph agents.
"""
from typing import List, Dict, Optional, Literal, TypedDict, Any
from pydantic import BaseModel, Field

class Hypothesis(BaseModel):
    id: str = Field(description="Unique hypothesis identifier, e.g. H1, H2")
    description: str = Field(description="Summary of the potential root cause")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="Confidence score between 0.0 and 1.0")
    reasoning: str = Field(description="Technical rationale based on error signatures and code")
    supporting_evidence: List[str] = Field(default_factory=list, description="Evidence references or doc paths")

class CodePatch(BaseModel):
    target_file: str = Field(description="Relative path of file to patch")
    original_snippet: str = Field(description="Exact code block to replace")
    replacement_snippet: str = Field(description="New code block replacing the original")
    diff_unified: str = Field(default="", description="Unified diff representation")
    explanation: str = Field(description="Explanation of the fix")

class TestExecutionResult(BaseModel):
    passed: bool = Field(description="True if all tests passed without error")
    exit_code: int = Field(default=0, description="Process return code from test runner")
    stdout: str = Field(default="", description="Captured test standard output")
    stderr: str = Field(default="", description="Captured test error output")
    test_count: int = Field(default=0, description="Total tests executed")
    failed_tests: List[str] = Field(default_factory=list, description="Names of failed test cases")

class SRESwarmState(TypedDict, total=False):
    # Incident Identification
    incident_id: str
    status: Literal["DETECTED", "INVESTIGATING", "REMEDIATING", "VERIFYING", "AWAITING_APPROVAL", "RESOLVED", "FAILED"]
    error_type: str
    error_message: str
    stack_trace: str
    affected_file: Optional[str]
    affected_line: Optional[int]
    
    # Reasoning & RAG Loop
    hypotheses: List[Dict[str, Any]]
    retrieval_queries: List[str]
    retrieved_documents: List[Dict[str, Any]]
    root_cause: Optional[str]
    root_cause_confidence: float
    
    # Patch & Sandbox Loop
    proposed_patch: Optional[Dict[str, Any]]
    test_results: Optional[Dict[str, Any]]
    retry_count: int
    max_retries: int
    
    # Human-in-the-Loop & Audit
    human_approval: Optional[Literal["APPROVED", "REJECTED"]]
    audit_log: List[str]
