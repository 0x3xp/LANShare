"""
netinfo.py — network + host introspection utilities for LANShare
Cross-platform (Windows / Linux / macOS) via socket + netifaces fallback.
"""
from __future__ import annotations
import socket
import platform
import secrets
import string

try:
    import netifaces
    HAVE_NETIFACES = True
except Exception:
    HAVE_NETIFACES = False


def get_primary_ip() -> str:
    """Best-effort detection of the LAN IP this machine is reachable on."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


def get_all_ipv4() -> list[dict]:
    """Return all IPv4 addresses across interfaces, tagged with iface name."""
    results = []
    if HAVE_NETIFACES:
        for iface in netifaces.interfaces():
            try:
                addrs = netifaces.ifaddresses(iface).get(netifaces.AF_INET, [])
            except Exception:
                continue
            for a in addrs:
                ip = a.get("addr")
                if ip and ip != "127.0.0.1":
                    results.append({"iface": iface, "ip": ip})
    if not results:
        results.append({"iface": "default", "ip": get_primary_ip()})
    return results


def get_hostname() -> str:
    return socket.gethostname()


def get_os_label() -> str:
    system = platform.system()
    release = platform.release()
    return f"{system} {release}"


def generate_token(length: int = 24) -> str:
    """URL-safe random token used for access auth."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def find_free_port(preferred: int = 8000) -> int:
    port = preferred
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                port += 1
    return preferred
