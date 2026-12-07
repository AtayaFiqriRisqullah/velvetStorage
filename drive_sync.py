# -*- coding: utf-8 -*-
"""Google Drive OAuth2 account selector, remote folder browser, and auto-sync engine (Qt-free).

Features:
  * User chooses which Google Account to sign in with (`prompt="select_account"`).
  * Interactive Drive Folder Picker (`list_drive_folders`, `create_drive_folder`) so the user
    binds their local vault (e.g. `D:\\Kuliah`) to any chosen Drive folder.
  * Incremental MD5-based sync supporting both `two_way` and `upload_only` modes,
    conflict-safe remote downloads, smart ignore rules (`*.exe`, `~$*`, etc.),
    max file size guardrails, and dry-run previews.
"""
from __future__ import annotations

import hashlib
import io
import logging
import mimetypes
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from indexer import is_ignored_path
from settings_store import DEFAULT_IGNORE_PATTERNS
from vault_db import VaultDB

log = logging.getLogger("velvet.drive")

DRIVE_SCOPES: list[str] = [
    "https://www.googleapis.com/auth/drive",
]
FOLDER_MIME = "application/vnd.google-apps.folder"
PIP_HINT = "pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib"


class DriveAuthError(Exception):
    """Raised when Google Drive credentials/token are missing, invalid, or expired."""


@dataclass
class DriveAccountInfo:
    email: str = ""
    display_name: str = ""
    storage_used: int = 0
    storage_limit: int = 0


@dataclass
class DriveFolderItem:
    id: str
    name: str
    modified_time: str = ""


@dataclass
class SyncActionItem:
    action: str          # "upload_new" | "upload_update" | "download_new" | "download_update" | "conflict" | "skip"
    rel_path: str
    reason: str = ""


@dataclass
class SyncSummary:
    ok: bool = True
    dry_run: bool = False
    uploaded: int = 0
    updated_remote: int = 0
    downloaded: int = 0
    conflicts: int = 0
    skipped: int = 0
    errors: int = 0
    message: str = ""
    planned: list[SyncActionItem] = field(default_factory=list)


def drive_libs_available() -> bool:
    try:
        import googleapiclient.discovery  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        return True
    except ImportError:
        return False


def compute_file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _parse_rfc3339(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.timestamp()
    except ValueError:
        return 0.0


def _escape_drive_query(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("'", "\\'")


# ---------------------------------------------------------------------------
# OAuth2 Authentication & Account Selection
# ---------------------------------------------------------------------------
def resolve_credentials_path(app_dir: Path, custom_path: str = "") -> Path | None:
    """Locate Google OAuth client `credentials.json` without ever exposing its contents."""
    if custom_path:
        p = Path(custom_path)
        if p.is_file():
            return p
    cand = Path(app_dir) / "credentials.json"
    return cand if cand.is_file() else None


def load_saved_credentials(token_path: Path):
    """Load and silently refresh existing OAuth2 token from `token_path`, or return None."""
    if not drive_libs_available():
        return None
    if not token_path.is_file():
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    try:
        creds = Credentials.from_authorized_user_file(str(token_path), DRIVE_SCOPES)
    except Exception as exc:
        log.warning("Failed to parse saved Drive token: %s", exc)
        return None

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token_secure(token_path, creds.to_json())
        except Exception as exc:
            log.warning("Drive token refresh failed: %s", exc)
            return None
    return creds if (creds and creds.valid) else None


def authenticate_interactive(credentials_path: Path, token_path: Path):
    """Launch system browser OAuth2 sign-in with explicit Google account chooser."""
    if not drive_libs_available():
        raise DriveAuthError(f"Google Drive libraries missing. Run: {PIP_HINT}")
    if not credentials_path or not Path(credentials_path).is_file():
        raise DriveAuthError("credentials.json not found. Select your Google OAuth Desktop JSON first.")

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), DRIVE_SCOPES)
    creds = flow.run_local_server(
        port=0,
        prompt="select_account consent",
        access_type="offline",
        open_browser=True,
    )
    _save_token_secure(token_path, creds.to_json())
    return creds


def _save_token_secure(token_path: Path, json_text: str) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = token_path.with_suffix(".tmp")
    tmp.write_text(json_text, encoding="utf-8")
    os.replace(tmp, token_path)


