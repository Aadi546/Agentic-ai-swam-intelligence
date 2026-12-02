"""Idempotent local configuration; never prints generated credentials."""
import os
import secrets
from pathlib import Path

from dotenv import dotenv_values, set_key


def configure(root):
    root = Path(root)
    env = root / ".env"
    env.touch(exist_ok=True)
    values = dotenv_values(env)
    defaults = {"REPAIR_API_TOKEN": secrets.token_urlsafe(32), "REPAIR_DATA_DIR": "data/repair",
                "REPAIR_MODEL_PROVIDER": "ollama", "OLLAMA_URL": "http://127.0.0.1:11434",
                "OLLAMA_MODEL": "qwen3.5:4b", "REPAIR_DAILY_MODEL_CALLS": "100",
                "REPAIR_SEMANTIC_SEARCH": "true", "REPAIR_EMBEDDING_MODEL": "nomic-embed-text", "REPAIR_FREE_TIER_CONFIRMED": "false",
                'REPAIR_V3_OLLAMA_MODEL': 'qwen2.5-coder:7b', 'REPAIR_WATCH_LIMIT': '3',
                'REPAIR_EMBEDDING_DEVICE': 'auto'}
    for key, value in defaults.items():
        if not values.get(key):
            set_key(str(env), key, value)
    return {"configured": True, "credentials_printed": False}


def configure_path():
    if os.name == "nt":
        folder = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "RedHat/Podman"
        if (folder / "podman.exe").exists():
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
        cli = Path(__file__).resolve().parents[2] / 'data/tools/github-cli'
        if (cli / 'gh.exe').exists():
            os.environ['PATH'] = str(cli) + os.pathsep + os.environ.get('PATH', '')


if __name__ == "__main__":
    print(configure(Path(__file__).resolve().parents[2]))
