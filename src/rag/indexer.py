"""
Document indexer: Loads files from knowledge_base, chunks them, and stores in ChromaDB.
"""
import os
import glob
from typing import List
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from src.rag.vector_store import VectorStoreManager

KNOWLEDGE_BASE_DIR = "./knowledge_base"

def load_documents_from_directory(base_dir: str = KNOWLEDGE_BASE_DIR) -> List[Document]:
    """Scan knowledge_base directories and create LangChain Document objects."""
    docs = []
    
    # Supported file extensions
    file_patterns = ["**/*.md", "**/*.txt"]
    all_files = []
    for pattern in file_patterns:
        all_files.extend(glob.glob(os.path.join(base_dir, pattern), recursive=True))
        
    for file_path in all_files:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            
        rel_path = os.path.relpath(file_path, base_dir)
        category = "documentation"
        if "historical_bugs" in rel_path:
            category = "historical_bug"
        elif "code_corpus" in rel_path:
            category = "code"
            
        doc = Document(
            page_content=content,
            metadata={
                "source": rel_path.replace("\\", "/"),
                "category": category,
                "filename": os.path.basename(file_path)
            }
        )
        docs.append(doc)
        
    return docs

def index_knowledge_base(persist_dir: str = None) -> int:
    """Chunks and indexes all knowledge base documents into ChromaDB."""
    print("[*] Ingesting documents from knowledge_base/ ...")
    raw_docs = load_documents_from_directory()
    print(f"[*] Found {len(raw_docs)} documents.")
    
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=600,
        chunk_overlap=100,
        separators=["\n## ", "\n### ", "\n\n", "\n", " "]
    )
    
    chunked_docs = splitter.split_documents(raw_docs)
    print(f"[*] Created {len(chunked_docs)} chunks.")
    
    vsm = VectorStoreManager(persist_dir=persist_dir)
    vsm.add_documents(chunked_docs)
    total_count = vsm.count()
    print(f"[+] Successfully indexed into ChromaDB. Total indexed items: {total_count}")
    return total_count

if __name__ == "__main__":
    index_knowledge_base()
