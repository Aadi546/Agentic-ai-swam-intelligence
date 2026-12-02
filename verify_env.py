"""
Verify LLM connection and configuration for Phase 1.
"""
import sys
from dotenv import load_dotenv

load_dotenv()

def verify_connection():
    print("[*] Testing LLM Provider Configuration...")
    try:
        from configs.llm_config import get_llm
        llm = get_llm(temperature=0.1)
        print(f"[*] Successfully instantiated LLM: {llm.__class__.__name__}")
        
        print("[*] Sending test ping to LLM...")
        response = llm.invoke("Respond with the single word 'READY' if you receive this.")
        content = response.content
        if isinstance(content, list):
            # In latest LangChain Google GenAI, content may be a list of dicts/parts
            text_parts = [item.get("text", str(item)) if isinstance(item, dict) else str(item) for item in content]
            content_str = " ".join(text_parts).strip()
        else:
            content_str = str(content).strip()
            
        print(f"[+] LLM Response: {content_str}")
        print("[+] Phase 1 Verification: SUCCESS! LLM is fully operational.")
        return 0
    except Exception as e:
        print(f"[-] LLM Connection Verification Failed: {e}", file=sys.stderr)
        print("[-] Please ensure your API key is properly set in the .env file.", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(verify_connection())
