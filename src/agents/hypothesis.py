"""
Agent 2: Hypothesis Agent.
Employs LLM chain-of-thought diagnostics to formulate competing root cause hypotheses
and identify required contextual information from the knowledge base.
"""
import os
import json
from typing import Dict, Any, List
from pydantic import BaseModel, Field
from configs.llm_config import get_llm
from src.utils.text_utils import extract_text

class HypothesisItem(BaseModel):
    id: str = Field(description="Unique id, e.g. H1, H2")
    description: str = Field(description="Clear explanation of the suspected root cause")
    confidence: float = Field(description="Confidence between 0.0 and 1.0")
    reasoning: str = Field(description="Technical rationale connecting stack trace and code logic")
    needed_information: List[str] = Field(description="Specific queries or docs needed to verify this hypothesis")

class DiagnosticAssessment(BaseModel):
    hypotheses: List[HypothesisItem]
    top_hypothesis_id: str
    recommended_search_queries: List[str]

class HypothesisAgent:
    """
    Formulates and updates diagnostic hypotheses using LLM reasoning.
    """
    def __init__(self):
        self.llm = get_llm(temperature=0.2)

    def generate_hypotheses(
        self,
        error_type: str,
        error_message: str,
        stack_trace: str,
        code_context: str = "",
        test_failure_trace: str = ""
    ) -> Dict[str, Any]:
        """
        Generates competing hypotheses for the observed error.
        If test_failure_trace is present, incorporates prior failed verification attempt.
        """
        prompt = f"""
You are the Senior Hypothesis & Diagnostics Agent in an Autonomous AI SRE Swarm.
Analyze this software incident and output a rigorous diagnostic assessment in valid JSON.

INCIDENT DETAILS:
Error Type: {error_type}
Error Message: {error_message}

STACK TRACE:
{stack_trace}

SOURCE CODE CONTEXT (if available):
{code_context or 'Not provided yet'}

PRIOR FIX VERIFICATION FEEDBACK (if this is a retry iteration):
{test_failure_trace or 'None. This is the first diagnostic pass.'}

INSTRUCTIONS:
1. Formulate 2 to 3 competing hypotheses explaining WHY this error occurred.
2. For each hypothesis, provide a confidence score (0.0 to 1.0) and technical reasoning.
3. Identify 2-3 specific search queries to look up in the historical bug database and architectural documentation.
4. Output STRICT JSON format matching this schema:
{{
  "hypotheses": [
    {{
      "id": "H1",
      "description": "...",
      "confidence": 0.85,
      "reasoning": "...",
      "needed_information": ["..."]
    }}
  ],
  "top_hypothesis_id": "H1",
  "recommended_search_queries": [
    "query 1",
    "query 2"
  ]
}}
Do NOT wrap the JSON in markdown code blocks or add any conversational filler. Return ONLY valid JSON.
"""
        response = self.llm.invoke(prompt)
        raw_text = extract_text(response)
        
        # Clean potential markdown wrapping if LLM included it
        if "```" in raw_text:
            raw_text = raw_text.split("```json")[-1].split("```")[0].strip()
            
        try:
            data = json.loads(raw_text)
        except Exception:
            # Fallback if LLM output was slightly irregular
            data = {
                "hypotheses": [
                    {
                        "id": "H1",
                        "description": f"Unhandled {error_type}: {error_message}",
                        "confidence": 0.8,
                        "reasoning": "Direct exception raised during execution.",
                        "needed_information": [f"Fixes for {error_type}"]
                    }
                ],
                "top_hypothesis_id": "H1",
                "recommended_search_queries": [f"{error_type} {error_message}"]
            }
            
        return data
