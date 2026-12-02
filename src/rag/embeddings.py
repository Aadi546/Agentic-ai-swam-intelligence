"""
Embedding model factory using local SentenceTransformers.
Model: all-MiniLM-L6-v2 (384 dimensions, zero API cost, fast local inference).
"""
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from langchain_community.embeddings import SentenceTransformerEmbeddings

DEFAULT_MODEL = "all-MiniLM-L6-v2"

def get_embedding_model(model_name: str = None) -> SentenceTransformerEmbeddings:
    """
    Returns an instance of SentenceTransformerEmbeddings.
    Loads locally or downloads weights to local HuggingFace cache on first run.
    """
    if model_name is None:
        model_name = os.getenv("EMBEDDING_MODEL_NAME", DEFAULT_MODEL)
    
    return SentenceTransformerEmbeddings(
        model_name=model_name,
        model_kwargs={"device": "cpu"},
        encode_kwargs={"normalize_embeddings": True}
    )
