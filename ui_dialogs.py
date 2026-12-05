# -*- coding: utf-8 -*-
"""Modern Velvet Room dialogs for Velvet Storage:
  * DriveFolderPickerDialog — browse & create remote Google Drive folders
  * DriveSyncDialog         — user Google Account picker, folder binding, auto-sync rules & logs
  * MorganaBridgeDialog     — direct Morgana Companion sync + live loopback HTTP bridge
  * QuickCaptureDialog      — instant Second Brain capture into any course/folder
  * AskVaultDialog          — AI RAG Q&A across indexed notes, PDFs, and Office docs
  * SettingsDialog          — vault, ignore rules, AI, Windows autostart & live UI scale
"""
from __future__ import annotations

import json
import shutil
import threading
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QDateTime, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import ai_service
import app_paths
import drive_sync
import morgana_bridge
from indexer import create_markdown_note, list_vault_folders
from settings_store import GEMINI_MODELS, SettingsStore, UI_SCALE_PRESETS
from theme import VelvetDivider, VelvetEmblem, sp
from vault_db import PARA_BUCKETS, VaultDB


class _SignalRelay(QObject):
    done = pyqtSignal(object, str)
    progress = pyqtSignal(int, int, str)


def _safe_emit(sig, *args) -> None:
    try:
        sig.emit(*args)
    except RuntimeError:
        # Dialog was closed while background thread was finishing
        pass


def _run_bg(
    parent: QObject,
    fn: Callable[[], object],
    on_done: Callable[[object, str], None],
    relays: list[_SignalRelay] | None = None,
) -> _SignalRelay:
    """Run `fn` on a daemon thread and emit `on_done(result, error)` safely on the Qt UI thread."""
    relay = _SignalRelay(parent)
    if relays is not None:
        relays.append(relay)

    def _wrapped(res, err: str) -> None:
        if relays is not None and relay in relays:
            relays.remove(relay)
        relay.deleteLater()
        on_done(res, err)

    relay.done.connect(_wrapped)

    def _worker() -> None:
        try:
            res = fn()
            _safe_emit(relay.done, res, "")
        except Exception as exc:
            _safe_emit(relay.done, None, str(exc))

    threading.Thread(target=_worker, daemon=True, name="velvet-dialog-bg").start()
    return relay


def _card(object_name: str = "velvetCard") -> QFrame:
    frame = QFrame()
    frame.setObjectName(object_name)
    return frame


# ===========================================================================
# 1. Interactive Google Drive Folder Picker Dialog
# ===========================================================================
class DriveFolderPickerDialog(QDialog):
    """Browse the connected Google Account's Drive folders, create folders, and choose target."""

    def __init__(self, service, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.ui_scale = ui_scale
        self.selected_folder_id = ""
        self.selected_folder_path = ""
        self._stack: list[tuple[str, str]] = [("root", "My Drive")]
        self._relays: list[_SignalRelay] = []

        self.setWindowTitle("Choose Google Drive Folder — Velvet Storage")
        self.resize(sp(560, ui_scale, 420), sp(480, ui_scale, 360))
        self._build_ui()
        self._load_current()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(sp(16, self.ui_scale), sp(14, self.ui_scale), sp(16, self.ui_scale), sp(14, self.ui_scale))
        lay.setSpacing(sp(10, self.ui_scale))

        title = QLabel("SELECT GOOGLE DRIVE SYNC FOLDER")
        title.setObjectName("heading")
        lay.addWidget(title)

        nav_row = QHBoxLayout()
        self.btn_up = QPushButton("Up")
        self.btn_up.clicked.connect(self._go_up)
        self.lbl_path = QLabel("My Drive")
        self.lbl_path.setObjectName("badgeCobalt")
        self.btn_new = QPushButton("+ New Folder")
        self.btn_new.setObjectName("goldBtn")
        self.btn_new.clicked.connect(self._create_folder)
        nav_row.addWidget(self.btn_up)
        nav_row.addWidget(self.lbl_path, 1)
        nav_row.addWidget(self.btn_new)
        lay.addLayout(nav_row)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter folders in current directory...")
        self.search_edit.textChanged.connect(self._apply_filter)
        lay.addWidget(self.search_edit)

        self.folder_list = QListWidget()
        self.folder_list.setObjectName("vaultList")
        self.folder_list.itemDoubleClicked.connect(self._enter_item)
        lay.addWidget(self.folder_list, 1)

        self.lbl_status = QLabel("Loading Drive folders...")
        self.lbl_status.setObjectName("muted")
        lay.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_select_cur = QPushButton("Select Current Folder")
        self.btn_select_cur.setObjectName("primaryBtn")
        self.btn_select_cur.clicked.connect(self._select_current)
        self.btn_select_hi = QPushButton("Select Highlighted")
        self.btn_select_hi.setObjectName("goldBtn")
        self.btn_select_hi.clicked.connect(self._select_highlighted)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_select_hi)
        btn_row.addWidget(self.btn_select_cur)
        lay.addLayout(btn_row)

        self._current_items: list[drive_sync.DriveFolderItem] = []

    def _breadcrumb_text(self) -> str:
        return " / ".join(name for _, name in self._stack)

    def _load_current(self) -> None:
        fid, _ = self._stack[-1]
        self.lbl_path.setText(self._breadcrumb_text())
        self.btn_up.setEnabled(len(self._stack) > 1)
        self.folder_list.clear()
        self.lbl_status.setText("Loading folders from Google Drive...")
        self.btn_new.setEnabled(False)

        def _done(res, err) -> None:
            self.btn_new.setEnabled(True)
            if err:
                self.lbl_status.setText(f"Error: {err}")
                return
            self._current_items = list(res or [])
            self._apply_filter()
            self.lbl_status.setText(
                f"{len(self._current_items)} subfolder(s) — double-click to open, or click 'Select Current Folder'."
            )

        _run_bg(self, lambda: drive_sync.list_drive_folders(self.service, fid), _done, self._relays)

    def _apply_filter(self) -> None:
        needle = self.search_edit.text().strip().lower()
        self.folder_list.clear()
        for item in self._current_items:
            if needle and needle not in item.name.lower():
                continue
            li = QListWidgetItem(f"[DIR]  {item.name}")
            li.setData(Qt.ItemDataRole.UserRole, item)
            self.folder_list.addItem(li)

    def _enter_item(self, item: QListWidgetItem) -> None:
        folder = item.data(Qt.ItemDataRole.UserRole)
        if folder:
            self._stack.append((folder.id, folder.name))
            self.search_edit.clear()
            self._load_current()

    def _go_up(self) -> None:
        if len(self._stack) > 1:
            self._stack.pop()
            self.search_edit.clear()
            self._load_current()

    def _create_folder(self) -> None:
        name, ok = QInputDialog.getText(self, "New Google Drive Folder", "Folder name (e.g. Velvet Storage):")
        if not ok or not name.strip():
            return
        parent_id, _ = self._stack[-1]
        self.lbl_status.setText(f"Creating '{name.strip()}' on Google Drive...")

        def _done(res, err) -> None:
            if err:
                QMessageBox.warning(self, "Create Folder Failed", err)
                self.lbl_status.setText(f"Error: {err}")
                return
            self._load_current()

        _run_bg(
            self,
            lambda: drive_sync.create_drive_folder(self.service, name.strip(), parent_id),
            _done,
            self._relays,
        )

    def _select_highlighted(self) -> None:
        cur = self.folder_list.currentItem()
        if not cur:
            self._select_current()
            return
        folder = cur.data(Qt.ItemDataRole.UserRole)
        self.selected_folder_id = folder.id
        self.selected_folder_path = f"{self._breadcrumb_text()} / {folder.name}"
        self.accept()

    def _select_current(self) -> None:
        fid, _ = self._stack[-1]
        self.selected_folder_id = fid
        self.selected_folder_path = self._breadcrumb_text()
        self.accept()