def disconnect_account(token_path: Path) -> None:
    try:
        if token_path.is_file():
            token_path.unlink()
    except OSError:
        pass


def build_drive_service(creds):
    from googleapiclient.discovery import build
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def get_account_info(service) -> DriveAccountInfo:
    """Fetch connected Google account display name, email, and storage quota."""
    data = service.about().get(fields="user(displayName,emailAddress),storageQuota(usage,limit)").execute()
    user = data.get("user") or {}
    quota = data.get("storageQuota") or {}
    return DriveAccountInfo(
        email=str(user.get("emailAddress") or ""),
        display_name=str(user.get("displayName") or ""),
        storage_used=int(quota.get("usage") or 0),
        storage_limit=int(quota.get("limit") or 0),
    )


# ---------------------------------------------------------------------------
# Remote Google Drive Folder Browser & Creator (for User Folder Picker UI)
# ---------------------------------------------------------------------------
def list_drive_folders(service, parent_id: str = "root", search: str = "") -> list[DriveFolderItem]:
    """List non-trashed subfolders inside `parent_id` on Google Drive."""
    pid = _escape_drive_query(parent_id or "root")
    q_parts = [
        f"'{pid}' in parents",
        f"mimeType = '{FOLDER_MIME}'",
        "trashed = false",
    ]
    if search.strip():
        q_parts.append(f"name contains '{_escape_drive_query(search.strip())}'")
    q = " and ".join(q_parts)

    items: list[DriveFolderItem] = []
    page_token = None
    for _ in range(10):  # bounded pagination
        resp = service.files().list(
            q=q,
            spaces="drive",
            fields="nextPageToken, files(id, name, modifiedTime)",
            orderBy="name_natural",
            pageSize=100,
            pageToken=page_token,
        ).execute()
        for f in resp.get("files") or []:
            items.append(DriveFolderItem(
                id=str(f.get("id") or ""),
                name=str(f.get("name") or "(Untitled)"),
                modified_time=str(f.get("modifiedTime") or ""),
            ))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return items


def create_drive_folder(service, name: str, parent_id: str = "root") -> DriveFolderItem:
    """Create a new subfolder inside `parent_id` on Google Drive."""
    clean = (name or "").strip()
    if not clean:
        raise ValueError("Folder name cannot be empty.")
    meta = {
        "name": clean,
        "mimeType": FOLDER_MIME,
        "parents": [parent_id or "root"],
    }
    created = service.files().create(body=meta, fields="id, name, modifiedTime").execute()
    return DriveFolderItem(
        id=str(created.get("id") or ""),
        name=str(created.get("name") or clean),
        modified_time=str(created.get("modifiedTime") or ""),
    )


# ---------------------------------------------------------------------------
# Live Drive Folder Browser (folders + files) for the "Google Drive" tab
# ---------------------------------------------------------------------------
GOOGLE_DOC_EXPORTS: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.spreadsheet": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.drawing": ("application/pdf", ".pdf"),
}


@dataclass
class DriveBrowserEntry:
    id: str
    name: str
    rel_path: str
    mime_type: str = ""
    is_folder: bool = False
    size: int = 0
    modified_time: str = ""
    md5: str = ""

    @property
    def is_exportable_google_doc(self) -> bool:
        return self.mime_type in GOOGLE_DOC_EXPORTS

    @property
    def export_mime(self) -> str:
        return GOOGLE_DOC_EXPORTS.get(self.mime_type, ("", ""))[0]

    @property
    def local_name(self) -> str:
        """File name to use on disk (Google Docs are exported as .pdf)."""
        if self.is_exportable_google_doc:
            ext = GOOGLE_DOC_EXPORTS[self.mime_type][1]
            return self.name if self.name.lower().endswith(ext) else self.name + ext
        return self.name

    @property
    def is_pdf(self) -> bool:
        return self.mime_type == "application/pdf" or self.local_name.lower().endswith(".pdf")

    @property
    def is_native_google_file(self) -> bool:
        return self.mime_type.startswith("application/vnd.google-apps.") and not self.is_folder \
            and not self.is_exportable_google_doc


