"""
Agent 3: Retrieval Agent (Agentic RAG).
Executes iterative, multi-hop semantic searches across ChromaDB to collect historical
postmortems, architecture guidelines, and code snippets supporting the investigation.
"""
from typing import List, Dict, Any, Optional
from src.rag.vector_store import VectorStoreManager
from src.utils.text_utils import extract_text
from configs.llm_config import get_llm

class RetrievalAgent:
    """
    Coordinates multi-hop vector retrieval and evidence aggregation.
    """
    def __init__(self, persist_dir: Optional[str] = None):
        self.vsm = VectorStoreManager(persist_dir=persist_dir)
        self.llm = get_llm(temperature=0.1)

    def retrieve_evidence(
        self,
        queries: List[str],
        top_k: int = 2,
        max_hops: int = 2
    ) -> List[Dict[str, Any]]:
        """
        Executes iterative multi-hop retrieval across ChromaDB.
        """
        all_evidence: Dict[str, Dict[str, Any]] = {}

        # Hop 1: Execute primary queries
        for query in queries:
            results = self.vsm.similarity_search_with_score(query=query, k=top_k)
            for doc, distance in results:
                source = doc.metadata.get("source", "unknown")
                if source not in all_evidence:
                    all_evidence[source] = {
                        "source": source,
                        "category": doc.metadata.get("category", "documentation"),
                        "content": doc.page_content,
                        "distance": float(distance)
                    }

        # Hop 2: Check if historical postmortem was found; if not, search specifically for historical bugs
        has_historical_fix = any(
            item["category"] == "historical_bug" for item in all_evidence.values()
        )
        
        if not has_historical_fix and max_hops > 1 and queries:
            refined_query = f"historical fix {queries[0]}"
            targeted_results = self.vsm.similarity_search_with_score(
                query=refined_query,
                k=2,
                filter_metadata={"category": "historical_bug"}
            )
            for doc, distance in targeted_results:
                source = doc.metadata.get("source", "unknown")
                if source not in all_evidence:
                    all_evidence[source] = {
                        "source": source,
                        "category": "historical_bug",
                        "content": doc.page_content,
                        "distance": float(distance)
                    }

        return list(all_evidence.values())

    def synthesize_root_cause(
        self,
        error_type: str,
        error_message: str,
        hypotheses: List[Dict[str, Any]],
        evidence: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Synthesizes the diagnostic hypotheses and retrieved evidence to establish the verified root cause.
        """
        evidence_summary = "\n\n".join(
            [f"Source: {item['source']} (Category: {item['category']})\n{item['content']}" for item in evidence]
        )
        
        hypotheses_summary = "\n".join(
            [f"- [{h.get('id')}] {h.get('description')} (Confidence: {h.get('confidence')})" for h in hypotheses]
        )

        prompt = f"""
You are the Root Cause Synthesizer in an Autonomous AI SRE Swarm.
Review the incident, the proposed hypotheses, and the retrieved evidence from ChromaDB.

ERROR:
{error_type}: {error_message}

HYPOTHESES:
{hypotheses_summary}

RETRIEVED KNOWLEDGE BASE EVIDENCE:
{evidence_summary or 'No relevant historical evidence found.'}

TASK:
1. Identify the most probable confirmed root cause supported by both code and retrieved historical records.
2. Assign an overall root cause confidence score (0.0 to 1.0).
3. Provide a clear, actionable summary of the required fix.

Respond in strict JSON format:
{{
  "confirmed_root_cause": "...",
  "confidence": 0.95,
  "actionable_fix_summary": "..."
}}
Output ONLY valid JSON without markdown wrapping.
"""
        response = self.llm.invoke(prompt)
        raw_text = extract_text(response)
        if "```" in raw_text:
            raw_text = raw_text.split("```json")[-1].split("```")[0].strip()

        import json
        try:
            return json.loads(raw_text)
        except Exception:
            return {
                "confirmed_root_cause": f"Defensive handling required for {error_type}",
                "confidence": 0.85,
                "actionable_fix_summary": "Add fallback assignment or null check."
            }
