"""
LANShare — server/app.py
FastAPI backend: token-auth, file upload/download/browse, path-traversal hardened,
structured event logging, WebSocket live log stream for the web GUI + TUI dashboard.
"""
from __future__ import annotations

import mimetypes
import os
import shutil
import time
import unicodedata
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, UploadFile, File, HTTPException, Depends, WebSocket, WebSocketDisconnect, Form
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.status import HTTP_303_SEE_OTHER

import sys
sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.events import bus, LogEvent
from core.netinfo import get_primary_ip, get_hostname, get_os_label

# ---------------------------------------------------------------------------
# Runtime config (populated by launcher via env vars, sane defaults for dev)
# ---------------------------------------------------------------------------
SHARE_ROOT = Path(os.environ.get("LANSHARE_ROOT", str(Path.home() / "LANShare_Files"))).resolve()
SHARE_ROOT.mkdir(parents=True, exist_ok=True)
ACCESS_TOKEN = os.environ.get("LANSHARE_TOKEN", "")
MAX_UPLOAD_BYTES = int(os.environ.get("LANSHARE_MAX_UPLOAD", str(20 * 1024 * 1024 * 1024)))  # 20GB default
ALLOW_DELETE = os.environ.get("LANSHARE_ALLOW_DELETE", "1") == "1"
READ_ONLY = os.environ.get("LANSHARE_READ_ONLY", "0") == "1"

app = FastAPI(title="LANShare", docs_url=None, redoc_url=None)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/assets", StaticFiles(directory=str(STATIC_DIR)), name="assets")


# ---------------------------------------------------------------------------
# Security helpers
# ---------------------------------------------------------------------------
def safe_join(base: Path, rel: str) -> Path:
    """Resolve rel path under base, blocking path traversal / symlink escape."""
    rel = rel.lstrip("/\\")
    candidate = (base / rel).resolve()
    if base not in candidate.parents and candidate != base:
        raise HTTPException(status_code=400, detail="Invalid path")
    return candidate


def sanitize_filename(name: str) -> str:
    name = unicodedata.normalize("NFKC", name)
    name = os.path.basename(name)
    name = name.replace("\x00", "")
    if name in ("", ".", ".."):
        name = "file"
    return name


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_auth(request: Request) -> bool:
    if not ACCESS_TOKEN:
        return True
    supplied = request.cookies.get("lanshare_token") or request.headers.get("x-lanshare-token") or request.query_params.get("token")
    return supplied == ACCESS_TOKEN


# ---------------------------------------------------------------------------
# Logging middleware — every request becomes a LogEvent on the shared bus
# ---------------------------------------------------------------------------
class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        ip = client_ip(request)
        try:
            response = await call_next(request)
        except Exception as e:
            bus.emit(LogEvent(ip=ip, method=request.method, path=request.url.path,
                               status=500, kind="system", detail=str(e)))
            raise
        duration = (time.time() - start) * 1000
        kind = "http"
        if request.url.path == "/api/upload" and request.method == "POST":
            kind = "upload"
        elif request.url.path.startswith("/api/download") or request.url.path.startswith("/dl/"):
            kind = "download"
        if response.status_code == 401:
            kind = "auth_fail"
        bus.emit(LogEvent(
            ip=ip, method=request.method, path=request.url.path,
            status=response.status_code, kind=kind,
            duration_ms=round(duration, 2),
            user_agent=request.headers.get("user-agent", "")[:200],
        ))
        return response


app.add_middleware(LoggingMiddleware)


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    open_paths = ("/login", "/assets", "/api/meta", "/favicon.ico")
    if any(request.url.path.startswith(p) for p in open_paths):
        return await call_next(request)
    if not check_auth(request):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return RedirectResponse(url=f"/login?next={request.url.path}")
    return await call_next(request)


# ---------------------------------------------------------------------------
# Auth / login
# ---------------------------------------------------------------------------
@app.get("/login")
async def login_page():
    return FileResponse(str(STATIC_DIR / "login.html"))


@app.post("/login")
async def login_submit(token: str = Form(...), next: str = Form("/")):
    if token != ACCESS_TOKEN:
        bus.emit(LogEvent(kind="auth_fail", detail="bad token on /login"))
        return RedirectResponse(url="/login?error=1", status_code=HTTP_303_SEE_OTHER)
    resp = RedirectResponse(url=next or "/", status_code=HTTP_303_SEE_OTHER)
    resp.set_cookie("lanshare_token", token, httponly=True, samesite="lax", max_age=60 * 60 * 12)
    return resp


@app.get("/logout")
async def logout():
    resp = RedirectResponse(url="/login")
    resp.delete_cookie("lanshare_token")
    return resp


# ---------------------------------------------------------------------------
# Meta / status
# ---------------------------------------------------------------------------
@app.get("/api/meta")
async def meta():
    return {
        "hostname": get_hostname(),
        "ip": get_primary_ip(),
        "os": get_os_label(),
        "root": str(SHARE_ROOT),
        "auth_required": bool(ACCESS_TOKEN),
        "read_only": READ_ONLY,
        "allow_delete": ALLOW_DELETE,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "server": "LANShare",
        "operator": "Piyusha Akash (0x3xp)",
    }