def list_drive_folder_contents(
    service,
    folder_id: str = "root",
    rel_prefix: str = "",
    include_hidden: bool = False,
) -> list[DriveBrowserEntry]:
    """List folders AND files inside `folder_id` (folders first, then name A-Z)."""
    pid = _escape_drive_query(folder_id or "root")
    q = f"'{pid}' in parents and trashed = false"
    prefix = rel_prefix.strip("/")
    entries: list[DriveBrowserEntry] = []
    page_token = None
    for _ in range(20):  # bounded pagination
        resp = service.files().list(
            q=q,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType, size, modifiedTime, md5Checksum)",
            pageSize=200,
            pageToken=page_token,
        ).execute()
        for f in resp.get("files") or []:
            name = str(f.get("name") or "(Untitled)")
            if not include_hidden and name.startswith("."):
                continue
            mime = str(f.get("mimeType") or "")
            entries.append(DriveBrowserEntry(
                id=str(f.get("id") or ""),
                name=name,
                rel_path=f"{prefix}/{name}" if prefix else name,
                mime_type=mime,
                is_folder=(mime == FOLDER_MIME),
                size=int(f.get("size") or 0),
                modified_time=str(f.get("modifiedTime") or ""),
                md5=str(f.get("md5Checksum") or ""),
            ))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    entries.sort(key=lambda e: (not e.is_folder, e.name.lower()))
    return entries


