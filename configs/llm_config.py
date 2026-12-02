"""
LLM Provider Factory.
Provides unified access to Google Gemini and Groq APIs with runtime validation.
"""
import os
from typing import Any
from dotenv import load_dotenv

load_dotenv()

def get_llm(temperature: float = 0.2) -> Any:
    """
    Factory function returning the configured LLM instance.
    Supports 'gemini' and 'groq' via standard LangChain chat models.
    """
    provider = os.getenv("LLM_PROVIDER", "gemini").lower()
    
    if provider == "gemini":
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key or api_key == "your_gemini_api_key_here":
            raise ValueError(
                "GEMINI_API_KEY is not set or contains default placeholder. "
                "Please configure your valid GEMINI_API_KEY in .env"
            )
        from langchain_google_genai import ChatGoogleGenerativeAI
        model_name = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
        return ChatGoogleGenerativeAI(
            model=model_name,
            temperature=temperature,
            google_api_key=api_key,
            max_retries=3,
            timeout=60.0,
        )
        
    elif provider == "groq":
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key or api_key == "your_groq_api_key_here":
            raise ValueError(
                "GROQ_API_KEY is not set or contains default placeholder. "
                "Please configure your valid GROQ_API_KEY in .env"
            )
        from langchain_groq import ChatGroq
        model_name = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
        return ChatGroq(
            model_name=model_name,
            temperature=temperature,
            groq_api_key=api_key,
        )
    else:
        raise ValueError(
            f"Unsupported LLM provider '{provider}'. Choose either 'gemini' or 'groq' in .env"
        )
