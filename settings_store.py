# -*- coding: utf-8 -*-
"""Atomic JSON settings store for Velvet Storage (Qt-free).

Provides zero-config defaults, strict range/type validation, corrupt-file backup,
and atomic replacement writes (`os.replace`) so settings cannot be half-written.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
from datetime import datetime
from pathlib import Path

log = logging.getLogger("velvet.settings")

DEFAULT_IGNORE_PATTERNS: list[str] = [
    "*.exe",
    "*.dll",
    "*.msi",
    "*.iso",
    "*.tmp",
    "*.lnk",
    "~$*",
    ".git",
    "__pycache__",
    "node_modules",
    ".velvet",
    "desktop.ini",
    "Thumbs.db",
    # Computer Science build / environment / IDE artifacts
    "venv",
    ".venv",
    "build",
    "cmake-build-*",
    "bin",
    "obj",
    "Debug",
    "Release",
    "x64",
    ".vs",
    ".idea",
    "target",
    "dist",
    "third_party",
    "external",
    "*.obj",
    "*.o",
    "*.pdb",
    "*.pyc",
    "*.class",
]

UI_SCALE_PRESETS: tuple[int, ...] = (85, 100, 115, 130)
SYNC_MODES: tuple[str, ...] = ("two_way", "upload_only")
AI_PROVIDERS: tuple[str, ...] = ("gemini", "openai")
FILE_FILTER_PROFILES: tuple[str, ...] = ("academic_docs", "strict_docs", "all_files")
FILE_FILTER_LABELS: dict[str, str] = {
    "academic_docs": "Dokumen Kuliah (PDF, Word, PPT, Excel & Gambar)",
    "strict_docs": "PDF, Word & PPT Saja",
    "all_files": "Semua File (Termasuk Coding & .md)",
}
FILE_FILTER_SHORT_LABELS: dict[str, str] = {
    "academic_docs": "Dokumen Kuliah",
    "strict_docs": "PDF, Word & PPT",
    "all_files": "Semua File",
}
EXPLORER_VIEW_MODES: tuple[str, ...] = ("compact", "cards")
EXPLORER_GROUP_MODES: tuple[str, ...] = ("smart", "course", "folder", "type", "none")
EXPLORER_SORT_MODES: tuple[str, ...] = ("newest", "name_asc", "name_desc", "type", "size_desc", "oldest")
GEMINI_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
)

SETTINGS_DEFAULTS: dict = {
    # Vault & Workspace
    "vault_path": "",                        # Local root folder (e.g. D:\Kuliah)
    "recent_vaults": [],                     # Up to 6 recent vault folder paths
    "notes_inbox_folder": "Velvet Notes",    # Relative folder inside vault for quick notes
    "file_filter_profile": "academic_docs",  # "academic_docs" | "strict_docs" | "all_files"
    "ignore_patterns": list(DEFAULT_IGNORE_PATTERNS),
    "max_sync_file_mb": 100,                 # Skip syncing binaries larger than N MB
    "auto_index_interval_sec": 60,           # Background incremental scan interval

    # Google Drive Auto-Sync (opt-in, user picks account & folder)
    "drive_sync_enabled": False,             # Auto-sync toggle
    "drive_sync_mode": "two_way",            # "two_way" | "upload_only"
    "drive_sync_interval_min": 5,            # Periodic sync interval (1..120 min)
    "drive_account_email": "",               # Display only: connected Google email
    "drive_account_name": "",                # Display only: connected Google name
    "drive_folder_id": "",                   # Target Google Drive folder ID chosen by user
    "drive_folder_name": "",                 # Target Google Drive folder display path/name
    "drive_credentials_path": "",            # Optional custom path to credentials.json
    "drive_sync_folders": [],                # Empty = sync all folders; non-empty = selective local rel folder paths

    # Morgana Companion Integration
    "morgana_data_dir": "",                  # Folder containing Morgana's tasks.json / notes.json
    "morgana_bridge_enabled": True,          # Local loopback HTTP bridge (127.0.0.1)
    "morgana_bridge_port": 47821,            # Loopback port (1024..65535)
    "morgana_bridge_token": "",              # Auto-generated local shared secret
    "morgana_auto_reward_xp": True,          # Award +Knowledge in Morgana on study distill/review

    # AI Second Brain Compendium (opt-in)
    "ai_enabled": False,
    "ai_provider": "gemini",                 # "gemini" | "openai"
    "ai_api_key": "",
    "ai_model": "gemini-2.5-flash",
    "ai_endpoint": "http://localhost:11434/v1/chat/completions",

    # Smart Explorer & Auto-Sorting UX
    "explorer_view_mode": "compact",         # "compact" | "cards"
    "explorer_group_by": "smart",            # "smart" | "course" | "folder" | "type" | "none"
    "explorer_sort_by": "newest",            # "newest" | "name_asc" | "name_desc" | "type" | "size_desc" | "oldest"
    "auto_route_imports": True,              # Auto-sort dropped/imported files into detected folder

    # UI, Audio SFX & Windows Behavior
    "ui_scale": 100,                         # 75..150%
    "sound_enabled": True,                   # Persona 3 Reload UI sound effects
    "sfx_volume": 75,                        # 0..100%
    "minimize_to_tray": True,
    "start_with_windows": False,
    "last_selected_rel_path": "",

    # Velvet Notes (Handwriting & PDF Annotation — synced with Android)
    "velvet_notes_stabilizer": 35,           # 0..100%
    "velvet_notes_auto_shape": True,
    "velvet_notes_hl_straight": True,
    "velvet_notes_export_light": False,
    "velvet_notes_default_template": "lined",
    "velvet_notes_default_paper": "cream",
    "velvet_notes_fav_colors": [],           # Up to 8 custom ARGB ints
    "velvet_notes_tool_colors": {},          # tool -> ARGB int
    "velvet_notes_tool_widths": {},          # tool -> float pt

    # Velvet Notes Pen Tablet & Keyboard Shortcuts (VEIKK / Wacom / Huion / XP-Pen)
    "velvet_notes_shortcut_preset": "veikk_csp",        # "veikk_csp" | "photoshop" | "minimal"
    "velvet_notes_shortcuts": {},                       # action_id -> list[str] (overrides)
    "velvet_notes_wheel_mode": "scroll_ctrl_zoom",      # "scroll_ctrl_zoom" | "zoom" | "brush_size"
    "velvet_notes_alt_hold_action": "eyedropper",       # "eyedropper" | "pan" | "eraser_stroke" | "eraser_area" | "none"
    "velvet_notes_right_click_action": "pan",           # "pan" | "eraser_stroke" | "eraser_area" | "pen_erase_toggle" | "eyedropper"
}

VELVET_SHORTCUT_PRESETS: tuple[str, ...] = ("veikk_csp", "photoshop", "minimal")
VELVET_WHEEL_MODES: tuple[str, ...] = ("scroll_ctrl_zoom", "zoom", "brush_size")
VELVET_ALT_HOLD_ACTIONS: tuple[str, ...] = ("eyedropper", "pan", "eraser_stroke", "eraser_area", "none")
VELVET_RIGHT_CLICK_ACTIONS: tuple[str, ...] = ("pan", "eraser_stroke", "eraser_area", "pen_erase_toggle", "eyedropper")

_INT_RANGES: dict[str, tuple[int, int]] = {
    "max_sync_file_mb": (1, 2048),
    "auto_index_interval_sec": (15, 3600),
    "drive_sync_interval_min": (1, 120),
    "morgana_bridge_port": (1024, 65535),
    "ui_scale": (75, 150),
    "sfx_volume": (0, 100),
    "velvet_notes_stabilizer": (0, 100),
}

_BOOL_KEYS: tuple[str, ...] = (
    "drive_sync_enabled",
    "morgana_bridge_enabled",
    "morgana_auto_reward_xp",
    "ai_enabled",
    "auto_route_imports",
    "sound_enabled",
    "minimize_to_tray",
    "start_with_windows",
    "velvet_notes_auto_shape",
    "velvet_notes_hl_straight",
    "velvet_notes_export_light",
)

_STR_KEYS: tuple[str, ...] = (
    "vault_path",
    "notes_inbox_folder",
    "drive_account_email",
    "drive_account_name",
    "drive_folder_id",
    "drive_folder_name",
    "drive_credentials_path",
    "morgana_data_dir",
    "morgana_bridge_token",
    "ai_api_key",
    "ai_model",
    "ai_endpoint",
    "last_selected_rel_path",
    "velvet_notes_default_template",
    "velvet_notes_default_paper",
)


def write_json_atomic(path: Path, payload) -> tuple[bool, str]:
    """Write JSON atomically via temp file + `os.replace`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = ""
    try:
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
        return True, ""
    except OSError as exc:
        log.error("Failed to write %s: %s", path.name, exc)
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        return False, str(exc)