@app.get("/api/stats")
async def stats():
    return bus.stats


# ---------------------------------------------------------------------------
# Directory listing
# ---------------------------------------------------------------------------
@app.get("/api/list")
async def list_dir(path: str = ""):
    target = safe_join(SHARE_ROOT, path)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Directory not found")
    entries = []
    for item in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        try:
            st = item.stat()
        except OSError:
            continue
        entries.append({
            "name": item.name,
            "is_dir": item.is_dir(),
            "size": st.st_size if item.is_file() else 0,
            "modified": st.st_mtime,
            "rel_path": str(item.relative_to(SHARE_ROOT)).replace("\\", "/"),
            "mime": mimetypes.guess_type(item.name)[0] if item.is_file() else None,
        })
    rel = str(target.relative_to(SHARE_ROOT)).replace("\\", "/")
    return {"path": "" if rel == "." else rel, "entries": entries}


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------
@app.post("/api/upload")
async def upload(request: Request, file: UploadFile = File(...), path: str = Form("")):
    if READ_ONLY:
        raise HTTPException(status_code=403, detail="Server is read-only")
    dest_dir = safe_join(SHARE_ROOT, path)
    dest_dir.mkdir(parents=True, exist_ok=True)
    fname = sanitize_filename(file.filename or "upload.bin")
    dest = dest_dir / fname
    # avoid overwrite: auto-increment
    counter = 1
    stem, suffix = dest.stem, dest.suffix
    while dest.exists():
        dest = dest_dir / f"{stem}_{counter}{suffix}"
        counter += 1

    total = 0
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    out.close()
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="File too large")
                out.write(chunk)
        tmp.rename(dest)
    except HTTPException:
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Upload failed: {e}")

    bus.emit(LogEvent(kind="upload", path=str(dest.relative_to(SHARE_ROOT)),
                       bytes=total, detail=f"uploaded {fname}", status=200))
    return {"ok": True, "name": dest.name, "size": total, "rel_path": str(dest.relative_to(SHARE_ROOT))}


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
@app.get("/api/download")
async def download(path: str):
    target = safe_join(SHARE_ROOT, path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    size = target.stat().st_size
    bus.emit(LogEvent(kind="download", path=path, bytes=size, detail=f"downloaded {target.name}", status=200))
    return FileResponse(str(target), filename=target.name, media_type="application/octet-stream")


@app.get("/api/download-zip")
async def download_zip(path: str = ""):
    target = safe_join(SHARE_ROOT, path)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Directory not found")
    import tempfile
    tmp_zip = Path(tempfile.gettempdir()) / f"lanshare_{int(time.time())}.zip"
    base_name = str(tmp_zip.with_suffix(""))
    shutil.make_archive(base_name, "zip", root_dir=str(target))
    bus.emit(LogEvent(kind="download", path=path, bytes=tmp_zip.stat().st_size,
                       detail=f"downloaded zip of {target.name}", status=200))
    return FileResponse(str(tmp_zip), filename=f"{target.name or 'root'}.zip", media_type="application/zip")


# ---------------------------------------------------------------------------
# Delete (optional, off by default guard via ALLOW_DELETE)
# ---------------------------------------------------------------------------
@app.delete("/api/delete")
async def delete(path: str):
    if READ_ONLY or not ALLOW_DELETE:
        raise HTTPException(status_code=403, detail="Delete disabled")
    target = safe_join(SHARE_ROOT, path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    bus.emit(LogEvent(kind="system", path=path, detail="deleted", status=200))
    return {"ok": True}


@app.post("/api/mkdir")
async def mkdir(path: str = Form(default=""), name: str = Form(...)):
    if READ_ONLY:
        raise HTTPException(status_code=403, detail="Server is read-only")
    dest_dir = safe_join(SHARE_ROOT, path)
    new_dir = dest_dir / sanitize_filename(name)
    new_dir.mkdir(parents=True, exist_ok=True)
    bus.emit(LogEvent(kind="system", path=str(new_dir.relative_to(SHARE_ROOT)), detail="folder created", status=200))
    return {"ok": True}


# ---------------------------------------------------------------------------
# WebSocket live log stream (drives both web GUI console + optional remote TUI)
# ---------------------------------------------------------------------------
@app.websocket("/ws/logs")
async def ws_logs(websocket: WebSocket):
    if ACCESS_TOKEN:
        token = websocket.query_params.get("token") or websocket.cookies.get("lanshare_token")
        if token != ACCESS_TOKEN:
            await websocket.close(code=4401)
            return
    await websocket.accept()
    q = bus.subscribe()
    try:
        for ev in bus.history[-50:]:
            await websocket.send_json(ev.as_dict())
        while True:
            ev = await q.get()
            await websocket.send_json(ev.as_dict())
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(q)


# ---------------------------------------------------------------------------
# Root — serve the web GUI
# ---------------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))
