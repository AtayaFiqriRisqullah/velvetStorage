# -*- coding: utf-8 -*-
"""Morgana Companion integration: Direct atomic JSON bridge + Live Loopback HTTP API (Qt-free).

Provides two seamless ways to connect Velvet Storage <-> Morgana Companion on Windows:
  1. Direct Morgana Data Folder Bridge:
     Reads/writes Morgana Companion's exact JSON stores (`tasks.json`, `notes.json`,
     `social_stats.json`, `settings.json`) atomically so you can:
       * Send any Velvet Storage file/note as a Morgana Study Task (with deadline & Social Stat)
       * Send distilled summaries directly to Morgana Notes
       * Award `+Knowledge` / `+Proficiency` Social Stats XP in Morgana after study sessions
       * Promote quick Morgana Notes into permanent Markdown notes inside your Velvet Vault
       * One-click import Gemini/OpenAI AI configuration from Morgana Companion
  2. Live Loopback HTTP Bridge (`127.0.0.1:<port>`, default `47821`):
     Token-authenticated local JSON API (`/api/ping`, `/api/health`, `/api/search`,
     `/api/recent`, `/api/courses`, `/api/capture`, `/api/open`) so Morgana Companion can
     query your Second Brain or capture notes into your vault in real time.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import subprocess
import sys
import threading
import urllib.parse
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from indexer import create_markdown_note
from settings_store import write_json_atomic
from vault_db import VaultDB

log = logging.getLogger("velvet.morgana")

# Exact Persona 5 Royal Social Stats constants matching Morgana-Companion/storage_manager.py
MORGANA_SOCIAL_STATS: tuple[str, ...] = ("knowledge", "charm", "kindness", "proficiency", "guts")
MORGANA_TIME_BLOCKS: tuple[str, ...] = ("Daytime", "After School", "Evening")
MORGANA_RANK_THRESHOLDS: tuple[int, ...] = (0, 30, 85, 175, 310)
MORGANA_MASTERY_STEP = 180


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _default_time_block(hour: int | None = None) -> str:
    h = datetime.now().hour if hour is None else int(hour)
    if h < 12:
        return MORGANA_TIME_BLOCKS[0]
    if h < 18:
        return MORGANA_TIME_BLOCKS[1]
    return MORGANA_TIME_BLOCKS[2]


def morgana_stat_level(points: int) -> int:
    pts = max(0, int(points))
    if pts >= MORGANA_RANK_THRESHOLDS[-1]:
        return len(MORGANA_RANK_THRESHOLDS) + (pts - MORGANA_RANK_THRESHOLDS[-1]) // MORGANA_MASTERY_STEP
    lv = 1
    for idx in range(1, len(MORGANA_RANK_THRESHOLDS)):
        if pts >= MORGANA_RANK_THRESHOLDS[idx]:
            lv = idx + 1
        else:
            break
    return lv


# ---------------------------------------------------------------------------
# Auto-detection & Process Status (Windows-first)
# ---------------------------------------------------------------------------
def is_valid_morgana_dir(path: str | Path) -> bool:
    p = Path(path)
    if not p.is_dir():
        return False
    markers = ("Morgana Companion.exe", "tasks.json", "notes.json", "social_stats.json", "morgana_list.md")
    return any((p / m).exists() for m in markers)


def auto_detect_morgana_dir(app_dir: Path | None = None) -> Path | None:
    """Search common Windows/dev locations for a Morgana Companion installation folder."""
    candidates: list[Path] = []
    if app_dir:
        candidates.extend([
            app_dir.parent / "Morgana-Companion",
            app_dir.parent / "Morgana Companion",
        ])
    home = Path.home()
    candidates.extend([
        home / "Desktop" / "Morgana Companion",
        home / "Desktop" / "Morgana-Companion",
        home / "Documents" / "Morgana Companion",
        home / "Documents" / "Morgana-Companion",
        home / "Downloads" / "Morgana Companion",
    ])
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Morgana Companion")
    for cand in candidates:
        if is_valid_morgana_dir(cand):
            return cand.resolve()
    return None


def is_morgana_running() -> bool:
    """Check if `Morgana Companion.exe` is currently running on Windows (non-throwing)."""
    if not sys.platform.startswith("win"):
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Morgana Companion.exe", "/NH"],
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).decode("utf-8", errors="ignore")
        return "morgana companion.exe" in out.lower()
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Direct Atomic JSON Store Access (100% Morgana v1.7+ Schema Compatible)
# ---------------------------------------------------------------------------
def _load_json_list_store(path: Path) -> tuple[list[dict], dict[str, str]]:
    if not path.is_file():
        return [], {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            items = [i for i in (data.get("items") or []) if isinstance(i, dict) and i.get("id")]
            raw_tomb = data.get("tombstones")
            tombstones = (
                {str(k): str(v) for k, v in raw_tomb.items() if str(k) and str(v)}
                if isinstance(raw_tomb, dict)
                else {}
            )
            return items, tombstones
        if isinstance(data, list):
            return [i for i in data if isinstance(i, dict) and i.get("id")], {}
    except (OSError, ValueError, TypeError) as exc:
        log.warning("Could not read Morgana store %s: %s", path.name, exc)
    return [], {}


def _save_json_list_store(path: Path, items: list[dict], tombstones: dict[str, str]) -> tuple[bool, str]:
    payload: dict = {"version": 1, "items": items}
    if tombstones:
        payload["tombstones"] = tombstones
    return write_json_atomic(path, payload)


@dataclass
class MorganaSnapshot:
    connected: bool = False
    morgana_dir: str = ""
    morgana_running: bool = False
    pending_tasks: list[dict] = field(default_factory=list)
    active_notes: list[dict] = field(default_factory=list)
    stat_totals: dict[str, int] = field(default_factory=dict)
    stat_levels: dict[str, int] = field(default_factory=dict)
    has_ai_config: bool = False
    error: str = ""


def read_morgana_snapshot(morgana_dir: str | Path) -> MorganaSnapshot:
    """Read live Tasks, Notes, and Social Stats from Morgana Companion's data folder."""
    snap = MorganaSnapshot(morgana_running=is_morgana_running())
    if not morgana_dir or not is_valid_morgana_dir(morgana_dir):
        snap.error = "Morgana Companion folder not configured or not found."
        return snap

    root = Path(morgana_dir)
    snap.connected = True
    snap.morgana_dir = str(root)

    tasks, _ = _load_json_list_store(root / "tasks.json")
    snap.pending_tasks = [t for t in tasks if not t.get("done")]

    notes, _ = _load_json_list_store(root / "notes.json")
    snap.active_notes = [n for n in notes if not n.get("archived")]

    stats_entries, _ = _load_json_list_store(root / "social_stats.json")
    totals = {k: 0 for k in MORGANA_SOCIAL_STATS}
    for e in stats_entries:
        st = str(e.get("stat") or "").strip().lower()
        if st in totals:
            try:
                totals[st] += max(0, int(e.get("points") or 0))
            except (TypeError, ValueError):
                pass
    snap.stat_totals = totals
    snap.stat_levels = {k: morgana_stat_level(v) for k, v in totals.items()}

    settings_path = root / "settings.json"
    if settings_path.is_file():
        try:
            sdata = json.loads(settings_path.read_text(encoding="utf-8"))
            snap.has_ai_config = bool(
                isinstance(sdata, dict)
                and (str(sdata.get("ai_api_key") or "").strip() or sdata.get("ai_provider") == "openai")
            )
        except (OSError, ValueError):
            pass
    return snap


