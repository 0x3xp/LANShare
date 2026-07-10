"""
dashboard.py — LANShare operator TUI.
A proper terminal dashboard (Textual) showing server IP, QR-able URL, live
request log, stats, and status — instead of a bare uvicorn scroll of text.
Runs in the same process as the FastAPI app via asyncio, subscribed to the
shared event bus.
"""
from __future__ import annotations

import asyncio
import time

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Header, Footer, Static, DataTable, Log
from textual.reactive import reactive
from textual import work

from core.events import bus, LogEvent
from core.netinfo import get_primary_ip, get_hostname, get_os_label


class StatCard(Static):
    def __init__(self, label: str, value: str = "0", **kw):
        super().__init__(**kw)
        self.label = label
        self.value = value

    def render(self) -> str:
        return f"[dim]{self.label}[/dim]\n[bold]{self.value}[/bold]"


class LANShareDashboard(App):
    CSS = """
    Screen { background: #06080a; }
    #meta { height: 5; border: round #1c8a4f; padding: 0 1; }
    #stats { height: 5; }
    StatCard { width: 1fr; border: round #212a30; padding: 0 1; content-align: center middle; }
    #body { height: 1fr; }
    #logpane { border: round #212a30; }
    DataTable { height: 1fr; }
    """
    BINDINGS = [("q", "quit", "Quit"), ("c", "clear_log", "Clear log")]

    def __init__(self, port: int, token: str, share_root: str, tunnel_url: str | None = None):
        super().__init__()
        self.port = port
        self.token = token
        self.share_root = share_root
        self.tunnel_url = tunnel_url
        self.ip = get_primary_ip()
        self._row_keys: list = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(self._meta_text(), id="meta")
        with Horizontal(id="stats"):
            yield StatCard("REQUESTS", id="c_req")
            yield StatCard("UPLOADS", id="c_up")
            yield StatCard("DOWNLOADS", id="c_down")
            yield StatCard("DATA IN", id="c_bin")
            yield StatCard("DATA OUT", id="c_bout")
            yield StatCard("AUTH FAILS", id="c_auth")
        with Vertical(id="body"):
            table = DataTable(id="logtable")
            table.add_columns("Time", "Method", "IP", "Path / Detail", "Status", "ms")
            table.zebra_stripes = True
            yield table
        yield Footer()

    def _meta_text(self) -> str:
        url = f"http://{self.ip}:{self.port}/"
        lines = [
            f"[bold #39ff8f]LANShare[/bold #39ff8f] :: {get_hostname()} ({get_os_label()})",
            f"[dim]LAN URL[/dim]  [bold]{url}[/bold]     [dim]TOKEN[/dim]  [bold]{self.token or '(none)'}[/bold]",
        ]
        if self.tunnel_url:
            lines.append(f"[dim]PUBLIC[/dim] [bold #ffb454]{self.tunnel_url}[/bold #ffb454]")
        lines.append(f"[dim]ROOT[/dim]   {self.share_root}")
        return "\n".join(lines)

    async def on_mount(self):
        self.set_interval(1.0, self.refresh_stats)
        self.consume_events()

    @work(exclusive=True)
    async def consume_events(self):
        q = bus.subscribe()
        table = self.query_one("#logtable", DataTable)
        while True:
            ev: LogEvent = await q.get()
            ts = time.strftime("%H:%M:%S", time.localtime(ev.ts))
            status_style = "green" if ev.status < 400 else ("yellow" if ev.status < 500 else "red")
            row_key = table.add_row(
                ts, ev.method or "-", ev.ip or "-",
                f"[{ev.kind}] {ev.detail or ev.path}",
                f"[{status_style}]{ev.status}[/{status_style}]",
                f"{ev.duration_ms:.0f}",
            )
            self._row_keys.append(row_key)
            if len(self._row_keys) > 500:
                oldest = self._row_keys.pop(0)
                try:
                    table.remove_row(oldest)
                except Exception:
                    pass

    def refresh_stats(self):
        s = bus.stats

        def fmt_bytes(n):
            for unit in ["B", "KB", "MB", "GB"]:
                if n < 1024:
                    return f"{n:.0f}{unit}"
                n /= 1024
            return f"{n:.1f}TB"

        self.query_one("#c_req", StatCard).value = str(s["requests"])
        self.query_one("#c_up", StatCard).value = str(s["uploads"])
        self.query_one("#c_down", StatCard).value = str(s["downloads"])
        self.query_one("#c_bin", StatCard).value = fmt_bytes(s["bytes_up"])
        self.query_one("#c_bout", StatCard).value = fmt_bytes(s["bytes_down"])
        self.query_one("#c_auth", StatCard).value = str(s["auth_fail"])
        for w in self.query("StatCard"):
            w.refresh()

    def action_clear_log(self):
        self.query_one("#logtable", DataTable).clear()
        self._row_keys.clear()