# ===========================================================================
# 2. Google Drive Auto-Sync Control Center
# ===========================================================================
class DriveSyncDialog(QDialog):
    """Manage user Google Account sign-in, remote target folder, auto-sync schedule & manual runs."""

    sync_completed = pyqtSignal(object)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        data_dir: Path,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self.data_dir = Path(data_dir)
        self.ui_scale = ui_scale
        self._relays: list[_SignalRelay] = []
        self._busy = False
        self._cancel_flag = False

        self.setWindowTitle("Google Drive Auto-Sync — Velvet Storage")
        self.resize(sp(740, ui_scale, 560), sp(730, ui_scale, 540))
        self._build_ui()
        self._refresh_state()

    def _token_path(self) -> Path:
        return self.data_dir / "drive_token.json"

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(sp(16, self.ui_scale), sp(14, self.ui_scale), sp(16, self.ui_scale), sp(14, self.ui_scale))
        outer.setSpacing(sp(8, self.ui_scale))

        hdr = QHBoxLayout()
        hdr.addWidget(VelvetEmblem(sp(28, self.ui_scale, 22)))
        ttl = QLabel("GOOGLE DRIVE AUTO-SYNC")
        ttl.setObjectName("heading")
        hdr.addWidget(ttl)
        hdr.addStretch()
        self.badge_conn = QLabel("NOT CONNECTED")
        self.badge_conn.setObjectName("badgeGold")
        hdr.addWidget(self.badge_conn)
        outer.addLayout(hdr)
        outer.addWidget(VelvetDivider())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scrollViewport")
        body_w = QWidget()
        body_w.setObjectName("scrollBody")
        lay = QVBoxLayout(body_w)
        lay.setContentsMargins(0, 0, sp(4, self.ui_scale), 0)
        lay.setSpacing(sp(9, self.ui_scale))

        # --- Step 1: Google Account Card ---
        c1 = _card("velvetGoldCard")
        c1_lay = QVBoxLayout(c1)
        c1_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        l1 = QLabel("1. GOOGLE ACCOUNT (USER CHOICE)")
        l1.setObjectName("sectionLabel")
        c1_lay.addWidget(l1)

        self.lbl_account = QLabel("No Google account signed in.")
        self.lbl_creds = QLabel("")
        self.lbl_creds.setObjectName("muted")
        c1_lay.addWidget(self.lbl_account)
        c1_lay.addWidget(self.lbl_creds)

        acc_btns = QHBoxLayout()
        self.btn_pick_creds = QPushButton("Select credentials.json...")
        self.btn_pick_creds.clicked.connect(self._pick_credentials)
        self.btn_signin = QPushButton("Sign In / Switch Account")
        self.btn_signin.setObjectName("primaryBtn")
        self.btn_signin.clicked.connect(self._sign_in_account)
        self.btn_signout = QPushButton("Disconnect Account")
        self.btn_signout.clicked.connect(self._disconnect_account)
        acc_btns.addWidget(self.btn_pick_creds)
        acc_btns.addWidget(self.btn_signin)
        acc_btns.addWidget(self.btn_signout)
        acc_btns.addStretch()
        c1_lay.addLayout(acc_btns)
        lay.addWidget(c1)

        # --- Step 2: Target Drive Folder ---
        c2 = _card()
        c2_lay = QVBoxLayout(c2)
        c2_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        l2 = QLabel("2. TARGET GOOGLE DRIVE FOLDER")
        l2.setObjectName("sectionLabel")
        c2_lay.addWidget(l2)

        f_row = QHBoxLayout()
        self.lbl_folder = QLabel("Not selected yet")
        self.btn_pick_folder = QPushButton("Choose Drive Folder...")
        self.btn_pick_folder.setObjectName("goldBtn")
        self.btn_pick_folder.clicked.connect(self._choose_drive_folder)
        f_row.addWidget(self.lbl_folder, 1)
        f_row.addWidget(self.btn_pick_folder)
        c2_lay.addLayout(f_row)

        self.lbl_local_bind = QLabel(f"Local Vault: {self.settings['vault_path'] or '(Select a local folder first)'}")
        self.lbl_local_bind.setObjectName("muted")
        c2_lay.addWidget(self.lbl_local_bind)
        lay.addWidget(c2)

        # --- Step 3: Auto-Sync Rules ---
        c3 = _card()
        c3_lay = QFormLayout(c3)
        c3_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        c3_lay.setSpacing(sp(7, self.ui_scale))

        self.chk_auto = QCheckBox("Enable automatic background sync to Google Drive")
        self.chk_auto.setChecked(bool(self.settings["drive_sync_enabled"]))
        c3_lay.addRow(self.chk_auto)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Two-Way Sync (Conflict-Safe, keeps both copies on collision)", "two_way")
        self.cmb_mode.addItem("Upload Only (Local -> Google Drive Backup Mirror)", "upload_only")
        idx_mode = 0 if self.settings["drive_sync_mode"] == "two_way" else 1
        self.cmb_mode.setCurrentIndex(idx_mode)
        c3_lay.addRow("Sync Mode:", self.cmb_mode)

        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(1, 120)
        self.spin_interval.setSuffix(" min")
        self.spin_interval.setValue(int(self.settings["drive_sync_interval_min"]))
        c3_lay.addRow("Auto-Sync Every:", self.spin_interval)

        self.spin_max_mb = QSpinBox()
        self.spin_max_mb.setRange(1, 2048)
        self.spin_max_mb.setSuffix(" MB")
        self.spin_max_mb.setValue(int(self.settings["max_sync_file_mb"]))
        c3_lay.addRow("Max File Size:", self.spin_max_mb)

        self.edit_ignore = QLineEdit(", ".join(self.settings["ignore_patterns"]))
        self.edit_ignore.setToolTip("Comma-separated glob patterns skipped from indexing and Drive sync (e.g. *.exe, ~$*, .git)")
        c3_lay.addRow("Ignore Patterns:", self.edit_ignore)
        lay.addWidget(c3)

        # --- Step 4: Actions, Progress & Log ---
        c4 = _card()
        c4_lay = QVBoxLayout(c4)
        c4_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        l4 = QLabel("3. SYNC CONTROL & ACTIVITY LOG")
        l4.setObjectName("sectionLabel")
        c4_lay.addWidget(l4)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.lbl_sync_msg = QLabel("Ready.")
        self.lbl_sync_msg.setObjectName("muted")
        c4_lay.addWidget(self.progress)
        c4_lay.addWidget(self.lbl_sync_msg)

        act_row = QHBoxLayout()
        self.btn_dry = QPushButton("Preview Changes (Dry Run)")
        self.btn_dry.clicked.connect(lambda: self._run_sync(dry_run=True))
        self.btn_sync_now = QPushButton("Sync Now")
        self.btn_sync_now.setObjectName("primaryBtn")
        self.btn_sync_now.clicked.connect(lambda: self._run_sync(dry_run=False))
        self.btn_cancel_sync = QPushButton("Stop")
        self.btn_cancel_sync.setEnabled(False)
        self.btn_cancel_sync.clicked.connect(self._cancel_sync)
        act_row.addWidget(self.btn_dry)
        act_row.addWidget(self.btn_sync_now)
        act_row.addWidget(self.btn_cancel_sync)
        act_row.addStretch()
        c4_lay.addLayout(act_row)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(sp(95, self.ui_scale, 75))
        c4_lay.addWidget(self.log_box)
        lay.addWidget(c4)

        scroll.setWidget(body_w)
        outer.addWidget(scroll, 1)

        foot = QHBoxLayout()
        btn_guide = QPushButton("OAuth Setup Guide")
        btn_guide.clicked.connect(self._show_setup_guide)
        btn_save = QPushButton("Save && Close")
        btn_save.setObjectName("goldBtn")
        btn_save.clicked.connect(self._save_and_close)
        foot.addWidget(btn_guide)
        foot.addStretch()
        foot.addWidget(btn_save)
        outer.addLayout(foot)

    def _refresh_state(self) -> None:
        creds_path = drive_sync.resolve_credentials_path(
            self.data_dir, self.settings["drive_credentials_path"]
        )
        if creds_path:
            self.lbl_creds.setText(f"OAuth client ready: {creds_path.name}")
        else:
            self.lbl_creds.setText("OAuth credentials.json missing — click 'Select credentials.json...' or view Setup Guide.")

        email = self.settings["drive_account_email"]
        name = self.settings["drive_account_name"]
        has_token = self._token_path().is_file()
        if email and has_token:
            self.lbl_account.setText(f"Signed in as: {name or 'Google User'} <{email}>")
            self.badge_conn.setText("CONNECTED")
            self.badge_conn.setObjectName("badgeMint")
            self.btn_signout.setEnabled(True)
            self.btn_pick_folder.setEnabled(True)
        else:
            self.lbl_account.setText("Not signed in. Click 'Sign In / Switch Account' to choose your Google account.")
            self.badge_conn.setText("NOT CONNECTED")
            self.badge_conn.setObjectName("badgeGold")
            self.btn_signout.setEnabled(False)
            self.btn_pick_folder.setEnabled(False)
        self.badge_conn.style().unpolish(self.badge_conn)
        self.badge_conn.style().polish(self.badge_conn)

        fname = self.settings["drive_folder_name"]
        fid = self.settings["drive_folder_id"]
        self.lbl_folder.setText(f"{fname}  (ID: {fid[:14]}...)" if fid else "No Drive folder selected yet.")
        self._reload_logs()

    def _reload_logs(self) -> None:
        logs = self.db.recent_sync_logs(limit=40)
        lines = [
            f"[{r['ts']}] [{r['level'].upper()}] {r['action']} {r['rel_path']} — {r['message']}"
            for r in logs
        ]
        self.log_box.setPlainText("\n".join(lines) if lines else "No sync events yet.")

    def _pick_credentials(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Google OAuth Desktop credentials.json", "", "JSON Files (*.json)"
        )
        if not path:
            return
        src = Path(path)
        try:
            raw = json.loads(src.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or ("installed" not in raw and "web" not in raw):
                QMessageBox.warning(
                    self, "Invalid Credentials File",
                    "Selected JSON does not look like a Google OAuth Desktop client file.",
                )
                return
            dest = self.data_dir / "credentials.json"
            shutil.copy2(src, dest)
            self.settings.set(drive_credentials_path=str(dest))
            self._refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "Failed to Import Credentials", str(exc))

    def _sign_in_account(self) -> None:
        if not drive_sync.drive_libs_available():
            QMessageBox.warning(
                self, "Missing Google Libraries",
                f"Please install Google Drive packages:\n{drive_sync.PIP_HINT}",
            )
            return
        creds_path = drive_sync.resolve_credentials_path(
            self.data_dir, self.settings["drive_credentials_path"]
        )
        if not creds_path:
            QMessageBox.information(
                self, "credentials.json Required",
                "Select your Google Cloud OAuth Desktop `credentials.json` first.\n"
                "Click 'OAuth Setup Guide' for 5-step instructions.",
            )
            return

        self.btn_signin.setEnabled(False)
        self.lbl_sync_msg.setText("Opening browser so you can choose your Google Account...")

        def _auth_job():
            creds = drive_sync.authenticate_interactive(creds_path, self._token_path())
            svc = drive_sync.build_drive_service(creds)
            info = drive_sync.get_account_info(svc)
            return info

        def _done(info, err) -> None:
            self.btn_signin.setEnabled(True)
            if err or not info:
                self.lbl_sync_msg.setText(f"Sign-in failed: {err}")
                QMessageBox.warning(self, "Google Sign-In Failed", err or "Unknown error.")
                return
            prev_email = self.settings["drive_account_email"]
            # If switching to a different Google account, clear bound Drive folder & ledger cleanly
            if prev_email and prev_email.lower() != info.email.lower():
                self.db.clear_drive_states()
                self.settings.set(drive_folder_id="", drive_folder_name="")
            self.settings.set(drive_account_email=info.email, drive_account_name=info.display_name)
            self.lbl_sync_msg.setText(f"Signed in as {info.email}. Now pick a target Drive folder!")
            self._refresh_state()

        _run_bg(self, _auth_job, _done, self._relays)

    def _disconnect_account(self) -> None:
        drive_sync.disconnect_account(self._token_path())
        self.db.clear_drive_states()
        self.settings.set(
            drive_sync_enabled=False,
            drive_account_email="",
            drive_account_name="",
            drive_folder_id="",
            drive_folder_name="",
        )
        self.chk_auto.setChecked(False)
        self._refresh_state()
        self.lbl_sync_msg.setText("Google account disconnected.")

    def _choose_drive_folder(self) -> None:
        self.btn_pick_folder.setEnabled(False)
        self.lbl_sync_msg.setText("Connecting to Google Drive...")

        def _connect():
            creds = drive_sync.load_saved_credentials(self._token_path())
            if not creds:
                raise drive_sync.DriveAuthError("Please sign in to your Google account first.")
            return drive_sync.build_drive_service(creds)

        def _done(service, err: str) -> None:
            self.btn_pick_folder.setEnabled(True)
            if err or not service:
                self.lbl_sync_msg.setText(err or "Sign-in required.")
                QMessageBox.information(self, "Sign In Required", err or "Please sign in to your Google account first.")
                return
            self.lbl_sync_msg.setText("Select a Google Drive folder...")
            picker = DriveFolderPickerDialog(service, self.ui_scale, self)
            if picker.exec() == QDialog.DialogCode.Accepted and picker.selected_folder_id:
                if picker.selected_folder_id != self.settings["drive_folder_id"]:
                    self.db.clear_drive_states()
                self.settings.set(
                    drive_folder_id=picker.selected_folder_id,
                    drive_folder_name=picker.selected_folder_path,
                )
                self._refresh_state()

        _run_bg(self, _connect, _done, self._relays)

    def _save_form_to_settings(self) -> None:
        patterns = [p.strip() for p in self.edit_ignore.text().split(",") if p.strip()]
        self.settings.set(
            drive_sync_enabled=self.chk_auto.isChecked(),
            drive_sync_mode=str(self.cmb_mode.currentData() or "two_way"),
            drive_sync_interval_min=int(self.spin_interval.value()),
            max_sync_file_mb=int(self.spin_max_mb.value()),
            ignore_patterns=patterns,
        )

    def _run_sync(self, dry_run: bool = False) -> None:
        if self._busy:
            return
        self._save_form_to_settings()
        vault = self.settings["vault_path"]
        fid = self.settings["drive_folder_id"]
        if not vault or not Path(vault).is_dir():
            QMessageBox.information(self, "No Vault Folder", "Open a local vault folder (e.g. D:\\Kuliah) first.")
            return
        if not fid:
            QMessageBox.information(self, "No Drive Folder", "Choose a target Google Drive folder first.")
            return
        if not self._token_path().is_file():
            QMessageBox.information(self, "Sign In Required", "Please sign in to your Google account first.")
            return

        self._busy = True
        self._cancel_flag = False
        self.btn_dry.setEnabled(False)
        self.btn_sync_now.setEnabled(False)
        self.btn_cancel_sync.setEnabled(True)
        self.progress.setValue(0)
        self.lbl_sync_msg.setText("Connecting to Google Drive and scanning files...")

        relay = _SignalRelay(self)
        self._relays.append(relay)
        relay.progress.connect(self._on_progress)

        def _finish(res, err: str) -> None:
            if relay in self._relays:
                self._relays.remove(relay)
            relay.deleteLater()
            self._on_sync_done(res, err)

        relay.done.connect(_finish)
        token_p = self._token_path()
        mode = self.settings["drive_sync_mode"]
        patterns = list(self.settings["ignore_patterns"])
        max_mb = int(self.settings["max_sync_file_mb"])

        def _worker() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_p)
                if not creds:
                    _safe_emit(relay.done, None, "Google sign-in expired. Click 'Sign In / Switch Account' again.")
                    return
                svc = drive_sync.build_drive_service(creds)
                engine = drive_sync.DriveSyncEngine(svc, self.db)
                res = engine.sync(
                    Path(vault),
                    fid,
                    mode=mode,
                    ignore_patterns=patterns,
                    max_file_mb=max_mb,
                    dry_run=dry_run,
                    cancel_check=lambda: self._cancel_flag,
                    progress_cb=lambda cur, tot, rel: _safe_emit(relay.progress, cur, tot, rel),
                )
                _safe_emit(relay.done, res, "")
            except Exception as exc:
                _safe_emit(relay.done, None, str(exc))

        threading.Thread(target=_worker, daemon=True, name="velvet-drive-sync").start()

    def _on_progress(self, cur: int, tot: int, rel: str) -> None:
        pct = int(round(100.0 * cur / max(1, tot)))
        self.progress.setValue(pct)
        self.lbl_sync_msg.setText(f"[{cur}/{tot}] {rel}")

    def _on_sync_done(self, res, err: str) -> None:
        self._busy = False
        self.btn_dry.setEnabled(True)
        self.btn_sync_now.setEnabled(True)
        self.btn_cancel_sync.setEnabled(False)
        self.progress.setValue(100 if (res and res.ok) else 0)
        if err or not res:
            self.lbl_sync_msg.setText(f"Sync error: {err}")
            return
        self.lbl_sync_msg.setText(res.message)
        self._reload_logs()
        if res.dry_run and res.planned:
            preview = "\n".join(f"• [{a.action}] {a.rel_path} ({a.reason})" for a in res.planned[:25])
            if len(res.planned) > 25:
                preview += f"\n... and {len(res.planned) - 25} more."
            QMessageBox.information(self, "Dry-Run Sync Preview", f"{res.message}\n\n{preview}")
        else:
            self.sync_completed.emit(res)

    def _cancel_sync(self) -> None:
        self._cancel_flag = True
        self.lbl_sync_msg.setText("Stopping sync safely...")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._cancel_flag = True
        super().closeEvent(event)

    def _show_setup_guide(self) -> None:
        QMessageBox.information(
            self,
            "Google Drive OAuth Setup (Once Only)",
            "1. Open https://console.cloud.google.com and create a project (e.g. 'Velvet Storage').\n"
            "2. APIs & Services > Library > search 'Google Drive API' > Enable.\n"
            "3. Google Auth Platform > Branding & Audience (External) > add your Gmail under Test Users.\n"
            "4. Clients > Create Client > Application Type: Desktop app > Download JSON.\n"
            "5. Click 'Select credentials.json...' here, then 'Sign In / Switch Account' to pick your Google account!",
        )

    def _save_and_close(self) -> None:
        self._save_form_to_settings()
        self.accept()