def read_morgana_ai_config(morgana_dir: str | Path) -> dict | None:
    """Read AI provider/model/endpoint/key from Morgana's `settings.json` (never logged)."""
    p = Path(morgana_dir) / "settings.json"
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return {
            "ai_provider": str(raw.get("ai_provider") or "gemini"),
            "ai_model": str(raw.get("ai_model") or "gemini-2.5-flash"),
            "ai_endpoint": str(raw.get("ai_endpoint") or "http://localhost:11434/v1/chat/completions"),
            "ai_api_key": str(raw.get("ai_api_key") or ""),
        }
    except (OSError, ValueError):
        return None


def push_task_to_morgana(
    morgana_dir: str | Path,
    title: str,
    *,
    priority: str = "normal",
    deadline: datetime | None = None,
    stat: str = "knowledge",
) -> tuple[dict | None, str]:
    """Append a task to Morgana Companion's `tasks.json` using its exact schema."""
    clean_title = (title or "").strip()
    if not clean_title:
        return None, "Task title cannot be empty."
    root = Path(morgana_dir)
    if not is_valid_morgana_dir(root):
        return None, "Morgana Companion folder is not connected."

    store_path = root / "tasks.json"
    items, tombstones = _load_json_list_store(store_path)
    ts = _now_iso()
    st = (stat or "knowledge").strip().lower()
    if st not in MORGANA_SOCIAL_STATS:
        st = "knowledge"
    task = {
        "id": uuid.uuid4().hex[:12],
        "title": clean_title[:240],
        "done": False,
        "priority": "high" if priority == "high" else "normal",
        "stat": st,
        "deadline": deadline.isoformat(timespec="minutes") if deadline else None,
        "notified": False,
        "rewarded": False,
        "created": ts,
        "done_at": None,
        "updated_at": ts,
    }
    items.append(task)
    ok, err = _save_json_list_store(store_path, items, tombstones)
    return (task, "") if ok else (None, err)


