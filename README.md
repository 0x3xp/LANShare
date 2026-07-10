# LANShare

![LANShare Banner](assets/LANShare-banner.png)

**One-command LAN file server with a professional operator console.**
Upload / download files across your network — no `python -m http.server` toy, a real tool: token auth, live traffic console (TUI + web GUI), path-traversal hardened, cross-platform, optional public tunnel.

Built by **Piyusha Akash** ([0x3xp](https://github.com/0x3xp)) — ethical hacker, reverse engineer, offensive tool engineer. Assembled with Claude.

---

## Quick start

```bash
pip install -r requirements.txt --break-system-packages   # Linux may need this flag
python3 lanshare.py
```

That's it. It prints your LAN URL and access token, opens a live terminal dashboard, and serves `~/LANShare_Files` to anyone on your network who has the token — over WiFi, hotspot, or Ethernet.

```
 __       _   __ _____ _
| |   ___| \ / / _ \ _  ) __ _ _ _ ___
| |__/ _ \ V / (_) / /(_-</ _` | '_/ -_)
|____\___/\_/ \___/___/__/\__,_|_| \___|

  host        : kali
  share root  : /home/kali/LANShare_Files
  LAN URL     : http://192.168.1.42:8000/
  access token: aB3xK9pLmQ2rT7vY
  quick login : http://192.168.1.42:8000/login?token=aB3xK9pLmQ2rT7vY
```

Open that URL from any device on the same network — laptop, phone, another box — and you get a full web GUI with drag-and-drop upload, a file browser, and a live traffic console.

---

## What you get

- **One command, zero config.** No Apache, no nginx, no docker-compose.
- **Web GUI** — drag/drop upload, per-file download, folder-as-zip download, mkdir, delete, live traffic console with method/status/IP, all in a dark operator-console theme.
- **Terminal dashboard (TUI)** — the same live feed in your terminal via Textual: request table, stats cards, IP/token banner. Runs by default; `--no-tui` for plain log mode (good for tmux panes / logging to file).
- **Token authentication** by default — a random token is generated per run; nobody joins without it. Disable explicitly with `--no-auth` if you're on a fully trusted network.
- **Path-traversal hardened** — every path is resolved and checked against the share root before touching disk.
- **Optional public tunnel** — `--public` shells out to `cloudflared` (preferred, no account needed) or `ngrok` if installed, and prints the public HTTPS URL. Off by default; this is the one feature that leaves your LAN, so it's opt-in only.
- **Self-signed HTTPS** — `--https` generates a local cert and serves over TLS (browsers will show a one-time warning, which is expected for a self-signed cert).
- **Cross-platform** — pure Python + FastAPI + Textual, runs the same on Kali/Linux, Windows, and macOS.
- **QR code** in the web GUI header — scan with your phone to jump straight to the share, no typing the IP.

---

## Usage

```bash
python3 lanshare.py [options]

--dir PATH              Directory to share (default: ~/LANShare_Files)
--port N                Port to bind (default: 8000, auto-bumps if taken)
--host ADDR             Bind address (default: 0.0.0.0, all interfaces)
--no-auth               Disable token auth (LAN-only, trusted network)
--token TOKEN           Set a fixed token instead of a random one
--read-only             Disable uploads/deletes entirely (download-only)
--no-delete             Allow uploads, but disable delete
--public                Expose via cloudflared/ngrok tunnel (opt-in, needs one installed)
--tunnel-provider WHICH  auto | cloudflared | ngrok  (default: auto)
--https                 Serve over self-signed TLS
--no-tui                Plain console logs instead of the TUI dashboard
--max-upload-gb N       Max upload size in GB (default: 20)
```

### Examples

Share a specific folder on a fixed port with a memorable token:
```bash
python3 lanshare.py --dir ~/Downloads --port 9000 --token myteam2026
```

Download-only kiosk mode (e.g. sharing a build output, no one can upload/delete):
```bash
python3 lanshare.py --dir ./release --read-only
```

Share publicly for a remote teammate (requires `cloudflared` or `ngrok` installed):
```bash
python3 lanshare.py --public
```

Plain logs (no TUI), good for piping into a log file or running under `screen`/`tmux`:
```bash
python3 lanshare.py --no-tui | tee lanshare.log
```

---

## Security notes

- Auth is **on by default**. The token is random per run unless you pass `--token`.
- `--no-auth` and `--public` are both explicit opt-ins — nothing here silently exposes your files.
- All file paths are resolved against the share root and rejected if they'd escape it (blocks `../../etc/passwd`-style traversal).
- Uploaded filenames are sanitized (no path components, no null bytes); name collisions get an auto-incremented suffix instead of overwriting.
- `--https` uses a self-signed certificate generated locally — fine for LAN use, but browsers will flag it as untrusted on first connect since it isn't CA-signed. That's expected, not a bug.
- `--public` tunnels your server to the internet via a third-party relay (Cloudflare's or ngrok's infrastructure). Anyone with the resulting URL *and* your access token can reach your files — don't run it unauthenticated.

This tool moves files over a network you control. It is not designed or intended for unauthorized access to systems you don't own or have explicit permission to test.

---

## Project layout

```
lanshare.py            # CLI entrypoint — parses args, boots server + TUI
server/
  app.py                # FastAPI backend — routes, auth, upload/download, WS log stream
  dashboard.py           # Textual TUI dashboard
core/
  netinfo.py             # IP/hostname/token/port utilities
  events.py               # shared event bus (feeds both TUI and web GUI)
  tunnel.py                # cloudflared/ngrok integration
static/
  index.html, login.html, style.css, app.js   # the web GUI
```

---

## Contact

**Piyusha Akash** — [github.com/0x3xp](https://github.com/0x3xp) · [0x3xp.github.io](https://0x3xp.github.io)
