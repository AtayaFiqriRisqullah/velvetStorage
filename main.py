# -*- coding: utf-8 -*-
"""Velvet Storage — Modern Velvet Room Second Brain for Windows.

Mounts your existing local college/personal folder hierarchy in-place (e.g. `D:\\Kuliah`),
adds instant SQLite FTS5 full-text search across notes/PDFs/Office docs/code, PARA + tags + pins,
automatic Google Drive sync (user-selected Google Account & Drive Folder), opt-in AI Compendium,
and seamless Morgana Companion integration.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QShortcut, QTextDocument
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import ai_service
import app_paths
import drive_sync
import morgana_bridge
from indexer import (
    IMAGE_EXTENSIONS,
    NOTE_EXTENSIONS,
    ScanReport,
    create_markdown_note,
    import_external_file,
    list_vault_folders,
    resolve_safe_vault_path,
    safe_filename,
    scan_vault,
    to_roman,
)
from settings_store import SettingsStore, UI_SCALE_PRESETS
from theme import (
    VelvetDivider,
    VelvetEmblem,
    VelvetHeaderFrame,
    app_qss,
    load_fonts,
    markdown_preview_html,
    sp,
    velvet_mono_font,
)
from ui_dialogs import (
    AskVaultDialog,
    DriveSyncDialog,
    MorganaBridgeDialog,
    QuickCaptureDialog,
    SettingsDialog,
)
from vault_db import PARA_BUCKETS, VaultDB

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("velvet.main")


def _fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _fmt_mtime(ts: float) -> str:
    if ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%d %b %Y %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _kind_badge(doc_kind: str, ext: str) -> str:
    mapping = {
        "note": "MD",
        "pdf": "PDF",
        "office": ext.lstrip(".").upper()[:4] or "DOC",
        "image": "IMG",
        "code": ext.lstrip(".").upper()[:4] or "CODE",
    }
    return mapping.get(doc_kind, ext.lstrip(".").upper()[:4] or "FILE")


class _MainSignals(QObject):
    scan_progress = pyqtSignal(int, str)
    scan_done = pyqtSignal(object)
    drive_done = pyqtSignal(object)
    ai_done = pyqtSignal(str, str, object, str)
    bridge_capture = pyqtSignal(str)
    bridge_open = pyqtSignal(str)


class VelvetMainWindow(QMainWindow):
    """Main 3-pane Velvet Storage desktop window."""

    def __init__(self, data_dir: Path | None = None) -> None:
        super().__init__()
        self.data_dir = Path(data_dir) if data_dir else app_paths.app_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings = SettingsStore(self.data_dir / "settings.json")
        self.db = VaultDB(self.data_dir / "velvet_index.db")

        self.ui_scale: float = max(0.75, min(1.50, float(self.settings["ui_scale"]) / 100.0))
        self._signals = _MainSignals(self)
        self._signals.scan_progress.connect(self._on_scan_progress)
        self._signals.scan_done.connect(self._on_scan_done)
        self._signals.drive_done.connect(self._on_bg_drive_done)
        self._signals.ai_done.connect(self._on_ai_distill_done)
        self._signals.bridge_capture.connect(self._on_bridge_capture)
        self._signals.bridge_open.connect(self._on_bridge_open)

        # Navigation & selection state
        self._active_view = "all"          # all | pinned | notes | admin | pdfs | recent
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_para = ""
        self._active_tag = ""
        self._current_item: dict | None = None
        self._pending_open_rel = ""
        self._note_dirty = False
        self._loading_editor = False
        self._scan_busy = False
        self._drive_busy = False
        self._quitting = False

        # Auto-detect Morgana once if not set yet
        if not self.settings["morgana_data_dir"]:
            detected = morgana_bridge.auto_detect_morgana_dir(self.data_dir)
            if detected:
                self.settings.set(morgana_data_dir=str(detected))

        self.bridge_server: morgana_bridge.VelvetBridgeServer | None = None

        self.setWindowTitle("Velvet Storage — Second Brain")
        icon_path = app_paths.resource_path("assets/velvet_icon.png")
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(sp(1280, self.ui_scale, 940), sp(780, self.ui_scale, 580))
        self.setAcceptDrops(True)

        # Timers (cleaned up on close)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(180)
        self._search_debounce.timeout.connect(self._refresh_file_list)

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(600)
        self._autosave_timer.timeout.connect(self._save_active_note)

        self._auto_index_timer = QTimer(self)
        self._auto_index_timer.timeout.connect(self._trigger_scan_quiet)

        self._auto_drive_timer = QTimer(self)
        self._auto_drive_timer.timeout.connect(self._trigger_bg_drive_sync)

        self._build_ui()
        self._setup_shortcuts()
        self._setup_tray()
        self._apply_ui_scale(int(self.settings["ui_scale"]), persist=False)
        self._restart_bridge()
        self._configure_timers()
        self._refresh_all_views()

        if self.settings["vault_path"] and Path(self.settings["vault_path"]).is_dir():
            QTimer.singleShot(250, self._trigger_scan_quiet)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # --- Top Modern Velvet Header ---
        self.header = VelvetHeaderFrame()
        h_lay = QHBoxLayout(self.header)
        h_lay.setContentsMargins(14, 9, 14, 9)
        h_lay.setSpacing(10)

        self.emblem = VelvetEmblem(34)
        h_lay.addWidget(self.emblem)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        self.lbl_brand = QLabel("VELVET STORAGE")
        self.lbl_brand.setObjectName("brandTitle")
        self.lbl_vault_sub = QLabel("No vault mounted")
        self.lbl_vault_sub.setObjectName("brandSubtitle")
        brand_col.addWidget(self.lbl_brand)
        brand_col.addWidget(self.lbl_vault_sub)
        h_lay.addLayout(brand_col)

        self.btn_switch_vault = QPushButton("Open Folder")
        self.btn_switch_vault.clicked.connect(self._choose_vault_folder)
        h_lay.addWidget(self.btn_switch_vault)

        h_lay.addSpacing(8)
        self.omnibox = QLineEdit()
        self.omnibox.setObjectName("omnibox")
        self.omnibox.setClearButtonEnabled(True)
        self.omnibox.setPlaceholderText("Search notes, PDFs, KRS, JarKom, tags, code... (Ctrl+K)")
        self.omnibox.textChanged.connect(lambda: self._search_debounce.start())
        h_lay.addWidget(self.omnibox, 1)

        self.btn_new_note = QPushButton("+ Note")
        self.btn_new_note.setObjectName("primaryBtn")
        self.btn_new_note.clicked.connect(self._create_note_prompt)
        self.btn_capture = QPushButton("Capture")
        self.btn_capture.setObjectName("goldBtn")
        self.btn_capture.clicked.connect(self._open_quick_capture)
        self.btn_ask_ai = QPushButton("Ask AI")
        self.btn_ask_ai.clicked.connect(self._open_ask_vault)
        self.btn_drive = QPushButton("Drive Sync")
        self.btn_drive.clicked.connect(self._open_drive_dialog)
        self.btn_morgana = QPushButton("Morgana")
        self.btn_morgana.setObjectName("morganaBtn")
        self.btn_morgana.clicked.connect(lambda: self._open_morgana_dialog(None))
        self.btn_settings = QPushButton("Settings")
        self.btn_settings.clicked.connect(self._open_settings)

        for b in (self.btn_new_note, self.btn_capture, self.btn_ask_ai, self.btn_drive, self.btn_morgana, self.btn_settings):
            h_lay.addWidget(b)

        root_lay.addWidget(self.header)

        # --- Main 3-Pane Splitter ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # PANE 1: Left Sanctuary Navigation Rail
        self.rail = QWidget()
        self.rail.setObjectName("railPanel")
        self.rail.setMinimumWidth(210)
        rail_outer = QVBoxLayout(self.rail)
        rail_outer.setContentsMargins(0, 0, 0, 0)

        rail_scroll = QScrollArea()
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rail_scroll.viewport().setObjectName("scrollViewport")
        rail_body = QWidget()
        rail_body.setObjectName("scrollBody")
        r_lay = QVBoxLayout(rail_body)
        r_lay.setContentsMargins(10, 10, 10, 10)
        r_lay.setSpacing(6)

        sec_views = QLabel("SANCTUARY VIEWS")
        sec_views.setObjectName("sectionLabel")
        r_lay.addWidget(sec_views)

        self._nav_buttons: dict[str, QPushButton] = {}
        for key, label in (
            ("all", "All Vault"),
            ("pinned", "Pinned Favorites"),
            ("notes", "Markdown Notes"),
            ("admin", "Admin && Essentials"),
            ("pdfs", "PDFs && Slides"),
            ("recent", "Recently Modified"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("navBtn")
            btn.clicked.connect(lambda _=False, k=key: self._select_view(k))
            r_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        r_lay.addWidget(VelvetDivider())
        sec_para = QLabel("PARA METHOD")
        sec_para.setObjectName("sectionLabel")
        r_lay.addWidget(sec_para)

        para_grid = QGridLayout()
        para_grid.setSpacing(5)
        self._para_buttons: dict[str, QPushButton] = {}
        for idx, p_name in enumerate(("Project", "Area", "Resource", "Archive")):
            pb = QPushButton(p_name)
            pb.setObjectName("pillBtn")
            pb.clicked.connect(lambda _=False, p=p_name: self._toggle_para_filter(p))
            para_grid.addWidget(pb, idx // 2, idx % 2)
            self._para_buttons[p_name] = pb
        r_lay.addLayout(para_grid)

        r_lay.addWidget(VelvetDivider())
        sec_acad = QLabel("SEMESTERS & COURSES")
        sec_acad.setObjectName("sectionLabel")
        r_lay.addWidget(sec_acad)

        self.academic_tree = QTreeWidget()
        self.academic_tree.setHeaderHidden(True)
        self.academic_tree.setMinimumHeight(145)
        self.academic_tree.itemClicked.connect(self._on_academic_clicked)
        r_lay.addWidget(self.academic_tree)

        r_lay.addWidget(VelvetDivider())
        sec_dirs = QLabel("FOLDERS")
        sec_dirs.setObjectName("sectionLabel")
        r_lay.addWidget(sec_dirs)

        self.folder_tree = QTreeWidget()
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setMinimumHeight(145)
        self.folder_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_tree.customContextMenuRequested.connect(self._folder_context_menu)
        self.folder_tree.itemClicked.connect(self._on_folder_clicked)
        r_lay.addWidget(self.folder_tree)

        r_lay.addWidget(VelvetDivider())
        sec_tags = QLabel("TAGS")
        sec_tags.setObjectName("sectionLabel")
        r_lay.addWidget(sec_tags)

        self.tags_list = QListWidget()
        self.tags_list.setMaximumHeight(95)
        self.tags_list.itemClicked.connect(self._on_tag_clicked)
        r_lay.addWidget(self.tags_list)
        r_lay.addStretch()

        rail_scroll.setWidget(rail_body)
        rail_outer.addWidget(rail_scroll)
        self.splitter.addWidget(self.rail)

        # PANE 2: Center Knowledge & File List
        self.list_panel = QWidget()
        self.list_panel.setObjectName("listPanel")
        self.list_panel.setMinimumWidth(315)
        l_lay = QVBoxLayout(self.list_panel)
        l_lay.setContentsMargins(10, 10, 10, 8)
        l_lay.setSpacing(6)

        lh_row = QHBoxLayout()
        self.lbl_list_title = QLabel("ALL VAULT")
        self.lbl_list_title.setObjectName("heading")
        self.lbl_list_count = QLabel("0 items")
        self.lbl_list_count.setObjectName("badgeCobalt")
        lh_row.addWidget(self.lbl_list_title, 1)
        lh_row.addWidget(self.lbl_list_count)
        l_lay.addLayout(lh_row)

        la_row = QHBoxLayout()
        la_row.setSpacing(5)
        btn_add_dir = QPushButton("+ Folder")
        btn_add_dir.clicked.connect(self._create_subfolder_prompt)
        btn_import = QPushButton("Import")
        btn_import.clicked.connect(self._import_files_prompt)
        self.btn_scan = QPushButton("Scan")
        self.btn_scan.clicked.connect(lambda: self._trigger_scan(force=False))
        btn_clear_f = QPushButton("Reset")
        btn_clear_f.clicked.connect(self._clear_filters)
        for b in (btn_add_dir, btn_import, self.btn_scan, btn_clear_f):
            la_row.addWidget(b)
        l_lay.addLayout(la_row)

        self.file_list = QListWidget()
        self.file_list.setObjectName("vaultList")
        self.file_list.setWordWrap(True)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._file_context_menu)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        self.file_list.itemDoubleClicked.connect(self._open_selected_external)
        l_lay.addWidget(self.file_list, 1)
        self.splitter.addWidget(self.list_panel)

        # PANE 3: Right Workspace (Welcome / Markdown Editor / Document Inspector)
        self.detail_panel = QWidget()
        self.detail_panel.setObjectName("detailPanel")
        d_lay = QVBoxLayout(self.detail_panel)
        d_lay.setContentsMargins(14, 10, 14, 10)
        d_lay.setSpacing(8)

        self.detail_stack = QStackedWidget()
        self._build_welcome_page()
        self._build_note_editor_page()
        self._build_inspector_page()
        d_lay.addWidget(self.detail_stack, 1)
        self.splitter.addWidget(self.detail_panel)

        self.splitter.setSizes([255, 390, 620])
        root_lay.addWidget(self.splitter, 1)

        # --- Bottom Velvet Status Strip ---
        self.status_strip = QWidget()
        self.status_strip.setObjectName("statusStrip")
        st_lay = QHBoxLayout(self.status_strip)
        st_lay.setContentsMargins(12, 5, 12, 5)
        st_lay.setSpacing(10)

        self.lbl_stats = QLabel("Ready")
        self.lbl_stats.setObjectName("muted")
        st_lay.addWidget(self.lbl_stats, 1)

        self.btn_status_drive = QPushButton("Drive: Off")
        self.btn_status_drive.setObjectName("pillBtn")
        self.btn_status_drive.clicked.connect(self._open_drive_dialog)
        self.btn_status_morgana = QPushButton("Morgana: Unlinked")
        self.btn_status_morgana.setObjectName("pillBtn")
        self.btn_status_morgana.clicked.connect(lambda: self._open_morgana_dialog(None))
        st_lay.addWidget(self.btn_status_drive)
        st_lay.addWidget(self.btn_status_morgana)

        scale_lbl = QLabel("Scale:")
        scale_lbl.setObjectName("muted")
        st_lay.addWidget(scale_lbl)
        self._scale_btns: dict[int, QPushButton] = {}
        for sc in UI_SCALE_PRESETS:
            sb = QPushButton(f"{sc}%")
            sb.setObjectName("pillBtn")
            sb.clicked.connect(lambda _=False, val=sc: self._apply_ui_scale(val, persist=True))
            st_lay.addWidget(sb)
            self._scale_btns[sc] = sb

        root_lay.addWidget(self.status_strip)

    def _build_welcome_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("velvetGoldCard")
        card.setMaximumWidth(560)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 26, 28, 26)
        cl.setSpacing(12)

        em_row = QHBoxLayout()
        em_row.addStretch()
        em_row.addWidget(VelvetEmblem(64))
        em_row.addStretch()
        cl.addLayout(em_row)

        h = QLabel("WELCOME TO THE VELVET STORAGE")
        h.setObjectName("heading")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(h)

        sub = QLabel(
            "Mount your existing Windows folder (such as D:\\Kuliah) in-place.\n"
            "Velvet Storage auto-detects Semesters, Courses, KRS/Admin docs, indexes PDFs & Office files,\n"
            "syncs automatically with your chosen Google Drive folder, and links directly to Morgana Companion."
        )
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        cl.addWidget(sub)
        cl.addWidget(VelvetDivider())

        b1 = QPushButton("Open Existing Local Folder (e.g. D:\\Kuliah)")
        b1.setObjectName("primaryBtn")
        b1.clicked.connect(self._choose_vault_folder)
        b2 = QPushButton("Configure Google Drive Auto-Sync")
        b2.setObjectName("goldBtn")
        b2.clicked.connect(self._open_drive_dialog)
        b3 = QPushButton("Connect Morgana Companion")
        b3.setObjectName("morganaBtn")
        b3.clicked.connect(lambda: self._open_morgana_dialog(None))
        cl.addWidget(b1)
        cl.addWidget(b2)
        cl.addWidget(b3)

        lay.addWidget(card)
        self.detail_stack.addWidget(page)  # index 0

    def _build_note_editor_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # Header + metadata bar
        top = QHBoxLayout()
        self.note_title_lbl = QLabel("Untitled.md")
        self.note_title_lbl.setObjectName("heading")
        self.note_course_badge = QLabel("")
        self.note_course_badge.setObjectName("badgeGold")
        self.note_save_lbl = QLabel("Saved")
        self.note_save_lbl.setObjectName("muted")
        top.addWidget(self.note_title_lbl, 1)
        top.addWidget(self.note_course_badge)
        top.addWidget(self.note_save_lbl)
        lay.addLayout(top)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.btn_note_pin = QPushButton("Pin")
        self.btn_note_pin.setObjectName("pillBtn")
        self.btn_note_pin.clicked.connect(self._toggle_current_pin)
        self.cmb_note_para = QComboBox()
        self.cmb_note_para.addItems(["(PARA)", "Project", "Area", "Resource", "Archive"])
        self.cmb_note_para.currentIndexChanged.connect(self._on_note_meta_changed)
        self.edit_note_tags = QLineEdit()
        self.edit_note_tags.setPlaceholderText("tags: uas, jarkom, penting...")
        self.edit_note_tags.editingFinished.connect(self._on_note_meta_changed)
        self.cmb_note_mode = QComboBox()
        self.cmb_note_mode.addItems(["Split", "Edit", "Preview"])
        self.cmb_note_mode.currentIndexChanged.connect(self._update_note_view_mode)
        meta.addWidget(self.btn_note_pin)
        meta.addWidget(self.cmb_note_para)
        meta.addWidget(self.edit_note_tags, 1)
        meta.addWidget(self.cmb_note_mode)
        lay.addLayout(meta)

        # Action toolbar
        act = QHBoxLayout()
        act.setSpacing(6)
        btn_open = QPushButton("Open App")
        btn_open.clicked.connect(self._open_selected_external)
        btn_exp = QPushButton("Explorer")
        btn_exp.clicked.connect(self._reveal_selected_explorer)
        btn_sum = QPushButton("AI Summarize")
        btn_sum.setObjectName("goldBtn")
        btn_sum.clicked.connect(lambda: self._distill_current("summary"))
        btn_quiz = QPushButton("AI Quiz")
        btn_quiz.clicked.connect(lambda: self._distill_current("quiz"))
        btn_morg = QPushButton("Send to Morgana")
        btn_morg.setObjectName("morganaBtn")
        btn_morg.clicked.connect(lambda: self._open_morgana_dialog(self._current_item))
        for b in (btn_open, btn_exp, btn_sum, btn_quiz, btn_morg):
            act.addWidget(b)
        act.addStretch()
        lay.addLayout(act)

        self.note_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.note_editor = QPlainTextEdit()
        self.note_editor.setFont(velvet_mono_font(13, self.ui_scale))
        self.note_editor.textChanged.connect(self._on_note_text_changed)

        self.note_preview = QTextBrowser()
        self.note_preview.setOpenExternalLinks(True)
        self.note_splitter.addWidget(self.note_editor)
        self.note_splitter.addWidget(self.note_preview)
        self.note_splitter.setSizes([320, 320])
        lay.addWidget(self.note_splitter, 1)

        self.detail_stack.addWidget(page)  # index 1

    def _build_inspector_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.insp_title = QLabel("Document")
        self.insp_title.setObjectName("heading")
        self.insp_title.setWordWrap(True)
        self.insp_sync_badge = QLabel("UNSYNCED")
        self.insp_sync_badge.setObjectName("badgeCobalt")
        top.addWidget(self.insp_title, 1)
        top.addWidget(self.insp_sync_badge)
        lay.addLayout(top)

        self.insp_path_lbl = QLabel("")
        self.insp_path_lbl.setObjectName("muted")
        self.insp_path_lbl.setWordWrap(True)
        lay.addWidget(self.insp_path_lbl)

        # Metadata overlay controls
        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.btn_insp_pin = QPushButton("Pin")
        self.btn_insp_pin.setObjectName("pillBtn")
        self.btn_insp_pin.clicked.connect(self._toggle_current_pin)
        self.cmb_insp_para = QComboBox()
        self.cmb_insp_para.addItems(["(PARA)", "Project", "Area", "Resource", "Archive"])
        self.cmb_insp_para.currentIndexChanged.connect(self._on_insp_meta_changed)
        self.edit_insp_tags = QLineEdit()
        self.edit_insp_tags.setPlaceholderText("tags: krs, uas, important...")
        self.edit_insp_tags.editingFinished.connect(self._on_insp_meta_changed)
        meta.addWidget(self.btn_insp_pin)
        meta.addWidget(self.cmb_insp_para)
        meta.addWidget(self.edit_insp_tags, 1)
        lay.addLayout(meta)

        # Primary file actions
        act = QHBoxLayout()
        act.setSpacing(6)
        btn_open = QPushButton("Open File")
        btn_open.setObjectName("primaryBtn")
        btn_open.clicked.connect(self._open_selected_external)
        btn_exp = QPushButton("Show in Explorer")
        btn_exp.clicked.connect(self._reveal_selected_explorer)
        btn_sum = QPushButton("AI Summarize -> .md")
        btn_sum.setObjectName("goldBtn")
        btn_sum.clicked.connect(lambda: self._distill_current("summary"))
        btn_quiz = QPushButton("AI Study Quiz")
        btn_quiz.clicked.connect(lambda: self._distill_current("quiz"))
        btn_morg = QPushButton("Send to Morgana")
        btn_morg.setObjectName("morganaBtn")
        btn_morg.clicked.connect(lambda: self._open_morgana_dialog(self._current_item))
        for b in (btn_open, btn_exp, btn_sum, btn_quiz, btn_morg):
            act.addWidget(b)
        act.addStretch()
        lay.addLayout(act)

        lay.addWidget(VelvetDivider())

        # Image preview label (shown only for images)
        self.insp_img_lbl = QLabel()
        self.insp_img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.insp_img_lbl.setMinimumHeight(200)
        self.insp_img_lbl.setVisible(False)
        lay.addWidget(self.insp_img_lbl)

        # Summary + Extracted text viewer
        self.insp_text = QTextBrowser()
        self.insp_text.setOpenExternalLinks(True)
        lay.addWidget(self.insp_text, 1)

        self.detail_stack.addWidget(page)  # index 2

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._create_note_prompt)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self, activated=self._open_quick_capture)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_active_note)

    def _setup_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon_path = app_paths.resource_path("assets/velvet_icon.png")
        icon = QIcon(str(icon_path)) if icon_path.is_file() else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("Velvet Storage — Second Brain")
        menu = QMenu()
        act_show = QAction("Open Velvet Storage", self)
        act_show.triggered.connect(self._restore_from_tray)
        act_cap = QAction("Quick Capture", self)
        act_cap.triggered.connect(self._open_quick_capture)
        act_sync = QAction("Sync Google Drive Now", self)
        act_sync.triggered.connect(self._trigger_bg_drive_sync)
        act_quit = QAction("Quit Velvet Storage", self)
        act_quit.triggered.connect(self._quit_completely)
        menu.addAction(act_show)
        menu.addAction(act_cap)
        menu.addAction(act_sync)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        tray.show()
        self.tray = tray

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_completely(self) -> None:
        self._quitting = True
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_active_note()
        if not self._quitting and self.settings["minimize_to_tray"] and self.tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            return
        self._search_debounce.stop()
        self._autosave_timer.stop()
        self._auto_index_timer.stop()
        self._auto_drive_timer.stop()
        if self.bridge_server:
            self.bridge_server.stop()
        if self.tray:
            self.tray.hide()
        self.db.close()
        event.accept()
        if self._quitting or not (self.settings["minimize_to_tray"] and self.tray):
            app = QApplication.instance()
            if app is not None and not app.closingDown():
                QTimer.singleShot(0, app.quit)

    # ------------------------------------------------------------------
    # Live UI Scale (75% - 150%)
    # ------------------------------------------------------------------
    def _apply_ui_scale(self, pct: int, *, persist: bool = True) -> None:
        pct = max(75, min(150, int(pct)))
        self.ui_scale = pct / 100.0
        if persist:
            self.settings.set(ui_scale=pct)
        app = QApplication.instance()
        if app:
            load_fonts()
            app.setStyleSheet(app_qss(self.ui_scale))
        self.emblem.set_emblem_size(sp(34, self.ui_scale, 24))
        self.note_editor.setFont(velvet_mono_font(13, self.ui_scale))
        for sc, btn in self._scale_btns.items():
            btn.setProperty("active", "true" if sc == pct else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if self._current_item and self.detail_stack.currentIndex() == 1:
            self._render_note_preview()

    # ------------------------------------------------------------------
    # Vault Selection, Scanning & Drag-Drop
    # ------------------------------------------------------------------
    def _choose_vault_folder(self) -> None:
        start_dir = self.settings["vault_path"] or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Choose Local Vault Folder (e.g. D:\\Kuliah)", start_dir)
        if not folder:
            return
        self.mount_vault(Path(folder))

    def mount_vault(self, folder: Path) -> None:
        """Mount a local folder as the active Velvet Storage vault."""
        target = Path(folder).resolve()
        if not target.is_dir():
            return
        prev = self.settings["vault_path"]
        if prev and Path(prev).resolve() != target:
            self.db.clear_files()
        self.settings.record_recent_vault(str(target))
        self._current_item = None
        self._clear_filters()
        self._restart_bridge()
        self._trigger_scan(force=False)

    def _trigger_scan_quiet(self) -> None:
        self._trigger_scan(force=False)

    def _trigger_scan(self, force: bool = False) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir() or self._scan_busy:
            return
        self._scan_busy = True
        self.btn_scan.setEnabled(False)
        self.lbl_stats.setText("Indexing vault files...")
        patterns = list(self.settings["ignore_patterns"])

        def _job() -> None:
            rep = scan_vault(
                Path(vault),
                self.db,
                patterns,
                force_reindex=force,
                progress_cb=lambda n, rp: self._signals.scan_progress.emit(n, rp),
            )
            self._signals.scan_done.emit(rep)

        threading.Thread(target=_job, daemon=True, name="velvet-scan").start()

    def _on_scan_progress(self, count: int, rel_path: str) -> None:
        self.lbl_stats.setText(f"Indexing ({count})... {rel_path}")

    def _on_scan_done(self, rep: ScanReport) -> None:
        self._scan_busy = False
        self.btn_scan.setEnabled(True)
        self._refresh_all_views()
        if self._pending_open_rel:
            target = self._pending_open_rel
            self._pending_open_rel = ""
            self.open_vault_item(target)
        if rep.error:
            self.lbl_stats.setText(f"Index error: {rep.error}")
        elif rep.indexed or rep.removed_stale:
            self.lbl_stats.setText(
                f"Indexed {rep.indexed} updated, {rep.skipped_unchanged} cached, {rep.skipped_ignored} ignored."
            )

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        dest_folder = self._target_folder_for_creation()
        imported = 0
        for url in event.mimeData().urls():
            local = Path(url.toLocalFile())
            if local.is_file():
                created, err = import_external_file(Path(vault), local, dest_folder)
                if created and not err:
                    imported += 1
        if imported:
            self._trigger_scan(force=False)

    # ------------------------------------------------------------------
    # Refreshing Sidebar, List & Status Strip
    # ------------------------------------------------------------------
    def _refresh_all_views(self) -> None:
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            self.lbl_vault_sub.setText(vault)
        else:
            self.lbl_vault_sub.setText("No vault mounted — click Open Folder")
            self.detail_stack.setCurrentIndex(0)

        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_status_strip()

    def _refresh_sidebar(self) -> None:
        stats = self.db.stats_summary()
        labels = {
            "all": f"All Vault  ({stats['total_files']})",
            "pinned": f"Pinned Favorites  ({stats['pinned']})",
            "notes": f"Markdown Notes  ({stats['notes']})",
            "admin": f"Admin && Essentials  ({stats['admin_docs']})",
            "pdfs": f"PDFs && Slides  ({stats['pdfs']})",
            "recent": "Recently Modified",
        }
        for key, btn in self._nav_buttons.items():
            btn.setText(labels[key])
            is_act = (
                self._active_view == key
                and not self._active_folder
                and not self._active_semester
                and not self._active_course
            )
            btn.setProperty("active", "true" if is_act else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        for p_name, pb in self._para_buttons.items():
            pb.setProperty("active", "true" if self._active_para == p_name else "false")
            pb.style().unpolish(pb)
            pb.style().polish(pb)

        # Academic Semesters & Courses Tree (Roman numeral Persona Velvet badges!)
        self.academic_tree.clear()
        for sem in self.db.get_academic_tree():
            roman = to_roman(sem["semester_num"])
            prefix = f"[{roman}] " if roman else ""
            sem_item = QTreeWidgetItem([f"{prefix}{sem['semester']}  ({sem['total_files']})"])
            sem_item.setData(0, Qt.ItemDataRole.UserRole, ("semester", sem["semester"], ""))
            for course in sem["courses"]:
                c_item = QTreeWidgetItem([f"{course['name']}  ({course['count']})"])
                c_item.setData(0, Qt.ItemDataRole.UserRole, ("course", sem["semester"], course["name"]))
                sem_item.addChild(c_item)
            self.academic_tree.addTopLevelItem(sem_item)
            sem_item.setExpanded(True)

        # Real Vault Folder Tree
        self.folder_tree.clear()
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            folders = list_vault_folders(Path(vault), self.settings["ignore_patterns"])
            nodes: dict[str, QTreeWidgetItem] = {}
            for rel_f in folders:
                parts = rel_f.split("/")
                label = parts[-1]
                node = QTreeWidgetItem([label])
                node.setData(0, Qt.ItemDataRole.UserRole, rel_f)
                if len(parts) == 1:
                    self.folder_tree.addTopLevelItem(node)
                else:
                    parent_key = "/".join(parts[:-1])
                    parent_node = nodes.get(parent_key)
                    if parent_node is not None:
                        parent_node.addChild(node)
                    else:
                        self.folder_tree.addTopLevelItem(node)
                nodes[rel_f] = node

        # Tags
        self.tags_list.clear()
        for tag, cnt in self.db.get_all_tags():
            li = QListWidgetItem(f"#{tag}  ({cnt})")
            li.setData(Qt.ItemDataRole.UserRole, tag)
            self.tags_list.addItem(li)

    def _refresh_file_list(self) -> None:
        query = self.omnibox.text().strip()
        items = self.db.query_files(
            search=query,
            view=self._active_view,
            folder_prefix=self._active_folder,
            semester=self._active_semester,
            course=self._active_course,
            para=self._active_para,
            tag=self._active_tag,
            limit=300,
        )
        # Update middle list header title
        if query:
            hdr = f"SEARCH: {query.upper()}"
        elif self._active_course:
            hdr = f"{self._active_semester} / {self._active_course}"
        elif self._active_semester:
            hdr = self._active_semester
        elif self._active_folder:
            hdr = self._active_folder
        elif self._active_tag:
            hdr = f"TAG #{self._active_tag}"
        elif self._active_para:
            hdr = f"PARA: {self._active_para}"
        else:
            hdr = self._active_view.replace("_", " ").upper()
        self.lbl_list_title.setText(hdr)
        self.lbl_list_count.setText(f"{len(items)} item{'s' if len(items) != 1 else ''}")

        cur_rel = self._current_item["rel_path"] if self._current_item else ""
        self.file_list.blockSignals(True)
        self.file_list.clear()
        select_row = -1
        for idx, it in enumerate(items):
            badge = _kind_badge(it["doc_kind"], it["ext"])
            pin_mark = "★ " if it["pinned"] else ""
            admin_mark = " [ADMIN]" if it["is_admin"] else ""
            sync_mark = " · [SYNCED]" if it["sync_status"] == "synced" else ""
            loc = it["folder_rel"] or "(Vault Root)"
            para_mark = f" · {it['para_bucket']}" if it["para_bucket"] else ""
            tags_mark = (" · " + " ".join(f"#{t}" for t in it["tags"][:3])) if it["tags"] else ""
            line1 = f"{pin_mark}[{badge}]  {it['name']}{admin_mark}"
            line2 = f"{loc}  ·  {_fmt_size(it['size'])}  ·  {_fmt_mtime(it['mtime'])}{para_mark}{tags_mark}{sync_mark}"
            text = f"{line1}\n{line2}"
            if it.get("snippet"):
                text += f"\n↳ {it['snippet']}"
            li = QListWidgetItem(text)
            li.setData(Qt.ItemDataRole.UserRole, it["rel_path"])
            self.file_list.addItem(li)
            if it["rel_path"] == cur_rel:
                select_row = idx
        if select_row >= 0:
            self.file_list.setCurrentRow(select_row)
        self.file_list.blockSignals(False)

    def _refresh_status_strip(self) -> None:
        stats = self.db.stats_summary()
        self.lbl_stats.setText(
            f"{stats['total_files']} indexed files  ·  {stats['courses']} courses  ·  "
            f"{stats['notes']} notes  ·  {stats['synced']} synced to Drive"
        )
        # Drive status pill
        email = self.settings["drive_account_email"]
        fid = self.settings["drive_folder_id"]
        auto_on = bool(self.settings["drive_sync_enabled"])
        if email and fid:
            mode_txt = "Auto ON" if auto_on else "Ready"
            self.btn_status_drive.setText(f"Drive: {mode_txt} ({self.settings['drive_folder_name'].split('/')[-1].strip()})")
            self.btn_status_drive.setProperty("active", "true" if auto_on else "false")
        elif email:
            self.btn_status_drive.setText("Drive: Pick Folder")
            self.btn_status_drive.setProperty("active", "false")
        else:
            self.btn_status_drive.setText("Drive: Not Connected")
            self.btn_status_drive.setProperty("active", "false")
        self.btn_status_drive.style().unpolish(self.btn_status_drive)
        self.btn_status_drive.style().polish(self.btn_status_drive)

        # Morgana status pill
        m_ok = morgana_bridge.is_valid_morgana_dir(self.settings["morgana_data_dir"])
        b_on = bool(self.bridge_server and self.bridge_server.running)
        if m_ok and b_on:
            self.btn_status_morgana.setText(f"Morgana: Linked · API :{self.bridge_server.port}")
            self.btn_status_morgana.setProperty("active", "true")
        elif m_ok:
            self.btn_status_morgana.setText("Morgana: Linked")
            self.btn_status_morgana.setProperty("active", "true")
        elif b_on:
            self.btn_status_morgana.setText(f"Morgana API :{self.bridge_server.port}")
            self.btn_status_morgana.setProperty("active", "false")
        else:
            self.btn_status_morgana.setText("Morgana: Unlinked")
            self.btn_status_morgana.setProperty("active", "false")
        self.btn_status_morgana.style().unpolish(self.btn_status_morgana)
        self.btn_status_morgana.style().polish(self.btn_status_morgana)

    # ------------------------------------------------------------------
    # Sidebar & Filter Interactions
    # ------------------------------------------------------------------
    def _focus_search(self) -> None:
        self.omnibox.setFocus()
        self.omnibox.selectAll()

    def _select_view(self, view: str) -> None:
        self._active_view = view
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._refresh_sidebar()
        self._refresh_file_list()

    def _toggle_para_filter(self, para: str) -> None:
        self._active_para = "" if self._active_para == para else para
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_academic_clicked(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, sem, course = data
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = sem
        self._active_course = course if kind == "course" else ""
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_folder_clicked(self, item: QTreeWidgetItem) -> None:
        rel_f = item.data(0, Qt.ItemDataRole.UserRole)
        if rel_f is None:
            return
        self._active_view = "all"
        self._active_semester = ""
        self._active_course = ""
        self._active_folder = str(rel_f)
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_tag_clicked(self, item: QListWidgetItem) -> None:
        tag = item.data(Qt.ItemDataRole.UserRole)
        if not tag:
            return
        self._active_tag = "" if self._active_tag == tag else str(tag)
        self._refresh_file_list()

    def _clear_filters(self) -> None:
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_para = ""
        self._active_tag = ""
        self.omnibox.clear()
        self._refresh_sidebar()
        self._refresh_file_list()

    # ------------------------------------------------------------------
    # Selecting, Editing & Inspecting Items
    # ------------------------------------------------------------------
    def _on_file_selected(self, current: QListWidgetItem | None, _prev) -> None:
        self._save_active_note()
        if not current:
            return
        rel = current.data(Qt.ItemDataRole.UserRole)
        if not rel:
            return
        self.open_vault_item(str(rel))

    def open_vault_item(self, rel_path: str) -> None:
        item = self.db.get_file(rel_path)
        if not item:
            return
        self._current_item = item
        self.db.touch_opened(rel_path)
        self.settings.set(save=False, last_selected_rel_path=rel_path)

        vault = self.settings["vault_path"]
        abs_path = resolve_safe_vault_path(Path(vault), rel_path) if vault else None

        if item["ext"] in NOTE_EXTENSIONS and abs_path and abs_path.is_file():
            self._load_note_editor(item, abs_path)
            self.detail_stack.setCurrentIndex(1)
        else:
            self._load_inspector(item, abs_path)
            self.detail_stack.setCurrentIndex(2)

    def _load_note_editor(self, item: dict, abs_path: Path) -> None:
        self._loading_editor = True
        self._note_dirty = False
        self.note_title_lbl.setText(item["name"])
        badge_txt = (
            f"{item['semester']} · {item['course']}"
            if item["course"]
            else (item["folder_rel"] or "Vault Root")
        )
        self.note_course_badge.setText(badge_txt)
        self.btn_note_pin.setText("★ Pinned" if item["pinned"] else "Pin")
        self.btn_note_pin.setProperty("active", "true" if item["pinned"] else "false")
        self.btn_note_pin.style().unpolish(self.btn_note_pin)
        self.btn_note_pin.style().polish(self.btn_note_pin)

        para_idx = PARA_BUCKETS.index(item["para_bucket"]) if item["para_bucket"] in PARA_BUCKETS else 0
        self.cmb_note_para.setCurrentIndex(para_idx)
        self.edit_note_tags.setText(", ".join(item["tags"]))

        try:
            text = abs_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = f"(Error reading file: {exc})"
        self.note_editor.setPlainText(text)
        self._render_note_preview()
        self.note_save_lbl.setText(f"Saved · {len(text.split())} words")
        self._loading_editor = False

    def _on_note_text_changed(self) -> None:
        if self._loading_editor:
            return
        self._note_dirty = True
        words = len(self.note_editor.toPlainText().split())
        self.note_save_lbl.setText(f"Editing... · {words} words")
        self._render_note_preview()
        self._autosave_timer.start()

    def _render_note_preview(self) -> None:
        doc = QTextDocument()
        doc.setMarkdown(self.note_editor.toPlainText())
        self.note_preview.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))

    def _update_note_view_mode(self) -> None:
        mode = self.cmb_note_mode.currentText()
        self.note_editor.setVisible(mode in ("Split", "Edit"))
        self.note_preview.setVisible(mode in ("Split", "Preview"))

    def _save_active_note(self) -> None:
        if not self._note_dirty or not self._current_item:
            return
        vault = self.settings["vault_path"]
        if not vault:
            return
        rel = self._current_item["rel_path"]
        abs_path = resolve_safe_vault_path(Path(vault), rel)
        if not abs_path:
            return
        text = self.note_editor.toPlainText()
        try:
            tmp = abs_path.with_name(abs_path.name + ".velvet.tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, abs_path)
            st = abs_path.stat()
            self.db.upsert_file(
                rel_path=rel,
                name=abs_path.name,
                ext=abs_path.suffix.lower(),
                size=st.st_size,
                mtime=st.st_mtime,
                folder_rel=self._current_item["folder_rel"],
                semester=self._current_item["semester"],
                semester_num=self._current_item["semester_num"],
                course=self._current_item["course"],
                is_admin=self._current_item["is_admin"],
                doc_kind="note",
                extracted_text=text,
            )
            self._note_dirty = False
            self.note_save_lbl.setText(f"Saved · {len(text.split())} words")
        except OSError as exc:
            self.note_save_lbl.setText(f"Save error: {exc}")

    def _load_inspector(self, item: dict, abs_path: Path | None) -> None:
        self._loading_editor = True
        self.insp_title.setText(item["name"])
        sync_st = (item["sync_status"] or "unsynced").upper()
        self.insp_sync_badge.setText(sync_st)
        self.insp_sync_badge.setObjectName("badgeMint" if sync_st == "SYNCED" else "badgeCobalt")
        self.insp_sync_badge.style().unpolish(self.insp_sync_badge)
        self.insp_sync_badge.style().polish(self.insp_sync_badge)

        meta_parts = [item["rel_path"], _fmt_size(item["size"]), _fmt_mtime(item["mtime"])]
        if item["semester"]:
            meta_parts.append(item["semester"])
        if item["course"]:
            meta_parts.append(item["course"])
        if item["is_admin"]:
            meta_parts.append("Admin / Essential")
        self.insp_path_lbl.setText("  ·  ".join(p for p in meta_parts if p))

        self.btn_insp_pin.setText("★ Pinned" if item["pinned"] else "Pin")
        self.btn_insp_pin.setProperty("active", "true" if item["pinned"] else "false")
        self.btn_insp_pin.style().unpolish(self.btn_insp_pin)
        self.btn_insp_pin.style().polish(self.btn_insp_pin)

        para_idx = PARA_BUCKETS.index(item["para_bucket"]) if item["para_bucket"] in PARA_BUCKETS else 0
        self.cmb_insp_para.setCurrentIndex(para_idx)
        self.edit_insp_tags.setText(", ".join(item["tags"]))

        # Image preview vs extracted text
        if item["ext"] in IMAGE_EXTENSIONS and abs_path and abs_path.is_file():
            pix = QPixmap(str(abs_path))
            if not pix.isNull():
                scaled = pix.scaled(
                    QSize(sp(520, self.ui_scale, 340), sp(320, self.ui_scale, 220)),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.insp_img_lbl.setPixmap(scaled)
                self.insp_img_lbl.setVisible(True)
            else:
                self.insp_img_lbl.setVisible(False)
        else:
            self.insp_img_lbl.setVisible(False)

        sections: list[str] = []
        if item.get("summary"):
            sections.append(f"## Velvet AI Summary\n\n{item['summary']}\n\n---")
        extracted = (item.get("extracted_text") or "").strip()
        if extracted:
            sections.append(f"## Indexed Content Preview\n\n{extracted[:9000]}")
        elif item["size"] == 0:
            sections.append("*This file is 0 bytes (empty file).*")
        elif item["ext"] not in IMAGE_EXTENSIONS:
            sections.append("*No searchable text extracted from this binary/media file. Click **Open File** to view it in Windows.*")

        doc = QTextDocument()
        doc.setMarkdown("\n\n".join(sections))
        self.insp_text.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))
        self._loading_editor = False

    def _toggle_current_pin(self) -> None:
        if not self._current_item:
            return
        rel = self._current_item["rel_path"]
        new_pin = not bool(self._current_item["pinned"])
        self.db.set_overlay(rel, pinned=new_pin)
        self._current_item = self.db.get_file(rel)
        self._refresh_sidebar()
        self._refresh_file_list()
        if self._current_item:
            self.open_vault_item(rel)

    def _on_note_meta_changed(self) -> None:
        if self._loading_editor or not self._current_item:
            return
        para = PARA_BUCKETS[self.cmb_note_para.currentIndex()]
        self.db.set_overlay(
            self._current_item["rel_path"],
            para_bucket=para,
            tags=self.edit_note_tags.text(),
        )
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_insp_meta_changed(self) -> None:
        if self._loading_editor or not self._current_item:
            return
        para = PARA_BUCKETS[self.cmb_insp_para.currentIndex()]
        self.db.set_overlay(
            self._current_item["rel_path"],
            para_bucket=para,
            tags=self.edit_insp_tags.text(),
        )
        self._refresh_sidebar()
        self._refresh_file_list()

    # ------------------------------------------------------------------
    # File Operations (Create Note, Subfolder, Import, Rename, Delete)
    # ------------------------------------------------------------------
    def _target_folder_for_creation(self) -> str:
        if self._active_folder:
            return self._active_folder
        if self._active_semester and self._active_course:
            # Find actual folder on disk matching semester + course
            vault = self.settings["vault_path"]
            if vault:
                for f in list_vault_folders(Path(vault), self.settings["ignore_patterns"]):
                    if f.lower().endswith(f"/{self._active_course.lower()}"):
                        return f
        return self.settings["notes_inbox_folder"] or "Velvet Notes"

    def _create_note_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        target_dir = self._target_folder_for_creation()
        title, ok = QInputDialog.getText(
            self, "New Markdown Note", f"Note title (saved in '{target_dir}'):"
        )
        if not ok or not title.strip():
            return
        created, err = create_markdown_note(Path(vault), target_dir, title.strip())
        if err or created is None:
            QMessageBox.warning(self, "Create Note Failed", err or "Error creating note.")
            return
        rel = created.relative_to(Path(vault).resolve()).as_posix()
        self._pending_open_rel = rel
        self._trigger_scan(force=False)

    def _create_subfolder_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        parent_rel = self._active_folder
        name, ok = QInputDialog.getText(
            self, "Create Folder",
            f"New subfolder name inside '{parent_rel or '(Vault Root)'}':",
        )
        if not ok or not name.strip():
            return
        clean = safe_filename(name.strip(), "New Folder")
        dest_rel = f"{parent_rel}/{clean}" if parent_rel else clean
        dest = resolve_safe_vault_path(Path(vault), dest_rel)
        if not dest:
            return
        try:
            dest.mkdir(parents=True, exist_ok=True)
            self._refresh_sidebar()
        except OSError as exc:
            QMessageBox.warning(self, "Create Folder Failed", str(exc))

    def _import_files_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Import Files into Vault")
        if not files:
            return
        dest = self._target_folder_for_creation()
        for f in files:
            import_external_file(Path(vault), Path(f), dest)
        self._trigger_scan(force=False)

    def _open_selected_external(self) -> None:
        if not self._current_item or not self.settings["vault_path"]:
            return
        abs_p = resolve_safe_vault_path(Path(self.settings["vault_path"]), self._current_item["rel_path"])
        if abs_p:
            ok, err = app_paths.open_with_default_app(abs_p)
            if not ok:
                QMessageBox.warning(self, "Open Failed", err)

    def _reveal_selected_explorer(self) -> None:
        if not self._current_item or not self.settings["vault_path"]:
            return
        abs_p = resolve_safe_vault_path(Path(self.settings["vault_path"]), self._current_item["rel_path"])
        if abs_p:
            ok, err = app_paths.reveal_in_explorer(abs_p)
            if not ok:
                QMessageBox.warning(self, "Explorer Error", err)

    def _file_context_menu(self, pos) -> None:
        li = self.file_list.itemAt(pos)
        if not li:
            return
        rel = str(li.data(Qt.ItemDataRole.UserRole) or "")
        item = self.db.get_file(rel)
        if not item:
            return
        self.open_vault_item(rel)

        menu = QMenu(self)
        menu.addAction("Open in Default Windows App", self._open_selected_external)
        menu.addAction("Show in Windows Explorer", self._reveal_selected_explorer)
        menu.addSeparator()
        menu.addAction("Unpin Favorite" if item["pinned"] else "Pin Favorite", self._toggle_current_pin)
        menu.addAction("AI Summarize -> .md", lambda: self._distill_current("summary"))
        menu.addAction("Send Study Task to Morgana...", lambda: self._open_morgana_dialog(item))
        menu.addSeparator()
        menu.addAction("Rename File...", lambda: self._rename_file(item))
        menu.addAction("Delete File...", lambda: self._delete_file(item))
        menu.exec(self.file_list.mapToGlobal(pos))

    def _folder_context_menu(self, pos) -> None:
        node = self.folder_tree.itemAt(pos)
        if not node or not self.settings["vault_path"]:
            return
        rel_f = str(node.data(0, Qt.ItemDataRole.UserRole) or "")
        menu = QMenu(self)
        menu.addAction("New Note in This Folder...", lambda: (setattr(self, "_active_folder", rel_f), self._create_note_prompt()))
        menu.addAction("New Subfolder...", lambda: (setattr(self, "_active_folder", rel_f), self._create_subfolder_prompt()))
        menu.addAction("Show Folder in Explorer", lambda: app_paths.reveal_in_explorer(Path(self.settings["vault_path"]) / rel_f))
        menu.exec(self.folder_tree.mapToGlobal(pos))

    def _rename_file(self, item: dict) -> None:
        vault = Path(self.settings["vault_path"])
        old_abs = resolve_safe_vault_path(vault, item["rel_path"])
        if not old_abs or not old_abs.is_file():
            return
        new_name, ok = QInputDialog.getText(self, "Rename File", "New filename:", text=old_abs.name)
        if not ok or not new_name.strip() or new_name.strip() == old_abs.name:
            return
        new_abs = old_abs.with_name(safe_filename(Path(new_name).stem) + (Path(new_name).suffix or old_abs.suffix))
        if new_abs.exists():
            QMessageBox.warning(self, "Rename Failed", "A file with that name already exists.")
            return
        try:
            old_abs.rename(new_abs)
            new_rel = new_abs.relative_to(vault.resolve()).as_posix()
            self.db.rename_rel_path(item["rel_path"], new_rel)
            self._trigger_scan(force=False)
        except OSError as exc:
            QMessageBox.warning(self, "Rename Failed", str(exc))

    def _delete_file(self, item: dict) -> None:
        vault = Path(self.settings["vault_path"])
        abs_p = resolve_safe_vault_path(vault, item["rel_path"])
        if not abs_p or not abs_p.is_file():
            return
        ans = QMessageBox.question(
            self, "Delete File",
            f"Permanently delete '{item['name']}' from your local folder?\n({abs_p})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            abs_p.unlink()
            self._current_item = None
            self.detail_stack.setCurrentIndex(0)
            self._trigger_scan(force=False)
        except OSError as exc:
            QMessageBox.warning(self, "Delete Failed", str(exc))

    # ------------------------------------------------------------------
    # AI Distill / Summarize / Study Quiz
    # ------------------------------------------------------------------
    def _distill_current(self, mode: str = "summary") -> None:
        if not self._current_item:
            return
        cfg = ai_service.AIConfig(
            enabled=bool(self.settings["ai_enabled"]),
            provider=str(self.settings["ai_provider"]),
            api_key=str(self.settings["ai_api_key"]),
            model=str(self.settings["ai_model"]),
            endpoint=str(self.settings["ai_endpoint"]),
        )
        if not cfg.is_ready():
            QMessageBox.information(
                self, "AI Compendium Disabled",
                "Enable AI Compendium and set your Gemini API key (or import from Morgana) in Settings first.",
            )
            return
        rel = self._current_item["rel_path"]
        name = self._current_item["name"]
        text = self._current_item.get("extracted_text") or ""
        if self.detail_stack.currentIndex() == 1:
            text = self.note_editor.toPlainText()
        if not text.strip():
            QMessageBox.information(self, "No Text", "This file has no extractable text to summarize.")
            return
        self.lbl_stats.setText(f"Velvet Compendium generating {mode} for {name}...")

        def _job() -> None:
            res = ai_service.distill_document(name, text, cfg, mode=mode)
            self._signals.ai_done.emit(rel, mode, res, name)

        threading.Thread(target=_job, daemon=True, name="velvet-ai-distill").start()

    def _on_ai_distill_done(self, rel: str, mode: str, res: ai_service.AIResponse, name: str) -> None:
        self._refresh_status_strip()
        if not res.ok:
            QMessageBox.warning(self, "AI Distill Failed", res.error)
            return
        if mode == "summary":
            self.db.save_summary(rel, res.text)
            # Also save as a companion Markdown summary note beside the source!
            vault = self.settings["vault_path"]
            folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
            stem = Path(name).stem
            if vault and Path(vault).is_dir():
                created, _ = create_markdown_note(
                    Path(vault),
                    folder,
                    f"{stem} - Summary",
                    f"# Summary: {name}\n\n> Source: `{rel}`\n\n{res.text}\n",
                    tags=["summary", "distilled"],
                )
                if created:
                    self._trigger_scan(force=False)
            if self.settings["morgana_auto_reward_xp"] and morgana_bridge.is_valid_morgana_dir(self.settings["morgana_data_dir"]):
                morgana_bridge.award_morgana_stat(
                    self.settings["morgana_data_dir"],
                    stat="knowledge",
                    activity=f"Distilled {name}",
                    points=2,
                    ref_id=rel,
                )
            if self._current_item and self._current_item["rel_path"] == rel:
                self.open_vault_item(rel)
            QMessageBox.information(
                self, "AI Summary Saved",
                f"Summary generated and saved beside '{name}' (and indexed in Velvet Storage)!",
            )
        else:
            dlg = QDialog(self)
            dlg.setWindowTitle(f"Study Quiz — {name}")
            dlg.resize(sp(600, self.ui_scale, 440), sp(480, self.ui_scale, 360))
            dl = QVBoxLayout(dlg)
            tb = QTextBrowser()
            doc = QTextDocument()
            doc.setMarkdown(res.text)
            tb.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))
            dl.addWidget(tb)
            btn = QPushButton("Close")
            btn.clicked.connect(dlg.accept)
            dl.addWidget(btn)
            dlg.exec()

    # ------------------------------------------------------------------
    # Dialog Launchers & Background Auto-Sync / Bridge
    # ------------------------------------------------------------------
    def _open_quick_capture(self) -> None:
        dlg = QuickCaptureDialog(
            self.settings, self.db, self._target_folder_for_creation(), self.ui_scale, self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_rel_path:
            self._pending_open_rel = dlg.created_rel_path
            self._trigger_scan(force=False)

    def _open_ask_vault(self) -> None:
        dlg = AskVaultDialog(self.settings, self.db, self.ui_scale, self)
        dlg.open_file_requested.connect(self.open_vault_item)
        dlg.exec()

    def _open_drive_dialog(self) -> None:
        dlg = DriveSyncDialog(self.settings, self.db, self.data_dir, self.ui_scale, self)
        dlg.sync_completed.connect(lambda _res: self._trigger_scan(force=False))
        dlg.exec()
        self._configure_timers()
        self._refresh_status_strip()

    def _open_morgana_dialog(self, prefill_item: dict | None = None) -> None:
        dlg = MorganaBridgeDialog(
            self.settings, self.bridge_server, prefill_item, self.ui_scale, self
        )
        dlg.vault_mutated.connect(lambda: self._trigger_scan(force=False))
        dlg.bridge_settings_changed.connect(self._restart_bridge)
        dlg.exec()
        self._refresh_status_strip()

    def _open_settings(self) -> None:
        prev_vault = self.settings["vault_path"]
        dlg = SettingsDialog(self.settings, self.ui_scale, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_ui_scale(int(self.settings["ui_scale"]), persist=False)
            self._configure_timers()
            if self.settings["vault_path"] != prev_vault:
                self.db.clear_files()
                self._trigger_scan(force=False)
            self._refresh_all_views()

    def _configure_timers(self) -> None:
        idx_ms = max(15, int(self.settings["auto_index_interval_sec"])) * 1000
        self._auto_index_timer.start(idx_ms)

        if (
            self.settings["drive_sync_enabled"]
            and self.settings["drive_folder_id"]
            and (self.data_dir / "drive_token.json").is_file()
        ):
            drv_ms = max(1, int(self.settings["drive_sync_interval_min"])) * 60 * 1000
            self._auto_drive_timer.start(drv_ms)
        else:
            self._auto_drive_timer.stop()

    def _trigger_bg_drive_sync(self) -> None:
        if self._drive_busy:
            return
        vault = self.settings["vault_path"]
        fid = self.settings["drive_folder_id"]
        token_path = self.data_dir / "drive_token.json"
        if not vault or not Path(vault).is_dir() or not fid or not token_path.is_file():
            return
        self._drive_busy = True
        self.btn_status_drive.setText("Drive: Syncing...")

        def _job() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_path)
                if not creds:
                    self._signals.drive_done.emit(None)
                    return
                svc = drive_sync.build_drive_service(creds)
                engine = drive_sync.DriveSyncEngine(svc, self.db)
                res = engine.sync(
                    Path(vault),
                    fid,
                    mode=self.settings["drive_sync_mode"],
                    ignore_patterns=self.settings["ignore_patterns"],
                    max_file_mb=int(self.settings["max_sync_file_mb"]),
                )
                self._signals.drive_done.emit(res)
            except Exception as exc:
                log.warning("Background Drive sync failed: %s", exc)
                self._signals.drive_done.emit(None)

        threading.Thread(target=_job, daemon=True, name="velvet-drive-auto").start()

    def _on_bg_drive_done(self, res) -> None:
        self._drive_busy = False
        self._refresh_status_strip()
        if res and (res.downloaded or res.uploaded or res.updated_remote):
            self._trigger_scan(force=False)

    def _restart_bridge(self) -> None:
        if self.bridge_server:
            self.bridge_server.stop()
            self.bridge_server = None
        if not self.settings["morgana_bridge_enabled"]:
            self._refresh_status_strip()
            return
        srv = morgana_bridge.VelvetBridgeServer(
            db=self.db,
            vault_path_getter=lambda: str(self.settings["vault_path"] or ""),
            inbox_folder_getter=lambda: str(self.settings["notes_inbox_folder"] or "Velvet Notes"),
            token=str(self.settings["morgana_bridge_token"]),
            port=int(self.settings["morgana_bridge_port"]),
            bridge_info_path=self.data_dir / "bridge_info.json",
            on_capture=lambda rel: self._signals.bridge_capture.emit(rel),
            on_open_request=lambda rel: self._signals.bridge_open.emit(rel),
        )
        srv.start()
        self.bridge_server = srv
        self._refresh_status_strip()

    def _on_bridge_capture(self, rel: str) -> None:
        self._pending_open_rel = rel
        self._trigger_scan(force=False)

    def _on_bridge_open(self, rel: str) -> None:
        self._restore_from_tray()
        self.open_vault_item(rel)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(app_paths.APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    load_fonts()
    win = VelvetMainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