def push_note_to_morgana(
    morgana_dir: str | Path,
    title: str,
    content: str,
    *,
    category: str = "Study",
    tags: list[str] | None = None,
) -> tuple[dict | None, str]:
    """Append a quick note/summary to Morgana Companion's `notes.json` using its exact schema."""
    clean_title = (title or "").strip()
    clean_content = (content or "").strip()
    if not clean_title and not clean_content:
        return None, "Note title and content cannot both be empty."
    root = Path(morgana_dir)
    if not is_valid_morgana_dir(root):
        return None, "Morgana Companion folder is not connected."

    store_path = root / "notes.json"
    items, tombstones = _load_json_list_store(store_path)
    ts = _now_iso()
    clean_tags = [
        str(t).strip().lstrip("#").lower()
        for t in (tags or ["velvet"])
        if str(t).strip()
    ][:12]
    note = {
        "id": uuid.uuid4().hex[:12],
        "title": clean_title or "Velvet Summary",
        "content": clean_content[:12000],
        "category": (category or "Study").strip() or "Study",
        "tags": clean_tags,
        "pinned": False,
        "archived": False,
        "deadline": None,
        "done": False,
        "notified": False,
        "rewarded": False,
        "created": ts,
        "updated": ts,
    }
    items.append(note)
    ok, err = _save_json_list_store(store_path, items, tombstones)
    return (note, "") if ok else (None, err)


def award_morgana_stat(
    morgana_dir: str | Path,
    *,
    stat: str = "knowledge",
    activity: str = "Velvet Storage study session",
    points: int = 2,
    ref_id: str = "",
) -> tuple[dict | None, str]:
    """Log Social Stat points directly in Morgana Companion's `social_stats.json`."""
    st = (stat or "knowledge").strip().lower()
    if st not in MORGANA_SOCIAL_STATS:
        return None, f"Invalid stat '{stat}'."
    root = Path(morgana_dir)
    if not is_valid_morgana_dir(root):
        return None, "Morgana Companion folder is not connected."

    store_path = root / "social_stats.json"
    items, tombstones = _load_json_list_store(store_path)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "stat": st,
        "activity": (activity or "Velvet Storage study").strip()[:200],
        "points": max(1, min(50, int(points))),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "block": _default_time_block(),
        "source": "velvet_storage",
        "ref_id": str(ref_id or "")[:120],
        "created": _now_iso(),
    }
    items.append(entry)
    ok, err = _save_json_list_store(store_path, items, tombstones)
    return (entry, "") if ok else (None, err)


def promote_morgana_note_to_vault(
    note: dict,
    vault_root: Path,
    folder_rel: str = "Velvet Notes",
) -> tuple[Path | None, str]:
    """Convert a Morgana quick note dict into a permanent Markdown file inside Velvet Storage."""
    title = str(note.get("title") or "Morgana Note").strip()
    body = str(note.get("content") or "").strip()
    cat = str(note.get("category") or "Personal").strip()
    tags = [str(t) for t in (note.get("tags") or []) if str(t).strip()]
    tag_line = " ".join(f"#{t.lstrip('#')}" for t in tags)

    md_lines = [
        f"# {title}",
        "",
        f"> Imported from Morgana Companion | Category: **{cat}** | Created: {note.get('created') or _now_iso()}",
    ]
    if tag_line:
        md_lines.append(f"> Tags: {tag_line}")
    md_lines.extend(["", body or "(Empty note)", ""])
    return create_markdown_note(vault_root, folder_rel, title, "\n".join(md_lines), tags=tags)


