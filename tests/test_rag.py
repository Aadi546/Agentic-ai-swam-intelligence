"""
Unit tests for Phase 2: RAG Pipeline.
Verifies embedding generation, ChromaDB vector indexing, and semantic similarity search.
"""
import pytest
from src.rag.vector_store import VectorStoreManager
from src.rag.indexer import index_knowledge_base

def test_vector_store_indexing_and_search():
    # 1. Ingest sample knowledge base
    count = index_knowledge_base()
    assert count > 0, "Vector store should contain indexed chunks"

    # 2. Query for payment type error
    vsm = VectorStoreManager()
    results = vsm.similarity_search_with_score("TypeError unsupported operand NoneType and float payment", k=2)
    
    assert len(results) > 0, "Search should return relevant documents"
    top_doc, distance = results[0]
    
    # 3. Verify semantic relevance and metadata attribution
    assert "payment" in top_doc.page_content.lower()
    assert "source" in top_doc.metadata
    print(f"\n[+] Top Match: {top_doc.metadata['source']} (Distance: {distance:.4f})")
    print(f"[+] Snippet: {top_doc.page_content[:150]}...")

def test_metadata_filtering():
    vsm = VectorStoreManager()
    results = vsm.similarity_search_with_score(
        query="database timeout",
        k=2,
        filter_metadata={"category": "historical_bug"}
    )
    assert len(results) > 0
    for doc, _ in results:
        assert doc.metadata.get("category") == "historical_bug"
