#!/usr/bin/env python3
"""
LANShare — one-command LAN file server with a professional operator console.

    python3 lanshare.py                      # serve ~/LANShare_Files on your LAN
    python3 lanshare.py --dir ./drop         # serve a specific folder
    python3 lanshare.py --port 9000          # custom port
    python3 lanshare.py --no-auth            # disable the access token (LAN-only, trusted network)
    python3 lanshare.py --public             # also expose via cloudflared/ngrok tunnel
    python3 lanshare.py --read-only          # download-only, no uploads/deletes
    python3 lanshare.py --no-tui             # plain logs instead of the TUI dashboard
    python3 lanshare.py --https              # serve over self-signed TLS

Built by Piyusha Akash (0x3xp) — assembled with Claude.
"""
from __future__ import annotations

import argparse
import os
import ssl
import sys
import threading
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

from core.netinfo import get_primary_ip, generate_token, find_free_port, get_hostname
from core.tunnel import start_tunnel

BANNER = r"""
 __       _   __ _____ _
| |   ___| \ / / _ \ _  ) __ _ _ _ ___
| |__/ _ \ V / (_) / /(_-</ _` | '_/ -_)
|____\___/\_/ \___/___/__/\__,_|_| \___|

  operator console :: file exchange over LAN
"""


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lanshare",
        description="Fast, secure, cross-platform LAN file server with a live operator console.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--dir", default=str(Path.home() / "LANShare_Files"), help="Directory to share")
    p.add_argument("--port", type=int, default=8000, help="Port to bind (default 8000)")
    p.add_argument("--host", default="0.0.0.0", help="Bind address (default 0.0.0.0 = all interfaces)")
    p.add_argument("--no-auth", action="store_true", help="Disable token authentication (not recommended)")
    p.add_argument("--token", default=None, help="Set a fixed access token instead of a random one")
    p.add_argument("--read-only", action="store_true", help="Disable uploads/deletes; download-only mode")
    p.add_argument("--no-delete", action="store_true", help="Allow uploads but disable delete")
    p.add_argument("--public", action="store_true", help="Expose via cloudflared/ngrok tunnel (opt-in)")
    p.add_argument("--tunnel-provider", choices=["auto", "cloudflared", "ngrok"], default="auto")
    p.add_argument("--https", action="store_true", help="Serve over self-signed HTTPS/TLS")
    p.add_argument("--no-tui", action="store_true", help="Disable the TUI dashboard; plain console logs only")
    p.add_argument("--max-upload-gb", type=float, default=20.0, help="Max upload size in GB (default 20)")
    return p


def ensure_self_signed_cert(cert_dir: Path) -> tuple[str, str]:
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert_path = cert_dir / "lanshare_cert.pem"
    key_path = cert_dir / "lanshare_key.pem"
    if cert_path.exists() and key_path.exists():
        return str(cert_path), str(key_path)
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    import datetime

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lanshare.local")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(issuer).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc))
        .not_valid_after(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ))
    return str(cert_path), str(key_path)


def main():
    args = build_arg_parser().parse_args()

    share_root = Path(args.dir).expanduser().resolve()
    share_root.mkdir(parents=True, exist_ok=True)

    port = find_free_port(args.port)
    token = "" if args.no_auth else (args.token or generate_token())

    os.environ["LANSHARE_ROOT"] = str(share_root)
    os.environ["LANSHARE_TOKEN"] = token
    os.environ["LANSHARE_MAX_UPLOAD"] = str(int(args.max_upload_gb * 1024 * 1024 * 1024))
    os.environ["LANSHARE_ALLOW_DELETE"] = "0" if args.no_delete else "1"
    os.environ["LANSHARE_READ_ONLY"] = "1" if args.read_only else "0"

    ip = get_primary_ip()
    scheme = "https" if args.https else "http"
    url = f"{scheme}://{ip}:{port}/"

    print(BANNER)
    print(f"  host        : {get_hostname()}")
    print(f"  share root  : {share_root}")
    print(f"  LAN URL     : {url}")
    if token:
        print(f"  access token: {token}")
        print(f"  quick login : {scheme}://{ip}:{port}/login?token={token}")
    else:
        print("  auth        : DISABLED (--no-auth) — anyone on your network can access this")
    if args.read_only:
        print("  mode        : READ-ONLY (downloads only)")
    print()

    ssl_kwargs = {}
    if args.https:
        try:
            import cryptography  # noqa
        except ImportError:
            print("  [!] --https requires the 'cryptography' package. Install with:")
            print("      pip install cryptography --break-system-packages")
            sys.exit(1)
        cert_path, key_path = ensure_self_signed_cert(share_root.parent / ".lanshare_certs")
        ssl_kwargs = {"ssl_certfile": cert_path, "ssl_keyfile": key_path}
        print("  [i] Using a self-signed cert — browsers will warn on first visit. That's expected.")

    tunnel_handle = None
    tunnel_url_holder = {"url": None}
    if args.public:
        def on_url(u):
            tunnel_url_holder["url"] = u
            print(f"\n  [🌐] Public tunnel ready: {u}\n")
        tunnel_handle = start_tunnel(port, args.tunnel_provider, on_url)
        if not tunnel_handle:
            print("  [!] --public requested but neither cloudflared nor ngrok was found in PATH.")
            print("      Install one of them to enable public tunneling:")
            print("        cloudflared: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/")
            print("        ngrok:       https://ngrok.com/download")

    import uvicorn
    config = uvicorn.Config(
        "server.app:app", host=args.host, port=port, log_level="warning",
        access_log=False, **ssl_kwargs,
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    time.sleep(0.6)  # let uvicorn bind before we render the dashboard / print ready state

    if args.no_tui:
        print("  status      : RUNNING — press Ctrl+C to stop\n")
        try:
            while server_thread.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n  shutting down...")
            server.should_exit = True
            if tunnel_handle:
                tunnel_handle.stop()
    else:
        from server.dashboard import LANShareDashboard
        app = LANShareDashboard(port=port, token=token, share_root=str(share_root),
                                 tunnel_url=tunnel_url_holder["url"])
        try:
            app.run()
        finally:
            server.should_exit = True
            if tunnel_handle:
                tunnel_handle.stop()


if __name__ == "__main__":
    main()
