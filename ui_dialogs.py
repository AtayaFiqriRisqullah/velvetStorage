# -*- coding: utf-8 -*-
"""Persona 3 Reload animated dialogs for Velvet Storage:
  * DriveFolderPickerDialog — browse & create remote Google Drive folders
  * DriveSyncDialog         — user Google Account picker, folder binding, auto-sync rules & logs
  * MorganaBridgeDialog     — direct Morgana Companion sync + live loopback HTTP bridge
  * QuickCaptureDialog      — instant Second Brain capture into any course/folder
  * AskVaultDialog          — AI RAG Q&A across indexed notes, PDFs, and Office docs
  * SettingsDialog          — vault, ignore rules, UI SFX, AI, Windows autostart & live UI scale
"""
from __future__ import annotations

import json
import shutil
import threading
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QDateTime, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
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
    QScrollArea,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import ai_service
import app_paths
import audio_manager
import auto_organizer
import drive_sync
import morgana_bridge
import vault_tools
from indexer import create_markdown_note, list_vault_folders, resolve_safe_vault_path
from preview_widgets import copy_file_to_clipboard
from settings_store import (
    FILE_FILTER_LABELS,
    FILE_FILTER_PROFILES,
    GEMINI_MODELS,
    SettingsStore,
    UI_SCALE_PRESETS,
)
from theme import sp
from vault_db import VaultDB
from velvet_widgets import (
    VelvetCheckBox,
    VelvetComboBox,
    VelvetDateTimeEdit,
    VelvetFluidButton,
    VelvetFluidDialog,
    VelvetSpinBox,
)


class _SignalRelay(QObject):
    done = pyqtSignal(object, str)
    progress = pyqtSignal(int, int, str)


