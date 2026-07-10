"""
tunnel.py — optional public exposure via cloudflared (preferred, no account
needed for quick tunnels) or ngrok, if installed on the host. Never enabled
by default: opt-in only via --public flag, since this bridges your LAN
server onto the internet.
"""
from __future__ import annotations
import re
import shutil
import subprocess
import threading
import time
from typing import Optional, Callable


def _which(name: str) -> Optional[str]:
    return shutil.which(name)


class TunnelHandle:
    def __init__(self, process: subprocess.Popen, url: Optional[str], provider: str):
        self.process = process
        self.url = url
        self.provider = provider

    def stop(self):
        try:
            self.process.terminate()
        except Exception:
            pass


def start_cloudflared(port: int, on_url: Callable[[str], None]) -> Optional[TunnelHandle]:
    binpath = _which("cloudflared")
    if not binpath:
        return None
    proc = subprocess.Popen(
        [binpath, "tunnel", "--url", f"http://localhost:{port}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    handle = TunnelHandle(proc, None, "cloudflared")

    def reader():
        pattern = re.compile(r"https://[a-zA-Z0-9\-]+\.trycloudflare\.com")
        for line in proc.stdout:
            m = pattern.search(line)
            if m and not handle.url:
                handle.url = m.group(0)
                on_url(handle.url)

    threading.Thread(target=reader, daemon=True).start()
    return handle


def start_ngrok(port: int, on_url: Callable[[str], None]) -> Optional[TunnelHandle]:
    binpath = _which("ngrok")
    if not binpath:
        return None
    proc = subprocess.Popen(
        [binpath, "http", str(port), "--log=stdout"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    handle = TunnelHandle(proc, None, "ngrok")

    def reader():
        # ngrok also exposes a local API at :4040/api/tunnels; poll it instead of parsing logs
        import urllib.request
        import json
        for _ in range(60):
            time.sleep(1)
            try:
                with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=1) as r:
                    data = json.loads(r.read().decode())
                    for t in data.get("tunnels", []):
                        if t.get("public_url", "").startswith("https"):
                            handle.url = t["public_url"]
                            on_url(handle.url)
                            return
            except Exception:
                continue

    threading.Thread(target=reader, daemon=True).start()
    return handle


def start_tunnel(port: int, provider: str, on_url: Callable[[str], None]) -> Optional[TunnelHandle]:
    """provider: 'cloudflared' | 'ngrok' | 'auto'"""
    if provider in ("cloudflared", "auto"):
        h = start_cloudflared(port, on_url)
        if h:
            return h
    if provider in ("ngrok", "auto"):
        h = start_ngrok(port, on_url)
        if h:
            return h
    return None
