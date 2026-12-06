# -*- coding: utf-8 -*-
"""Thread-safe SQLite + FTS5 Second Brain index and Google Drive sync ledger (Qt-free).

Stores file metadata, extracted full text, Second Brain overlays (PARA bucket, tags,
pins, quick notes), and per-file Google Drive sync state without cluttering the user's
actual Windows folders.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

log = logging.getLogger("velvet.db")

PARA_BUCKETS: tuple[str, ...] = ("", "Project", "Area", "Resource", "Archive")
STUDY_STATUSES: tuple[str, ...] = ("unread", "reading", "mastered")
MAX_SYNC_LOGS = 300
_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F]+")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sanitize_fts_query(raw: str) -> str:
    """Convert arbitrary user input into a safe FTS5 prefix-AND query string."""
    tokens = _FTS_TOKEN_RE.findall((raw or "").strip())
    if not tokens:
        return ""
    return " AND ".join(f'"{tok}"*' for tok in tokens[:12])


def normalize_tags(tags: list[str] | str | None) -> str:
    """Normalize a list or comma/space-separated tag string into canonical comma-separated tags."""
    if tags is None:
        return ""
    if isinstance(tags, str):
        parts = re.split(r"[,;\s]+", tags)
    else:
        parts = [str(t) for t in tags]
    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        tok = re.sub(r"[^0-9A-Za-z_\-]", "", part.strip().lstrip("#")).lower()
        if tok and tok not in seen:
            seen.add(tok)
            cleaned.append(tok)
    return ",".join(cleaned[:16])


class VaultDB:
    """SQLite + FTS5 database for Velvet Storage."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    rel_path       TEXT PRIMARY KEY,
                    name           TEXT NOT NULL,
                    ext            TEXT NOT NULL DEFAULT '',
                    size           INTEGER NOT NULL DEFAULT 0,
                    mtime          REAL NOT NULL DEFAULT 0,
                    folder_rel     TEXT NOT NULL DEFAULT '',
                    semester       TEXT NOT NULL DEFAULT '',
                    semester_num   INTEGER NOT NULL DEFAULT 0,
                    course         TEXT NOT NULL DEFAULT '',
                    is_admin       INTEGER NOT NULL DEFAULT 0,
                    doc_kind       TEXT NOT NULL DEFAULT 'file',
                    extracted_text TEXT NOT NULL DEFAULT '',
                    summary        TEXT NOT NULL DEFAULT '',
                    indexed_at     TEXT NOT NULL DEFAULT '',
                    smart_category TEXT NOT NULL DEFAULT '',
                    is_messy       INTEGER NOT NULL DEFAULT 0
                );
            """)
            # Safe schema upgrade for existing SQLite vaults
            existing_cols = {r["name"] for r in cur.execute("PRAGMA table_info(files)").fetchall()}
            if "smart_category" not in existing_cols:
                cur.execute("ALTER TABLE files ADD COLUMN smart_category TEXT NOT NULL DEFAULT ''")
            if "is_messy" not in existing_cols:
                cur.execute("ALTER TABLE files ADD COLUMN is_messy INTEGER NOT NULL DEFAULT 0")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_files_folder ON files(folder_rel);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_files_sem ON files(semester_num, course);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_files_smart ON files(smart_category, is_messy);")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS meta_overlay (
                    rel_path     TEXT PRIMARY KEY,
                    pinned       INTEGER NOT NULL DEFAULT 0,
                    para_bucket  TEXT NOT NULL DEFAULT '',
                    tags         TEXT NOT NULL DEFAULT '',
                    custom_note  TEXT NOT NULL DEFAULT '',
                    last_opened  TEXT NOT NULL DEFAULT '',
                    study_status TEXT NOT NULL DEFAULT 'unread',
                    last_page    INTEGER NOT NULL DEFAULT 0
                );
            """)
            meta_cols = {r["name"] for r in cur.execute("PRAGMA table_info(meta_overlay)").fetchall()}
            if "study_status" not in meta_cols:
                cur.execute("ALTER TABLE meta_overlay ADD COLUMN study_status TEXT NOT NULL DEFAULT 'unread'")
            if "last_page" not in meta_cols:
                cur.execute("ALTER TABLE meta_overlay ADD COLUMN last_page INTEGER NOT NULL DEFAULT 0")

            cur.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                    rel_path UNINDEXED,
                    name,
                    folder_rel,
                    semester,
                    course,
                    tags,
                    extracted_text,
                    summary,
                    tokenize='unicode61'
                );
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS drive_sync_state (
                    rel_path       TEXT PRIMARY KEY,
                    drive_file_id  TEXT NOT NULL DEFAULT '',
                    local_md5      TEXT NOT NULL DEFAULT '',
                    drive_md5      TEXT NOT NULL DEFAULT '',
                    local_mtime    REAL NOT NULL DEFAULT 0,
                    drive_mtime    TEXT NOT NULL DEFAULT '',
                    last_synced_at TEXT NOT NULL DEFAULT '',
                    status         TEXT NOT NULL DEFAULT 'pending',
                    error_msg      TEXT NOT NULL DEFAULT ''
                );
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS sync_log (
                    id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts        TEXT NOT NULL,
                    level     TEXT NOT NULL DEFAULT 'info',
                    action    TEXT NOT NULL DEFAULT '',
                    rel_path  TEXT NOT NULL DEFAULT '',
                    message   TEXT NOT NULL DEFAULT ''
                );
            """)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    # ------------------------------------------------------------------
    # Incremental indexing & FTS sync
    # ------------------------------------------------------------------
    def get_mtime_size_map(self) -> dict[str, tuple[float, int]]:
        """Return `{rel_path: (mtime, size)}` for fast incremental scans."""
        with self._lock:
            rows = self._conn.execute("SELECT rel_path, mtime, size FROM files").fetchall()
            return {r["rel_path"]: (float(r["mtime"]), int(r["size"])) for r in rows}

    def upsert_file(
        self,
        *,
        rel_path: str,
        name: str,
        ext: str,
        size: int,
        mtime: float,
        folder_rel: str,
        semester: str,
        semester_num: int,
        course: str,
        is_admin: bool,
        doc_kind: str,
        extracted_text: str,
        summary: str | None = None,
        smart_category: str = "",
        is_messy: bool = False,
    ) -> None:
        with self._lock:
            existing_summary = ""
            if summary is None:
                row = self._conn.execute(
                    "SELECT summary FROM files WHERE rel_path = ?", (rel_path,)
                ).fetchone()
                if row:
                    existing_summary = row["summary"] or ""
            else:
                existing_summary = summary

            ts = now_iso()
            self._conn.execute(
                """
                INSERT INTO files (
                    rel_path, name, ext, size, mtime, folder_rel,
                    semester, semester_num, course, is_admin, doc_kind,
                    extracted_text, summary, indexed_at, smart_category, is_messy
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    name=excluded.name,
                    ext=excluded.ext,
                    size=excluded.size,
                    mtime=excluded.mtime,
                    folder_rel=excluded.folder_rel,
                    semester=excluded.semester,
                    semester_num=excluded.semester_num,
                    course=excluded.course,
                    is_admin=excluded.is_admin,
                    doc_kind=excluded.doc_kind,
                    extracted_text=excluded.extracted_text,
                    summary=excluded.summary,
                    indexed_at=excluded.indexed_at,
                    smart_category=excluded.smart_category,
                    is_messy=excluded.is_messy
                """,
                (
                    rel_path, name, ext, int(size), float(mtime), folder_rel,
                    semester, int(semester_num), course, 1 if is_admin else 0,
                    doc_kind, extracted_text, existing_summary, ts,
                    smart_category or "", 1 if is_messy else 0,
                ),
            )
            self._refresh_fts_row(rel_path)
            self._conn.commit()

    def _refresh_fts_row(self, rel_path: str) -> None:
        row = self._conn.execute(
            """
            SELECT f.rel_path, f.name, f.folder_rel, f.semester, f.course,
                   f.extracted_text, f.summary,
                   COALESCE(m.tags, '') AS tags,
                   COALESCE(m.custom_note, '') AS custom_note
            FROM files f
            LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
            WHERE f.rel_path = ?
            """,
            (rel_path,),
        ).fetchone()
        self._conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (rel_path,))
        if row:
            combined_notes = "\n".join(p for p in (row["summary"], row["custom_note"]) if p)
            self._conn.execute(
                """
                INSERT INTO files_fts (
                    rel_path, name, folder_rel, semester, course,
                    tags, extracted_text, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["rel_path"],
                    row["name"],
                    row["folder_rel"],
                    row["semester"],
                    row["course"],
                    row["tags"],
                    row["extracted_text"],
                    combined_notes,
                ),
            )

    def remove_missing_files(self, existing_rel_paths: set[str]) -> int:
        """Delete stale index rows for files that no longer exist on disk."""
        with self._lock:
            rows = self._conn.execute("SELECT rel_path FROM files").fetchall()
            stale = [r["rel_path"] for r in rows if r["rel_path"] not in existing_rel_paths]
            if not stale:
                return 0
            for rp in stale:
                self._conn.execute("DELETE FROM files WHERE rel_path = ?", (rp,))
                self._conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (rp,))
            self._conn.commit()
            return len(stale)

    def clear_files(self) -> None:
        """Reset indexed file rows (used when switching to a different vault root)."""
        with self._lock:
            self._conn.execute("DELETE FROM files")
            self._conn.execute("DELETE FROM files_fts")
            self._conn.commit()

    def save_summary(self, rel_path: str, summary: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE files SET summary = ? WHERE rel_path = ?",
                ((summary or "").strip(), rel_path),
            )
            self._refresh_fts_row(rel_path)
            self._conn.commit()

    # ------------------------------------------------------------------
    # Second Brain overlay (pins, PARA, tags, study notes, progress & PDF page)
    # ------------------------------------------------------------------
    def set_overlay(
        self,
        rel_path: str,
        *,
        pinned: bool | None = None,
        para_bucket: str | None = None,
        tags: list[str] | str | None = None,
        custom_note: str | None = None,
        study_status: str | None = None,
        last_page: int | None = None,
    ) -> dict:
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT pinned, para_bucket, tags, custom_note, last_opened,
                       study_status, last_page
                FROM meta_overlay WHERE rel_path = ?
                """,
                (rel_path,),
            ).fetchone()
            cur_pinned = int(cur["pinned"]) if cur else 0
            cur_para = cur["para_bucket"] if cur else ""
            cur_tags = cur["tags"] if cur else ""
            cur_note = cur["custom_note"] if cur else ""
            cur_opened = cur["last_opened"] if cur else ""
            cur_status = cur["study_status"] if cur else "unread"
            cur_page = int(cur["last_page"] or 0) if cur else 0

            new_pinned = (1 if pinned else 0) if pinned is not None else cur_pinned
            new_para = (
                para_bucket if (para_bucket is not None and para_bucket in PARA_BUCKETS)
                else cur_para
            )
            new_tags = normalize_tags(tags) if tags is not None else cur_tags
            new_note = custom_note.strip() if custom_note is not None else cur_note
            new_status = (
                study_status if (study_status is not None and study_status in STUDY_STATUSES)
                else cur_status
            )
            new_page = max(0, int(last_page)) if last_page is not None else cur_page

            self._conn.execute(
                """
                INSERT INTO meta_overlay (
                    rel_path, pinned, para_bucket, tags, custom_note,
                    last_opened, study_status, last_page
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    pinned=excluded.pinned,
                    para_bucket=excluded.para_bucket,
                    tags=excluded.tags,
                    custom_note=excluded.custom_note,
                    study_status=excluded.study_status,
                    last_page=excluded.last_page
                """,
                (rel_path, new_pinned, new_para, new_tags, new_note, cur_opened, new_status, new_page),
            )
            self._refresh_fts_row(rel_path)
            self._conn.commit()
            return {
                "rel_path": rel_path,
                "pinned": bool(new_pinned),
                "para_bucket": new_para,
                "tags": [t for t in new_tags.split(",") if t],
                "custom_note": new_note,
                "last_opened": cur_opened,
                "study_status": new_status,
                "last_page": new_page,
            }

    def touch_opened(self, rel_path: str) -> None:
        with self._lock:
            ts = now_iso()
            self._conn.execute(
                """
                INSERT INTO meta_overlay (rel_path, last_opened)
                VALUES (?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET last_opened=excluded.last_opened
                """,
                (rel_path, ts),
            )
            self._conn.commit()

    def rename_rel_path(self, old_rel: str, new_rel: str) -> None:
        """Carry overlay & drive state over when a file is renamed or moved inside the vault."""
        with self._lock:
            self._conn.execute(
                "UPDATE OR REPLACE meta_overlay SET rel_path = ? WHERE rel_path = ?",
                (new_rel, old_rel),
            )
            self._conn.execute(
                "UPDATE OR REPLACE drive_sync_state SET rel_path = ? WHERE rel_path = ?",
                (new_rel, old_rel),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Queries & Full-Text Search
    # ------------------------------------------------------------------
    def _row_to_item(self, r: sqlite3.Row) -> dict:
        keys = r.keys()
        tags_raw = r["tags"] or ""
        return {
            "rel_path": r["rel_path"],
            "name": r["name"],
            "ext": r["ext"],
            "size": int(r["size"] or 0),
            "mtime": float(r["mtime"] or 0.0),
            "folder_rel": r["folder_rel"] or "",
            "semester": r["semester"] or "",
            "semester_num": int(r["semester_num"] or 0),
            "course": r["course"] or "",
            "is_admin": bool(r["is_admin"]),
            "doc_kind": r["doc_kind"] or "file",
            "smart_category": (r["smart_category"] or "") if "smart_category" in keys else "",
            "is_messy": bool(r["is_messy"]) if "is_messy" in keys else False,
            "extracted_text": r["extracted_text"] or "",
            "summary": r["summary"] or "",
            "pinned": bool(r["pinned"]),
            "para_bucket": r["para_bucket"] or "",
            "tags": [t for t in tags_raw.split(",") if t],
            "custom_note": r["custom_note"] or "",
            "last_opened": r["last_opened"] or "",
            "study_status": (r["study_status"] or "unread") if "study_status" in keys else "unread",
            "last_page": int(r["last_page"] or 0) if "last_page" in keys else 0,
            "sync_status": r["sync_status"] or "unsynced",
            "drive_file_id": r["drive_file_id"] or "",
            "snippet": r["snippet"] if "snippet" in keys else "",
        }

    def get_file(self, rel_path: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT f.*,
                       COALESCE(m.pinned, 0) AS pinned,
                       COALESCE(m.para_bucket, '') AS para_bucket,
                       COALESCE(m.tags, '') AS tags,
                       COALESCE(m.custom_note, '') AS custom_note,
                       COALESCE(m.last_opened, '') AS last_opened,
                       COALESCE(m.study_status, 'unread') AS study_status,
                       COALESCE(m.last_page, 0) AS last_page,
                       COALESCE(d.status, 'unsynced') AS sync_status,
                       COALESCE(d.drive_file_id, '') AS drive_file_id
                FROM files f
                LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                WHERE f.rel_path = ?
                """,
                (rel_path,),
            ).fetchone()
            return self._row_to_item(row) if row else None

    def query_files(
        self,
        *,
        search: str = "",
        view: str = "all",
        folder_prefix: str = "",
        folder_exact: bool = False,
        semester: str = "",
        course: str = "",
        para: str = "",
        tag: str = "",
        doc_kind: str = "",
        smart_category: str = "",
        sort_by: str = "newest",
        limit: int = 300,
    ) -> list[dict]:
        """Filter, sort, and rank vault items via SQLite + FTS5."""
        limit = max(1, min(2000, int(limit)))
        fts_q = sanitize_fts_query(search)

        where: list[str] = []
        params: list = []

        if view == "pinned":
            where.append("COALESCE(m.pinned, 0) = 1")
        elif view == "important":
            where.append("(COALESCE(m.pinned, 0) = 1 OR f.is_admin = 1)")
        elif view == "notes":
            where.append("f.doc_kind = 'note'")
        elif view == "admin":
            where.append("f.is_admin = 1")
        elif view == "pdfs":
            where.append("f.ext = '.pdf'")
        elif view == "loose":
            where.append("f.is_messy = 1")
        elif view == "recent":
            pass  # ordered by mtime DESC below

        if folder_exact:
            where.append("f.folder_rel = ?")
            params.append(folder_prefix.strip("/"))
        elif folder_prefix:
            pref = folder_prefix.strip("/")
            where.append("(f.folder_rel = ? OR f.folder_rel LIKE ?)")
            params.extend([pref, pref + "/%"])
        if semester:
            where.append("f.semester = ?")
            params.append(semester)
        if course:
            where.append("f.course = ?")
            params.append(course)
        if para:
            where.append("COALESCE(m.para_bucket, '') = ?")
            params.append(para)
        if tag:
            clean_tag = tag.strip().lstrip("#").lower()
            where.append("(',' || COALESCE(m.tags, '') || ',') LIKE ?")
            params.append(f"%,{clean_tag},%")
        if doc_kind:
            if doc_kind == "loose":
                where.append("f.is_messy = 1")
            else:
                where.append("f.doc_kind = ?")
                params.append(doc_kind)
        if smart_category:
            where.append("f.smart_category = ?")
            params.append(smart_category)

        sort_clauses = {
            "newest": "ORDER BY COALESCE(m.pinned, 0) DESC, f.mtime DESC, f.name COLLATE NOCASE ASC",
            "oldest": "ORDER BY COALESCE(m.pinned, 0) DESC, f.mtime ASC, f.name COLLATE NOCASE ASC",
            "name_asc": "ORDER BY COALESCE(m.pinned, 0) DESC, f.name COLLATE NOCASE ASC",
            "name_desc": "ORDER BY COALESCE(m.pinned, 0) DESC, f.name COLLATE NOCASE DESC",
            "size_desc": "ORDER BY COALESCE(m.pinned, 0) DESC, f.size DESC, f.name COLLATE NOCASE ASC",
            "type": "ORDER BY COALESCE(m.pinned, 0) DESC, f.doc_kind ASC, f.ext ASC, f.name COLLATE NOCASE ASC",
        }

        with self._lock:
            if fts_q:
                where_sql = (" AND " + " AND ".join(where)) if where else ""
                sql = f"""
                    SELECT f.*,
                           COALESCE(m.pinned, 0) AS pinned,
                           COALESCE(m.para_bucket, '') AS para_bucket,
                           COALESCE(m.tags, '') AS tags,
                           COALESCE(m.custom_note, '') AS custom_note,
                           COALESCE(m.last_opened, '') AS last_opened,
                           COALESCE(m.study_status, 'unread') AS study_status,
                           COALESCE(m.last_page, 0) AS last_page,
                           COALESCE(d.status, 'unsynced') AS sync_status,
                           COALESCE(d.drive_file_id, '') AS drive_file_id,
                           snippet(files_fts, 6, '[', ']', '...', 18) AS snippet
                    FROM files_fts
                    JOIN files f ON f.rel_path = files_fts.rel_path
                    LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                    LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                    WHERE files_fts MATCH ? {where_sql}
                    ORDER BY COALESCE(m.pinned, 0) DESC, bm25(files_fts, 0.0, 8.0, 2.0, 3.0, 4.0, 6.0, 1.0, 4.0), f.mtime DESC
                    LIMIT ?
                """
                try:
                    rows = self._conn.execute(sql, [fts_q, *params, limit]).fetchall()
                    return [self._row_to_item(r) for r in rows]
                except sqlite3.OperationalError as exc:
                    log.debug("FTS fallback due to query error: %s", exc)
                    like_pat = f"%{search.strip()}%"
                    where.append("(f.name LIKE ? OR f.rel_path LIKE ? OR f.extracted_text LIKE ?)")
                    params.extend([like_pat, like_pat, like_pat])

            where_sql = ("WHERE " + " AND ".join(where)) if where else ""
            order_sql = (
                "ORDER BY f.mtime DESC"
                if view == "recent"
                else sort_clauses.get(sort_by, sort_clauses["newest"])
            )
            sql = f"""
                SELECT f.*,
                       COALESCE(m.pinned, 0) AS pinned,
                       COALESCE(m.para_bucket, '') AS para_bucket,
                       COALESCE(m.tags, '') AS tags,
                       COALESCE(m.custom_note, '') AS custom_note,
                       COALESCE(m.last_opened, '') AS last_opened,
                       COALESCE(m.study_status, 'unread') AS study_status,
                       COALESCE(m.last_page, 0) AS last_page,
                       COALESCE(d.status, 'unsynced') AS sync_status,
                       COALESCE(d.drive_file_id, '') AS drive_file_id,
                       '' AS snippet
                FROM files f
                LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                {where_sql}
                {order_sql}
                LIMIT ?
            """
            rows = self._conn.execute(sql, [*params, limit]).fetchall()
            return [self._row_to_item(r) for r in rows]

    def get_recently_opened(self, limit: int = 6) -> list[dict]:
        """Return files recently opened inside Velvet Storage (Continue Studying cards)."""
        limit = max(1, min(30, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT f.*,
                       COALESCE(m.pinned, 0) AS pinned,
                       COALESCE(m.para_bucket, '') AS para_bucket,
                       COALESCE(m.tags, '') AS tags,
                       COALESCE(m.custom_note, '') AS custom_note,
                       COALESCE(m.last_opened, '') AS last_opened,
                       COALESCE(m.study_status, 'unread') AS study_status,
                       COALESCE(m.last_page, 0) AS last_page,
                       COALESCE(d.status, 'unsynced') AS sync_status,
                       COALESCE(d.drive_file_id, '') AS drive_file_id,
                       '' AS snippet
                FROM files f
                JOIN meta_overlay m ON m.rel_path = f.rel_path
                LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                WHERE m.last_opened != ''
                ORDER BY m.last_opened DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def get_quick_essentials(self, limit: int = 8) -> list[dict]:
        """Return pinned items and Admin/Essential documents (KTP, CV, KRS, Jadwal) for 1-click access."""
        limit = max(1, min(30, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT f.*,
                       COALESCE(m.pinned, 0) AS pinned,
                       COALESCE(m.para_bucket, '') AS para_bucket,
                       COALESCE(m.tags, '') AS tags,
                       COALESCE(m.custom_note, '') AS custom_note,
                       COALESCE(m.last_opened, '') AS last_opened,
                       COALESCE(m.study_status, 'unread') AS study_status,
                       COALESCE(m.last_page, 0) AS last_page,
                       COALESCE(d.status, 'unsynced') AS sync_status,
                       COALESCE(d.drive_file_id, '') AS drive_file_id,
                       '' AS snippet
                FROM files f
                LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                WHERE COALESCE(m.pinned, 0) = 1 OR f.is_admin = 1
                ORDER BY COALESCE(m.pinned, 0) DESC, f.is_admin DESC, f.mtime DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def get_course_readiness(self) -> list[dict]:
        """Return study progress stats per detected course (`total`, `mastered`, `reading`, `percent`)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT f.semester, f.semester_num, f.course,
                       COUNT(*) AS total,
                       SUM(CASE WHEN COALESCE(m.study_status, 'unread') = 'mastered' THEN 1 ELSE 0 END) AS mastered,
                       SUM(CASE WHEN COALESCE(m.study_status, 'unread') = 'reading' THEN 1 ELSE 0 END) AS reading,
                       SUM(CASE WHEN COALESCE(m.custom_note, '') != '' THEN 1 ELSE 0 END) AS annotated
                FROM files f
                LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                WHERE f.course != '' AND f.is_messy = 0
                GROUP BY f.semester, f.semester_num, f.course
                ORDER BY f.semester_num DESC, total DESC, f.course ASC
                """
            ).fetchall()
        out: list[dict] = []
        for r in rows:
            tot = max(1, int(r["total"]))
            mast = int(r["mastered"] or 0)
            read = int(r["reading"] or 0)
            pct = int(round(((mast + 0.45 * read) / tot) * 100.0))
            out.append({
                "semester": r["semester"],
                "semester_num": int(r["semester_num"]),
                "course": r["course"],
                "total": int(r["total"]),
                "mastered": mast,
                "reading": read,
                "annotated": int(r["annotated"] or 0),
                "percent": min(100, pct),
            })
        return out

    def find_related_files(self, rel_path: str, limit: int = 5) -> list[dict]:
        """Discover related files across ALL folders via shared keywords, course, or tags."""
        src = self.get_file(rel_path)
        if not src:
            return []
        found: dict[str, dict] = {}

        # 1) Keyword-driven cross-folder discovery via FTS5 (finds e.g. `Latihan_Routing_OSPF.pdf` from `Catatan OSPF & TCP.md`!)
        stop = {
            "catatan", "tugas", "modul", "materi", "semester", "file", "pdf", "docx", "pptx",
            "xlsx", "notes", "note", "final", "revisi", "baru", "lama", "dan", "yang", "untuk",
            "dari", "pada", "with", "the", "and", "for", "kuliah",
        }
        raw_tokens = _FTS_TOKEN_RE.findall(f"{Path(src['name']).stem} {' '.join(src['tags'])}")
        sig_tokens = [t.lower() for t in raw_tokens if len(t) >= 3 and t.lower() not in stop]
        if sig_tokens:
            or_q = " OR ".join(f'"{t}"*' for t in sig_tokens[:5])
            with self._lock:
                try:
                    rows = self._conn.execute(
                        """
                        SELECT f.*,
                               COALESCE(m.pinned, 0) AS pinned,
                               COALESCE(m.para_bucket, '') AS para_bucket,
                               COALESCE(m.tags, '') AS tags,
                               COALESCE(m.custom_note, '') AS custom_note,
                               COALESCE(m.last_opened, '') AS last_opened,
                               COALESCE(m.study_status, 'unread') AS study_status,
                               COALESCE(m.last_page, 0) AS last_page,
                               COALESCE(d.status, 'unsynced') AS sync_status,
                               COALESCE(d.drive_file_id, '') AS drive_file_id,
                               '' AS snippet
                        FROM files_fts
                        JOIN files f ON f.rel_path = files_fts.rel_path
                        LEFT JOIN meta_overlay m ON m.rel_path = f.rel_path
                        LEFT JOIN drive_sync_state d ON d.rel_path = f.rel_path
                        WHERE files_fts MATCH ? AND f.rel_path != ?
                        ORDER BY bm25(files_fts, 0.0, 8.0, 2.0, 3.0, 4.0, 6.0, 1.0, 4.0)
                        LIMIT ?
                        """,
                        (or_q, rel_path, limit + 2),
                    ).fetchall()
                    for r in rows:
                        it = self._row_to_item(r)
                        found[it["rel_path"]] = it
                except sqlite3.OperationalError:
                    pass

        # 2) Same course siblings if we still have room
        if len(found) < limit and src.get("course"):
            for it in self.query_files(semester=src["semester"], course=src["course"], limit=limit + 2):
                if it["rel_path"] != rel_path and it["rel_path"] not in found:
                    found[it["rel_path"]] = it
                if len(found) >= limit:
                    break

        return list(found.values())[:limit]

    def get_academic_tree(self) -> list[dict]:
        """Return detected Semesters and their Courses with file counts (excluding messy dump folders)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT semester, semester_num, course, COUNT(*) AS cnt
                FROM files
                WHERE semester != '' AND (course = '' OR is_messy = 0)
                GROUP BY semester, semester_num, course
                ORDER BY semester_num DESC, semester ASC, course ASC
                """
            ).fetchall()
        by_sem: dict[tuple[int, str], dict] = {}
        for r in rows:
            key = (int(r["semester_num"]), r["semester"])
            entry = by_sem.setdefault(
                key,
                {
                    "semester": r["semester"],
                    "semester_num": int(r["semester_num"]),
                    "total_files": 0,
                    "courses": [],
                },
            )
            cnt = int(r["cnt"])
            entry["total_files"] += cnt
            if r["course"]:
                entry["courses"].append({"name": r["course"], "count": cnt})
        return [by_sem[k] for k in sorted(by_sem.keys(), key=lambda x: (-x[0], x[1]))]

    def get_smart_categories(self) -> list[tuple[str, int]]:
        """Return auto-classified Smart Categories and their file counts."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT smart_category, COUNT(*) AS cnt
                FROM files
                WHERE smart_category != ''
                GROUP BY smart_category
                ORDER BY cnt DESC, smart_category ASC
                """
            ).fetchall()
        return [(str(r["smart_category"]), int(r["cnt"])) for r in rows]

    def get_direct_subfolders(self, parent_folder: str = "") -> list[tuple[str, str, int]]:
        """Return immediate child folders under `parent_folder` with recursive indexed file counts.

        Returns `[(child_rel_path, child_name, total_files_inside), ...]`.
        """
        prefix = parent_folder.strip("/")
        with self._lock:
            rows = self._conn.execute("SELECT folder_rel, COUNT(*) AS cnt FROM files GROUP BY folder_rel").fetchall()
        counts: dict[str, int] = {}
        for r in rows:
            f = (r["folder_rel"] or "").strip("/")
            cnt = int(r["cnt"])
            if not f:
                continue
            if prefix:
                if not f.startswith(prefix + "/"):
                    continue
                rem = f[len(prefix) + 1:]
                child_name = rem.split("/", 1)[0]
                child_rel = f"{prefix}/{child_name}"
            else:
                child_name = f.split("/", 1)[0]
                child_rel = child_name
            counts[child_rel] = counts.get(child_rel, 0) + cnt
        return sorted(
            [(rel, rel.rsplit("/", 1)[-1], c) for rel, c in counts.items()],
            key=lambda x: x[1].lower(),
        )

    def get_all_tags(self) -> list[tuple[str, int]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT tags FROM meta_overlay WHERE tags != ''"
            ).fetchall()
        counts: dict[str, int] = {}
        for r in rows:
            for t in (r["tags"] or "").split(","):
                tok = t.strip()
                if tok:
                    counts[tok] = counts.get(tok, 0) + 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    def stats_summary(self) -> dict:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            notes = self._conn.execute("SELECT COUNT(*) FROM files WHERE doc_kind='note'").fetchone()[0]
            pdfs = self._conn.execute("SELECT COUNT(*) FROM files WHERE ext='.pdf'").fetchone()[0]
            admin = self._conn.execute("SELECT COUNT(*) FROM files WHERE is_admin=1").fetchone()[0]
            loose = self._conn.execute("SELECT COUNT(*) FROM files WHERE is_messy=1").fetchone()[0]
            pinned = self._conn.execute(
                "SELECT COUNT(*) FROM meta_overlay m JOIN files f ON f.rel_path=m.rel_path WHERE m.pinned=1"
            ).fetchone()[0]
            important = self._conn.execute(
                "SELECT COUNT(*) FROM files f LEFT JOIN meta_overlay m ON m.rel_path=f.rel_path "
                "WHERE COALESCE(m.pinned, 0)=1 OR f.is_admin=1"
            ).fetchone()[0]
            mastered = self._conn.execute(
                "SELECT COUNT(*) FROM meta_overlay m JOIN files f ON f.rel_path=m.rel_path WHERE m.study_status='mastered'"
            ).fetchone()[0]
            reading = self._conn.execute(
                "SELECT COUNT(*) FROM meta_overlay m JOIN files f ON f.rel_path=m.rel_path WHERE m.study_status='reading'"
            ).fetchone()[0]
            synced = self._conn.execute(
                "SELECT COUNT(*) FROM drive_sync_state WHERE status='synced'"
            ).fetchone()[0]
            courses = self._conn.execute(
                "SELECT COUNT(DISTINCT semester || '/' || course) FROM files WHERE course != '' AND is_messy = 0"
            ).fetchone()[0]
        return {
            "total_files": int(total),
            "notes": int(notes),
            "pdfs": int(pdfs),
            "admin_docs": int(admin),
            "loose": int(loose),
            "pinned": int(pinned),
            "important": int(important),
            "mastered": int(mastered),
            "reading": int(reading),
            "synced": int(synced),
            "courses": int(courses),
        }

    # ------------------------------------------------------------------
    # Google Drive sync state ledger & bounded log
    # ------------------------------------------------------------------
    def all_drive_states(self) -> dict[str, dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM drive_sync_state").fetchall()
            return {r["rel_path"]: dict(r) for r in rows}

    def upsert_drive_state(
        self,
        *,
        rel_path: str,
        drive_file_id: str,
        local_md5: str,
        drive_md5: str,
        local_mtime: float,
        drive_mtime: str,
        status: str = "synced",
        error_msg: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO drive_sync_state (
                    rel_path, drive_file_id, local_md5, drive_md5,
                    local_mtime, drive_mtime, last_synced_at, status, error_msg
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    drive_file_id=excluded.drive_file_id,
                    local_md5=excluded.local_md5,
                    drive_md5=excluded.drive_md5,
                    local_mtime=excluded.local_mtime,
                    drive_mtime=excluded.drive_mtime,
                    last_synced_at=excluded.last_synced_at,
                    status=excluded.status,
                    error_msg=excluded.error_msg
                """,
                (
                    rel_path, drive_file_id, local_md5, drive_md5,
                    float(local_mtime), drive_mtime, now_iso(), status, error_msg[:300],
                ),
            )
            self._conn.commit()

    def delete_drive_state(self, rel_path: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM drive_sync_state WHERE rel_path = ?", (rel_path,))
            self._conn.commit()

    def clear_drive_states(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM drive_sync_state")
            self._conn.commit()

    def append_sync_log(self, level: str, action: str, rel_path: str, message: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO sync_log (ts, level, action, rel_path, message) VALUES (?, ?, ?, ?, ?)",
                (now_iso(), level[:16], action[:32], rel_path[:260], message[:400]),
            )
            self._conn.execute(
                """
                DELETE FROM sync_log WHERE id NOT IN (
                    SELECT id FROM sync_log ORDER BY id DESC LIMIT ?
                )
                """,
                (MAX_SYNC_LOGS,),
            )
            self._conn.commit()

    def recent_sync_logs(self, limit: int = 80) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, level, action, rel_path, message FROM sync_log ORDER BY id DESC LIMIT ?",
                (max(1, min(MAX_SYNC_LOGS, int(limit))),),
            ).fetchall()
            return [dict(r) for r in rows]