# ---------------------------------------------------------------------------
# Live Loopback HTTP Bridge (`127.0.0.1:<port>`) for Morgana Companion
# ---------------------------------------------------------------------------
class VelvetBridgeServer:
    """Lightweight loopback-only HTTP JSON API allowing Morgana to query & capture into Velvet Storage."""

    def __init__(
        self,
        *,
        db: VaultDB,
        vault_path_getter: Callable[[], str],
        inbox_folder_getter: Callable[[], str],
        token: str,
        port: int = 47821,
        bridge_info_path: Path | None = None,
        on_capture: Callable[[str], None] | None = None,
        on_open_request: Callable[[str], None] | None = None,
    ) -> None:
        self.db = db
        self.vault_path_getter = vault_path_getter
        self.inbox_folder_getter = inbox_folder_getter
        self.token = token
        self.port = int(port)
        self.bridge_info_path = bridge_info_path
        self.on_capture = on_capture
        self.on_open_request = on_open_request
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.running = False
        self.last_error = ""

    def start(self) -> bool:
        if self.running:
            return True
        bridge = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:  # silence noisy stderr logs
                log.debug("bridge %s", fmt % args)

            def _send_json(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                provided = (self.headers.get("X-Velvet-Token") or "").strip()
                if not provided or not hmac.compare_digest(provided, bridge.token):
                    self._send_json(401, {"ok": False, "error": "Unauthorized. Provide valid X-Velvet-Token."})
                    return False
                return True

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                route = parsed.path.rstrip("/") or "/"
                qs = urllib.parse.parse_qs(parsed.query)

                if route == "/api/ping":
                    self._send_json(200, {"ok": True, "app": "Velvet Storage", "version": "1.0.0"})
                    return

                if not self._check_auth():
                    return

                if route == "/api/health":
                    self._send_json(200, {
                        "ok": True,
                        "vault_path": bridge.vault_path_getter(),
                        "stats": bridge.db.stats_summary(),
                    })
                elif route == "/api/search":
                    q = (qs.get("q") or [""])[0]
                    try:
                        lim = max(1, min(30, int((qs.get("limit") or ["10"])[0])))
                    except ValueError:
                        lim = 10
                    hits = bridge.db.query_files(search=q, limit=lim)
                    slim = [
                        {
                            "rel_path": h["rel_path"],
                            "name": h["name"],
                            "course": h["course"],
                            "semester": h["semester"],
                            "tags": h["tags"],
                            "pinned": h["pinned"],
                            "snippet": h["snippet"],
                        }
                        for h in hits
                    ]
                    self._send_json(200, {"ok": True, "query": q, "results": slim})
                elif route == "/api/recent":
                    try:
                        lim = max(1, min(30, int((qs.get("limit") or ["10"])[0])))
                    except ValueError:
                        lim = 10
                    hits = bridge.db.query_files(view="recent", limit=lim)
                    slim = [
                        {
                            "rel_path": h["rel_path"],
                            "name": h["name"],
                            "course": h["course"],
                            "semester": h["semester"],
                        }
                        for h in hits
                    ]
                    self._send_json(200, {"ok": True, "results": slim})
                elif route == "/api/courses":
                    self._send_json(200, {"ok": True, "semesters": bridge.db.get_academic_tree()})
                else:
                    self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

            def do_POST(self) -> None:
                if not self._check_auth():
                    return
                parsed = urllib.parse.urlparse(self.path)
                route = parsed.path.rstrip("/")
                try:
                    length = min(256_000, max(0, int(self.headers.get("Content-Length") or "0")))
                    body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                    if not isinstance(body, dict):
                        body = {}
                except (ValueError, OSError):
                    self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
                    return

                if route == "/api/capture":
                    vault = bridge.vault_path_getter()
                    if not vault or not Path(vault).is_dir():
                        self._send_json(400, {"ok": False, "error": "No active Velvet Storage vault configured."})
                        return
                    title = str(body.get("title") or "Morgana Quick Capture").strip()
                    content = str(body.get("content") or "").strip()
                    folder = str(body.get("folder") or bridge.inbox_folder_getter() or "Velvet Notes").strip()
                    tags = body.get("tags") if isinstance(body.get("tags"), list) else ["morgana"]
                    created, err = create_markdown_note(Path(vault), folder, title, content, tags=tags)
                    if err or created is None:
                        self._send_json(400, {"ok": False, "error": err or "Failed to create note."})
                        return
                    rel = created.relative_to(Path(vault).resolve()).as_posix()
                    if bridge.on_capture:
                        bridge.on_capture(rel)
                    self._send_json(200, {"ok": True, "rel_path": rel})
                elif route == "/api/open":
                    rel = str(body.get("rel_path") or "").strip()
                    if not rel:
                        self._send_json(400, {"ok": False, "error": "Missing rel_path."})
                        return
                    if bridge.on_open_request:
                        bridge.on_open_request(rel)
                    self._send_json(200, {"ok": True, "rel_path": rel})
                else:
                    self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

        try:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
            self._httpd.daemon_threads = True
            self.port = int(self._httpd.server_address[1])
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True, name="velvet-bridge")
            self._thread.start()
            self.running = True
            self.last_error = ""
            self._write_bridge_info()
            return True
        except OSError as exc:
            self.last_error = str(exc)
            self.running = False
            log.warning("Could not start Velvet Bridge on 127.0.0.1:%s: %s", self.port, exc)
            return False

    def _write_bridge_info(self) -> None:
        if not self.bridge_info_path:
            return
        write_json_atomic(self.bridge_info_path, {
            "app": "Velvet Storage",
            "url": f"http://127.0.0.1:{self.port}",
            "port": self.port,
            "token": self.token,
            "vault_path": self.vault_path_getter(),
            "pid": os.getpid(),
            "updated": _now_iso(),
        })

    def stop(self) -> None:
        self.running = False
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        self._thread = None
