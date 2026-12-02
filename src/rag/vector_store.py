"""
ChromaDB Vector Store wrapper with persistence and metadata search.
"""
import os
from typing import List, Dict, Any, Optional
from langchain_community.vectorstores import Chroma
from langchain_core.documents import Document
from src.rag.embeddings import get_embedding_model

DEFAULT_PERSIST_DIR = "./data/chromadb"
DEFAULT_COLLECTION = "sre_knowledge_base"

class VectorStoreManager:
    """
    Manages local ChromaDB instance: ingestion, querying, and collection lifecycle.
    """
    def __init__(self, persist_dir: str = None, collection_name: str = None):
        self.persist_dir = persist_dir or os.getenv("CHROMA_PERSIST_DIR", DEFAULT_PERSIST_DIR)
        self.collection_name = collection_name or DEFAULT_COLLECTION
        self.embeddings = get_embedding_model()
        self.vector_store = Chroma(
            collection_name=self.collection_name,
            embedding_function=self.embeddings,
            persist_directory=self.persist_dir
        )

    def add_documents(self, documents: List[Document]) -> List[str]:
        """Add a batch of LangChain Documents to ChromaDB."""
        if not documents:
            return []
        ids = self.vector_store.add_documents(documents)
        return ids

    def similarity_search_with_score(
        self,
        query: str,
        k: int = 3,
        filter_metadata: Optional[Dict[str, Any]] = None
    ) -> List[tuple[Document, float]]:
        """
        Perform vector similarity search returning (Document, distance) pairs.
        Lower distance indicates higher semantic similarity in ChromaDB.
        """
        return self.vector_store.similarity_search_with_score(
            query=query,
            k=k,
            filter=filter_metadata
        )

    def count(self) -> int:
        """Returns the number of documents indexed in the collection."""
        return self.vector_store._collection.count()