def _safe_emit(sig, *args) -> None:
    try:
        sig.emit(*args)
    except RuntimeError:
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
class DriveFolderPickerDialog(VelvetFluidDialog):
    """Browse the connected Google Account's Drive folders, create folders, and choose target."""

    def __init__(self, service, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__("DRIVE FOLDER PICKER", QSize(590, 500), ui_scale, parent)
        self.service = service
        self.selected_folder_id = ""
        self.selected_folder_path = ""
        self._stack: list[tuple[str, str]] = [("root", "My Drive")]
        self._relays: list[_SignalRelay] = []
        self._current_items: list[drive_sync.DriveFolderItem] = []
        self._build_ui()
        self._load_current()

    def _build_ui(self) -> None:
        sc = self.ui_scale
        nav_row = QHBoxLayout()
        self.btn_up = VelvetFluidButton("Up", variant="soft", icon="up", scale=sc)
        self.btn_up.clicked.connect(self._go_up)
        self.lbl_path = QLabel("My Drive")
        self.lbl_path.setObjectName("badgeCobalt")
        self.btn_new = VelvetFluidButton("New Folder", variant="gold", icon="plus", scale=sc)
        self.btn_new.clicked.connect(self._create_folder)
        nav_row.addWidget(self.btn_up)
        nav_row.addWidget(self.lbl_path, 1)
        nav_row.addWidget(self.btn_new)
        self.body.addLayout(nav_row)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter folders in current directory...")
        self.search_edit.textChanged.connect(self._apply_filter)
        self.body.addWidget(self.search_edit)

        self.folder_list = QListWidget()
        self.folder_list.itemDoubleClicked.connect(self._enter_item)
        self.body.addWidget(self.folder_list, 1)

        self.lbl_status = QLabel("Loading Drive folders...")
        self.lbl_status.setObjectName("muted")
        self.body.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        btn_cancel = VelvetFluidButton("Cancel", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        self.btn_select_hi = VelvetFluidButton("Select Highlighted", variant="gold", icon="check", scale=sc)
        self.btn_select_hi.clicked.connect(self._select_highlighted)
        self.btn_select_cur = VelvetFluidButton("Select Current Folder", variant="primary", icon="folder", scale=sc)
        self.btn_select_cur.clicked.connect(self._select_current)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_select_hi)
        btn_row.addWidget(self.btn_select_cur)
        self.body.addLayout(btn_row)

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
                self.notify(f"Drive error: {err}", tone="err")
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

        def _done(_res, err) -> None:
            if err:
                self.notify(f"Create folder failed: {err}", tone="err")
                self.lbl_status.setText(f"Error: {err}")
                return
            self.notify(f"Created '{name.strip()}' on Google Drive", tone="ok")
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
def _fmt_backup_size(nbytes: int) -> str:
    n = max(0, int(nbytes or 0))
    if n >= 1024 * 1024 * 1024:
        return f"{n / (1024 ** 3):.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / (1024 ** 2):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


class DriveSyncDialog(VelvetFluidDialog):
    """Manage user Google Account sign-in, remote target folder, selective local folder backup, auto-sync schedule & manual runs."""

    sync_completed = pyqtSignal(object)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        data_dir: Path,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("SINKRONISASI GOOGLE DRIVE", QSize(780, 780), ui_scale, parent, accent_badge="BELUM TERHUBUNG")
        self.settings = settings
        self.db = db
        self.data_dir = Path(data_dir)
        self._relays: list[_SignalRelay] = []
        self._busy = False
        self._cancel_flag = False
        self._populating_folders = False
        self._build_ui()
        self._refresh_state()

    def _token_path(self) -> Path:
        return self.data_dir / "drive_token.json"

    def _build_ui(self) -> None:
        sc = self.ui_scale
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("scrollViewport")
        body_w = QWidget()
        body_w.setObjectName("scrollBody")
        lay = QVBoxLayout(body_w)
        lay.setContentsMargins(0, 0, sp(4, sc), 0)
        lay.setSpacing(sp(9, sc))

        # --- Step 1: Google Account Card ---
        c1 = _card("velvetGoldCard")
        c1_lay = QVBoxLayout(c1)
        c1_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        l1 = QLabel("1. AKUN GOOGLE")
        l1.setObjectName("sectionLabel")
        c1_lay.addWidget(l1)

        self.lbl_account = QLabel("Belum ada akun Google yang terhubung.")
        self.lbl_creds = QLabel("")
        self.lbl_creds.setObjectName("muted")
        c1_lay.addWidget(self.lbl_account)
        c1_lay.addWidget(self.lbl_creds)

        acc_btns = QHBoxLayout()
        self.btn_pick_creds = VelvetFluidButton("Pilih credentials.json...", variant="soft", icon="folder", scale=sc)
        self.btn_pick_creds.clicked.connect(self._pick_credentials)
        self.btn_signin = VelvetFluidButton("Masuk / Ganti Akun", variant="primary", icon="cloud", scale=sc)
        self.btn_signin.clicked.connect(self._sign_in_account)
        self.btn_signout = VelvetFluidButton("Putuskan Akun", variant="danger", scale=sc)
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
        c2_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        l2 = QLabel("2. FOLDER TUJUAN DI GOOGLE DRIVE")
        l2.setObjectName("sectionLabel")
        c2_lay.addWidget(l2)

        f_row = QHBoxLayout()
        self.lbl_folder = QLabel("Belum dipilih")
        self.btn_pick_folder = VelvetFluidButton("Pilih Folder Drive...", variant="gold", icon="folder", scale=sc)
        self.btn_pick_folder.clicked.connect(self._choose_drive_folder)
        f_row.addWidget(self.lbl_folder, 1)
        f_row.addWidget(self.btn_pick_folder)
        c2_lay.addLayout(f_row)

        self.lbl_local_bind = QLabel(f"Vault Lokal: {self.settings['vault_path'] or '(Pilih folder lokal terlebih dahulu)'}")
        self.lbl_local_bind.setObjectName("muted")
        c2_lay.addWidget(self.lbl_local_bind)
        lay.addWidget(c2)

        # --- Step 3: Selective Local Folder Backup ---
        c_sel = _card()
        cs_lay = QVBoxLayout(c_sel)
        cs_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        cs_lay.setSpacing(sp(6, sc))
        lsel = QLabel("3. PILIH FOLDER LOKAL UNTUK BACKUP KE DRIVE")
        lsel.setObjectName("sectionLabel")
        cs_lay.addWidget(lsel)

        saved_folders = list(self.settings["drive_sync_folders"] or [])
        self.chk_backup_all = VelvetCheckBox("Backup semua folder di Vault (Default — seluruh isi Vault)", scale=sc)
        self.chk_backup_all.setChecked(len(saved_folders) == 0)
        self.chk_backup_all.toggled.connect(self._on_backup_all_toggled)
        cs_lay.addWidget(self.chk_backup_all)

        sel_ctrl = QHBoxLayout()
        sel_ctrl.setSpacing(sp(6, sc))
        self.btn_sel_all_folders = VelvetFluidButton("Pilih Semua", variant="soft", scale=sc)
        self.btn_sel_all_folders.clicked.connect(lambda: self._set_all_folder_checks(True))
        self.btn_clear_folders = VelvetFluidButton("Kosongkan", variant="soft", scale=sc)
        self.btn_clear_folders.clicked.connect(lambda: self._set_all_folder_checks(False))
        self.btn_refresh_folders = VelvetFluidButton("Segarkan Daftar", variant="soft", icon="refresh", scale=sc)
        self.btn_refresh_folders.clicked.connect(lambda: self._populate_backup_folders(preserve_ui_checks=True))
        sel_ctrl.addWidget(self.btn_sel_all_folders)
        sel_ctrl.addWidget(self.btn_clear_folders)
        sel_ctrl.addWidget(self.btn_refresh_folders)
        sel_ctrl.addStretch()
        cs_lay.addLayout(sel_ctrl)

        self.folder_backup_list = QListWidget()
        self.folder_backup_list.setMinimumHeight(sp(134, sc, 110))
        self.folder_backup_list.setMaximumHeight(sp(185, sc, 145))
        self.folder_backup_list.setStyleSheet(
            """
            QListWidget {
                background: #041029;
                border: 1px solid #14428A;
                border-radius: 10px;
                padding: 4px;
                color: #F0FAFF;
            }
            QListWidget::item {
                padding: 5px 8px;
                border-radius: 6px;
            }
            QListWidget::item:hover {
                background: #0D2E6B;
            }
            QListWidget::item:selected {
                background: #14428A;
                color: #77FEFC;
            }
            QListWidget::indicator {
                width: 15px;
                height: 15px;
                border: 1.5px solid #2EA9E8;
                border-radius: 4px;
                background: #071D4E;
            }
            QListWidget::indicator:hover {
                border-color: #77FEFC;
            }
            QListWidget::indicator:checked {
                background: #16CFFB;
                border-color: #77FEFC;
            }
            QListWidget:disabled {
                color: #5C83B0;
                background: #030C20;
            }
            QListWidget::indicator:disabled {
                border-color: #1A3A6E;
                background: #05122B;
            }
            """
        )
        self.folder_backup_list.itemChanged.connect(lambda _item: self._update_backup_folder_summary())
        cs_lay.addWidget(self.folder_backup_list)

        self.lbl_folder_summary = QLabel("")
        self.lbl_folder_summary.setWordWrap(True)
        self.lbl_folder_summary.setObjectName("muted")
        cs_lay.addWidget(self.lbl_folder_summary)

        tip_sel = QLabel(
            "Tips: Memilih folder induk otomatis mencakup subfolder di dalamnya. "
            "Folder yang tidak dicentang tetap aman (tidak disentuh & tidak dihapus)."
        )
        tip_sel.setWordWrap(True)
        tip_sel.setObjectName("muted")
        cs_lay.addWidget(tip_sel)
        lay.addWidget(c_sel)

        # --- Step 4: Auto-Sync Rules ---
        c3 = _card()
        c3_lay = QFormLayout(c3)
        c3_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        c3_lay.setSpacing(sp(7, sc))
        l3 = QLabel("4. ATURAN SINKRONISASI OTOMATIS")
        l3.setObjectName("sectionLabel")
        c3_lay.addRow(l3)

        self.chk_auto = VelvetCheckBox("Aktifkan sinkronisasi latar belakang otomatis ke Google Drive", scale=sc)
        self.chk_auto.setChecked(bool(self.settings["drive_sync_enabled"]))
        c3_lay.addRow(self.chk_auto)

        self.cmb_mode = VelvetComboBox()
        self.cmb_mode.addItem("Dua Arah (Aman dari Konflik — simpan salinan bila bentrok)", "two_way")
        self.cmb_mode.addItem("Upload Saja (Backup Lokal -> Google Drive)", "upload_only")
        self.cmb_mode.setCurrentIndex(0 if self.settings["drive_sync_mode"] == "two_way" else 1)
        c3_lay.addRow("Mode Sync:", self.cmb_mode)

        self.spin_interval = VelvetSpinBox()
        self.spin_interval.setRange(1, 120)
        self.spin_interval.setSuffix(" menit")
        self.spin_interval.setValue(int(self.settings["drive_sync_interval_min"]))
        c3_lay.addRow("Interval Auto-Sync:", self.spin_interval)

        self.spin_max_mb = VelvetSpinBox()
        self.spin_max_mb.setRange(1, 2048)
        self.spin_max_mb.setSuffix(" MB")
        self.spin_max_mb.setValue(int(self.settings["max_sync_file_mb"]))
        c3_lay.addRow("Maks Ukuran File:", self.spin_max_mb)

        self.edit_ignore = QLineEdit(", ".join(self.settings["ignore_patterns"]))
        self.edit_ignore.setToolTip("Pola file yang diabaikan saat indexing & sync Drive (pisahkan koma, mis. *.exe, ~$*, .git)")
        c3_lay.addRow("Pola Abaikan:", self.edit_ignore)
        lay.addWidget(c3)

        # --- Step 5: Actions, Progress & Log ---
        c4 = _card()
        c4_lay = QVBoxLayout(c4)
        c4_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        l4 = QLabel("5. KONTROL SINKRONISASI & LOG AKTIVITAS")
        l4.setObjectName("sectionLabel")
        c4_lay.addWidget(l4)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.lbl_sync_msg = QLabel("Siap.")
        self.lbl_sync_msg.setObjectName("muted")
        c4_lay.addWidget(self.progress)
        c4_lay.addWidget(self.lbl_sync_msg)

        act_row = QHBoxLayout()
        self.btn_dry = VelvetFluidButton("Pratinjau Perubahan (Dry Run)", variant="soft", scale=sc)
        self.btn_dry.clicked.connect(lambda: self._run_sync(dry_run=True))
        self.btn_sync_now = VelvetFluidButton("Sync Sekarang", variant="primary", icon="refresh", scale=sc)
        self.btn_sync_now.clicked.connect(lambda: self._run_sync(dry_run=False))
        self.btn_cancel_sync = VelvetFluidButton("Hentikan", variant="danger", scale=sc)
        self.btn_cancel_sync.setEnabled(False)
        self.btn_cancel_sync.clicked.connect(self._cancel_sync)
        act_row.addWidget(self.btn_dry)
        act_row.addWidget(self.btn_sync_now)
        act_row.addWidget(self.btn_cancel_sync)
        act_row.addStretch()
        c4_lay.addLayout(act_row)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(sp(92, sc, 72))
        c4_lay.addWidget(self.log_box)
        lay.addWidget(c4)

        scroll.setWidget(body_w)
        self.body.addWidget(scroll, 1)

        foot = QHBoxLayout()
        btn_guide = VelvetFluidButton("Panduan OAuth", variant="soft", scale=sc)
        btn_guide.clicked.connect(self._show_setup_guide)
        btn_save = VelvetFluidButton("Simpan & Tutup", variant="gold", icon="check", scale=sc)
        btn_save.clicked.connect(self._save_and_close)
        foot.addWidget(btn_guide)
        foot.addStretch()
        foot.addWidget(btn_save)
        self.body.addLayout(foot)

        self._populate_backup_folders(preserve_ui_checks=False)
        self._on_backup_all_toggled(self.chk_backup_all.isChecked())

    def _populate_backup_folders(self, *, preserve_ui_checks: bool = False) -> None:
        if preserve_ui_checks:
            checked_set = set(self._checked_folder_rels())
        else:
            checked_set = set(self.settings["drive_sync_folders"] or [])

        self._populating_folders = True
        try:
            self.folder_backup_list.clear()
            vault = str(self.settings["vault_path"] or "").strip()
            patterns = [p.strip() for p in self.edit_ignore.text().split(",") if p.strip()]
            entries: list[dict] = []
            if vault and Path(vault).is_dir():
                entries = drive_sync.list_local_backup_folders(Path(vault), ignore_patterns=patterns)

            seen_rels: set[str] = set()
            for entry in entries:
                rel = str(entry["rel"])
                seen_rels.add(rel)
                fcount = int(entry["file_count"])
                sz_txt = _fmt_backup_size(int(entry["size_bytes"]))
                if entry.get("is_root"):
                    label = f"📄 File di Root Vault  ({fcount} file · {sz_txt})"
                elif int(entry["depth"]) > 0:
                    label = f"    ↳ 📂 {rel}  ({fcount} file · {sz_txt})"
                else:
                    label = f"📁 {rel}  ({fcount} file · {sz_txt})"
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, rel)
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                is_checked = (rel in checked_set) if checked_set else False
                item.setCheckState(Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked)
                self.folder_backup_list.addItem(item)

            # Preserve any previously saved folder paths not yet present locally (e.g. Drive-only)
            for rel in sorted(checked_set):
                if rel in seen_rels:
                    continue
                label = (
                    "📄 File di Root Vault  (hanya di Drive)"
                    if rel == drive_sync.ROOT_FILES_TOKEN
                    else f"☁ {rel}  (belum ada di lokal / hanya di Drive)"
                )
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, rel)
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Checked)
                self.folder_backup_list.addItem(item)

            if self.folder_backup_list.count() == 0:
                empty_item = QListWidgetItem(
                    "(Belum ada subfolder ditemukan di Vault lokal)"
                    if (vault and Path(vault).is_dir())
                    else "(Pilih folder Vault lokal terlebih dahulu untuk memilih folder backup)"
                )
                empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.folder_backup_list.addItem(empty_item)
        finally:
            self._populating_folders = False
        self._update_backup_folder_summary()

    def _checked_folder_rels(self) -> list[str]:
        rels: list[str] = []
        for i in range(self.folder_backup_list.count()):
            item = self.folder_backup_list.item(i)
            if item is None:
                continue
            rel = item.data(Qt.ItemDataRole.UserRole)
            if rel and item.checkState() == Qt.CheckState.Checked:
                rels.append(str(rel))
        return rels

    def _set_all_folder_checks(self, checked: bool) -> None:
        self._populating_folders = True
        try:
            state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            for i in range(self.folder_backup_list.count()):
                item = self.folder_backup_list.item(i)
                if item is not None and item.data(Qt.ItemDataRole.UserRole):
                    item.setCheckState(state)
        finally:
            self._populating_folders = False
        self._update_backup_folder_summary()

    def _on_backup_all_toggled(self, backup_all: bool) -> None:
        selective = not bool(backup_all)
        self.folder_backup_list.setEnabled(selective)
        self.btn_sel_all_folders.setEnabled(selective)
        self.btn_clear_folders.setEnabled(selective)
        self._update_backup_folder_summary()

    def _update_backup_folder_summary(self) -> None:
        if self._populating_folders:
            return
        if self.chk_backup_all.isChecked():
            self.lbl_folder_summary.setText("Mode: Semua folder di Vault disinkronkan (folder baru ikut otomatis).")
            self.lbl_folder_summary.setStyleSheet("")
            return
        chosen = self._checked_folder_rels()
        if not chosen:
            self.lbl_folder_summary.setText(
                "⚠ Belum ada folder dicentang — centang minimal 1 folder atau aktifkan 'Backup semua folder'."
            )
            self.lbl_folder_summary.setStyleSheet("color: #FFB454; font-weight: 700;")
        else:
            preview = ", ".join(
                "Root Vault" if r == drive_sync.ROOT_FILES_TOKEN else r
                for r in chosen[:4]
            )
            if len(chosen) > 4:
                preview += f", +{len(chosen) - 4} lainnya"
            self.lbl_folder_summary.setText(f"Mode Selektif ({len(chosen)} folder dipilih): {preview}")
            self.lbl_folder_summary.setStyleSheet("color: #77FEFC; font-weight: 700;")

    def _refresh_state(self) -> None:
        creds_path = drive_sync.resolve_credentials_path(
            self.data_dir, self.settings["drive_credentials_path"]
        )
        if creds_path:
            self.lbl_creds.setText(f"OAuth client siap: {creds_path.name}")
        else:
            self.lbl_creds.setText("File credentials.json belum ada — klik 'Pilih credentials.json...' atau buka Panduan OAuth.")

        email = self.settings["drive_account_email"]
        name = self.settings["drive_account_name"]
        has_token = self._token_path().is_file()
        if self.header_badge is not None:
            if email and has_token:
                self.header_badge.setText("TERHUBUNG")
                self.header_badge.setObjectName("badgeMint")
            else:
                self.header_badge.setText("BELUM TERHUBUNG")
                self.header_badge.setObjectName("badgeGold")
            self.header_badge.style().unpolish(self.header_badge)
            self.header_badge.style().polish(self.header_badge)

        if email and has_token:
            self.lbl_account.setText(f"Terhubung sebagai: {name or 'Pengguna Google'} <{email}>")
            self.btn_signout.setEnabled(True)
            self.btn_pick_folder.setEnabled(True)
        else:
            self.lbl_account.setText("Belum masuk. Klik 'Masuk / Ganti Akun' untuk memilih akun Google.")
            self.btn_signout.setEnabled(False)
            self.btn_pick_folder.setEnabled(False)

        fname = self.settings["drive_folder_name"]
        fid = self.settings["drive_folder_id"]
        self.lbl_folder.setText(f"{fname}  (ID: {fid[:14]}...)" if fid else "Belum ada folder Drive yang dipilih.")
        self._reload_logs()

    def _reload_logs(self) -> None:
        logs = self.db.recent_sync_logs(limit=40)
        lines = [
            f"[{r['ts']}] [{r['level'].upper()}] {r['action']} {r['rel_path']} — {r['message']}"
            for r in logs
        ]
        self.log_box.setPlainText("\n".join(lines) if lines else "Belum ada riwayat sinkronisasi.")

    def _pick_credentials(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Pilih Google OAuth Desktop credentials.json", "", "File JSON (*.json)"
        )
        if not path:
            return
        src = Path(path)
        try:
            raw = json.loads(src.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or ("installed" not in raw and "web" not in raw):
                self.notify("File JSON yang dipilih bukan Google OAuth Desktop.", tone="warn")
                return
            dest = self.data_dir / "credentials.json"
            shutil.copy2(src, dest)
            self.settings.set(drive_credentials_path=str(dest))
            self._refresh_state()
            self.notify("OAuth credentials.json berhasil diimpor!", tone="ok")
        except Exception as exc:
            self.notify(f"Gagal impor credentials.json: {exc}", tone="err")

    def _sign_in_account(self) -> None:
        if not drive_sync.drive_libs_available():
            QMessageBox.warning(self, "Library Google Belum Terpasang", f"Jalankan:\n{drive_sync.PIP_HINT}")
            return
        creds_path = drive_sync.resolve_credentials_path(
            self.data_dir, self.settings["drive_credentials_path"]
        )
        if not creds_path:
            self.notify("Pilih credentials.json terlebih dahulu (atau buka Panduan OAuth).", tone="warn")
            return

        self.btn_signin.setEnabled(False)
        self.lbl_sync_msg.setText("Membuka browser untuk memilih Akun Google...")

        def _auth_job():
            creds = drive_sync.authenticate_interactive(creds_path, self._token_path())
            svc = drive_sync.build_drive_service(creds)
            return drive_sync.get_account_info(svc)

        def _done(info, err) -> None:
            self.btn_signin.setEnabled(True)
            if err or not info:
                self.lbl_sync_msg.setText(f"Gagal masuk: {err}")
                self.notify(f"Gagal masuk: {err}", tone="err")
                return
            prev_email = self.settings["drive_account_email"]
            if prev_email and prev_email.lower() != info.email.lower():
                self.db.clear_drive_states()
                self.settings.set(drive_folder_id="", drive_folder_name="")
            self.settings.set(drive_account_email=info.email, drive_account_name=info.display_name)
            self.lbl_sync_msg.setText(f"Masuk sebagai {info.email}. Sekarang pilih folder Drive tujuan!")
            self.notify(f"Terhubung sebagai {info.email}", tone="ok")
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
        self.lbl_sync_msg.setText("Akun Google diputuskan.")
        self.notify("Akun Google diputuskan.", tone="warn")

    def _choose_drive_folder(self) -> None:
        self.btn_pick_folder.setEnabled(False)
        self.lbl_sync_msg.setText("Menghubungkan ke Google Drive...")

        def _connect():
            creds = drive_sync.load_saved_credentials(self._token_path())
            if not creds:
                raise drive_sync.DriveAuthError("Silakan masuk ke akun Google terlebih dahulu.")
            return drive_sync.build_drive_service(creds)

        def _done(service, err: str) -> None:
            self.btn_pick_folder.setEnabled(True)
            if err or not service:
                self.lbl_sync_msg.setText(err or "Perlu login akun Google.")
                self.notify(err or "Perlu login akun Google.", tone="warn")
                return
            picker = DriveFolderPickerDialog(service, self.ui_scale, self)
            if picker.exec() == QDialog.DialogCode.Accepted and picker.selected_folder_id:
                if picker.selected_folder_id != self.settings["drive_folder_id"]:
                    self.db.clear_drive_states()
                self.settings.set(
                    drive_folder_id=picker.selected_folder_id,
                    drive_folder_name=picker.selected_folder_path,
                )
                self._refresh_state()
                self.notify(f"Folder Drive terhubung: {picker.selected_folder_path}", tone="gold")

        _run_bg(self, _connect, _done, self._relays)

    def _save_form_to_settings(self) -> bool:
        selected_folders: list[str] = []
        if not self.chk_backup_all.isChecked():
            selected_folders = self._checked_folder_rels()
            if not selected_folders:
                self.notify(
                    "Pilih minimal 1 folder untuk backup, atau centang 'Backup semua folder di Vault'.",
                    tone="warn",
                )
                return False

        patterns = [p.strip() for p in self.edit_ignore.text().split(",") if p.strip()]
        self.settings.set(
            drive_sync_enabled=self.chk_auto.isChecked(),
            drive_sync_mode=str(self.cmb_mode.currentData() or "two_way"),
            drive_sync_interval_min=int(self.spin_interval.value()),
            max_sync_file_mb=int(self.spin_max_mb.value()),
            ignore_patterns=patterns,
            drive_sync_folders=selected_folders,
        )
        return True

    def _run_sync(self, dry_run: bool = False) -> None:
        if self._busy:
            return
        if not self._save_form_to_settings():
            return
        vault = self.settings["vault_path"]
        fid = self.settings["drive_folder_id"]
        if not vault or not Path(vault).is_dir():
            self.notify("Buka folder Vault lokal (mis. D:\\Kuliah) terlebih dahulu.", tone="warn")
            return
        if not fid:
            self.notify("Pilih folder tujuan Google Drive terlebih dahulu.", tone="warn")
            return
        if not self._token_path().is_file():
            self.notify("Masuk ke akun Google terlebih dahulu.", tone="warn")
            return

        self._busy = True
        self._cancel_flag = False
        self.btn_dry.setEnabled(False)
        self.btn_sync_now.setEnabled(False)
        self.btn_cancel_sync.setEnabled(True)
        self.progress.setValue(0)
        self.lbl_sync_msg.setText("Menghubungkan ke Google Drive & memindai file...")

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
        selected_folders = list(self.settings["drive_sync_folders"] or [])

        def _worker() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_p)
                if not creds:
                    _safe_emit(relay.done, None, "Sesi Google habis. Klik 'Masuk / Ganti Akun' lagi.")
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
                    selected_folders=selected_folders,
                    cancel_check=lambda: self._cancel_flag,
                    progress_cb=lambda cur, tot, rel: _safe_emit(relay.progress, cur, tot, rel),
                )
                _safe_emit(relay.done, res, "")
            except Exception as exc:
                _safe_emit(relay.done, None, str(exc))

        threading.Thread(target=_worker, daemon=True, name="velvet-drive-sync").start()

    def _on_progress(self, cur: int, tot: int, rel: str) -> None:
        self.progress.setValue(int(round(100.0 * cur / max(1, tot))))
        self.lbl_sync_msg.setText(f"[{cur}/{tot}] {rel}")

    def _on_sync_done(self, res, err: str) -> None:
        self._busy = False
        self.btn_dry.setEnabled(True)
        self.btn_sync_now.setEnabled(True)
        self.btn_cancel_sync.setEnabled(False)
        self.progress.setValue(100 if (res and res.ok) else 0)
        if err or not res:
            self.lbl_sync_msg.setText(f"Gagal sinkronisasi: {err}")
            self.notify(f"Gagal sinkronisasi: {err}", tone="err")
            return
        self.lbl_sync_msg.setText(res.message)
        self._reload_logs()
        if res.dry_run and res.planned:
            preview = "\n".join(f"• [{a.action}] {a.rel_path} ({a.reason})" for a in res.planned[:25])
            if len(res.planned) > 25:
                preview += f"\n... dan {len(res.planned) - 25} lainnya."
            QMessageBox.information(self, "Pratinjau Sinkronisasi (Dry Run)", f"{res.message}\n\n{preview}")
        else:
            if res.ok:
                audio_manager.play_sfx("sync_done")
            self.notify(res.message, tone="ok" if res.ok else "warn", quiet=bool(res.ok))
            self.sync_completed.emit(res)

    def _cancel_sync(self) -> None:
        self._cancel_flag = True
        self.lbl_sync_msg.setText("Menghentikan sinkronisasi dengan aman...")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._cancel_flag = True
        super().closeEvent(event)

    def _show_setup_guide(self) -> None:
        QMessageBox.information(
            self,
            "Panduan Setup Google Drive OAuth (Sekali Saja)",
            "1. Buka https://console.cloud.google.com dan buat project (mis. 'Velvet Storage').\n"
            "2. APIs & Services > Library > cari 'Google Drive API' > Enable.\n"
            "3. Google Auth Platform > Branding & Audience (External) > tambahkan Gmail kamu di Test Users.\n"
            "4. Clients > Create Client > Application Type: Desktop app > Download JSON.\n"
            "5. Klik 'Pilih credentials.json...' di sini, lalu klik 'Masuk / Ganti Akun' untuk memilih akun Google!",
        )

    def _save_and_close(self) -> None:
        if not self._save_form_to_settings():
            return
        self.accept()


