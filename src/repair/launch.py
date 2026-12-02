"""One foreground supervisor for API, worker, collector and dashboard."""
import argparse
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from contextlib import ExitStack
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .local_setup import configure, configure_path


def launch(smoke=False):
    root = Path(__file__).resolve().parents[2]
    configure(root)
    configure_path()
    load_dotenv(root / ".env", override=True)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    processes = []
    logs = root / "data/repair/logs"
    logs.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        try:
            runtime_log = stack.enter_context(open(logs / "runtime.log", "ab"))
            podman = shutil.which("podman")
            if not podman:
                raise RuntimeError("Podman is not installed")
            info = subprocess.run([podman, "info", "--format=json"], stdout=runtime_log, stderr=runtime_log,
                                  timeout=20, check=False, creationflags=flags)
            if info.returncode != 0:
                print("Starting Podman machine...", flush=True)
                subprocess.run([podman, "machine", "start"], stdout=runtime_log, stderr=runtime_log,
                               timeout=120, check=True, creationflags=flags)
            if os.getenv("REPAIR_MODEL_PROVIDER", "ollama") == "ollama":
                ollama = shutil.which("ollama")
                if not ollama:
                    raise RuntimeError("Ollama is not installed")
                subprocess.run([ollama, "list"], stdout=runtime_log, stderr=runtime_log,
                               timeout=30, check=True, creationflags=flags)
            with httpx.Client(timeout=2, trust_env=False) as client:
                for port in (8000, 8501):
                    try:
                        client.get(f"http://127.0.0.1:{port}/")
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        pass
                    else:
                        raise RuntimeError(f"Port {port} is already in use; stop the existing app first")
            commands = {
                "api": [sys.executable, "-m", "src.repair", "api"],
                "worker": [sys.executable, "-m", "src.repair", "worker"],
                "collector": [sys.executable, "-m", "src.repair", "collector"],
                "dashboard": [sys.executable, "-m", "streamlit", "run", "dashboard/app.py", "--server.address=127.0.0.1", "--server.headless=true", "--browser.gatherUsageStats=false"],
            }
            for name, command in commands.items():
                handle = stack.enter_context(open(logs / f"{name}.log", "ab"))
                processes.append(subprocess.Popen(command, cwd=root, stdout=handle, stderr=handle, creationflags=flags))
            deadline = time.monotonic() + 45
            ready = False
            with httpx.Client(timeout=2, trust_env=False) as client:
                while time.monotonic() < deadline:
                    if any(p.poll() is not None for p in processes):
                        raise RuntimeError(f"A service stopped; inspect {logs}")
                    try:
                        api = client.get("http://127.0.0.1:8000/health")
                        ui = client.get("http://127.0.0.1:8501/_stcore/health")
                        ready = api.status_code == ui.status_code == 200
                        if ready:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(1)
            if not ready:
                raise RuntimeError(f"Services did not become ready; inspect {logs}")
            print("App ready: http://127.0.0.1:8501", flush=True)
            print("API: http://127.0.0.1:8000/docs | Ctrl+C stops all services.", flush=True)
            if smoke:
                print("API and dashboard health checks passed; worker and collector are running.", flush=True)
                return
            webbrowser.open("http://127.0.0.1:8501")
            while all(p.poll() is None for p in processes):
                time.sleep(1)
            raise RuntimeError(f"A service stopped; inspect {logs}")
        except KeyboardInterrupt:
            print("Stopping app...", flush=True)
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    launch(parser.parse_args().smoke)
