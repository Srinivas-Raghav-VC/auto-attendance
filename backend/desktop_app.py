from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent


def _is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((host, port)) != 0


def _pick_port(host: str, preferred: int) -> int:
    if _is_port_free(host, preferred):
        return preferred
    for offset in range(1, 40):
        candidate = preferred + offset
        if _is_port_free(host, candidate):
            return candidate
    raise RuntimeError("Could not find a free local port for desktop backend.")


def _wait_for_backend(base_url: str, timeout_sec: int = 35) -> bool:
    deadline = time.monotonic() + max(5, timeout_sec)
    with httpx.Client(timeout=2.5) as client:
        while time.monotonic() < deadline:
            try:
                response = client.get(f"{base_url}/health")
                if response.status_code == 200:
                    return True
            except Exception:
                pass
            time.sleep(0.35)
    return False


def _stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=6)
        return
    except Exception:
        pass
    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
            proc.wait(timeout=4)
        else:
            proc.kill()
            proc.wait(timeout=4)
    except Exception:
        pass


def main() -> None:
    host = os.getenv("LMS_DESKTOP_HOST", "127.0.0.1").strip() or "127.0.0.1"
    preferred_port_raw = os.getenv("LMS_DESKTOP_PORT", "8000").strip() or "8000"
    try:
        preferred_port = int(preferred_port_raw)
    except ValueError:
        preferred_port = 8000

    port = _pick_port(host, preferred_port)
    base_url = f"http://{host}:{port}"

    backend_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "backend.app:app",
        "--host",
        host,
        "--port",
        str(port),
    ]

    proc = subprocess.Popen(backend_cmd, cwd=str(ROOT_DIR))
    try:
        if not _wait_for_backend(base_url):
            raise RuntimeError("Backend did not start in time for desktop app.")

        url = f"{base_url}/"
        try:
            import webview
        except Exception:
            print("pywebview is unavailable. Falling back to system browser.")
            webbrowser.open(url)
            proc.wait()
            return

        webview.create_window(
            "LMS Automation",
            url=url,
            width=1220,
            height=860,
            min_size=(980, 700),
        )
        webview.start()
    finally:
        _stop_process(proc)


if __name__ == "__main__":
    main()