# ===========================================================================
# 3. Morgana Companion Integration Dialog
# ===========================================================================
class MorganaBridgeDialog(QDialog):
    """Connect Velvet Storage <-> Morgana Companion (direct JSON sync + live HTTP bridge)."""

    vault_mutated = pyqtSignal()
    bridge_settings_changed = pyqtSignal()

    def __init__(
        self,
        settings: SettingsStore,
        bridge_server: morgana_bridge.VelvetBridgeServer | None,
        prefill_item: dict | None = None,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.bridge_server = bridge_server
        self.prefill_item = prefill_item
        self.ui_scale = ui_scale
        self._snapshot = morgana_bridge.MorganaSnapshot()

        self.setWindowTitle("Morgana Companion Link — Velvet Storage")
        self.resize(sp(740, ui_scale, 560), sp(620, ui_scale, 460))
        self._build_ui()
        self._reload_snapshot()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(sp(16, self.ui_scale), sp(14, self.ui_scale), sp(16, self.ui_scale), sp(14, self.ui_scale))
        lay.setSpacing(sp(10, self.ui_scale))

        hdr = QHBoxLayout()
        hdr.addWidget(VelvetEmblem(sp(28, self.ui_scale, 22)))
        ttl = QLabel("MORGANA COMPANION LINK")
        ttl.setObjectName("heading")
        hdr.addWidget(ttl)
        hdr.addStretch()
        self.badge_link = QLabel("UNLINKED")
        self.badge_link.setObjectName("badgeCrimson")
        hdr.addWidget(self.badge_link)
        lay.addLayout(hdr)
        lay.addWidget(VelvetDivider())

        # Folder link bar
        top_card = _card("velvetGoldCard")
        tc_lay = QVBoxLayout(top_card)
        tc_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        path_row = QHBoxLayout()
        self.edit_dir = QLineEdit(self.settings["morgana_data_dir"])
        self.edit_dir.setPlaceholderText("Path to Morgana Companion folder (containing tasks.json / notes.json)...")
        btn_auto = QPushButton("Auto-Detect")
        btn_auto.clicked.connect(self._auto_detect)
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_dir)
        btn_connect = QPushButton("Connect")
        btn_connect.setObjectName("primaryBtn")
        btn_connect.clicked.connect(self._apply_dir)
        path_row.addWidget(self.edit_dir, 1)
        path_row.addWidget(btn_auto)
        path_row.addWidget(btn_browse)
        path_row.addWidget(btn_connect)
        tc_lay.addLayout(path_row)

        self.lbl_summary = QLabel("Link your Morgana Companion folder to sync study tasks, notes, and Social Stats.")
        self.lbl_summary.setObjectName("muted")
        self.lbl_summary.setWordWrap(True)
        tc_lay.addWidget(self.lbl_summary)
        lay.addWidget(top_card)

        # Tabs
        self.tabs = QTabWidget()

        # --- Tab 1: Push to Morgana ---
        t_push = QWidget()
        tp_lay = QVBoxLayout(t_push)
        tp_lay.setSpacing(sp(10, self.ui_scale))

        task_card = _card()
        tf = QFormLayout(task_card)
        tf.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        default_title = ""
        if self.prefill_item:
            course = self.prefill_item.get("course") or ""
            fname = self.prefill_item.get("name") or ""
            default_title = f"Review [{course}] {fname}" if course else f"Review {fname}"
        self.edit_task_title = QLineEdit(default_title)
        self.edit_task_title.setPlaceholderText("e.g. Review JarKom Modul UAS / Kerjakan Tugas Basis Data")
        tf.addRow("Study Task Title:", self.edit_task_title)

        opt_row = QHBoxLayout()
        self.cmb_prio = QComboBox()
        self.cmb_prio.addItems(["normal", "high"])
        self.cmb_stat = QComboBox()
        self.cmb_stat.addItems(list(morgana_bridge.MORGANA_SOCIAL_STATS))
        self.chk_deadline = QCheckBox("Set Deadline")
        self.dt_deadline = QDateTimeEdit(QDateTime.currentDateTime().addDays(1))
        self.dt_deadline.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.dt_deadline.setEnabled(False)
        self.chk_deadline.toggled.connect(self.dt_deadline.setEnabled)
        opt_row.addWidget(QLabel("Priority:"))
        opt_row.addWidget(self.cmb_prio)
        opt_row.addWidget(QLabel("Stat:"))
        opt_row.addWidget(self.cmb_stat)
        opt_row.addWidget(self.chk_deadline)
        opt_row.addWidget(self.dt_deadline)
        tf.addRow("Options:", opt_row)

        btn_push_task = QPushButton("Send Study Task to Morgana")
        btn_push_task.setObjectName("morganaBtn")
        btn_push_task.clicked.connect(self._send_task)
        tf.addRow(btn_push_task)
        tp_lay.addWidget(task_card)

        xp_card = _card()
        xp_lay = QHBoxLayout(xp_card)
        xp_lay.setContentsMargins(sp(12, self.ui_scale), sp(10, self.ui_scale), sp(12, self.ui_scale), sp(10, self.ui_scale))
        self.edit_xp_act = QLineEdit(default_title or "Velvet Storage deep study session")
        self.cmb_xp_stat = QComboBox()
        self.cmb_xp_stat.addItems(list(morgana_bridge.MORGANA_SOCIAL_STATS))
        self.spin_xp = QSpinBox()
        self.spin_xp.setRange(1, 20)
        self.spin_xp.setValue(2)
        self.spin_xp.setPrefix("+")
        btn_xp = QPushButton("Award Social Stat XP")
        btn_xp.setObjectName("goldBtn")
        btn_xp.clicked.connect(self._award_xp)
        xp_lay.addWidget(self.edit_xp_act, 1)
        xp_lay.addWidget(self.cmb_xp_stat)
        xp_lay.addWidget(self.spin_xp)
        xp_lay.addWidget(btn_xp)
        tp_lay.addWidget(xp_card)

        self.lbl_push_res = QLabel("")
        self.lbl_push_res.setObjectName("muted")
        tp_lay.addWidget(self.lbl_push_res)
        tp_lay.addStretch()
        self.tabs.addTab(t_push, "Send to Morgana")

        # --- Tab 2: Promote Morgana Notes -> Velvet Vault ---
        t_pull = QWidget()
        pl_lay = QVBoxLayout(t_pull)
        pl_lay.setSpacing(sp(8, self.ui_scale))
        dest_row = QHBoxLayout()
        dest_row.addWidget(QLabel("Save into Vault Folder:"))
        self.cmb_dest_folder = QComboBox()
        self.cmb_dest_folder.setEditable(True)
        self._populate_vault_folders()
        dest_row.addWidget(self.cmb_dest_folder, 1)
        btn_promote = QPushButton("Promote Selected Note -> Vault (.md)")
        btn_promote.setObjectName("primaryBtn")
        btn_promote.clicked.connect(self._promote_note)
        dest_row.addWidget(btn_promote)
        pl_lay.addLayout(dest_row)

        self.morgana_notes_list = QListWidget()
        self.morgana_notes_list.setObjectName("vaultList")
        pl_lay.addWidget(self.morgana_notes_list, 1)
        self.tabs.addTab(t_pull, "Import Morgana Notes")

        # --- Tab 3: Live HTTP Bridge & AI Key Sync ---
        t_api = QWidget()
        api_lay = QVBoxLayout(t_api)
        api_lay.setSpacing(sp(10, self.ui_scale))

        self.chk_bridge = QCheckBox("Enable Local Loopback HTTP Bridge (127.0.0.1) for Morgana Companion")
        self.chk_bridge.setChecked(bool(self.settings["morgana_bridge_enabled"]))
        api_lay.addWidget(self.chk_bridge)

        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Loopback Port:"))
        self.spin_port = QSpinBox()
        self.spin_port.setRange(1024, 65535)
        self.spin_port.setValue(int(self.settings["morgana_bridge_port"]))
        port_row.addWidget(self.spin_port)
        self.lbl_bridge_status = QLabel("")
        self.lbl_bridge_status.setObjectName("badgeCobalt")
        port_row.addWidget(self.lbl_bridge_status)
        port_row.addStretch()
        api_lay.addLayout(port_row)

        self.api_info = QPlainTextEdit()
        self.api_info.setReadOnly(True)
        self.api_info.setMaximumHeight(sp(145, self.ui_scale, 110))
        api_lay.addWidget(self.api_info)

        api_btns = QHBoxLayout()
        btn_ping = QPushButton("Test Bridge Ping")
        btn_ping.clicked.connect(self._test_ping)
        btn_copy_cfg = QPushButton("Copy Connector JSON")
        btn_copy_cfg.clicked.connect(self._copy_connector_json)
        btn_import_ai = QPushButton("Import Gemini / AI Settings from Morgana")
        btn_import_ai.setObjectName("goldBtn")
        btn_import_ai.clicked.connect(self._import_morgana_ai)
        api_btns.addWidget(btn_ping)
        api_btns.addWidget(btn_copy_cfg)
        api_btns.addWidget(btn_import_ai)
        api_btns.addStretch()
        api_lay.addLayout(api_btns)
        api_lay.addStretch()
        self.tabs.addTab(t_api, "Live HTTP Bridge && AI")

        lay.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Save && Close")
        btn_close.setObjectName("goldBtn")
        btn_close.clicked.connect(self._save_and_close)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def _populate_vault_folders(self) -> None:
        self.cmb_dest_folder.clear()
        inbox = self.settings["notes_inbox_folder"] or "Velvet Notes"
        self.cmb_dest_folder.addItem(inbox)
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            for f in list_vault_folders(Path(vault), self.settings["ignore_patterns"])[:60]:
                if f != inbox:
                    self.cmb_dest_folder.addItem(f)

    def _auto_detect(self) -> None:
        found = morgana_bridge.auto_detect_morgana_dir(app_paths.app_dir())
        if found:
            self.edit_dir.setText(str(found))
            self._apply_dir()
        else:
            QMessageBox.information(
                self, "Morgana Not Auto-Detected",
                "Could not find Morgana Companion automatically. Use 'Browse...' to pick its folder.",
            )

    def _browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Morgana Companion Folder", self.edit_dir.text())
        if folder:
            self.edit_dir.setText(folder)
            self._apply_dir()

    def _apply_dir(self) -> None:
        folder = self.edit_dir.text().strip()
        if folder and not morgana_bridge.is_valid_morgana_dir(folder):
            QMessageBox.warning(
                self, "Invalid Morgana Folder",
                "This folder does not contain Morgana Companion files (tasks.json / notes.json / Morgana Companion.exe).",
            )
            return
        self.settings.set(morgana_data_dir=folder)
        self._reload_snapshot()

    def _reload_snapshot(self) -> None:
        self._snapshot = morgana_bridge.read_morgana_snapshot(self.settings["morgana_data_dir"])
        if self._snapshot.connected:
            state_txt = "CONNECTED (RUNNING)" if self._snapshot.morgana_running else "CONNECTED"
            self.badge_link.setText(state_txt)
            self.badge_link.setObjectName("badgeMint")
            stat_str = "  |  ".join(
                f"{k.title()} Lv.{self._snapshot.stat_levels.get(k, 1)} ({self._snapshot.stat_totals.get(k, 0)} pts)"
                for k in ("knowledge", "proficiency", "guts", "charm", "kindness")
            )
            note_warn = (
                "  (Note: Morgana is running; disk updates appear on Morgana reload/sync or via HTTP Bridge.)"
                if self._snapshot.morgana_running
                else ""
            )
            self.lbl_summary.setText(
                f"Pending Tasks: {len(self._snapshot.pending_tasks)}  ·  Active Notes: {len(self._snapshot.active_notes)}{note_warn}\n{stat_str}"
            )
        else:
            self.badge_link.setText("UNLINKED")
            self.badge_link.setObjectName("badgeCrimson")
            self.lbl_summary.setText("Point to your Morgana Companion folder to sync Study Tasks, Notes, and Social Stats.")
        self.badge_link.style().unpolish(self.badge_link)
        self.badge_link.style().polish(self.badge_link)

        # Populate Morgana Notes tab
        self.morgana_notes_list.clear()
        for n in self._snapshot.active_notes:
            title = n.get("title") or "(Untitled)"
            cat = n.get("category") or "Personal"
            preview = (n.get("content") or "").replace("\n", " ")[:90]
            item = QListWidgetItem(f"[{cat}] {title}\n{preview}")
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.morgana_notes_list.addItem(item)

        # Bridge info
        running = bool(self.bridge_server and self.bridge_server.running)
        port = self.bridge_server.port if running and self.bridge_server else int(self.settings["morgana_bridge_port"])
        self.lbl_bridge_status.setText(f"ONLINE :{port}" if running else "STOPPED")
        self.api_info.setPlainText(
            f"Base URL : http://127.0.0.1:{port}\n"
            f"Header   : X-Velvet-Token: (stored locally in bridge_info.json)\n"
            f"Endpoints:\n"
            f"  GET  /api/ping                  — health check\n"
            f"  GET  /api/search?q=<query>      — instant FTS5 vault search\n"
            f"  GET  /api/courses               — detected Semesters & Courses\n"
            f"  POST /api/capture               — create Markdown note in Vault\n"
            f"  POST /api/open                  — focus/open a file in Velvet Storage"
        )

    def _send_task(self) -> None:
        dl = self.dt_deadline.dateTime().toPyDateTime() if self.chk_deadline.isChecked() else None
        task, err = morgana_bridge.push_task_to_morgana(
            self.settings["morgana_data_dir"],
            self.edit_task_title.text(),
            priority=self.cmb_prio.currentText(),
            deadline=dl,
            stat=self.cmb_stat.currentText(),
        )
        if err or not task:
            QMessageBox.warning(self, "Send Task Failed", err or "Could not write to Morgana.")
            return
        self.lbl_push_res.setText(f"Added task '{task['title']}' to Morgana Companion!")
        self.edit_task_title.clear()
        self._reload_snapshot()

    def _award_xp(self) -> None:
        entry, err = morgana_bridge.award_morgana_stat(
            self.settings["morgana_data_dir"],
            stat=self.cmb_xp_stat.currentText(),
            activity=self.edit_xp_act.text(),
            points=int(self.spin_xp.value()),
            ref_id=self.prefill_item.get("rel_path", "") if self.prefill_item else "",
        )
        if err or not entry:
            QMessageBox.warning(self, "Award XP Failed", err or "Could not log Social Stat.")
            return
        self.lbl_push_res.setText(f"Logged +{entry['points']} {entry['stat'].title()} in Morgana Companion!")
        self._reload_snapshot()

    def _promote_note(self) -> None:
        cur = self.morgana_notes_list.currentItem()
        if not cur:
            QMessageBox.information(self, "Select a Note", "Select a Morgana note to promote into your Velvet Vault.")
            return
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            QMessageBox.warning(self, "No Active Vault", "Open a local vault folder first.")
            return
        note = cur.data(Qt.ItemDataRole.UserRole)
        folder = self.cmb_dest_folder.currentText().strip() or "Velvet Notes"
        created, err = morgana_bridge.promote_morgana_note_to_vault(note, Path(vault), folder)
        if err or not created:
            QMessageBox.warning(self, "Promote Failed", err or "Failed to create Markdown note.")
            return
        self.vault_mutated.emit()
        QMessageBox.information(self, "Promoted to Velvet Vault", f"Saved permanent note:\n{created}")

    def _test_ping(self) -> None:
        port = self.bridge_server.port if (self.bridge_server and self.bridge_server.running) else int(self.spin_port.value())
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            QMessageBox.information(self, "Bridge Online", f"Velvet Bridge responded OK:\n{json.dumps(data, indent=2)}")
        except Exception as exc:
            QMessageBox.warning(self, "Bridge Unreachable", f"Could not reach 127.0.0.1:{port}:\n{exc}")

    def _copy_connector_json(self) -> None:
        port = self.bridge_server.port if (self.bridge_server and self.bridge_server.running) else int(self.spin_port.value())
        payload = json.dumps({
            "url": f"http://127.0.0.1:{port}",
            "token": self.settings["morgana_bridge_token"],
        }, indent=2)
        cb = QApplication.clipboard()
        if cb:
            cb.setText(payload)
        QMessageBox.information(self, "Copied", "Connector JSON copied to clipboard.")

    def _import_morgana_ai(self) -> None:
        cfg = morgana_bridge.read_morgana_ai_config(self.settings["morgana_data_dir"])
        if not cfg or (not cfg["ai_api_key"] and cfg["ai_provider"] == "gemini"):
            QMessageBox.information(
                self, "No AI Key Found",
                "No Gemini/OpenAI key was found in Morgana's settings.json.",
            )
            return
        self.settings.set(
            ai_enabled=True,
            ai_provider=cfg["ai_provider"],
            ai_model=cfg["ai_model"],
            ai_endpoint=cfg["ai_endpoint"],
            ai_api_key=cfg["ai_api_key"],
        )
        QMessageBox.information(
            self, "AI Settings Imported",
            f"Imported AI provider ({cfg['ai_provider']} / {cfg['ai_model']}) from Morgana Companion!",
        )

    def _save_and_close(self) -> None:
        self.settings.set(
            morgana_bridge_enabled=self.chk_bridge.isChecked(),
            morgana_bridge_port=int(self.spin_port.value()),
        )
        self.bridge_settings_changed.emit()
        self.accept()