def backup_corrupt(path: Path) -> None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        path.rename(path.with_name(f"{path.name}.corrupt-{stamp}"))
    except OSError:
        pass


class SettingsStore:
    """Crash-safe settings manager backed by `settings.json`."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.data: dict = self._fresh_defaults()
        self.last_error = ""
        self.load()
        if not self.data["morgana_bridge_token"]:
            self.data["morgana_bridge_token"] = secrets.token_hex(16)
            self.save()

    @staticmethod
    def _fresh_defaults() -> dict:
        d = dict(SETTINGS_DEFAULTS)
        d["ignore_patterns"] = list(DEFAULT_IGNORE_PATTERNS)
        d["recent_vaults"] = []
        d["velvet_notes_fav_colors"] = []
        d["velvet_notes_tool_colors"] = {}
        d["velvet_notes_tool_widths"] = {}
        d["velvet_notes_shortcuts"] = {}
        d["drive_sync_folders"] = []
        return d

    def load(self) -> None:
        self.data = self._fresh_defaults()
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings.json root is not a JSON object")
        except (OSError, ValueError) as exc:
            log.warning("Corrupt or unreadable %s (%s); resetting defaults.", self.path.name, exc)
            backup_corrupt(self.path)
            return
        self.set(save=False, **{k: v for k, v in raw.items() if k in SETTINGS_DEFAULTS})

    def set(self, save: bool = True, **values) -> None:
        for key, value in values.items():
            if key not in SETTINGS_DEFAULTS:
                continue
            if key in _BOOL_KEYS:
                if isinstance(value, bool):
                    self.data[key] = value
            elif key in _INT_RANGES:
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    lo, hi = _INT_RANGES[key]
                    self.data[key] = max(lo, min(hi, int(value)))
            elif key == "drive_sync_mode":
                if isinstance(value, str) and value.strip().lower() in SYNC_MODES:
                    self.data[key] = value.strip().lower()
            elif key == "ai_provider":
                if isinstance(value, str) and value.strip().lower() in AI_PROVIDERS:
                    self.data[key] = value.strip().lower()
            elif key == "file_filter_profile":
                if isinstance(value, str) and value.strip().lower() in FILE_FILTER_PROFILES:
                    self.data[key] = value.strip().lower()
            elif key == "explorer_view_mode":
                if isinstance(value, str) and value.strip().lower() in EXPLORER_VIEW_MODES:
                    self.data[key] = value.strip().lower()
            elif key == "explorer_group_by":
                if isinstance(value, str) and value.strip().lower() in EXPLORER_GROUP_MODES:
                    self.data[key] = value.strip().lower()
            elif key == "explorer_sort_by":
                if isinstance(value, str) and value.strip().lower() in EXPLORER_SORT_MODES:
                    self.data[key] = value.strip().lower()
            elif key == "velvet_notes_shortcut_preset":
                if isinstance(value, str) and value.strip().lower() in VELVET_SHORTCUT_PRESETS:
                    self.data[key] = value.strip().lower()
            elif key == "velvet_notes_wheel_mode":
                if isinstance(value, str) and value.strip().lower() in VELVET_WHEEL_MODES:
                    self.data[key] = value.strip().lower()
            elif key == "velvet_notes_alt_hold_action":
                if isinstance(value, str) and value.strip().lower() in VELVET_ALT_HOLD_ACTIONS:
                    self.data[key] = value.strip().lower()
            elif key == "velvet_notes_right_click_action":
                if isinstance(value, str) and value.strip().lower() in VELVET_RIGHT_CLICK_ACTIONS:
                    self.data[key] = value.strip().lower()
            elif key == "velvet_notes_shortcuts":
                if isinstance(value, dict):
                    cleaned_map: dict[str, list[str]] = {}
                    for act_id, seqs in value.items():
                        aid = str(act_id or "").strip()[:64]
                        if not aid:
                            continue
                        if isinstance(seqs, str):
                            seq_list = [seqs.strip()[:32]] if seqs.strip() else []
                        elif isinstance(seqs, (list, tuple)):
                            seq_list = [str(s).strip()[:32] for s in seqs if str(s).strip()][:3]
                        else:
                            continue
                        cleaned_map[aid] = seq_list
                    self.data[key] = cleaned_map
            elif key == "drive_sync_folders":
                if isinstance(value, (list, tuple)):
                    seen_f: list[str] = []
                    for item in value:
                        s = str(item or "").strip().replace("\\", "/").strip("/")
                        if s and s not in seen_f:
                            seen_f.append(s[:256])
                    self.data[key] = seen_f[:200]
            elif key == "ignore_patterns":
                if isinstance(value, (list, tuple)):
                    cleaned = [str(x).strip() for x in value if str(x).strip()]
                    self.data[key] = cleaned[:100]
            elif key == "recent_vaults":
                if isinstance(value, (list, tuple)):
                    seen: list[str] = []
                    for item in value:
                        s = str(item or "").strip()
                        if s and s not in seen:
                            seen.append(s)
                    self.data[key] = seen[:6]
            elif key == "velvet_notes_fav_colors":
                if isinstance(value, (list, tuple)):
                    self.data[key] = [int(c) & 0xFFFFFFFF for c in value if isinstance(c, int)][:8]
            elif key == "velvet_notes_tool_colors":
                if isinstance(value, dict):
                    self.data[key] = {str(k): int(v) & 0xFFFFFFFF for k, v in value.items() if isinstance(v, int)}
            elif key == "velvet_notes_tool_widths":
                if isinstance(value, dict):
                    self.data[key] = {
                        str(k): max(0.5, min(64.0, float(v)))
                        for k, v in value.items()
                        if isinstance(v, (int, float))
                    }
            elif key in _STR_KEYS:
                if isinstance(value, str):
                    self.data[key] = value.strip()[:1024]
        if save:
            self.save()

    def record_recent_vault(self, folder: str) -> None:
        clean = str(folder or "").strip()
        if not clean:
            return
        recent = [p for p in self.data.get("recent_vaults", []) if p.lower() != clean.lower()]
        recent.insert(0, clean)
        self.set(vault_path=clean, recent_vaults=recent[:6])

    def save(self) -> bool:
        ok, err = write_json_atomic(self.path, self.data)
        self.last_error = err
        return ok

    def __getitem__(self, key: str):
        return self.data[key]

    def get(self, key: str, default=None):
        return self.data.get(key, default)