# ===========================================================================
# 3. Morgana Companion Integration Dialog
# ===========================================================================
class MorganaBridgeDialog(VelvetFluidDialog):
    """Connect Velvet Storage <-> Morgana Companion (direct JSON sync + live HTTP bridge)."""

    vault_mutated = pyqtSignal()
    bridge_settings_changed = pyqtSignal()
    morgana_action_done = pyqtSignal(str)

    def __init__(
        self,
        settings: SettingsStore,
        bridge_server: morgana_bridge.VelvetBridgeServer | None,
        prefill_item: dict | None = None,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("MORGANA COMPANION LINK", QSize(760, 640), ui_scale, parent, accent_badge="UNLINKED")
        self.settings = settings
        self.bridge_server = bridge_server
        self.prefill_item = prefill_item
        self._snapshot = morgana_bridge.MorganaSnapshot()
        self._build_ui()
        self._reload_snapshot()

    def _build_ui(self) -> None:
        sc = self.ui_scale
        top_card = _card("velvetGoldCard")
        tc_lay = QVBoxLayout(top_card)
        tc_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        path_row = QHBoxLayout()
        self.edit_dir = QLineEdit(self.settings["morgana_data_dir"])
        self.edit_dir.setPlaceholderText("Path to Morgana Companion folder (containing tasks.json / notes.json)...")
        btn_auto = VelvetFluidButton("Auto-Detect", variant="soft", icon="sparkle", scale=sc)
        btn_auto.clicked.connect(self._auto_detect)
        btn_browse = VelvetFluidButton("Browse...", variant="soft", icon="folder", scale=sc)
        btn_browse.clicked.connect(self._browse_dir)
        btn_connect = VelvetFluidButton("Connect", variant="primary", icon="check", scale=sc)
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
        self.body.addWidget(top_card)

        self.tabs = QTabWidget()

        # --- Tab 1: Send to Morgana ---
        t_push = QWidget()
        tp_lay = QVBoxLayout(t_push)
        tp_lay.setSpacing(sp(10, sc))

        task_card = _card()
        tf = QFormLayout(task_card)
        tf.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        default_title = ""
        if self.prefill_item:
            course = self.prefill_item.get("course") or ""
            fname = self.prefill_item.get("name") or ""
            default_title = f"Review [{course}] {fname}" if course else f"Review {fname}"
        self.edit_task_title = QLineEdit(default_title)
        self.edit_task_title.setPlaceholderText("e.g. Review JarKom Modul UAS / Kerjakan Tugas Basis Data")
        tf.addRow("Study Task Title:", self.edit_task_title)

        opt_row = QHBoxLayout()
        self.cmb_prio = VelvetComboBox()
        self.cmb_prio.addItems(["normal", "high"])
        self.cmb_stat = VelvetComboBox()
        self.cmb_stat.addItems(list(morgana_bridge.MORGANA_SOCIAL_STATS))
        self.chk_deadline = VelvetCheckBox("Set Deadline", scale=sc)
        self.dt_deadline = VelvetDateTimeEdit(QDateTime.currentDateTime().addDays(1))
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

        btn_push_task = VelvetFluidButton("Send Study Task to Morgana", variant="morgana", icon="morgana", scale=sc)
        btn_push_task.clicked.connect(self._send_task)
        tf.addRow(btn_push_task)
        tp_lay.addWidget(task_card)

        xp_card = _card()
        xp_lay = QHBoxLayout(xp_card)
        xp_lay.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        self.edit_xp_act = QLineEdit(default_title or "Velvet Storage deep study session")
        self.cmb_xp_stat = VelvetComboBox()
        self.cmb_xp_stat.addItems(list(morgana_bridge.MORGANA_SOCIAL_STATS))
        self.spin_xp = VelvetSpinBox()
        self.spin_xp.setRange(1, 20)
        self.spin_xp.setValue(2)
        self.spin_xp.setPrefix("+")
        btn_xp = VelvetFluidButton("Award Social Stat XP", variant="gold", icon="sparkle", scale=sc)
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
        pl_lay.setSpacing(sp(8, sc))
        dest_row = QHBoxLayout()
        dest_row.addWidget(QLabel("Save into Vault Folder:"))
        self.cmb_dest_folder = VelvetComboBox()
        self.cmb_dest_folder.setEditable(True)
        self._populate_vault_folders()
        dest_row.addWidget(self.cmb_dest_folder, 1)
        btn_promote = VelvetFluidButton("Promote Selected Note -> Vault (.md)", variant="primary", icon="import", scale=sc)
        btn_promote.clicked.connect(self._promote_note)
        dest_row.addWidget(btn_promote)
        pl_lay.addLayout(dest_row)

        self.morgana_notes_list = QListWidget()
        pl_lay.addWidget(self.morgana_notes_list, 1)
        self.tabs.addTab(t_pull, "Import Morgana Notes")

        # --- Tab 3: Live HTTP Bridge & AI Key Sync ---
        t_api = QWidget()
        api_lay = QVBoxLayout(t_api)
        api_lay.setSpacing(sp(10, sc))

        self.chk_bridge = VelvetCheckBox("Enable Local Loopback HTTP Bridge (127.0.0.1) for Morgana Companion", scale=sc)
        self.chk_bridge.setChecked(bool(self.settings["morgana_bridge_enabled"]))
        api_lay.addWidget(self.chk_bridge)

        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Loopback Port:"))
        self.spin_port = VelvetSpinBox()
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
        self.api_info.setMaximumHeight(sp(145, sc, 110))
        api_lay.addWidget(self.api_info)

        api_btns = QHBoxLayout()
        btn_ping = VelvetFluidButton("Test Bridge Ping", variant="soft", icon="refresh", scale=sc)
        btn_ping.clicked.connect(self._test_ping)
        btn_copy_cfg = VelvetFluidButton("Copy Connector JSON", variant="soft", scale=sc)
        btn_copy_cfg.clicked.connect(self._copy_connector_json)
        btn_import_ai = VelvetFluidButton("Import AI Settings from Morgana", variant="gold", icon="sparkle", scale=sc)
        btn_import_ai.clicked.connect(self._import_morgana_ai)
        api_btns.addWidget(btn_ping)
        api_btns.addWidget(btn_copy_cfg)
        api_btns.addWidget(btn_import_ai)
        api_btns.addStretch()
        api_lay.addLayout(api_btns)
        api_lay.addStretch()
        self.tabs.addTab(t_api, "Live HTTP Bridge && AI")

        self.body.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = VelvetFluidButton("Save & Close", variant="gold", icon="check", scale=sc)
        btn_close.clicked.connect(self._save_and_close)
        foot.addWidget(btn_close)
        self.body.addLayout(foot)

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
            self.notify("Could not auto-detect Morgana — use Browse.", tone="warn")

    def _browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Morgana Companion Folder", self.edit_dir.text())
        if folder:
            self.edit_dir.setText(folder)
            self._apply_dir()

    def _apply_dir(self) -> None:
        folder = self.edit_dir.text().strip()
        if folder and not morgana_bridge.is_valid_morgana_dir(folder):
            self.notify("Folder does not contain Morgana Companion data files.", tone="err")
            return
        self.settings.set(morgana_data_dir=folder)
        self._reload_snapshot()
        if self._snapshot.connected:
            self.notify("Connected to Morgana Companion!", tone="morgana")

    def _reload_snapshot(self) -> None:
        self._snapshot = morgana_bridge.read_morgana_snapshot(self.settings["morgana_data_dir"])
        if self.header_badge is not None:
            if self._snapshot.connected:
                self.header_badge.setText("CONNECTED (RUNNING)" if self._snapshot.morgana_running else "CONNECTED")
                self.header_badge.setObjectName("badgeMint")
            else:
                self.header_badge.setText("UNLINKED")
                self.header_badge.setObjectName("badgeCrimson")
            self.header_badge.style().unpolish(self.header_badge)
            self.header_badge.style().polish(self.header_badge)

        if self._snapshot.connected:
            stat_str = "  |  ".join(
                f"{k.title()} Lv.{self._snapshot.stat_levels.get(k, 1)} ({self._snapshot.stat_totals.get(k, 0)} pts)"
                for k in ("knowledge", "proficiency", "guts", "charm", "kindness")
            )
            note_warn = (
                "  (Morgana is running; disk updates sync on reload or via HTTP Bridge.)"
                if self._snapshot.morgana_running
                else ""
            )
            self.lbl_summary.setText(
                f"Pending Tasks: {len(self._snapshot.pending_tasks)}  ·  Active Notes: {len(self._snapshot.active_notes)}{note_warn}\n{stat_str}"
            )
        else:
            self.lbl_summary.setText("Point to your Morgana Companion folder to sync Study Tasks, Notes, and Social Stats.")

        self.morgana_notes_list.clear()
        for n in self._snapshot.active_notes:
            title = n.get("title") or "(Untitled)"
            cat = n.get("category") or "Personal"
            preview = (n.get("content") or "").replace("\n", " ")[:90]
            item = QListWidgetItem(f"[{cat}] {title}\n{preview}")
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.morgana_notes_list.addItem(item)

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
            self.notify(err or "Could not write to Morgana.", tone="err")
            return
        msg = f"Sent task '{task['title']}' to Morgana!"
        self.lbl_push_res.setText(msg)
        self.notify(msg, tone="morgana")
        self.morgana_action_done.emit(msg)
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
            self.notify(err or "Could not log Social Stat.", tone="err")
            return
        msg = f"+{entry['points']} {entry['stat'].title()} logged in Morgana!"
        self.lbl_push_res.setText(msg)
        self.notify(msg, tone="gold")
        self.morgana_action_done.emit(msg)
        self._reload_snapshot()

    def _promote_note(self) -> None:
        cur = self.morgana_notes_list.currentItem()
        if not cur:
            self.notify("Select a Morgana note first.", tone="warn")
            return
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self.notify("Open a local vault folder first.", tone="warn")
            return
        note = cur.data(Qt.ItemDataRole.UserRole)
        folder = self.cmb_dest_folder.currentText().strip() or "Velvet Notes"
        created, err = morgana_bridge.promote_morgana_note_to_vault(note, Path(vault), folder)
        if err or not created:
            self.notify(err or "Promote failed.", tone="err")
            return
        self.vault_mutated.emit()
        self.notify(f"Promoted to {created.name}!", tone="ok")

    def _test_ping(self) -> None:
        port = self.bridge_server.port if (self.bridge_server and self.bridge_server.running) else int(self.spin_port.value())
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.notify(f"Bridge ONLINE :{port} ({data.get('app', 'OK')})", tone="ok")
        except Exception as exc:
            self.notify(f"Bridge unreachable: {exc}", tone="err")

    def _copy_connector_json(self) -> None:
        port = self.bridge_server.port if (self.bridge_server and self.bridge_server.running) else int(self.spin_port.value())
        payload = json.dumps({
            "url": f"http://127.0.0.1:{port}",
            "token": self.settings["morgana_bridge_token"],
        }, indent=2)
        cb = QApplication.clipboard()
        if cb:
            cb.setText(payload)
        self.notify("Connector JSON copied to clipboard.", tone="velvet")

    def _import_morgana_ai(self) -> None:
        cfg = morgana_bridge.read_morgana_ai_config(self.settings["morgana_data_dir"])
        if not cfg or (not cfg["ai_api_key"] and cfg["ai_provider"] == "gemini"):
            self.notify("No Gemini/OpenAI key found in Morgana's settings.json.", tone="warn")
            return
        self.settings.set(
            ai_enabled=True,
            ai_provider=cfg["ai_provider"],
            ai_model=cfg["ai_model"],
            ai_endpoint=cfg["ai_endpoint"],
            ai_api_key=cfg["ai_api_key"],
        )
        self.notify(f"Imported AI ({cfg['ai_provider']} / {cfg['ai_model']}) from Morgana!", tone="gold")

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
class QuickCaptureDialog(VelvetFluidDialog):
    """Rapidly capture a Markdown note/snippet into any Course or Inbox folder."""

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        default_folder: str = "",
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("VELVET QUICK CAPTURE", QSize(580, 470), ui_scale, parent)
        self.settings = settings
        self.db = db
        self.created_rel_path = ""
        sc = self.ui_scale

        form = QFormLayout()
        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText("Note title (e.g. Rangkuman Routing OSPF / Ide Project)")
        form.addRow("Title:", self.edit_title)

        self.cmb_folder = VelvetComboBox()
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
        self.cmb_para = VelvetComboBox()
        self.cmb_para.addItems(["(None)", "Project", "Area", "Resource", "Archive"])
        self.edit_tags = QLineEdit()
        self.edit_tags.setPlaceholderText("tags: uas, penting, rangkuman")
        meta_row.addWidget(self.cmb_para)
        meta_row.addWidget(self.edit_tags, 1)
        form.addRow("PARA & Tags:", meta_row)
        self.body.addLayout(form)

        self.edit_body = QPlainTextEdit()
        self.edit_body.setPlaceholderText("Write key takeaways, links, commands, or lecture notes in Markdown...")
        self.body.addWidget(self.edit_body, 1)

        self.chk_morgana_task = VelvetCheckBox("Also add a follow-up Study Task in Morgana Companion", scale=sc)
        self.chk_morgana_task.setEnabled(morgana_bridge.is_valid_morgana_dir(settings["morgana_data_dir"]))
        self.body.addWidget(self.chk_morgana_task)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = VelvetFluidButton("Cancel", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        btn_save = VelvetFluidButton("Capture to Vault", variant="primary", icon="capture", scale=sc)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        self.body.addLayout(btn_row)

    def _save(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self.notify("Please open a local vault folder first.", tone="warn")
            return
        title = self.edit_title.text().strip() or f"Capture {datetime.now().strftime('%Y-%m-%d %H-%M')}"
        folder = self.cmb_folder.currentText().strip() or self.settings["notes_inbox_folder"] or "Velvet Notes"
        tags = [t.strip() for t in self.edit_tags.text().replace("#", "").split(",") if t.strip()]
        body = self.edit_body.toPlainText().strip()
        full_md = f"# {title}\n\n{body}\n" if body else ""

        created, err = create_markdown_note(Path(vault), folder, title, full_md, tags=tags)
        if err or created is None:
            self.notify(err or "Could not save note.", tone="err")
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
class AskVaultDialog(VelvetFluidDialog):
    """Ask natural-language questions grounded in your entire indexed Second Brain vault."""

    open_file_requested = pyqtSignal(str)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("VELVET COMPENDIUM AI", QSize(700, 580), ui_scale, parent, accent_badge="RAG")
        self.settings = settings
        self.db = db
        self._relays: list[_SignalRelay] = []
        sc = self.ui_scale

        q_row = QHBoxLayout()
        self.edit_q = QLineEdit()
        self.edit_q.setPlaceholderText("Ask anything from your notes, PDFs, or slides (e.g. Apa beda TCP dan UDP di JarKom?)")
        self.edit_q.returnPressed.connect(self._ask)
        self.btn_ask = VelvetFluidButton("Ask Compendium", variant="primary", icon="sparkle", scale=sc)
        self.btn_ask.clicked.connect(self._ask)
        q_row.addWidget(self.edit_q, 1)
        q_row.addWidget(self.btn_ask)
        self.body.addLayout(q_row)

        self.ans_view = QTextBrowser()
        self.ans_view.setOpenExternalLinks(False)
        self.ans_view.setPlaceholderText(
            "Grounded answers with citations from your indexed PDFs, Office files, code, and Markdown notes will appear here."
        )
        self.body.addWidget(self.ans_view, 1)

        src_lbl = QLabel("REFERENCED VAULT SOURCES (DOUBLE-CLICK TO OPEN)")
        src_lbl.setObjectName("sectionLabel")
        self.body.addWidget(src_lbl)
        self.sources_list = QListWidget()
        self.sources_list.setMaximumHeight(sp(112, sc, 82))
        self.sources_list.itemDoubleClicked.connect(self._open_source)
        self.body.addWidget(self.sources_list)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("muted")
        self.body.addWidget(self.lbl_status)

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
            self.notify("Enable AI Compendium & add Gemini key in Settings first.", tone="warn")
            return
        self.btn_ask.setEnabled(False)
        self.lbl_status.setText("Searching vault index and consulting Velvet Compendium...")
        self.sources_list.clear()

        def _done(res, err) -> None:
            self.btn_ask.setEnabled(True)
            if err or not res:
                self.lbl_status.setText(f"Error: {err}")
                self.notify(f"AI error: {err}", tone="err")
                return
            if not res.ok:
                self.lbl_status.setText(res.error)
                self.ans_view.setPlainText(res.error)
                self.notify(res.error, tone="warn")
                return
            self.ans_view.setMarkdown(res.text)
            for rp in res.citations:
                self.sources_list.addItem(rp)
            self.lbl_status.setText(f"Answered using {len(res.citations)} indexed source(s).")
            self.notify(f"Found {len(res.citations)} matching source(s).", tone="velvet")

        _run_bg(self, lambda: ai_service.ask_vault(q, self.db, cfg), _done, self._relays)

    def _open_source(self, item: QListWidgetItem) -> None:
        self.open_file_requested.emit(item.text())
        self.accept()


# ===========================================================================
# 6. Settings Dialog
# ===========================================================================
class SettingsDialog(VelvetFluidDialog):
    """Vault, UI Sound Effects, AI Compendium, Ignore rules, Windows autostart & live UI Scale settings."""

    settings_saved = pyqtSignal()

    def __init__(self, settings: SettingsStore, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__("VELVET SETTINGS", QSize(670, 650), ui_scale, parent, accent_badge="P3R")
        self.settings = settings
        self._build_ui()

    def _build_ui(self) -> None:
        sc = self.ui_scale
        tabs = QTabWidget()

        # --- Tab 1: Vault, Audio SFX & Windows ---
        t_gen = QWidget()
        gf = QFormLayout(t_gen)
        gf.setContentsMargins(sp(12, sc), sp(12, sc), sp(12, sc), sp(12, sc))
        gf.setSpacing(sp(9, sc))

        v_row = QHBoxLayout()
        self.edit_vault = QLineEdit(self.settings["vault_path"])
        btn_v = VelvetFluidButton("Browse...", variant="soft", icon="folder", scale=sc)
        btn_v.clicked.connect(self._browse_vault)
        v_row.addWidget(self.edit_vault, 1)
        v_row.addWidget(btn_v)
        gf.addRow("Local Vault Folder:", v_row)

        self.edit_inbox = QLineEdit(self.settings["notes_inbox_folder"])
        gf.addRow("Quick Notes Folder:", self.edit_inbox)

        self.cmb_filter_profile = VelvetComboBox()
        for prof in FILE_FILTER_PROFILES:
            self.cmb_filter_profile.addItem(FILE_FILTER_LABELS.get(prof, prof), prof)
        f_idx = self.cmb_filter_profile.findData(self.settings["file_filter_profile"])
        if f_idx >= 0:
            self.cmb_filter_profile.setCurrentIndex(f_idx)
        gf.addRow("Mode Filter File:", self.cmb_filter_profile)

        self.edit_ignore = QLineEdit(", ".join(self.settings["ignore_patterns"]))
        self.edit_ignore.setCursorPosition(0)
        gf.addRow("Ignore Patterns:", self.edit_ignore)

        self.spin_scan = VelvetSpinBox()
        self.spin_scan.setRange(15, 3600)
        self.spin_scan.setSuffix(" sec")
        self.spin_scan.setValue(int(self.settings["auto_index_interval_sec"]))
        gf.addRow("Auto Re-Index Every:", self.spin_scan)

        self.cmb_scale = VelvetComboBox()
        for preset in UI_SCALE_PRESETS:
            self.cmb_scale.addItem(f"{preset}%", preset)
        idx = self.cmb_scale.findData(int(self.settings["ui_scale"]))
        if idx >= 0:
            self.cmb_scale.setCurrentIndex(idx)
        gf.addRow("UI Scale:", self.cmb_scale)

        sfx_row = QHBoxLayout()
        self.spin_sfx_vol = VelvetSpinBox()
        self.spin_sfx_vol.setRange(0, 100)
        self.spin_sfx_vol.setSuffix(" %")
        self.spin_sfx_vol.setValue(int(self.settings["sfx_volume"]))
        btn_test_sfx = VelvetFluidButton("Test SFX", variant="soft", icon="sound", scale=sc, sfx="none")
        btn_test_sfx.clicked.connect(self._test_sfx)
        sfx_row.addWidget(self.spin_sfx_vol)
        sfx_row.addWidget(btn_test_sfx)
        sfx_row.addStretch()
        gf.addRow("P3R SFX Volume:", sfx_row)

        self.chk_sfx = VelvetCheckBox("Enable Persona 3 Reload UI sound effects (hover, select, dialog, pin, sync)", scale=sc)
        self.chk_sfx.setChecked(bool(self.settings["sound_enabled"]))
        self.chk_sfx.toggled.connect(self.spin_sfx_vol.setEnabled)
        self.spin_sfx_vol.setEnabled(bool(self.settings["sound_enabled"]))
        gf.addRow(self.chk_sfx)

        self.chk_auto_route = VelvetCheckBox("Auto-route newly dropped & imported files into the right course/category folder", scale=sc)
        self.chk_auto_route.setChecked(bool(self.settings["auto_route_imports"]))
        gf.addRow(self.chk_auto_route)

        self.chk_tray = VelvetCheckBox("Minimize to Windows system tray (keeps Drive Sync & Morgana Bridge alive)", scale=sc)
        self.chk_tray.setChecked(bool(self.settings["minimize_to_tray"]))
        gf.addRow(self.chk_tray)

        self.chk_autostart = VelvetCheckBox("Start Velvet Storage automatically with Windows", scale=sc)
        self.chk_autostart.setChecked(bool(self.settings["start_with_windows"]))
        gf.addRow(self.chk_autostart)

        self.chk_xp = VelvetCheckBox("Automatically award +Knowledge XP in Morgana when distilling notes", scale=sc)
        self.chk_xp.setChecked(bool(self.settings["morgana_auto_reward_xp"]))
        gf.addRow(self.chk_xp)

        tabs.addTab(t_gen, "Vault && Audio")

        # --- Tab 2: AI Compendium ---
        t_ai = QWidget()
        af = QFormLayout(t_ai)
        af.setContentsMargins(sp(12, sc), sp(12, sc), sp(12, sc), sp(12, sc))
        af.setSpacing(sp(10, sc))

        self.chk_ai = VelvetCheckBox("Enable Opt-In AI Compendium (Ask Vault, Summarize PDF/Notes, Study Quiz)", scale=sc)
        self.chk_ai.setChecked(bool(self.settings["ai_enabled"]))
        af.addRow(self.chk_ai)

        self.cmb_provider = VelvetComboBox()
        self.cmb_provider.addItem("Google Gemini (AI Studio)", "gemini")
        self.cmb_provider.addItem("OpenAI-Compatible (Ollama / LM Studio / OpenAI)", "openai")
        self.cmb_provider.setCurrentIndex(0 if self.settings["ai_provider"] == "gemini" else 1)
        af.addRow("Provider:", self.cmb_provider)

        self.edit_key = QLineEdit(self.settings["ai_api_key"])
        self.edit_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_key.setPlaceholderText("Paste Gemini or OpenAI API key (stored locally only)")
        af.addRow("API Key:", self.edit_key)

        self.cmb_model = VelvetComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.addItems(list(GEMINI_MODELS))
        self.cmb_model.setCurrentText(self.settings["ai_model"])
        af.addRow("Model:", self.cmb_model)

        self.edit_ep = QLineEdit(self.settings["ai_endpoint"])
        af.addRow("OpenAI Endpoint:", self.edit_ep)

        btn_imp = VelvetFluidButton("Import AI Config from Linked Morgana Companion", variant="gold", icon="morgana", scale=sc)
        btn_imp.clicked.connect(self._import_from_morgana)
        af.addRow(btn_imp)

        tabs.addTab(t_ai, "AI Compendium")
        self.body.addWidget(tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = VelvetFluidButton("Cancel", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        btn_save = VelvetFluidButton("Save Settings", variant="primary", icon="check", scale=sc)
        btn_save.clicked.connect(self._save)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_save)
        self.body.addLayout(foot)

    def _browse_vault(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Local Vault Folder", self.edit_vault.text())
        if folder:
            self.edit_vault.setText(folder)

    def _test_sfx(self) -> None:
        audio_manager.set_sound_enabled(True)
        audio_manager.set_sfx_volume(int(self.spin_sfx_vol.value()))
        audio_manager.play_sfx("sync_done")
        self.notify(f"Playing Persona 3 Reload SFX at {self.spin_sfx_vol.value()}%", tone="velvet", ms=1500)

    def reject(self) -> None:
        # Restore persisted audio settings if user previewed SFX then cancelled
        audio_manager.set_sound_enabled(bool(self.settings["sound_enabled"]))
        audio_manager.set_sfx_volume(int(self.settings["sfx_volume"]))
        super().reject()

    def _import_from_morgana(self) -> None:
        cfg = morgana_bridge.read_morgana_ai_config(self.settings["morgana_data_dir"])
        if not cfg:
            self.notify("Link Morgana Companion folder first via Morgana button.", tone="warn")
            return
        self.chk_ai.setChecked(True)
        self.cmb_provider.setCurrentIndex(0 if cfg["ai_provider"] == "gemini" else 1)
        self.cmb_model.setCurrentText(cfg["ai_model"])
        self.edit_ep.setText(cfg["ai_endpoint"])
        self.edit_key.setText(cfg["ai_api_key"])
        self.notify("Loaded AI settings from Morgana Companion!", tone="gold")

    def _save(self) -> None:
        patterns = [p.strip() for p in self.edit_ignore.text().split(",") if p.strip()]
        vault = self.edit_vault.text().strip()
        if vault:
            self.settings.record_recent_vault(vault)
        want_auto = self.chk_autostart.isChecked()
        if want_auto != bool(self.settings["start_with_windows"]):
            app_paths.set_windows_autostart(want_auto)

        snd_on = self.chk_sfx.isChecked()
        snd_vol = int(self.spin_sfx_vol.value())
        self.settings.set(
            notes_inbox_folder=self.edit_inbox.text().strip() or "Velvet Notes",
            file_filter_profile=str(self.cmb_filter_profile.currentData() or "academic_docs"),
            ignore_patterns=patterns,
            auto_index_interval_sec=int(self.spin_scan.value()),
            ui_scale=int(self.cmb_scale.currentData() or 100),
            sound_enabled=snd_on,
            sfx_volume=snd_vol,
            auto_route_imports=self.chk_auto_route.isChecked(),
            minimize_to_tray=self.chk_tray.isChecked(),
            start_with_windows=want_auto,
            morgana_auto_reward_xp=self.chk_xp.isChecked(),
            ai_enabled=self.chk_ai.isChecked(),
            ai_provider=str(self.cmb_provider.currentData() or "gemini"),
            ai_api_key=self.edit_key.text().strip(),
            ai_model=self.cmb_model.currentText().strip() or "gemini-2.5-flash",
            ai_endpoint=self.edit_ep.text().strip(),
        )
        audio_manager.set_sound_enabled(snd_on)
        audio_manager.set_sfx_volume(snd_vol)
        self.settings_saved.emit()
        self.accept()


# ===========================================================================
# 7. Smart Auto-Sort Organizer Dialog (Preview + Checkboxes + 1-Click Undo!)
# ===========================================================================
class AutoSortDialog(VelvetFluidDialog):
    """Analyze messy/loose vault files, preview smart move proposals, apply cleanly & undo anytime."""

    sort_applied = pyqtSignal(object)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        data_dir: Path,
        *,
        scope_folder: str = "",
        only_rel_paths: list[str] | None = None,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("AUTO-SORT ORGANIZER", QSize(780, 640), ui_scale, parent, accent_badge="SAFE + UNDO")
        self.settings = settings
        self.db = db
        self.data_dir = Path(data_dir)
        self.scope_folder = scope_folder
        self.only_rel_paths = only_rel_paths
        self._proposals: list[auto_organizer.MoveProposal] = []
        self._build_ui()
        self._regenerate_plan()

    def _history_path(self) -> Path:
        return self.data_dir / "sort_history.json"

    def _build_ui(self) -> None:
        sc = self.ui_scale
        top_card = _card("velvetGoldCard")
        tl = QVBoxLayout(top_card)
        tl.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        tl.setSpacing(sp(7, sc))

        row1 = QHBoxLayout()
        lbl_s = QLabel("Sort Strategy:")
        lbl_s.setObjectName("sectionLabel")
        self.cmb_strategy = VelvetComboBox()
        for key, label in auto_organizer.SORT_STRATEGIES:
            self.cmb_strategy.addItem(label, key)
        if self.scope_folder and not self.only_rel_paths:
            # Keep Smart College as default, user can switch to Tidy Current Folder in 1 click
            self.cmb_strategy.setCurrentIndex(0)
        self.cmb_strategy.currentIndexChanged.connect(self._regenerate_plan)
        row1.addWidget(lbl_s)
        row1.addWidget(self.cmb_strategy, 1)
        tl.addLayout(row1)

        self.lbl_summary = QLabel("Scanning messy files...")
        self.lbl_summary.setObjectName("muted")
        self.lbl_summary.setWordWrap(True)
        tl.addWidget(self.lbl_summary)
        self.body.addWidget(top_card)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        self.edit_filter = QLineEdit()
        self.edit_filter.setPlaceholderText("Filter proposed moves by filename or destination...")
        self.edit_filter.textChanged.connect(self._render_proposals)
        btn_all = VelvetFluidButton("Select All", variant="soft", px=11, scale=sc)
        btn_all.clicked.connect(lambda: self._set_all_checked(True))
        btn_none = VelvetFluidButton("None", variant="soft", px=11, scale=sc)
        btn_none.clicked.connect(lambda: self._set_all_checked(False))
        btn_edit = VelvetFluidButton("Edit Target...", variant="soft", icon="folder", px=11, scale=sc)
        btn_edit.clicked.connect(self._edit_selected_target)
        ctrl.addWidget(self.edit_filter, 1)
        ctrl.addWidget(btn_all)
        ctrl.addWidget(btn_none)
        ctrl.addWidget(btn_edit)
        self.body.addLayout(ctrl)

        self.prop_list = QListWidget()
        self.prop_list.itemChanged.connect(self._on_item_check_changed)
        self.body.addWidget(self.prop_list, 1)

        self.chk_auto_route = VelvetCheckBox(
            "Also auto-route newly dropped & imported files into the right folder automatically",
            scale=sc,
        )
        self.chk_auto_route.setChecked(bool(self.settings["auto_route_imports"]))
        self.chk_auto_route.toggled.connect(lambda v: self.settings.set(auto_route_imports=bool(v)))
        self.body.addWidget(self.chk_auto_route)

        foot = QHBoxLayout()
        self.btn_undo = VelvetFluidButton("Undo Last Sort", variant="gold", icon="undo", scale=sc)
        self.btn_undo.clicked.connect(self._undo_last)
        foot.addWidget(self.btn_undo)
        foot.addStretch()
        btn_cancel = VelvetFluidButton("Close", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = VelvetFluidButton("Apply Auto-Sort", variant="primary", icon="sort", scale=sc)
        self.btn_apply.clicked.connect(self._apply_sort)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_apply)
        self.body.addLayout(foot)
        self._refresh_undo_button()

    def _refresh_undo_button(self) -> None:
        vault = self.settings["vault_path"]
        cnt, ts = auto_organizer.undo_stack_info(
            self._history_path(),
            Path(vault) if vault and Path(vault).is_dir() else None,
        )
        if cnt > 0:
            self.btn_undo.setEnabled(True)
            self.btn_undo.setText(f"Undo Last Sort ({cnt})")
            self.btn_undo.setToolTip(f"Restore {cnt} file(s) moved at {ts}")
        else:
            self.btn_undo.setEnabled(False)
            self.btn_undo.setText("Undo Last Sort")
            self.btn_undo.setToolTip("No previous Auto-Sort history yet")

    def _regenerate_plan(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._proposals = []
            self._render_proposals()
            return
        strat = str(self.cmb_strategy.currentData() or "smart_college")
        self._proposals = auto_organizer.build_sort_plan(
            Path(vault),
            self.db,
            strategy=strat,
            scope_folder=self.scope_folder,
            only_rel_paths=self.only_rel_paths,
            ignore_patterns=self.settings["ignore_patterns"],
        )
        self._render_proposals()

    def _render_proposals(self) -> None:
        needle = self.edit_filter.text().strip().lower()
        self.prop_list.blockSignals(True)
        self.prop_list.clear()
        dest_folders: set[str] = set()
        selected_cnt = 0

        for idx, pr in enumerate(self._proposals):
            if pr.selected:
                selected_cnt += 1
                dest_folders.add(pr.dst_rel.rsplit("/", 1)[0] if "/" in pr.dst_rel else "")
            if needle and needle not in pr.src_rel.lower() and needle not in pr.dst_rel.lower() and needle not in pr.reason.lower():
                continue
            src_dir = pr.src_rel.rsplit("/", 1)[0] if "/" in pr.src_rel else "(Vault Root)"
            dst_dir = pr.dst_rel.rsplit("/", 1)[0] if "/" in pr.dst_rel else "(Vault Root)"
            fname = pr.src_rel.rsplit("/", 1)[-1]
            li = QListWidgetItem(
                f"{fname}   [{pr.category} · {pr.confidence}%]\n"
                f"   {src_dir}  →  {dst_dir}   ({pr.reason})"
            )
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked if pr.selected else Qt.CheckState.Unchecked)
            li.setData(Qt.ItemDataRole.UserRole, idx)
            self.prop_list.addItem(li)

        self.prop_list.blockSignals(False)
        if not self._proposals:
            self.lbl_summary.setText(
                "All files in this scope are already neatly organized! Try another strategy if you want to reorganize existing folders."
            )
            self.btn_apply.setEnabled(False)
            self.btn_apply.setText("Nothing to Sort")
        else:
            self.lbl_summary.setText(
                f"Ready to tidy {selected_cnt} / {len(self._proposals)} file(s) into {len(dest_folders)} clean folder(s). "
                "Existing pins, tags, PARA, and Drive links are preserved automatically — and every move can be undone in 1 click."
            )
            self.btn_apply.setEnabled(selected_cnt > 0)
            self.btn_apply.setText(f"Apply Auto-Sort ({selected_cnt})")

    def _on_item_check_changed(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self._proposals):
            self._proposals[idx].selected = item.checkState() == Qt.CheckState.Checked
            sel = sum(1 for p in self._proposals if p.selected)
            self.btn_apply.setEnabled(sel > 0)
            self.btn_apply.setText(f"Apply Auto-Sort ({sel})")

    def _set_all_checked(self, checked: bool) -> None:
        for p in self._proposals:
            p.selected = checked
        self._render_proposals()

    def _edit_selected_target(self) -> None:
        cur = self.prop_list.currentItem()
        if not cur:
            self.notify("Click a proposed move row first to edit its target folder.", tone="warn")
            return
        idx = cur.data(Qt.ItemDataRole.UserRole)
        if not isinstance(idx, int) or not (0 <= idx < len(self._proposals)):
            return
        pr = self._proposals[idx]
        cur_dir = pr.dst_rel.rsplit("/", 1)[0] if "/" in pr.dst_rel else ""
        fname = pr.src_rel.rsplit("/", 1)[-1]
        new_dir, ok = QInputDialog.getText(
            self, "Edit Target Folder", f"Destination folder inside vault for '{fname}':", text=cur_dir
        )
        if not ok:
            return
        clean = new_dir.replace("\\", "/").strip("/")
        cand_rel = f"{clean}/{fname}" if clean else fname
        vault = self.settings["vault_path"]
        if vault and auto_organizer.resolve_safe_vault_path(Path(vault), cand_rel) is None:
            self.notify("Destination must stay inside your vault folder.", tone="err")
            return
        pr.dst_rel = cand_rel
        pr.reason = "Custom destination"
        pr.selected = True
        self._render_proposals()

    def _apply_sort(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        strat = str(self.cmb_strategy.currentData() or "smart_college")
        rep = auto_organizer.apply_sort_plan(
            Path(vault), self.db, self._proposals, self._history_path(), strategy=strat
        )
        self._refresh_undo_button()
        if rep.moved > 0:
            audio_manager.play_sfx("sync_done")
            self.sort_applied.emit(rep)
            self.accept()
        else:
            self.notify(rep.message or "No files moved.", tone="warn")

    def _undo_last(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        rep = auto_organizer.undo_last_sort(Path(vault), self.db, self._history_path())
        self._refresh_undo_button()
        if rep.ok and rep.moved > 0:
            audio_manager.play_sfx("sync_done")
            self.sort_applied.emit(rep)
            self.notify(rep.message, tone="ok", quiet=True)
            self._regenerate_plan()
        else:
            self.notify(rep.message, tone="warn")


# ===========================================================================
# 8. Quick Move Files Dialog (Single or Multi-Select Bulk Move!)
# ===========================================================================
class MoveFilesDialog(VelvetFluidDialog):
    """Move 1 or more selected vault files into any existing or newly typed folder."""

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        rel_paths: list[str],
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        title = f"MOVE {len(rel_paths)} FILE{'S' if len(rel_paths) != 1 else ''}"
        super().__init__(title, QSize(540, 420), ui_scale, parent, accent_badge="EXPLORER")
        self.settings = settings
        self.db = db
        self.rel_paths = list(rel_paths)
        self.target_folder = ""
        sc = self.ui_scale

        vault = Path(settings["vault_path"]) if settings["vault_path"] else None
        suggested = ""
        suggested_reason = ""
        if vault and vault.is_dir() and rel_paths:
            first = db.get_file(rel_paths[0])
            if first:
                suggested, suggested_reason = auto_organizer.suggest_folder_for_file(
                    vault, db, first["name"], first.get("extracted_text") or "",
                    ignore_patterns=settings["ignore_patterns"],
                    fallback_folder=settings["notes_inbox_folder"] or "Velvet Notes",
                )

        lbl = QLabel(
            f"Choose or type a target folder inside your vault for {len(rel_paths)} selected item(s)."
            + (f"\nSmart suggestion: {suggested} ({suggested_reason})" if suggested else "")
        )
        lbl.setObjectName("muted")
        lbl.setWordWrap(True)
        self.body.addWidget(lbl)

        self.edit_dest = QLineEdit(suggested)
        self.edit_dest.setPlaceholderText("e.g. Semester_3/JarKom  or  Admin & Essentials")
        self.body.addWidget(self.edit_dest)

        self.folder_list = QListWidget()
        folders: list[str] = []
        if suggested:
            folders.append(suggested)
        if vault and vault.is_dir():
            for f in list_vault_folders(vault, settings["ignore_patterns"]):
                if f not in folders:
                    folders.append(f)
        for f in folders:
            prefix = "★ " if f == suggested else "[DIR] "
            li = QListWidgetItem(f"{prefix}{f}")
            li.setData(Qt.ItemDataRole.UserRole, f)
            self.folder_list.addItem(li)
        self.folder_list.itemClicked.connect(lambda it: self.edit_dest.setText(str(it.data(Qt.ItemDataRole.UserRole) or "")))
        self.folder_list.itemDoubleClicked.connect(lambda it: (self.edit_dest.setText(str(it.data(Qt.ItemDataRole.UserRole) or "")), self._confirm()))
        self.body.addWidget(self.folder_list, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = VelvetFluidButton("Cancel", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        btn_ok = VelvetFluidButton("Move Here", variant="primary", icon="move", scale=sc)
        btn_ok.clicked.connect(self._confirm)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_ok)
        self.body.addLayout(foot)

    def _confirm(self) -> None:
        self.target_folder = self.edit_dest.text().replace("\\", "/").strip("/")
        self.accept()


# ===========================================================================
# 9. Spotlight Quick-Jump Palette (`Ctrl+P` — Instant Search + Copy File!)
# ===========================================================================
class QuickJumpDialog(VelvetFluidDialog):
    """Raycast/Spotlight-style instant file & full-text jump palette (beats Windows Explorer search!)."""

    open_file_requested = pyqtSignal(str)
    copy_file_requested = pyqtSignal(str)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("VELVET QUICK JUMP", QSize(720, 520), ui_scale, parent, accent_badge="CTRL+P")
        self.settings = settings
        self.db = db
        self.selected_rel_path = ""
        sc = self.ui_scale

        self.edit_q = QLineEdit()
        self.edit_q.setObjectName("omnibox")
        self.edit_q.setPlaceholderText("Type filename, PDF content, margin note, KRS, OSPF, deadlock... (↑↓ Enter)")
        self.edit_q.textChanged.connect(self._run_search)
        self.edit_q.returnPressed.connect(self._open_selected)
        self.edit_q.installEventFilter(self)
        self.body.addWidget(self.edit_q)

        self.lbl_hint = QLabel("Searches filenames, PDF/DOCX/XLSX contents, tags & personal Margin Notes instantaneously.")
        self.lbl_hint.setObjectName("muted")
        self.body.addWidget(self.lbl_hint)

        self.results_list = QListWidget()
        self.results_list.itemDoubleClicked.connect(lambda _it: self._open_selected())
        self.body.addWidget(self.results_list, 1)

        foot = QHBoxLayout()
        btn_copy = VelvetFluidButton("Copy File (Ctrl+V Ready)", variant="gold", icon="copy", scale=sc, sfx="none")
        btn_copy.setToolTip("Copy actual file to clipboard so you can Ctrl+V straight into WhatsApp/Chrome/Explorer")
        btn_copy.clicked.connect(self._copy_selected)
        btn_ext = VelvetFluidButton("Open in App", variant="soft", icon="open", scale=sc)
        btn_ext.clicked.connect(self._open_external)
        btn_open = VelvetFluidButton("Preview Now", variant="primary", icon="jump", scale=sc)
        btn_open.clicked.connect(self._open_selected)
        foot.addWidget(btn_copy)
        foot.addWidget(btn_ext)
        foot.addStretch(1)
        foot.addWidget(btn_open)
        self.body.addLayout(foot)

        self._run_search()
        self.edit_q.setFocus()

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.edit_q and event.type() == event.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                row = min(self.results_list.count() - 1, self.results_list.currentRow() + 1)
                if row >= 0:
                    self.results_list.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Up:
                row = max(0, self.results_list.currentRow() - 1)
                if row >= 0:
                    self.results_list.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def _run_search(self) -> None:
        q = self.edit_q.text().strip()
        if q:
            items = self.db.query_files(search=q, limit=40)
            self.lbl_hint.setText(f"{len(items)} instant match{'es' if len(items) != 1 else ''} for '{q}'")
        else:
            rec = self.db.get_recently_opened(limit=8)
            ess = self.db.get_quick_essentials(limit=12)
            seen: set[str] = set()
            items = []
            for it in (*rec, *ess):
                if it["rel_path"] not in seen:
                    seen.add(it["rel_path"])
                    items.append(it)
            if not items:
                items = self.db.query_files(limit=25)
            self.lbl_hint.setText("Recent & Quick Essentials — start typing to search inside every PDF, doc, and note!")

        self.results_list.clear()
        for it in items:
            loc = it.get("folder_rel") or "(Vault Root)"
            st = (it.get("study_status") or "unread").upper()
            st_tag = f" · {st}" if st != "UNREAD" else ""
            snip = (it.get("snippet") or "").replace("\n", " ").strip()
            line2 = f"   {loc}{st_tag}" + (f"  —  {snip[:95]}" if snip else "")
            li = QListWidgetItem(f"[{it['ext'].lstrip('.').upper() or 'FILE'}]  {it['name']}\n{line2}")
            li.setData(Qt.ItemDataRole.UserRole, it["rel_path"])
            self.results_list.addItem(li)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _current_rel(self) -> str:
        cur = self.results_list.currentItem()
        return str(cur.data(Qt.ItemDataRole.UserRole) or "") if cur else ""

    def _open_selected(self) -> None:
        rel = self._current_rel()
        if not rel:
            return
        self.selected_rel_path = rel
        self.open_file_requested.emit(rel)
        self.accept()

    def _copy_selected(self) -> None:
        rel = self._current_rel()
        vault = self.settings["vault_path"]
        if not rel or not vault:
            return
        abs_p = resolve_safe_vault_path(Path(vault), rel)
        if abs_p and copy_file_to_clipboard(abs_p):
            audio_manager.play_sfx("sync_done")
            self.copy_file_requested.emit(rel)
            self.notify(f"Copied '{abs_p.name}' — press Ctrl+V in WhatsApp/Chrome/Explorer!", tone="ok", quiet=True)
        else:
            self.notify("Could not copy file to clipboard.", tone="err")

    def _open_external(self) -> None:
        rel = self._current_rel()
        vault = self.settings["vault_path"]
        if not rel or not vault:
            return
        abs_p = resolve_safe_vault_path(Path(vault), rel)
        if abs_p:
            ok, err = app_paths.open_with_default_app(abs_p)
            if not ok:
                self.notify(err, tone="err")
            else:
                self.accept()


# ===========================================================================
# 10. Duplicate File Finder Dialog (Reclaim Space in Messy Vaults!)
# ===========================================================================
class DuplicateFinderDialog(VelvetFluidDialog):
    """Find byte-identical duplicate files across folders and safely remove redundant copies."""

    vault_mutated = pyqtSignal()

    def __init__(
        self,
        settings: SettingsStore,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("DUPLICATE FILE CLEANER", QSize(740, 560), ui_scale, parent, accent_badge="SHA-256")
        self.settings = settings
        self._groups: list[vault_tools.DuplicateGroup] = []
        sc = self.ui_scale

        top = _card("velvetGoldCard")
        tl = QVBoxLayout(top)
        tl.setContentsMargins(sp(12, sc), sp(10, sc), sp(12, sc), sp(10, sc))
        self.lbl_summary = QLabel("Scanning vault for byte-identical duplicate files...")
        self.lbl_summary.setObjectName("muted")
        self.lbl_summary.setWordWrap(True)
        tl.addWidget(self.lbl_summary)
        self.body.addWidget(top)

        self.dup_list = QListWidget()
        self.dup_list.itemChanged.connect(self._update_delete_btn)
        self.body.addWidget(self.dup_list, 1)

        foot = QHBoxLayout()
        btn_rescan = VelvetFluidButton("Rescan", variant="soft", icon="refresh", scale=sc)
        btn_rescan.clicked.connect(self._scan)
        foot.addWidget(btn_rescan)
        foot.addStretch(1)
        btn_close = VelvetFluidButton("Close", variant="soft", scale=sc)
        btn_close.clicked.connect(self.reject)
        self.btn_del = VelvetFluidButton("Delete Selected Duplicates", variant="danger", icon="reset", scale=sc)
        self.btn_del.clicked.connect(self._delete_checked)
        foot.addWidget(btn_close)
        foot.addWidget(self.btn_del)
        self.body.addLayout(foot)

        self._scan()

    @staticmethod
    def _fmt_bytes(n: int) -> str:
        if n < 1024:
            return f"{n} B"
        if n < 1024 * 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n / (1024 * 1024):.2f} MB"

    def _scan(self) -> None:
        vault = self.settings["vault_path"]
        self.dup_list.blockSignals(True)
        self.dup_list.clear()
        self._groups = []
        if vault and Path(vault).is_dir():
            self._groups = vault_tools.find_duplicate_files(
                Path(vault),
                self.settings["ignore_patterns"],
                file_filter_profile=self.settings["file_filter_profile"],
                notes_inbox_folder=self.settings["notes_inbox_folder"],
            )

        total_wasted = sum(g.wasted_bytes for g in self._groups)
        total_dups = sum(len(g.redundant_rels) for g in self._groups)
        if not self._groups:
            self.lbl_summary.setText("Zero byte-identical duplicate files found — your vault storage is super clean!")
        else:
            self.lbl_summary.setText(
                f"Found {len(self._groups)} duplicate group(s) ({total_dups} redundant copy/copies, "
                f"{self._fmt_bytes(total_wasted)} reclaimable). "
                "The cleanest copy in each group is automatically kept safe; checked copies will be deleted."
            )
            for grp in self._groups:
                keep_li = QListWidgetItem(f"[KEEP SAFE]  {grp.keep_rel}  ({self._fmt_bytes(grp.size)})")
                keep_li.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.dup_list.addItem(keep_li)
                for dup_rel in grp.redundant_rels:
                    li = QListWidgetItem(f"   [DUPLICATE]  {dup_rel}")
                    li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    li.setCheckState(Qt.CheckState.Checked)
                    li.setData(Qt.ItemDataRole.UserRole, (dup_rel, grp.size))
                    self.dup_list.addItem(li)

        self.dup_list.blockSignals(False)
        self._update_delete_btn()

    def _checked_items(self) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        for i in range(self.dup_list.count()):
            li = self.dup_list.item(i)
            data = li.data(Qt.ItemDataRole.UserRole)
            if data and li.checkState() == Qt.CheckState.Checked:
                out.append(data)
        return out

    def _update_delete_btn(self) -> None:
        checked = self._checked_items()
        sz = sum(x[1] for x in checked)
        self.btn_del.setEnabled(len(checked) > 0)
        self.btn_del.setText(
            f"Delete {len(checked)} Duplicate(s) ({self._fmt_bytes(sz)})" if checked else "Nothing Selected"
        )

    def _delete_checked(self) -> None:
        checked = self._checked_items()
        vault = self.settings["vault_path"]
        if not checked or not vault:
            return
        ans = QMessageBox.question(
            self,
            "Delete Duplicate Copies",
            f"Permanently delete {len(checked)} duplicate file(s)?\nThe cleanest original copy of each group is preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        deleted, reclaimed, errs = vault_tools.delete_duplicate_files(Path(vault), [x[0] for x in checked])
        if deleted:
            audio_manager.play_sfx("sync_done")
            self.vault_mutated.emit()
            self.notify(f"Removed {deleted} duplicate(s), freed {self._fmt_bytes(reclaimed)}!", tone="ok", quiet=True)
        if errs:
            self.notify(f"Some files could not be deleted: {errs[0]}", tone="warn")
        self._scan()


# ===========================================================================
# 11. Exam Cheat-Sheet Compiler Dialog (Merge Course Notes + PDF Margin Notes!)
# ===========================================================================
class CheatSheetDialog(VelvetFluidDialog):
    """Compile all Markdown notes, PDF/Slide Margin Notes & AI Summaries for a Course or Tag into 1 `.md`."""

    cheatsheet_created = pyqtSignal(str)

    def __init__(
        self,
        settings: SettingsStore,
        db: VaultDB,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("EXAM CHEAT-SHEET COMPILER", QSize(620, 440), ui_scale, parent, accent_badge="STUDY PACK")
        self.settings = settings
        self.db = db
        sc = self.ui_scale

        intro = QLabel(
            "Select a Course or #Tag to merge all Markdown notes, personal Margin Study Notes "
            "attached to PDFs/slides, and AI Summaries into one clean Exam Cheat-Sheet (.md)."
        )
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        self.body.addWidget(intro)

        form = QFormLayout()
        self.cmb_scope = VelvetComboBox()
        for sem in db.get_academic_tree():
            for c in sem["courses"]:
                self.cmb_scope.addItem(
                    f"[Course] {sem['semester']} · {c['name']} ({c['count']} files)",
                    ("course", sem["semester"], c["name"]),
                )
        for tag, cnt in db.get_all_tags():
            self.cmb_scope.addItem(f"[Tag] #{tag} ({cnt} files)", ("tag", tag, ""))
        self.cmb_scope.currentIndexChanged.connect(self._update_preview)
        form.addRow("Course or Tag:", self.cmb_scope)

        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText("e.g. Cheat-Sheet UAS JarKom")
        form.addRow("Output Note Title:", self.edit_title)
        self.body.addLayout(form)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.body.addWidget(self.preview_box, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_cancel = VelvetFluidButton("Cancel", variant="soft", scale=sc)
        btn_cancel.clicked.connect(self.reject)
        self.btn_go = VelvetFluidButton("Compile Cheat-Sheet (.md)", variant="primary", icon="cheatsheet", scale=sc)
        self.btn_go.clicked.connect(self._compile)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_go)
        self.body.addLayout(foot)

        self._update_preview()

    def _update_preview(self) -> None:
        data = self.cmb_scope.currentData()
        if not data:
            self.preview_box.setPlainText("No courses or tags detected yet. Open a vault or add tags first.")
            self.btn_go.setEnabled(False)
            return
        self.btn_go.setEnabled(True)
        kind, a, b = data
        if kind == "course":
            items = self.db.query_files(semester=a, course=b, limit=200)
            self.edit_title.setText(f"Cheat-Sheet - {b}")
        else:
            items = self.db.query_files(tag=a, limit=200)
            self.edit_title.setText(f"Cheat-Sheet - #{a}")

        lines = [f"Matched {len(items)} file(s):"]
        for it in items:
            flags = []
            if it["doc_kind"] == "note":
                flags.append("Markdown")
            if (it.get("custom_note") or "").strip():
                flags.append("Margin Note")
            if (it.get("summary") or "").strip():
                flags.append("AI Summary")
            st = (it.get("study_status") or "unread").upper()
            lines.append(f"• {it['name']}  [{st}]" + (f"  ({', '.join(flags)})" if flags else ""))
        self.preview_box.setPlainText("\n".join(lines))

    def _compile(self) -> None:
        vault = self.settings["vault_path"]
        data = self.cmb_scope.currentData()
        if not vault or not Path(vault).is_dir() or not data:
            return
        kind, a, b = data
        dest = ""
        if self.settings["file_filter_profile"] != "all_files":
            dest = self.settings["notes_inbox_folder"] or "Velvet Notes"
        created, included, err = vault_tools.compile_study_cheatsheet(
            Path(vault),
            self.db,
            title=self.edit_title.text().strip(),
            semester=a if kind == "course" else "",
            course=b if kind == "course" else "",
            tag=a if kind == "tag" else "",
            dest_folder=dest,
        )
        if err or created is None:
            self.notify(err or "Failed to compile cheat-sheet.", tone="err")
            return
        rel = created.relative_to(Path(vault).resolve()).as_posix()
        audio_manager.play_sfx("sync_done")
        self.cheatsheet_created.emit(rel)
        self.accept()