# ===========================================================================
# 4. Quick Second Brain Capture Dialog
# ===========================================================================
class QuickCaptureDialog(QDialog):
    """Rapidly capture a Markdown note/snippet into any Course or Inbox folder."""

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        default_folder: str = "",
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self.ui_scale = ui_scale
        self.created_rel_path = ""

        self.setWindowTitle("Quick Capture — Velvet Storage")
        self.resize(sp(560, ui_scale, 420), sp(440, ui_scale, 340))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(sp(16, ui_scale), sp(14, ui_scale), sp(16, ui_scale), sp(14, ui_scale))
        lay.setSpacing(sp(9, ui_scale))

        ttl = QLabel("VELVET QUICK CAPTURE")
        ttl.setObjectName("heading")
        lay.addWidget(ttl)

        form = QFormLayout()
        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText("Note title (e.g. Rangkuman Routing OSPF / Ide Project)")
        form.addRow("Title:", self.edit_title)

        self.cmb_folder = QComboBox()
        self.cmb_folder.setEditable(True)
        inbox = settings["notes_inbox_folder"] or "Velvet Notes"
        vault = settings["vault_path"]
        folders = [inbox]
        if vault and Path(vault).is_dir():
            for f in list_vault_folders(Path(vault), settings["ignore_patterns"]):
                if f not in folders:
                    folders.append(f)
        self.cmb_folder.addItems(folders)
        if default_folder:
            self.cmb_folder.setCurrentText(default_folder)
        form.addRow("Folder / Course:", self.cmb_folder)

        meta_row = QHBoxLayout()
        self.cmb_para = QComboBox()
        self.cmb_para.addItems(["(None)", "Project", "Area", "Resource", "Archive"])
        self.edit_tags = QLineEdit()
        self.edit_tags.setPlaceholderText("tags: uas, penting, rangkuman")
        meta_row.addWidget(self.cmb_para)
        meta_row.addWidget(self.edit_tags, 1)
        form.addRow("PARA & Tags:", meta_row)
        lay.addLayout(form)

        self.edit_body = QPlainTextEdit()
        self.edit_body.setPlaceholderText("Write key takeaways, links, commands, or lecture notes in Markdown...")
        lay.addWidget(self.edit_body, 1)

        self.chk_morgana_task = QCheckBox("Also add a follow-up Study Task in Morgana Companion")
        self.chk_morgana_task.setEnabled(morgana_bridge.is_valid_morgana_dir(settings["morgana_data_dir"]))
        lay.addWidget(self.chk_morgana_task)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Capture to Vault")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        lay.addLayout(btn_row)

    def _save(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            QMessageBox.warning(self, "No Vault", "Please open a local vault folder first.")
            return
        title = self.edit_title.text().strip() or f"Capture {datetime.now().strftime('%Y-%m-%d %H-%M')}"
        folder = self.cmb_folder.currentText().strip() or self.settings["notes_inbox_folder"] or "Velvet Notes"
        tags = [t.strip() for t in self.edit_tags.text().replace("#", "").split(",") if t.strip()]
        body = self.edit_body.toPlainText().strip()
        full_md = f"# {title}\n\n{body}\n" if body else ""

        created, err = create_markdown_note(Path(vault), folder, title, full_md, tags=tags)
        if err or created is None:
            QMessageBox.warning(self, "Capture Failed", err or "Could not save note.")
            return
        rel = created.relative_to(Path(vault).resolve()).as_posix()
        para = self.cmb_para.currentText()
        self.db.set_overlay(
            rel,
            para_bucket="" if para == "(None)" else para,
            tags=tags,
        )
        if self.chk_morgana_task.isChecked():
            morgana_bridge.push_task_to_morgana(
                self.settings["morgana_data_dir"],
                f"Review note: {title}",
                stat="knowledge",
            )
        self.created_rel_path = rel
        self.accept()


# ===========================================================================
# 5. AI Velvet Compendium Q&A Dialog
# ===========================================================================
class AskVaultDialog(QDialog):
    """Ask natural-language questions grounded in your entire indexed Second Brain vault."""

    open_file_requested = pyqtSignal(str)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self.ui_scale = ui_scale
        self._relays: list[_SignalRelay] = []

        self.setWindowTitle("Velvet Compendium — Ask Your Vault")
        self.resize(sp(680, ui_scale, 500), sp(560, ui_scale, 420))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(sp(16, ui_scale), sp(14, ui_scale), sp(16, ui_scale), sp(14, ui_scale))
        lay.setSpacing(sp(10, ui_scale))

        ttl = QLabel("ASK YOUR SECOND BRAIN (AI COMPENDIUM)")
        ttl.setObjectName("heading")
        lay.addWidget(ttl)

        q_row = QHBoxLayout()
        self.edit_q = QLineEdit()
        self.edit_q.setPlaceholderText("Ask anything from your notes, PDFs, or slides (e.g. Apa beda TCP dan UDP di JarKom?)")
        self.edit_q.returnPressed.connect(self._ask)
        self.btn_ask = QPushButton("Ask Compendium")
        self.btn_ask.setObjectName("primaryBtn")
        self.btn_ask.clicked.connect(self._ask)
        q_row.addWidget(self.edit_q, 1)
        q_row.addWidget(self.btn_ask)
        lay.addLayout(q_row)

        self.ans_view = QTextBrowser()
        self.ans_view.setOpenExternalLinks(False)
        self.ans_view.setPlaceholderText(
            "Grounded answers with citations from your indexed PDFs, Office files, code, and Markdown notes will appear here."
        )
        lay.addWidget(self.ans_view, 1)

        src_lbl = QLabel("REFERENCED VAULT SOURCES (DOUBLE-CLICK TO OPEN)")
        src_lbl.setObjectName("sectionLabel")
        lay.addWidget(src_lbl)
        self.sources_list = QListWidget()
        self.sources_list.setMaximumHeight(sp(115, ui_scale, 85))
        self.sources_list.itemDoubleClicked.connect(self._open_source)
        lay.addWidget(self.sources_list)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("muted")
        lay.addWidget(self.lbl_status)

    def _ai_config(self) -> ai_service.AIConfig:
        return ai_service.AIConfig(
            enabled=bool(self.settings["ai_enabled"]),
            provider=str(self.settings["ai_provider"]),
            api_key=str(self.settings["ai_api_key"]),
            model=str(self.settings["ai_model"]),
            endpoint=str(self.settings["ai_endpoint"]),
        )

    def _ask(self) -> None:
        q = self.edit_q.text().strip()
        if not q:
            return
        cfg = self._ai_config()
        if not cfg.is_ready():
            QMessageBox.information(
                self, "AI Not Configured",
                "Enable AI Compendium and add your Gemini API key (or import it from Morgana) in Settings first.",
            )
            return
        self.btn_ask.setEnabled(False)
        self.lbl_status.setText("Searching vault index and consulting Velvet Compendium...")
        self.sources_list.clear()

        def _done(res, err) -> None:
            self.btn_ask.setEnabled(True)
            if err or not res:
                self.lbl_status.setText(f"Error: {err}")
                return
            if not res.ok:
                self.lbl_status.setText(res.error)
                self.ans_view.setPlainText(res.error)
                return
            self.ans_view.setMarkdown(res.text)
            for rp in res.citations:
                self.sources_list.addItem(rp)
            self.lbl_status.setText(f"Answered using {len(res.citations)} indexed source(s).")

        _run_bg(self, lambda: ai_service.ask_vault(q, self.db, cfg), _done, self._relays)

    def _open_source(self, item: QListWidgetItem) -> None:
        self.open_file_requested.emit(item.text())
        self.accept()


# ===========================================================================
# 6. Settings Dialog
# ===========================================================================
class SettingsDialog(QDialog):
    """Vault, AI Compendium, Ignore rules, Windows autostart & live UI Scale settings."""

    settings_saved = pyqtSignal()

    def __init__(self, settings: SettingsStore, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.ui_scale = ui_scale

        self.setWindowTitle("Settings — Velvet Storage")
        self.resize(sp(640, ui_scale, 480), sp(580, ui_scale, 440))
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(sp(16, self.ui_scale), sp(14, self.ui_scale), sp(16, self.ui_scale), sp(14, self.ui_scale))
        lay.setSpacing(sp(10, self.ui_scale))

        ttl = QLabel("VELVET STORAGE SETTINGS")
        ttl.setObjectName("heading")
        lay.addWidget(ttl)
        lay.addWidget(VelvetDivider())

        tabs = QTabWidget()

        # --- Tab 1: Vault & Windows ---
        t_gen = QWidget()
        gf = QFormLayout(t_gen)
        gf.setContentsMargins(sp(12, self.ui_scale), sp(12, self.ui_scale), sp(12, self.ui_scale), sp(12, self.ui_scale))
        gf.setSpacing(sp(10, self.ui_scale))

        v_row = QHBoxLayout()
        self.edit_vault = QLineEdit(self.settings["vault_path"])
        btn_v = QPushButton("Browse...")
        btn_v.clicked.connect(self._browse_vault)
        v_row.addWidget(self.edit_vault, 1)
        v_row.addWidget(btn_v)
        gf.addRow("Local Vault Folder:", v_row)

        self.edit_inbox = QLineEdit(self.settings["notes_inbox_folder"])
        gf.addRow("Quick Notes Folder:", self.edit_inbox)

        self.edit_ignore = QLineEdit(", ".join(self.settings["ignore_patterns"]))
        gf.addRow("Ignore Patterns:", self.edit_ignore)

        self.spin_scan = QSpinBox()
        self.spin_scan.setRange(15, 3600)
        self.spin_scan.setSuffix(" sec")
        self.spin_scan.setValue(int(self.settings["auto_index_interval_sec"]))
        gf.addRow("Auto Re-Index Every:", self.spin_scan)

        self.cmb_scale = QComboBox()
        for sc in UI_SCALE_PRESETS:
            self.cmb_scale.addItem(f"{sc}%", sc)
        cur_sc = int(self.settings["ui_scale"])
        idx = self.cmb_scale.findData(cur_sc)
        if idx >= 0:
            self.cmb_scale.setCurrentIndex(idx)
        gf.addRow("UI Scale:", self.cmb_scale)

        self.chk_tray = QCheckBox("Minimize to Windows system tray (keeps Drive Sync && Morgana Bridge alive)")
        self.chk_tray.setChecked(bool(self.settings["minimize_to_tray"]))
        gf.addRow(self.chk_tray)

        self.chk_autostart = QCheckBox("Start Velvet Storage automatically with Windows")
        self.chk_autostart.setChecked(bool(self.settings["start_with_windows"]))
        gf.addRow(self.chk_autostart)

        self.chk_xp = QCheckBox("Automatically award +Knowledge XP in Morgana when distilling notes")
        self.chk_xp.setChecked(bool(self.settings["morgana_auto_reward_xp"]))
        gf.addRow(self.chk_xp)

        tabs.addTab(t_gen, "Vault && Windows")

        # --- Tab 2: AI Compendium ---
        t_ai = QWidget()
        af = QFormLayout(t_ai)
        af.setContentsMargins(sp(12, self.ui_scale), sp(12, self.ui_scale), sp(12, self.ui_scale), sp(12, self.ui_scale))
        af.setSpacing(sp(10, self.ui_scale))

        self.chk_ai = QCheckBox("Enable Opt-In AI Compendium (Ask Vault, Summarize PDF/Notes, Study Quiz)")
        self.chk_ai.setChecked(bool(self.settings["ai_enabled"]))
        af.addRow(self.chk_ai)

        self.cmb_provider = QComboBox()
        self.cmb_provider.addItem("Google Gemini (AI Studio)", "gemini")
        self.cmb_provider.addItem("OpenAI-Compatible (Ollama / LM Studio / OpenAI)", "openai")
        self.cmb_provider.setCurrentIndex(0 if self.settings["ai_provider"] == "gemini" else 1)
        af.addRow("Provider:", self.cmb_provider)

        self.edit_key = QLineEdit(self.settings["ai_api_key"])
        self.edit_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_key.setPlaceholderText("Paste Gemini or OpenAI API key (stored locally only)")
        af.addRow("API Key:", self.edit_key)

        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.addItems(list(GEMINI_MODELS))
        self.cmb_model.setCurrentText(self.settings["ai_model"])
        af.addRow("Model:", self.cmb_model)

        self.edit_ep = QLineEdit(self.settings["ai_endpoint"])
        af.addRow("OpenAI Endpoint:", self.edit_ep)

        btn_imp = QPushButton("Import AI Config from Linked Morgana Companion")
        btn_imp.setObjectName("goldBtn")
        btn_imp.clicked.connect(self._import_from_morgana)
        af.addRow(btn_imp)

        tabs.addTab(t_ai, "AI Compendium")
        lay.addWidget(tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save Settings")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(self._save)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_save)
        lay.addLayout(foot)

    def _browse_vault(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Local Vault Folder", self.edit_vault.text())
        if folder:
            self.edit_vault.setText(folder)

    def _import_from_morgana(self) -> None:
        cfg = morgana_bridge.read_morgana_ai_config(self.settings["morgana_data_dir"])
        if not cfg:
            QMessageBox.information(
                self, "Morgana Not Linked",
                "Link your Morgana Companion folder first via the 'Morgana' button.",
            )
            return
        self.chk_ai.setChecked(True)
        self.cmb_provider.setCurrentIndex(0 if cfg["ai_provider"] == "gemini" else 1)
        self.cmb_model.setCurrentText(cfg["ai_model"])
        self.edit_ep.setText(cfg["ai_endpoint"])
        self.edit_key.setText(cfg["ai_api_key"])

    def _save(self) -> None:
        patterns = [p.strip() for p in self.edit_ignore.text().split(",") if p.strip()]
        vault = self.edit_vault.text().strip()
        if vault:
            self.settings.record_recent_vault(vault)
        want_auto = self.chk_autostart.isChecked()
        if want_auto != bool(self.settings["start_with_windows"]):
            app_paths.set_windows_autostart(want_auto)

        self.settings.set(
            notes_inbox_folder=self.edit_inbox.text().strip() or "Velvet Notes",
            ignore_patterns=patterns,
            auto_index_interval_sec=int(self.spin_scan.value()),
            ui_scale=int(self.cmb_scale.currentData() or 100),
            minimize_to_tray=self.chk_tray.isChecked(),
            start_with_windows=want_auto,
            morgana_auto_reward_xp=self.chk_xp.isChecked(),
            ai_enabled=self.chk_ai.isChecked(),
            ai_provider=str(self.cmb_provider.currentData() or "gemini"),
            ai_api_key=self.edit_key.text().strip(),
            ai_model=self.cmb_model.currentText().strip() or "gemini-2.5-flash",
            ai_endpoint=self.edit_ep.text().strip(),
        )
        self.settings_saved.emit()
        self.accept()