def download_drive_file_by_id(service, file_id: str, dest_path: Path, export_mime: str = "") -> Path:
    """Download (or export, for Google Docs) a single Drive file atomically to `dest_path`."""
    from googleapiclient.http import MediaIoBaseDownload

    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(dest_path.name + ".velvet_dl.tmp")
    if export_mime:
        request = service.files().export_media(fileId=file_id, mimeType=export_mime)
    else:
        request = service.files().get_media(fileId=file_id)
    try:
        with io.FileIO(str(tmp_path), "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request, chunksize=1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        os.replace(tmp_path, dest_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return dest_path


# ---------------------------------------------------------------------------
# Incremental Sync Engine (MD5-verified, conflict-safe, injectable service)
# ---------------------------------------------------------------------------
ROOT_FILES_TOKEN = "__ROOT__"


def is_rel_path_in_selected_folders(
    rel_path: str,
    selected_folders: list[str] | tuple[str, ...] | set[str] | None,
    *,
    include_velvet_meta: bool = True,
) -> bool:
    """Return True if `rel_path` falls inside the user's selected backup folders.

    - Empty or None `selected_folders` means "backup all folders" (returns True).
    - `.velvet/` editable note metadata is preserved when `include_velvet_meta=True`.
    - Root-level loose files (no `/`) match `ROOT_FILES_TOKEN` (`"__ROOT__"`).
    """
    if not selected_folders:
        return True
    rel = (rel_path or "").replace("\\", "/").strip("/")
    if not rel:
        return False
    if include_velvet_meta and (rel == ".velvet" or rel.startswith(".velvet/")):
        return True

    norm_folders = [
        str(f).replace("\\", "/").strip("/")
        for f in selected_folders
        if str(f or "").strip()
    ]
    if not norm_folders:
        return True

    if "/" not in rel:
        return ROOT_FILES_TOKEN in norm_folders

    rel_low = rel.lower()
    for folder in norm_folders:
        if folder == ROOT_FILES_TOKEN:
            continue
        f_low = folder.lower()
        if rel_low == f_low or rel_low.startswith(f_low + "/"):
            return True
    return False


def list_local_backup_folders(
    vault_root: Path,
    ignore_patterns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Scan local vault folders (depth 1 & 2) with file counts & sizes for selective backup UI."""
    root = Path(vault_root)
    if not root.is_dir():
        return []
    raw_patterns = ignore_patterns if ignore_patterns is not None else DEFAULT_IGNORE_PATTERNS
    patterns = list(raw_patterns)
    if ".velvet" not in patterns:
        patterns.append(".velvet")

    stats: dict[str, dict[str, int]] = {}
    root_files_count = 0
    root_files_bytes = 0

    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        rel_dir_posix = "" if str(rel_dir) == "." else rel_dir.as_posix()
        dirnames[:] = [
            d for d in sorted(dirnames)
            if not is_ignored_path(f"{rel_dir_posix}/{d}" if rel_dir_posix else d, patterns)
        ]
        if rel_dir_posix:
            parts = rel_dir_posix.split("/")
            if len(parts) <= 2:
                stats.setdefault(rel_dir_posix, {"files": 0, "bytes": 0})
        for fname in filenames:
            rel = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
            if is_ignored_path(rel, patterns):
                continue
            try:
                sz = (Path(dirpath) / fname).stat().st_size
            except OSError:
                sz = 0
            if not rel_dir_posix:
                root_files_count += 1
                root_files_bytes += sz
            else:
                parts = rel_dir_posix.split("/")
                top = parts[0]
                st_top = stats.setdefault(top, {"files": 0, "bytes": 0})
                st_top["files"] += 1
                st_top["bytes"] += sz
                if len(parts) >= 2:
                    sub2 = f"{parts[0]}/{parts[1]}"
                    st_sub = stats.setdefault(sub2, {"files": 0, "bytes": 0})
                    st_sub["files"] += 1
                    st_sub["bytes"] += sz

    entries: list[dict[str, Any]] = []
    for rel_key in sorted(stats.keys(), key=lambda s: (s.split("/")[0].lower(), s.count("/"), s.lower())):
        st = stats[rel_key]
        entries.append({
            "rel": rel_key,
            "depth": rel_key.count("/"),
            "file_count": st["files"],
            "size_bytes": st["bytes"],
            "is_root": False,
        })
    if root_files_count > 0:
        entries.append({
            "rel": ROOT_FILES_TOKEN,
            "depth": 0,
            "file_count": root_files_count,
            "size_bytes": root_files_bytes,
            "is_root": True,
        })
    return entries


_GLOBAL_SYNC_LOCK = threading.Lock()


class DriveSyncEngine:
    """Synchronizes a local vault folder with a user-selected Google Drive folder."""

    def __init__(self, service: Any, db: VaultDB) -> None:
        self.service = service
        self.db = db
        self._folder_cache: dict[str, str] = {}  # rel_folder_posix -> drive_folder_id

    def _list_remote_tree(
        self,
        root_folder_id: str,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[dict[str, dict], dict[str, str]]:
        """Recursively enumerate files & folders under `root_folder_id`.

        Returns `(remote_files_by_rel_path, folder_rel_to_id)`.
        """
        remote_files: dict[str, dict] = {}
        folder_map: dict[str, str] = {"": root_folder_id}
        queue: list[tuple[str, str]] = [("", root_folder_id)]

        while queue:
            if cancel_check and cancel_check():
                break
            rel_prefix, fid = queue.pop(0)
            q = f"'{_escape_drive_query(fid)}' in parents and trashed = false"
            page_token = None
            for _ in range(25):
                resp = self.service.files().list(
                    q=q,
                    spaces="drive",
                    fields="nextPageToken, files(id, name, mimeType, md5Checksum, modifiedTime, size)",
                    pageSize=200,
                    pageToken=page_token,
                ).execute()
                for item in resp.get("files") or []:
                    name = str(item.get("name") or "").strip()
                    if not name:
                        continue
                    rel = f"{rel_prefix}/{name}" if rel_prefix else name
                    if item.get("mimeType") == FOLDER_MIME:
                        folder_map[rel] = str(item["id"])
                        queue.append((rel, str(item["id"])))
                    else:
                        # Skip native Google Docs/Sheets without downloadable binary MD5
                        if str(item.get("mimeType") or "").startswith("application/vnd.google-apps."):
                            continue
                        remote_files[rel] = item
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
        return remote_files, folder_map

    def _ensure_remote_folder(self, rel_folder: str, root_folder_id: str) -> str:
        rel_folder = (rel_folder or "").strip("/")
        if not rel_folder:
            return root_folder_id
        if rel_folder in self._folder_cache:
            return self._folder_cache[rel_folder]

        parts = rel_folder.split("/")
        cur_rel = ""
        parent_id = root_folder_id
        for part in parts:
            cur_rel = f"{cur_rel}/{part}" if cur_rel else part
            if cur_rel in self._folder_cache:
                parent_id = self._folder_cache[cur_rel]
                continue
            created = create_drive_folder(self.service, part, parent_id)
            self._folder_cache[cur_rel] = created.id
            parent_id = created.id
        return parent_id

    def _upload_file(self, local_path: Path, parent_id: str, existing_id: str = "") -> dict:
        from googleapiclient.http import MediaFileUpload

        mime, _ = mimetypes.guess_type(str(local_path))
        size = local_path.stat().st_size
        media = MediaFileUpload(
            str(local_path),
            mimetype=mime or "application/octet-stream",
            resumable=(size > 0),
        )
        if existing_id:
            return self.service.files().update(
                fileId=existing_id,
                media_body=media,
                fields="id, name, md5Checksum, modifiedTime, size",
            ).execute()
        meta = {"name": local_path.name, "parents": [parent_id]}
        return self.service.files().create(
            body=meta,
            media_body=media,
            fields="id, name, md5Checksum, modifiedTime, size",
        ).execute()

    def _download_file(self, file_id: str, dest_path: Path) -> None:
        from googleapiclient.http import MediaIoBaseDownload

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dest_path.with_name(dest_path.name + ".velvet_dl.tmp")
        request = self.service.files().get_media(fileId=file_id)
        try:
            with io.FileIO(str(tmp_path), "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request, chunksize=1024 * 1024)
                done = False
                while not done:
                    _, done = downloader.next_chunk()
            os.replace(tmp_path, dest_path)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

    def sync(
        self,
        vault_root: Path,
        drive_folder_id: str,
        *,
        mode: str = "two_way",
        ignore_patterns: list[str] | None = None,
        max_file_mb: int = 100,
        selected_folders: list[str] | None = None,
        dry_run: bool = False,
        cancel_check: Callable[[], bool] | None = None,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> SyncSummary:
        """Synchronize `vault_root` with `drive_folder_id` safely (optionally scoped to `selected_folders`)."""
        summary = SyncSummary(dry_run=dry_run)
        root = Path(vault_root)
        if not root.is_dir():
            summary.ok = False
            summary.message = f"Local vault folder not found: {root}"
            return summary
        if not (drive_folder_id or "").strip():
            summary.ok = False
            summary.message = "No Google Drive target folder selected."
            return summary

        raw_patterns = ignore_patterns if ignore_patterns is not None else DEFAULT_IGNORE_PATTERNS
        # Sync `.velvet/` editable vector notes/assets between Windows and Android,
        # while `indexer.py` keeps `.velvet/` hidden from the document explorer.
        patterns = [p for p in raw_patterns if str(p).strip() != ".velvet"]
        max_bytes = max(1, int(max_file_mb)) * 1024 * 1024
        clean_selected = [
            str(f).replace("\\", "/").strip("/")
            for f in (selected_folders or [])
            if str(f or "").strip()
        ]

        if not _GLOBAL_SYNC_LOCK.acquire(blocking=False):
            summary.ok = False
            summary.message = "Another Google Drive sync is already running."
            return summary

        try:
            return self._sync_locked(
                root, drive_folder_id, mode, patterns, max_bytes, max_file_mb,
                clean_selected, dry_run, cancel_check, progress_cb, summary,
            )
        finally:
            _GLOBAL_SYNC_LOCK.release()

    def _sync_locked(
        self,
        root: Path,
        drive_folder_id: str,
        mode: str,
        patterns: list[str],
        max_bytes: int,
        max_file_mb: int,
        selected_folders: list[str],
        dry_run: bool,
        cancel_check: Callable[[], bool] | None,
        progress_cb: Callable[[int, int, str], None] | None,
        summary: SyncSummary,
    ) -> SyncSummary:
        if True:
            try:
                remote_files, folder_map = self._list_remote_tree(drive_folder_id, cancel_check)
                self._folder_cache = dict(folder_map)
            except Exception as exc:
                summary.ok = False
                summary.errors += 1
                summary.message = f"Failed to scan Google Drive folder: {exc}"
                self.db.append_sync_log("error", "scan_drive", "", summary.message)
                return summary

            if selected_folders:
                remote_files = {
                    rel: item
                    for rel, item in remote_files.items()
                    if is_rel_path_in_selected_folders(rel, selected_folders, include_velvet_meta=True)
                }

            # Enumerate local eligible files
            local_files: dict[str, Path] = {}
            for dirpath, dirnames, filenames in os.walk(root):
                if cancel_check and cancel_check():
                    break
                rel_dir = Path(dirpath).relative_to(root)
                rel_dir_posix = "" if str(rel_dir) == "." else rel_dir.as_posix()
                dirnames[:] = [
                    d for d in sorted(dirnames)
                    if not is_ignored_path(f"{rel_dir_posix}/{d}" if rel_dir_posix else d, patterns)
                ]
                for fname in sorted(filenames):
                    rel = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
                    if is_ignored_path(rel, patterns):
                        summary.skipped += 1
                        continue
                    if selected_folders and not is_rel_path_in_selected_folders(
                        rel, selected_folders, include_velvet_meta=True
                    ):
                        continue
                    fpath = Path(dirpath) / fname
                    try:
                        size = fpath.stat().st_size
                    except OSError:
                        continue
                    if size > max_bytes:
                        summary.skipped += 1
                        summary.planned.append(SyncActionItem("skip", rel, f"Exceeds {max_file_mb} MB limit"))
                        continue
                    local_files[rel] = fpath

            ledger = self.db.all_drive_states()
            all_paths = sorted(set(local_files.keys()) | set(remote_files.keys()))
            total_steps = max(1, len(all_paths))

            for idx, rel in enumerate(all_paths, start=1):
                if cancel_check and cancel_check():
                    summary.message = "Sync canceled by user."
                    break
                if progress_cb:
                    progress_cb(idx, total_steps, rel)

                lpath = local_files.get(rel)
                ritem = remote_files.get(rel)
                state = ledger.get(rel)

                if lpath is not None and ritem is None:
                    # Exists locally, not on Drive -> upload new
                    summary.planned.append(SyncActionItem("upload_new", rel, "New local file"))
                    if dry_run:
                        summary.uploaded += 1
                        continue
                    try:
                        lmd5 = compute_file_md5(lpath)
                        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
                        parent_id = self._ensure_remote_folder(parent_rel, drive_folder_id)
                        up = self._upload_file(lpath, parent_id)
                        self.db.upsert_drive_state(
                            rel_path=rel,
                            drive_file_id=str(up.get("id") or ""),
                            local_md5=lmd5,
                            drive_md5=str(up.get("md5Checksum") or lmd5),
                            local_mtime=lpath.stat().st_mtime,
                            drive_mtime=str(up.get("modifiedTime") or ""),
                            status="synced",
                        )
                        self.db.append_sync_log("info", "upload", rel, "Uploaded new file to Drive")
                        summary.uploaded += 1
                    except Exception as exc:
                        summary.errors += 1
                        self.db.upsert_drive_state(
                            rel_path=rel, drive_file_id="", local_md5="", drive_md5="",
                            local_mtime=0.0, drive_mtime="", status="error", error_msg=str(exc),
                        )
                        self.db.append_sync_log("error", "upload", rel, str(exc))

                elif lpath is None and ritem is not None:
                    # Exists on Drive only
                    if mode == "upload_only":
                        summary.skipped += 1
                        continue
                    if is_ignored_path(rel, patterns):
                        summary.skipped += 1
                        continue
                    rsize = int(ritem.get("size") or 0)
                    if rsize > max_bytes:
                        summary.skipped += 1
                        continue
                    summary.planned.append(SyncActionItem("download_new", rel, "New file from Drive"))
                    if dry_run:
                        summary.downloaded += 1
                        continue
                    try:
                        dest = (root / rel).resolve()
                        dest.relative_to(root.resolve())  # prevent path traversal from remote names
                        self._download_file(str(ritem["id"]), dest)
                        lmd5 = compute_file_md5(dest)
                        self.db.upsert_drive_state(
                            rel_path=rel,
                            drive_file_id=str(ritem["id"]),
                            local_md5=lmd5,
                            drive_md5=str(ritem.get("md5Checksum") or lmd5),
                            local_mtime=dest.stat().st_mtime,
                            drive_mtime=str(ritem.get("modifiedTime") or ""),
                            status="synced",
                        )
                        self.db.append_sync_log("info", "download", rel, "Downloaded from Drive")
                        summary.downloaded += 1
                    except Exception as exc:
                        summary.errors += 1
                        self.db.append_sync_log("error", "download", rel, str(exc))

                elif lpath is not None and ritem is not None:
                    # Exists on BOTH sides -> compare MD5 checksums!
                    try:
                        lmd5 = compute_file_md5(lpath)
                    except OSError as exc:
                        summary.errors += 1
                        self.db.append_sync_log("error", "hash", rel, str(exc))
                        continue
                    rmd5 = str(ritem.get("md5Checksum") or "")
                    if rmd5 and lmd5 == rmd5:
                        # Already byte-identical; refresh ledger if needed
                        if not dry_run and (not state or state.get("status") != "synced" or state.get("drive_file_id") != ritem["id"]):
                            self.db.upsert_drive_state(
                                rel_path=rel,
                                drive_file_id=str(ritem["id"]),
                                local_md5=lmd5,
                                drive_md5=rmd5,
                                local_mtime=lpath.stat().st_mtime,
                                drive_mtime=str(ritem.get("modifiedTime") or ""),
                                status="synced",
                            )
                        summary.skipped += 1
                        continue

                    last_local_md5 = state.get("local_md5", "") if state else ""
                    last_drive_md5 = state.get("drive_md5", "") if state else ""
                    local_changed = (not last_local_md5) or (lmd5 != last_local_md5)
                    drive_changed = (not last_drive_md5) or (bool(rmd5) and rmd5 != last_drive_md5)

                    if mode == "upload_only" or (local_changed and not drive_changed):
                        summary.planned.append(SyncActionItem("upload_update", rel, "Local file updated"))
                        if dry_run:
                            summary.updated_remote += 1
                            continue
                        try:
                            up = self._upload_file(lpath, drive_folder_id, existing_id=str(ritem["id"]))
                            self.db.upsert_drive_state(
                                rel_path=rel,
                                drive_file_id=str(up.get("id") or ritem["id"]),
                                local_md5=lmd5,
                                drive_md5=str(up.get("md5Checksum") or lmd5),
                                local_mtime=lpath.stat().st_mtime,
                                drive_mtime=str(up.get("modifiedTime") or ""),
                                status="synced",
                            )
                            self.db.append_sync_log("info", "update_remote", rel, "Updated file on Drive")
                            summary.updated_remote += 1
                        except Exception as exc:
                            summary.errors += 1
                            self.db.append_sync_log("error", "update_remote", rel, str(exc))

                    elif drive_changed and not local_changed:
                        summary.planned.append(SyncActionItem("download_update", rel, "Drive file updated"))
                        if dry_run:
                            summary.downloaded += 1
                            continue
                        try:
                            self._download_file(str(ritem["id"]), lpath)
                            new_md5 = compute_file_md5(lpath)
                            self.db.upsert_drive_state(
                                rel_path=rel,
                                drive_file_id=str(ritem["id"]),
                                local_md5=new_md5,
                                drive_md5=rmd5 or new_md5,
                                local_mtime=lpath.stat().st_mtime,
                                drive_mtime=str(ritem.get("modifiedTime") or ""),
                                status="synced",
                            )
                            self.db.append_sync_log("info", "update_local", rel, "Updated local file from Drive")
                            summary.downloaded += 1
                        except Exception as exc:
                            summary.errors += 1
                            self.db.append_sync_log("error", "update_local", rel, str(exc))

                    else:
                        # Both sides diverged! Never silently destroy data:
                        # compare timestamps -> keep local intact, save remote copy as conflict file
                        # unless remote is strictly newer and no prior sync existed.
                        rmtime = _parse_rfc3339(str(ritem.get("modifiedTime") or ""))
                        lmtime = lpath.stat().st_mtime
                        if not state and rmtime > lmtime + 2.0:
                            summary.planned.append(SyncActionItem("conflict", rel, "Conflict: saving remote copy beside local"))
                        else:
                            summary.planned.append(SyncActionItem("conflict", rel, "Both modified: preserving conflict copy"))
                        if dry_run:
                            summary.conflicts += 1
                            continue
                        try:
                            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
                            conflict_name = f"{lpath.stem} (Drive conflict {stamp}){lpath.suffix}"
                            conflict_path = lpath.with_name(conflict_name)
                            self._download_file(str(ritem["id"]), conflict_path)
                            self.db.append_sync_log(
                                "warn", "conflict", rel,
                                f"Saved Drive version as {conflict_name} to prevent data loss",
                            )
                            summary.conflicts += 1
                        except Exception as exc:
                            summary.errors += 1
                            self.db.append_sync_log("error", "conflict", rel, str(exc))

            summary.ok = summary.errors == 0
            if not summary.message:
                verb = "Pratinjau" if dry_run else "Sinkronisasi selesai"
                scope = f" ({len(selected_folders)} folder terpilih)" if selected_folders else ""
                summary.message = (
                    f"{verb}{scope}: {summary.uploaded} diunggah, {summary.updated_remote} diperbarui, "
                    f"{summary.downloaded} diunduh, {summary.conflicts} konflik, {summary.skipped} tidak berubah."
                )
            return summary
