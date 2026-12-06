# -*- coding: utf-8 -*-
"""Velvet Storage — Persona Velvet Room Second Brain for Windows.

Mounts your existing local college/personal folder hierarchy in-place (e.g. `D:\\Kuliah`),
adds instant SQLite FTS5 full-text search across notes/PDFs/Office docs/code, PARA + tags + pins,
automatic Google Drive sync (user-selected Google Account & Drive Folder), opt-in AI Compendium,
and seamless Morgana Companion integration — rendered with Morgana-grade Persona animations.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QShortcut, QTextDocument
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
import audio_manager
import auto_organizer
import drive_sync
import morgana_bridge
from indexer import (
    IMAGE_EXTENSIONS,
    NOTE_EXTENSIONS,
    ScanReport,
    create_markdown_note,
    extract_file_text,
    import_external_file,
    list_vault_folders,
    resolve_safe_vault_path,
    safe_filename,
    scan_vault,
    to_roman,
)
from preview_widgets import (
    VelvetCommandHubWidget,
    VelvetImagePreviewWidget,
    VelvetPdfPreviewWidget,
    copy_file_to_clipboard,
)
from settings_store import SettingsStore, UI_SCALE_PRESETS
from theme import (
    app_qss,
    load_fonts,
    markdown_preview_html,
    sp,
    velvet_mono_font,
)
from ui_dialogs import (
    AskVaultDialog,
    AutoSortDialog,
    CheatSheetDialog,
    DriveSyncDialog,
    DuplicateFinderDialog,
    MorganaBridgeDialog,
    MoveFilesDialog,
    QuickCaptureDialog,
    QuickJumpDialog,
    SettingsDialog,
)
from vault_db import PARA_BUCKETS, STUDY_STATUSES, VaultDB
from velvet_widgets import (
    P3RBreadcrumbBar,
    P3RDateMoonHud,
    ROLE_ITEM_DICT,
    ROLE_REL_PATH,
    ROLE_ROW_KIND,
    VelvetButterflyEmblem,
    VelvetComboBox,
    VelvetDivider,
    VelvetFileCardDelegate,
    VelvetFluidButton,
    VelvetFluidDialog,
    VelvetHeaderBanner,
    VelvetKpiCard,
    VelvetNavButton,
    VelvetSparkleOverlay,
    VelvetToastOverlay,
    VelvetWelcomeCanvas,
)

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
        return datetime.fromtimestamp(ts).strftime("%d %b %Y")
    except (OSError, OverflowError, ValueError):
        return ""


class _MainSignals(QObject):
    scan_progress = pyqtSignal(int, str)
    scan_done = pyqtSignal(object)
    drive_done = pyqtSignal(object)
    ai_done = pyqtSignal(str, str, object, str)
    bridge_capture = pyqtSignal(str)
    bridge_open = pyqtSignal(str)


class VelvetMainWindow(QMainWindow):
    """Main 3-pane Persona 3 Reload Second Brain desktop window with Smart Explorer & Auto-Sort."""

    def __init__(self, data_dir: Path | None = None) -> None:
        super().__init__()
        self.data_dir = Path(data_dir) if data_dir else app_paths.app_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings = SettingsStore(self.data_dir / "settings.json")
        self.db = VaultDB(self.data_dir / "velvet_index.db")

        audio_manager.init_audio(
            self,
            enabled=bool(self.settings["sound_enabled"]),
            volume_pct=int(self.settings["sfx_volume"]),
        )

        self.ui_scale: float = max(0.75, min(1.50, float(self.settings["ui_scale"]) / 100.0))
        self._signals = _MainSignals(self)
        self._signals.scan_progress.connect(self._on_scan_progress)
        self._signals.scan_done.connect(self._on_scan_done)
        self._signals.drive_done.connect(self._on_bg_drive_done)
        self._signals.ai_done.connect(self._on_ai_distill_done)
        self._signals.bridge_capture.connect(self._on_bridge_capture)
        self._signals.bridge_open.connect(self._on_bridge_open)

        # Navigation, Explorer & Auto-Sort state
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_para = ""
        self._active_tag = ""
        self._active_kind = ""        # "" | "pdf" | "office" | "note" | "code" | "image" | "loose"
        self._active_category = ""    # Smart Category filter
        self._nav_history: list[dict] = []
        self._wide_mode = False
        self._current_item: dict | None = None
        self._pending_open_rel = ""
        self._note_dirty = False
        self._margin_dirty = False
        self._loading_editor = False
        self._scan_busy = False
        self._drive_busy = False
        self._quitting = False

        # Track scaled fluid widgets for live UI scale updates
        self._fluid_buttons: list[VelvetFluidButton] = []
        self._kpi_cards: list[VelvetKpiCard] = []

        if not self.settings["morgana_data_dir"]:
            detected = morgana_bridge.auto_detect_morgana_dir(self.data_dir)
            if detected:
                self.settings.set(morgana_data_dir=str(detected))

        self.bridge_server: morgana_bridge.VelvetBridgeServer | None = None

        self.setWindowTitle("Velvet Storage — Second Brain")
        icon_path = app_paths.resource_path("assets/velvet_icon.png")
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(sp(1300, self.ui_scale, 960), sp(800, self.ui_scale, 600))
        self.setAcceptDrops(True)

        # Timers (stopped cleanly on close)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(180)
        self._search_debounce.timeout.connect(self._refresh_file_list)

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(600)
        self._autosave_timer.timeout.connect(self._save_active_note)

        self._margin_timer = QTimer(self)
        self._margin_timer.setSingleShot(True)
        self._margin_timer.setInterval(550)
        self._margin_timer.timeout.connect(self._save_margin_note)

        self._auto_index_timer = QTimer(self)
        self._auto_index_timer.timeout.connect(self._trigger_scan_quiet)

        self._auto_drive_timer = QTimer(self)
        self._auto_drive_timer.timeout.connect(self._trigger_bg_drive_sync)

        self._build_ui()
        self._toast = VelvetToastOverlay(self, scale=self.ui_scale)
        self._sparkles = VelvetSparkleOverlay(self)

        self._setup_shortcuts()
        self._setup_tray()
        self._apply_ui_scale(int(self.settings["ui_scale"]), persist=False)
        self._restart_bridge()
        self._configure_timers()
        self._refresh_all_views()

        if self.settings["vault_path"] and Path(self.settings["vault_path"]).is_dir():
            QTimer.singleShot(250, self._trigger_scan_quiet)

    def _fbtn(
        self,
        text: str,
        variant: str = "soft",
        icon: str = "",
        display: bool = False,
        px: int = 12,
    ) -> VelvetFluidButton:
        btn = VelvetFluidButton(text, variant=variant, icon=icon, display=display, px=px, scale=self.ui_scale)
        self._fluid_buttons.append(btn)
        return btn

    def notify(self, message: str, tone: str = "velvet", ms: int = 2400, quiet: bool = False) -> None:
        self._toast.show_toast(message, tone=tone, ms=ms, quiet=quiet)

    def celebrate(self, widget: QWidget | None = None, *, tone: str = "velvet") -> None:
        if widget is not None and widget.isVisible():
            pos = widget.mapTo(self, widget.rect().center())
            self._sparkles.burst(float(pos.x()), float(pos.y()), tone=tone)
        else:
            self._sparkles.burst(tone=tone)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.header.animate_reveal()
        self.emblem.trigger_flutter()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_toast") and self._toast.isVisible():
            self._toast._reposition()
        if hasattr(self, "_sparkles") and self._sparkles.isVisible():
            self._sparkles.setGeometry(self.rect())

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # --- Top Persona 3 Reload Underwater Header + Pure-White Anchor + Date/Moon HUD ---
        self.header = VelvetHeaderBanner()
        h_lay = QHBoxLayout(self.header)
        h_lay.setContentsMargins(14, 8, 12, 8)
        h_lay.setSpacing(6)

        self.emblem = VelvetButterflyEmblem(38)
        self.emblem.setToolTip("Velvet Storage — Persona 3 Reload Edition")
        self.emblem.clicked.connect(lambda: (self.celebrate(self.emblem, tone="velvet"), self.header.pulse_shimmer()))
        h_lay.addWidget(self.emblem)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        self.lbl_brand = QLabel("VELVET STORAGE")
        self.lbl_brand.setObjectName("brandTitle")
        self.lbl_vault_sub = QLabel("SECOND BRAIN // P3R")
        self.lbl_vault_sub.setObjectName("brandSubtitle")
        self.lbl_vault_sub.setMaximumWidth(sp(175, self.ui_scale, 130))
        brand_col.addWidget(self.lbl_brand)
        brand_col.addWidget(self.lbl_vault_sub)
        h_lay.addLayout(brand_col)

        h_lay.addSpacing(30)
        self.btn_switch_vault = self._fbtn("", variant="soft", icon="folder")
        self.btn_switch_vault.setToolTip("Open / Switch Local Folder (e.g. D:\\Kuliah)")
        self.btn_switch_vault.clicked.connect(self._choose_vault_folder)
        h_lay.addWidget(self.btn_switch_vault)

        self.btn_hub = self._fbtn("Hub", variant="soft", icon="hub", display=True)
        self.btn_hub.setToolTip("Velvet Command Hub — Quick Essentials, Resume Reading & Study Progress (Ctrl+H)")
        self.btn_hub.clicked.connect(self._show_command_hub)
        h_lay.addWidget(self.btn_hub)

        self.omnibox = QLineEdit()
        self.omnibox.setObjectName("omnibox")
        self.omnibox.setMinimumWidth(sp(135, self.ui_scale, 100))
        self.omnibox.setClearButtonEnabled(True)
        self.omnibox.setPlaceholderText("Search notes, PDFs, margin notes... (Ctrl+K / Ctrl+P)")
        self.omnibox.textChanged.connect(lambda: self._search_debounce.start())
        h_lay.addWidget(self.omnibox, 1)

        self.btn_jump = self._fbtn("", variant="soft", icon="jump")
        self.btn_jump.setToolTip("Spotlight Quick Jump & Instant Copy File (Ctrl+P)")
        self.btn_jump.clicked.connect(self._open_quick_jump)
        self.btn_autosort = self._fbtn("Auto-Sort", variant="gold", icon="sort", display=True)
        self.btn_autosort.setToolTip("Smart Auto-Sort messy files with preview & 1-click Undo (Ctrl+Shift+S)")
        self.btn_autosort.clicked.connect(lambda: self._open_auto_sort_dialog())
        self.btn_new_note = self._fbtn("Note", variant="primary", icon="plus", display=True)
        self.btn_new_note.clicked.connect(self._create_note_prompt)
        self.btn_capture = self._fbtn("", variant="soft", icon="capture")
        self.btn_capture.setToolTip("Quick Capture Note (Ctrl+Shift+V)")
        self.btn_capture.clicked.connect(self._open_quick_capture)
        self.btn_ask_ai = self._fbtn("AI", variant="soft", icon="sparkle", display=True)
        self.btn_ask_ai.setToolTip("Ask Velvet Compendium AI (RAG)")
        self.btn_ask_ai.clicked.connect(self._open_ask_vault)
        self.btn_drive = self._fbtn("Drive", variant="soft", icon="cloud", display=True)
        self.btn_drive.setToolTip("Google Drive Auto-Sync")
        self.btn_drive.clicked.connect(self._open_drive_dialog)
        self.btn_morgana = self._fbtn("Morgana", variant="morgana", icon="morgana", display=True)
        self.btn_morgana.clicked.connect(lambda: self._open_morgana_dialog(None))
        self.btn_settings = self._fbtn("", variant="soft", icon="gear")
        self.btn_settings.setToolTip("Settings & Audio SFX")
        self.btn_settings.clicked.connect(self._open_settings)

        for b in (
            self.btn_jump,
            self.btn_autosort,
            self.btn_new_note,
            self.btn_capture,
            self.btn_ask_ai,
            self.btn_drive,
            self.btn_morgana,
            self.btn_settings,
        ):
            h_lay.addWidget(b)

        # Iconic Persona 3 Reload top-right Date / Time-of-Day / Moon Phase HUD!
        self.p3r_hud = P3RDateMoonHud(scale=self.ui_scale)
        self.p3r_hud.clicked.connect(lambda: (self.celebrate(self.p3r_hud, tone="velvet"), self.header.pulse_shimmer()))
        h_lay.addWidget(self.p3r_hud)

        root_lay.addWidget(self.header)

        # --- Main 3-Pane Splitter ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # PANE 1: Left Persona 3 Reload Camp-Menu + Full-Height Tabbed Explorer Tree
        self.rail = QWidget()
        self.rail.setObjectName("railPanel")
        self.rail.setMinimumWidth(230)
        r_lay = QVBoxLayout(self.rail)
        r_lay.setContentsMargins(10, 10, 10, 8)
        r_lay.setSpacing(6)

        sec_views = QLabel("CAMP MENU // VIEWS")
        sec_views.setObjectName("sectionLabel")
        r_lay.addWidget(sec_views)

        self._nav_buttons: dict[str, VelvetNavButton] = {}
        for idx, (key, label, icon) in enumerate((
            ("all", "All Vault", "folder"),
            ("loose", "Needs Sorting", "sort"),
            ("admin", "Admin & Essentials", "sparkle"),
            ("pinned", "Pinned Favorites", "pin"),
            ("recent", "Recently Modified", "refresh"),
        )):
            btn = VelvetNavButton(label, icon=icon, scale=self.ui_scale, color_index=idx)
            btn.clicked.connect(lambda _=False, k=key: self._select_view(k))
            r_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        r_lay.addWidget(VelvetDivider())
        sec_para = QLabel("PARA FILTER")
        sec_para.setObjectName("sectionLabel")
        r_lay.addWidget(sec_para)

        para_grid = QGridLayout()
        para_grid.setSpacing(4)
        self._para_buttons: dict[str, QPushButton] = {}
        for idx, p_name in enumerate(("Project", "Area", "Resource", "Archive")):
            pb = QPushButton(p_name)
            pb.setObjectName("pillBtn")
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _=False, p=p_name: self._toggle_para_filter(p))
            para_grid.addWidget(pb, idx // 2, idx % 2)
            self._para_buttons[p_name] = pb
        r_lay.addLayout(para_grid)

        r_lay.addWidget(VelvetDivider())

        # Full-height 4-Pill Segmented Navigator (zero overflow or Qt scroll arrows at 85%-130%!)
        tab_bar = QHBoxLayout()
        tab_bar.setSpacing(3)
        self._nav_tab_btns: list[QPushButton] = []
        for t_idx, t_lbl in enumerate(("Courses", "Folders", "Smart", "Tags")):
            tb = QPushButton(t_lbl)
            tb.setObjectName("pillBtn")
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.clicked.connect(lambda _=False, ti=t_idx: self._select_sidebar_tab(ti))
            tab_bar.addWidget(tb, 1)
            self._nav_tab_btns.append(tb)
        r_lay.addLayout(tab_bar)

        self.nav_stack = QStackedWidget()

        self.academic_tree = QTreeWidget()
        self.academic_tree.setHeaderHidden(True)
        self.academic_tree.itemClicked.connect(self._on_academic_clicked)
        self.nav_stack.addWidget(self.academic_tree)

        self.folder_tree = QTreeWidget()
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_tree.customContextMenuRequested.connect(self._folder_context_menu)
        self.folder_tree.itemClicked.connect(self._on_folder_clicked)
        self.nav_stack.addWidget(self.folder_tree)

        self.category_list = QListWidget()
        self.category_list.itemClicked.connect(self._on_category_clicked)
        self.nav_stack.addWidget(self.category_list)

        self.tags_list = QListWidget()
        self.tags_list.itemClicked.connect(self._on_tag_clicked)
        self.nav_stack.addWidget(self.tags_list)

        r_lay.addWidget(self.nav_stack, 1)
        self._select_sidebar_tab(0, quiet=True)
        self.splitter.addWidget(self.rail)

        # PANE 2: Center High-Density Smart Explorer (Compact Stat Bar + Breadcrumbs + Chips + Grouped List)
        self.list_panel = QWidget()
        self.list_panel.setObjectName("listPanel")
        self.list_panel.setMinimumWidth(380)
        l_lay = QVBoxLayout(self.list_panel)
        l_lay.setContentsMargins(10, 8, 10, 8)
        l_lay.setSpacing(6)

        # Row 1: Sleek Single-Row Compact P3R Stat Strip (~36px high -> frees ~100px for files!)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(5)
        self.kpi_files = VelvetKpiCard("FILES", "#16CFFB", "#0A2E75", "ALL", scale=self.ui_scale, compact=True)
        self.kpi_files.clicked.connect(self._clear_filters)
        self.kpi_loose = VelvetKpiCard("LOOSE", "#FF3A62", "#3A0E24", "SORT", scale=self.ui_scale, compact=True)
        self.kpi_loose.clicked.connect(lambda: self._select_view("loose"))
        self.kpi_admin = VelvetKpiCard("ADMIN", "#FFFFFF", "#0E3685", "ADMIN", scale=self.ui_scale, compact=True)
        self.kpi_admin.clicked.connect(lambda: self._select_view("admin"))
        self.kpi_synced = VelvetKpiCard("SYNC", "#4CF0C4", "#083440", "DRIVE", scale=self.ui_scale, compact=True)
        self.kpi_synced.clicked.connect(self._open_drive_dialog)
        self._kpi_cards.extend([self.kpi_files, self.kpi_loose, self.kpi_admin, self.kpi_synced])
        for kc in self._kpi_cards:
            kpi_row.addWidget(kc, 1)
        l_lay.addLayout(kpi_row)

        # Row 2: Clickable Breadcrumb Trail + Item Count + Wide Explorer Toggle
        bc_row = QHBoxLayout()
        bc_row.setSpacing(5)
        self.breadcrumb = P3RBreadcrumbBar(scale=self.ui_scale)
        self.breadcrumb.folder_clicked.connect(self._navigate_to_folder)
        self.breadcrumb.back_clicked.connect(self._navigate_back)
        self.breadcrumb.up_clicked.connect(self._navigate_up)
        bc_row.addWidget(self.breadcrumb, 1)
        self.lbl_list_count = QLabel("0 items")
        self.lbl_list_count.setObjectName("badgeCobalt")
        bc_row.addWidget(self.lbl_list_count)
        self.btn_wide = self._fbtn("", variant="soft", icon="wide", px=11)
        self.btn_wide.setToolTip("Toggle Wide Explorer (hide/show right preview pane)")
        self.btn_wide.clicked.connect(self._toggle_wide_explorer)
        bc_row.addWidget(self.btn_wide)
        l_lay.addLayout(bc_row)

        # Row 3: 1-Click Quick Type Filter Chips + Reset Filters
        chip_row = QHBoxLayout()
        chip_row.setSpacing(4)
        self._kind_buttons: dict[str, QPushButton] = {}
        for k_key, k_lbl in (
            ("", "All"),
            ("pdf", "PDF"),
            ("office", "Docs"),
            ("note", "Notes"),
            ("code", "Code"),
            ("image", "Img"),
            ("loose", "Loose"),
        ):
            kb = QPushButton(k_lbl)
            kb.setObjectName("pillBtn")
            kb.setCursor(Qt.CursorShape.PointingHandCursor)
            kb.clicked.connect(lambda _=False, kk=k_key: self._select_kind_filter(kk))
            chip_row.addWidget(kb)
            self._kind_buttons[k_key] = kb
        chip_row.addStretch(1)
        btn_clear_f = self._fbtn("", variant="soft", icon="reset", px=10)
        btn_clear_f.setToolTip("Reset All Filters")
        btn_clear_f.clicked.connect(self._clear_filters)
        chip_row.addWidget(btn_clear_f)
        l_lay.addLayout(chip_row)

        # Row 4: Group By + Sort By + Density Toggle + Quick Actions (spacious & unclipped at 85-130%!)
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(5)

        self.cmb_group = VelvetComboBox()
        self.cmb_group.setToolTip("Auto-group files visually (Smart, Course, Folder, Type, Flat)")
        for g_key, g_lbl in (
            ("smart", "Smart"),
            ("course", "Course"),
            ("folder", "Folder"),
            ("type", "Type"),
            ("none", "Flat"),
        ):
            self.cmb_group.addItem(g_lbl, g_key)
        g_idx = self.cmb_group.findData(self.settings["explorer_group_by"])
        if g_idx >= 0:
            self.cmb_group.setCurrentIndex(g_idx)
        self.cmb_group.currentIndexChanged.connect(self._on_group_changed)
        ctrl_row.addWidget(self.cmb_group, 1)

        self.cmb_sort = VelvetComboBox()
        self.cmb_sort.setToolTip("Sort file order (Newest, A-Z, Z-A, Type, Largest, Oldest)")
        for s_key, s_lbl in (
            ("newest", "Newest"),
            ("name_asc", "A → Z"),
            ("name_desc", "Z → A"),
            ("type", "Type"),
            ("size_desc", "Largest"),
            ("oldest", "Oldest"),
        ):
            self.cmb_sort.addItem(s_lbl, s_key)
        s_idx = self.cmb_sort.findData(self.settings["explorer_sort_by"])
        if s_idx >= 0:
            self.cmb_sort.setCurrentIndex(s_idx)
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        ctrl_row.addWidget(self.cmb_sort, 1)

        self.btn_density = self._fbtn("Compact", variant="soft", icon="compact", px=10)
        self.btn_density.setToolTip("Switch between high-density Compact rows and full Detail Cards")
        self.btn_density.clicked.connect(self._toggle_density)
        ctrl_row.addWidget(self.btn_density)

        btn_add_dir = self._fbtn("", variant="soft", icon="plus", px=11)
        btn_add_dir.setToolTip("Create New Subfolder")
        btn_add_dir.clicked.connect(self._create_subfolder_prompt)
        btn_import = self._fbtn("", variant="soft", icon="import", px=11)
        btn_import.setToolTip("Import Files into Vault (Auto-Routes if enabled)")
        btn_import.clicked.connect(self._import_files_prompt)
        self.btn_scan = self._fbtn("", variant="soft", icon="refresh", px=11)
        self.btn_scan.setToolTip("Re-scan Local Vault Folder")
        self.btn_scan.clicked.connect(lambda: self._trigger_scan(force=False, announce=True))
        for b in (btn_add_dir, btn_import, self.btn_scan):
            ctrl_row.addWidget(b)
        l_lay.addLayout(ctrl_row)

        # Row 5: Smart Messy-Files Tidy Banner (appears automatically when loose files need sorting!)
        self.tidy_banner = QFrame()
        self.tidy_banner.setObjectName("velvetGoldCard")
        tb_lay = QHBoxLayout(self.tidy_banner)
        tb_lay.setContentsMargins(10, 5, 8, 5)
        tb_lay.setSpacing(6)
        self.lbl_tidy_msg = QLabel("Loose files detected — organize in 1 click!")
        self.lbl_tidy_msg.setObjectName("muted")
        self.lbl_tidy_msg.setWordWrap(False)
        self.btn_tidy_go = self._fbtn("Auto-Sort", variant="primary", icon="sort", px=11)
        self.btn_tidy_go.clicked.connect(lambda: self._open_auto_sort_dialog())
        self.btn_tidy_undo = self._fbtn("Undo", variant="soft", icon="undo", px=11)
        self.btn_tidy_undo.setVisible(False)
        self.btn_tidy_undo.clicked.connect(self._undo_last_sort_quick)
        tb_lay.addWidget(self.lbl_tidy_msg, 1)
        tb_lay.addWidget(self.btn_tidy_undo)
        tb_lay.addWidget(self.btn_tidy_go)
        self.tidy_banner.setVisible(False)
        l_lay.addWidget(self.tidy_banner)

        # Row 6: Grouped & Multi-Selectable Explorer List (Subfolders + Section Headers + Files)
        self.file_list = QListWidget()
        self.file_list.setObjectName("vaultList")
        self.file_list.setMouseTracking(True)
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        is_compact = self.settings["explorer_view_mode"] == "compact"
        self._card_delegate = VelvetFileCardDelegate(self.file_list, scale=self.ui_scale, compact=is_compact)
        self.file_list.setItemDelegate(self._card_delegate)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._file_context_menu)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        self.file_list.itemSelectionChanged.connect(self._on_selection_changed)
        self.file_list.itemClicked.connect(self._on_list_item_clicked)
        self.file_list.itemDoubleClicked.connect(self._on_list_item_double_clicked)
        l_lay.addWidget(self.file_list, 1)

        # Row 7: Contextual Multi-Select Bulk Action Bar (hidden until 2+ files selected!)
        self.bulk_bar = QFrame()
        self.bulk_bar.setObjectName("velvetGoldCard")
        bk_lay = QHBoxLayout(self.bulk_bar)
        bk_lay.setContentsMargins(10, 5, 8, 5)
        bk_lay.setSpacing(6)
        self.lbl_bulk_cnt = QLabel("0 selected")
        self.lbl_bulk_cnt.setObjectName("sectionLabel")
        btn_bulk_sort = self._fbtn("Auto-Sort Selected", variant="primary", icon="sort", px=11)
        btn_bulk_sort.clicked.connect(self._auto_sort_selected)
        btn_bulk_move = self._fbtn("Move to Folder...", variant="gold", icon="move", px=11)
        btn_bulk_move.clicked.connect(self._move_selected_files)
        btn_bulk_clear = self._fbtn("Clear", variant="soft", px=11)
        btn_bulk_clear.clicked.connect(self.file_list.clearSelection)
        bk_lay.addWidget(self.lbl_bulk_cnt, 1)
        bk_lay.addWidget(btn_bulk_sort)
        bk_lay.addWidget(btn_bulk_move)
        bk_lay.addWidget(btn_bulk_clear)
        self.bulk_bar.setVisible(False)
        l_lay.addWidget(self.bulk_bar)

        self.splitter.addWidget(self.list_panel)

        # PANE 3: Right Workspace (P3R Underwater Welcome / Markdown Editor / Document Inspector)
        self.detail_panel = QWidget()
        self.detail_panel.setObjectName("detailPanel")
        d_lay = QVBoxLayout(self.detail_panel)
        d_lay.setContentsMargins(14, 10, 14, 10)
        d_lay.setSpacing(8)

        self.detail_stack = QStackedWidget()
        self._build_welcome_page()
        self._build_note_editor_page()
        self._build_inspector_page()
        self._build_command_hub_page()
        d_lay.addWidget(self.detail_stack, 1)
        self.splitter.addWidget(self.detail_panel)

        self.splitter.setSizes([245, 455, 600])
        root_lay.addWidget(self.splitter, 1)

        # --- Bottom Persona 3 Reload Context & Status Strip ---
        self.status_strip = QWidget()
        self.status_strip.setObjectName("statusStrip")
        st_lay = QHBoxLayout(self.status_strip)
        st_lay.setContentsMargins(12, 5, 12, 5)
        st_lay.setSpacing(8)

        self.lbl_stats = QLabel("Ready")
        self.lbl_stats.setObjectName("muted")
        st_lay.addWidget(self.lbl_stats, 1)

        self.btn_status_sfx = QPushButton("SFX: ON")
        self.btn_status_sfx.setObjectName("pillBtn")
        self.btn_status_sfx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_status_sfx.setToolTip("Toggle Persona 3 Reload UI sound effects")
        self.btn_status_sfx.clicked.connect(self._toggle_sfx_quick)
        st_lay.addWidget(self.btn_status_sfx)

        self.btn_status_drive = QPushButton("Drive: Off")
        self.btn_status_drive.setObjectName("pillBtn")
        self.btn_status_drive.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_status_drive.clicked.connect(self._open_drive_dialog)
        self.btn_status_morgana = QPushButton("Morgana: Unlinked")
        self.btn_status_morgana.setObjectName("pillBtn")
        self.btn_status_morgana.setCursor(Qt.CursorShape.PointingHandCursor)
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
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _=False, val=sc: self._apply_ui_scale(val, persist=True))
            st_lay.addWidget(sb)
            self._scale_btns[sc] = sb

        root_lay.addWidget(self.status_strip)
        self._sync_density_label()

    def _build_welcome_page(self) -> None:
        page = VelvetWelcomeCanvas()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("velvetGoldCard")
        card.setMaximumWidth(540)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 24, 28, 24)
        cl.setSpacing(12)

        em_row = QHBoxLayout()
        em_row.addStretch()
        em_row.addWidget(VelvetButterflyEmblem(72))
        em_row.addStretch()
        cl.addLayout(em_row)

        h = QLabel("VELVET STORAGE // RELOAD")
        h.setObjectName("heading")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(h)

        sub = QLabel(
            "Mount your existing Windows folder (such as D:\\Kuliah) in-place.\n"
            "Instant visual PDF & Image previews, Margin Study Notes on any PDF, 1-click Copy File,\n"
            "Smart Auto-Sorting with Undo, Google Drive Auto-Sync & Morgana Companion link."
        )
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        cl.addWidget(sub)
        cl.addWidget(VelvetDivider())

        b1 = self._fbtn("Open Existing Local Folder (e.g. D:\\Kuliah)", variant="primary", icon="folder", display=True)
        b1.clicked.connect(self._choose_vault_folder)
        b2 = self._fbtn("Configure Google Drive Auto-Sync", variant="gold", icon="cloud", display=True)
        b2.clicked.connect(self._open_drive_dialog)
        b3 = self._fbtn("Connect Morgana Companion", variant="morgana", icon="morgana", display=True)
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
        lay.setSpacing(7)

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
        self.btn_note_pin = self._fbtn("Pin", variant="soft", icon="pin", px=10)
        self.btn_note_pin.clicked.connect(self._toggle_current_pin)
        self.btn_note_study = self._fbtn("Unread", variant="soft", icon="study", px=10)
        self.btn_note_study.setToolTip("Cycle Study Status: Unread -> Reading -> Mastered")
        self.btn_note_study.clicked.connect(self._cycle_study_status)
        self.cmb_note_para = VelvetComboBox()
        self.cmb_note_para.addItems(["(PARA)", "Project", "Area", "Resource", "Archive"])
        self.cmb_note_para.currentIndexChanged.connect(self._on_note_meta_changed)
        self.edit_note_tags = QLineEdit()
        self.edit_note_tags.setPlaceholderText("tags: uas, jarkom, penting...")
        self.edit_note_tags.editingFinished.connect(self._on_note_meta_changed)
        self.cmb_note_mode = VelvetComboBox()
        self.cmb_note_mode.addItems(["Split", "Edit", "Preview"])
        self.cmb_note_mode.currentIndexChanged.connect(self._update_note_view_mode)
        meta.addWidget(self.btn_note_pin)
        meta.addWidget(self.btn_note_study)
        meta.addWidget(self.cmb_note_para)
        meta.addWidget(self.edit_note_tags, 1)
        meta.addWidget(self.cmb_note_mode)
        lay.addLayout(meta)

        act = QHBoxLayout()
        act.setSpacing(5)
        btn_open = self._fbtn("Open", variant="soft", icon="open", px=10)
        btn_open.clicked.connect(self._open_selected_external)
        btn_copy = self._fbtn("Copy File", variant="soft", icon="copy", px=10)
        btn_copy.setToolTip("Copy actual file to clipboard (Ctrl+V in WhatsApp, Chrome, Explorer)")
        btn_copy.clicked.connect(lambda: self._copy_file_clipboard())
        btn_exp = self._fbtn("Explorer", variant="soft", icon="folder", px=10)
        btn_exp.clicked.connect(self._reveal_selected_explorer)
        btn_move = self._fbtn("Move", variant="soft", icon="move", px=10)
        btn_move.setToolTip("Move this note to another folder")
        btn_move.clicked.connect(lambda: self._move_selected_files([self._current_item["rel_path"]] if self._current_item else []))
        btn_sum = self._fbtn("AI Summary", variant="gold", icon="sparkle", px=10)
        btn_sum.clicked.connect(lambda: self._distill_current("summary"))
        btn_quiz = self._fbtn("Quiz", variant="soft", icon="quiz", px=10)
        btn_quiz.clicked.connect(lambda: self._distill_current("quiz"))
        btn_morg = self._fbtn("Morgana", variant="morgana", icon="morgana", px=10)
        btn_morg.clicked.connect(lambda: self._open_morgana_dialog(self._current_item))
        for b in (btn_open, btn_copy, btn_exp, btn_move, btn_sum, btn_quiz, btn_morg):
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
        self.note_splitter.setSizes([310, 310])
        lay.addWidget(self.note_splitter, 1)

        # Auto-discovered Related Files Strip
        self.note_related_bar = QFrame()
        self.note_related_bar.setObjectName("velvetCard")
        nrl = QHBoxLayout(self.note_related_bar)
        nrl.setContentsMargins(8, 4, 8, 4)
        nrl.setSpacing(5)
        nr_lbl = QLabel("RELATED:")
        nr_lbl.setObjectName("sectionLabel")
        nrl.addWidget(nr_lbl)
        self._note_rel_lay = QHBoxLayout()
        self._note_rel_lay.setSpacing(4)
        nrl.addLayout(self._note_rel_lay, 1)
        self.note_related_bar.setVisible(False)
        lay.addWidget(self.note_related_bar)

        self.detail_stack.addWidget(page)  # index 1

    def _build_inspector_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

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

        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.btn_insp_pin = self._fbtn("Pin", variant="soft", icon="pin", px=10)
        self.btn_insp_pin.clicked.connect(self._toggle_current_pin)
        self.btn_insp_study = self._fbtn("Unread", variant="soft", icon="study", px=10)
        self.btn_insp_study.setToolTip("Cycle Study Status: Unread -> Reading -> Mastered")
        self.btn_insp_study.clicked.connect(self._cycle_study_status)
        self.cmb_insp_para = VelvetComboBox()
        self.cmb_insp_para.addItems(["(PARA)", "Project", "Area", "Resource", "Archive"])
        self.cmb_insp_para.currentIndexChanged.connect(self._on_insp_meta_changed)
        self.edit_insp_tags = QLineEdit()
        self.edit_insp_tags.setPlaceholderText("tags: krs, uas, important...")
        self.edit_insp_tags.editingFinished.connect(self._on_insp_meta_changed)
        meta.addWidget(self.btn_insp_pin)
        meta.addWidget(self.btn_insp_study)
        meta.addWidget(self.cmb_insp_para)
        meta.addWidget(self.edit_insp_tags, 1)
        lay.addLayout(meta)

        act = QHBoxLayout()
        act.setSpacing(5)
        btn_open = self._fbtn("Open", variant="primary", icon="open", px=10)
        btn_open.clicked.connect(self._open_selected_external)
        btn_copy = self._fbtn("Copy File", variant="gold", icon="copy", px=10)
        btn_copy.setToolTip("Copy actual file to clipboard (Ctrl+V in WhatsApp, Chrome, Explorer)")
        btn_copy.clicked.connect(lambda: self._copy_file_clipboard())
        btn_exp = self._fbtn("Explorer", variant="soft", icon="folder", px=10)
        btn_exp.clicked.connect(self._reveal_selected_explorer)
        btn_move = self._fbtn("Move", variant="soft", icon="move", px=10)
        btn_move.setToolTip("Move this file to another folder")
        btn_move.clicked.connect(lambda: self._move_selected_files([self._current_item["rel_path"]] if self._current_item else []))
        btn_sum = self._fbtn("AI Summary", variant="soft", icon="sparkle", px=10)
        btn_sum.clicked.connect(lambda: self._distill_current("summary"))
        btn_quiz = self._fbtn("Quiz", variant="soft", icon="quiz", px=10)
        btn_quiz.clicked.connect(lambda: self._distill_current("quiz"))
        btn_morg = self._fbtn("Morgana", variant="morgana", icon="morgana", px=10)
        btn_morg.clicked.connect(lambda: self._open_morgana_dialog(self._current_item))
        for b in (btn_open, btn_copy, btn_exp, btn_move, btn_sum, btn_quiz, btn_morg):
            act.addWidget(b)
        act.addStretch()
        lay.addLayout(act)

        # Vertical Splitter: Visual PDF / Image / Doc Preview (Top) + Per-File Study Notes & Related (Bottom)
        self.insp_splitter = QSplitter(Qt.Orientation.Vertical)

        self.preview_stack = QStackedWidget()
        self.pdf_preview = VelvetPdfPreviewWidget(ui_scale=self.ui_scale)
        self.pdf_preview.page_changed.connect(self._on_pdf_page_changed)
        self.pdf_preview.status_feedback.connect(lambda msg, tone: self.notify(msg, tone=tone))
        self.preview_stack.addWidget(self.pdf_preview)  # 0: Visual PDF Reader

        self.img_preview = VelvetImagePreviewWidget(ui_scale=self.ui_scale)
        self.img_preview.status_feedback.connect(lambda msg, tone: self.notify(msg, tone=tone))
        self.preview_stack.addWidget(self.img_preview)  # 1: Interactive Image Viewer

        self.insp_text = QTextBrowser()
        self.insp_text.setOpenExternalLinks(True)
        self.preview_stack.addWidget(self.insp_text)    # 2: Office / Code / Text Viewer
        self.insp_splitter.addWidget(self.preview_stack)

        # Bottom Second-Brain Study Drawer (Per-File Margin Notes + Auto-Related Files!)
        study_drawer = QFrame()
        study_drawer.setObjectName("velvetCard")
        sd_lay = QVBoxLayout(study_drawer)
        sd_lay.setContentsMargins(10, 6, 10, 6)
        sd_lay.setSpacing(5)

        sd_hdr = QHBoxLayout()
        sd_lbl = QLabel("MY STUDY NOTES ON THIS FILE  (SEARCHABLE VIA CTRL+P / INCLUDED IN CHEAT-SHEET)")
        sd_lbl.setObjectName("sectionLabel")
        self.lbl_margin_state = QLabel("Saved")
        self.lbl_margin_state.setObjectName("muted")
        sd_hdr.addWidget(sd_lbl, 1)
        sd_hdr.addWidget(self.lbl_margin_state)
        sd_lay.addLayout(sd_hdr)

        self.insp_margin_note = QPlainTextEdit()
        self.insp_margin_note.setPlaceholderText(
            "Jot down exam hints, page bookmarks, formulas, or reminders attached to this PDF/image/file..."
        )
        self.insp_margin_note.setMaximumHeight(sp(115, self.ui_scale, 76))
        self.insp_margin_note.textChanged.connect(self._on_margin_note_changed)
        sd_lay.addWidget(self.insp_margin_note, 1)

        self.insp_related_row = QWidget()
        irl = QHBoxLayout(self.insp_related_row)
        irl.setContentsMargins(0, 0, 0, 0)
        irl.setSpacing(5)
        ir_lbl = QLabel("RELATED:")
        ir_lbl.setObjectName("sectionLabel")
        irl.addWidget(ir_lbl)
        self._insp_rel_lay = QHBoxLayout()
        self._insp_rel_lay.setSpacing(4)
        irl.addLayout(self._insp_rel_lay, 1)
        self.insp_related_row.setVisible(False)
        sd_lay.addWidget(self.insp_related_row)

        self.insp_splitter.addWidget(study_drawer)
        self.insp_splitter.setSizes([470, 145])
        lay.addWidget(self.insp_splitter, 1)

        self.detail_stack.addWidget(page)  # index 2

    def _build_command_hub_page(self) -> None:
        self.command_hub = VelvetCommandHubWidget(ui_scale=self.ui_scale)
        self.command_hub.open_file_requested.connect(lambda rp: self.open_vault_item(rp, reveal_panel=True))
        self.command_hub.copy_file_requested.connect(self._copy_file_clipboard)
        self.command_hub.open_course_requested.connect(self._jump_to_course)
        self.command_hub.quick_jump_requested.connect(self._open_quick_jump)
        self.command_hub.auto_sort_requested.connect(lambda: self._open_auto_sort_dialog())
        self.command_hub.duplicates_requested.connect(self._open_duplicate_finder)
        self.command_hub.cheatsheet_requested.connect(self._open_cheatsheet_compiler)
        self.detail_stack.addWidget(self.command_hub)  # index 3

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self._open_quick_jump)
        QShortcut(QKeySequence("Ctrl+H"), self, activated=self._show_command_hub)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._create_note_prompt)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self, activated=self._open_quick_capture)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=lambda: self._open_auto_sort_dialog())
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=lambda: self._copy_file_clipboard())
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_active_note)
        QShortcut(QKeySequence("Alt+Left"), self, activated=self._navigate_back)
        QShortcut(QKeySequence("Alt+Up"), self, activated=self._navigate_up)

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
        self._save_margin_note()
        if not self._quitting and self.settings["minimize_to_tray"] and self.tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            return
        self._search_debounce.stop()
        self._autosave_timer.stop()
        self._margin_timer.stop()
        self._auto_index_timer.stop()
        self._auto_drive_timer.stop()
        self.pdf_preview.clear()
        self.p3r_hud.stop_timers()
        self._toast.stop_all()
        self._sparkles.stop_all()
        if self.bridge_server:
            self.bridge_server.stop()
        if self.tray:
            self.tray.hide()
        audio_manager.shutdown_audio()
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
            audio_manager.play_sfx("select")
        app = QApplication.instance()
        if app:
            load_fonts()
            app.setStyleSheet(app_qss(self.ui_scale))
        self.emblem.set_emblem_size(sp(38, self.ui_scale, 28))
        self.p3r_hud.set_scale(self.ui_scale)
        self.breadcrumb.set_scale(self.ui_scale)
        self.pdf_preview.set_scale(self.ui_scale)
        self.img_preview.set_scale(self.ui_scale)
        self.command_hub.set_scale(self.ui_scale)
        self.lbl_vault_sub.setMaximumWidth(sp(175, self.ui_scale, 130))
        self.omnibox.setMinimumWidth(sp(135, self.ui_scale, 100))
        self.rail.setMinimumWidth(sp(230, self.ui_scale, 196))
        self.list_panel.setMinimumWidth(sp(370, self.ui_scale, 300))
        self.header.set_banner_width(sp(218, self.ui_scale, 182))
        self.note_editor.setFont(velvet_mono_font(13, self.ui_scale))
        self.insp_margin_note.setMaximumHeight(sp(115, self.ui_scale, 76))
        self._card_delegate.set_scale(self.ui_scale)
        self.file_list.doItemsLayout()
        for btn in self._fluid_buttons:
            btn.set_scale(self.ui_scale)
        for nav in self._nav_buttons.values():
            nav.set_scale(self.ui_scale)
        for card in self._kpi_cards:
            card.set_scale(self.ui_scale)
        if hasattr(self, "_toast"):
            self._toast.set_scale(self.ui_scale)
        for sc, btn in self._scale_btns.items():
            btn.setProperty("active", "true" if sc == pct else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if self._current_item and self.detail_stack.currentIndex() == 1:
            self._render_note_preview()
        if persist:
            self.notify(f"UI scale set to {pct}%", tone="velvet", ms=1600)

    # ------------------------------------------------------------------
    # Vault Selection, Scanning & Smart Drag-Drop
    # ------------------------------------------------------------------
    def _choose_vault_folder(self) -> None:
        start_dir = self.settings["vault_path"] or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Choose Local Vault Folder (e.g. D:\\Kuliah)", start_dir)
        if not folder:
            return
        self.mount_vault(Path(folder))

    def mount_vault(self, folder: Path) -> None:
        target = Path(folder).resolve()
        if not target.is_dir():
            return
        prev = self.settings["vault_path"]
        if prev and Path(prev).resolve() != target:
            self.db.clear_files()
        self.settings.record_recent_vault(str(target))
        self._current_item = None
        self._nav_history.clear()
        self._clear_filters()
        self._restart_bridge()
        self.header.pulse_shimmer()
        self._trigger_scan(force=False, announce=True)

    def _trigger_scan_quiet(self) -> None:
        self._trigger_scan(force=False, announce=False)

    def _trigger_scan(self, force: bool = False, announce: bool = False) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir() or self._scan_busy:
            return
        self._scan_busy = True
        self._announce_scan = announce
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
            self.notify(f"Scan error: {rep.error}", tone="err")
        elif getattr(self, "_announce_scan", False):
            self.notify(
                f"Vault synced: {rep.total_seen} files ({rep.indexed} updated, {rep.skipped_ignored} ignored)",
                tone="velvet",
            )
            self.header.pulse_shimmer()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def _import_files_with_routing(self, paths: list[Path]) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        vault_root = Path(vault)
        auto_route = (
            bool(self.settings["auto_route_imports"])
            and not self._active_folder
            and not self._active_course
        )
        fallback_dest = self._target_folder_for_creation()
        imported = 0
        routed_targets: list[str] = []

        for local in paths:
            if not local.is_file():
                continue
            dest_folder = fallback_dest
            if auto_route:
                snippet = ""
                try:
                    snippet = extract_file_text(local, max_chars=2500)
                except Exception:
                    snippet = ""
                dest_folder, _reason = auto_organizer.suggest_folder_for_file(
                    vault_root,
                    self.db,
                    local.name,
                    snippet,
                    ignore_patterns=self.settings["ignore_patterns"],
                    fallback_folder=self.settings["notes_inbox_folder"] or "Velvet Notes",
                )
            created, err = import_external_file(vault_root, local, dest_folder)
            if created and not err:
                imported += 1
                if dest_folder not in routed_targets:
                    routed_targets.append(dest_folder)

        if imported:
            dest_preview = ", ".join(routed_targets[:2]) + ("..." if len(routed_targets) > 2 else "")
            verb = "Auto-routed" if auto_route else "Imported"
            self.notify(f"{verb} {imported} file(s) -> {dest_preview}", tone="ok")
            self.celebrate(self.file_list, tone="velvet")
            self._trigger_scan(force=False)

    def dropEvent(self, event) -> None:  # noqa: N802
        local_files = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.toLocalFile()]
        if local_files:
            self._import_files_with_routing(local_files)

    # ------------------------------------------------------------------
    # Refreshing Sidebar, KPI Strip, Smart Explorer List & Status Strip
    # ------------------------------------------------------------------
    def _refresh_all_views(self) -> None:
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            vp = Path(vault)
            short_lbl = f"VAULT // {vp.name.upper()}" if vp.name else vault
            self.lbl_vault_sub.setText(short_lbl)
            self.lbl_vault_sub.setToolTip(vault)
            if self._current_item is None and self.detail_stack.currentIndex() == 0:
                self.detail_stack.setCurrentIndex(3)
        else:
            self.lbl_vault_sub.setText("SECOND BRAIN // P3R")
            self.lbl_vault_sub.setToolTip("No local vault mounted — click Folder")
            self.detail_stack.setCurrentIndex(0)

        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_status_strip()
        self._refresh_command_hub()

    def _refresh_command_hub(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        self.command_hub.refresh(
            stats=self.db.stats_summary(),
            essentials=self.db.get_quick_essentials(limit=6),
            recent=self.db.get_recently_opened(limit=5),
            readiness=self.db.get_course_readiness(),
        )

    def _show_command_hub(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        if self._wide_mode:
            self._wide_mode = False
            self.detail_panel.setVisible(True)
            self.btn_wide.set_active(False)
        self._refresh_command_hub()
        self.detail_stack.setCurrentIndex(3)
        self.btn_hub.set_active(True, active_variant="gold")

    def _jump_to_course(self, semester: str, course: str) -> None:
        self._push_nav_history()
        self._active_view = "all"
        self._active_folder = ""
        self._active_category = ""
        self._active_semester = semester
        self._active_course = course
        self._refresh_sidebar()
        self._refresh_file_list()

    def _refresh_sidebar(self) -> None:
        stats = self.db.stats_summary()
        counts = {
            "all": stats["total_files"],
            "loose": stats["loose"],
            "admin": stats["admin_docs"],
            "pinned": stats["pinned"],
            "recent": None,
        }
        for key, btn in self._nav_buttons.items():
            btn.set_count(counts.get(key))
            is_act = (
                self._active_view == key
                and not self._active_folder
                and not self._active_semester
                and not self._active_course
                and not self._active_category
            )
            btn.set_active(is_act)

        # Update sleek single-row KPI stat strip
        self.kpi_files.set_value(str(stats["total_files"]), f"{stats['notes']} notes · {stats['pdfs']} PDFs")
        self.kpi_files.set_active(
            self._active_view == "all"
            and not self._active_folder
            and not self._active_semester
            and not self._active_course
            and not self._active_category
            and not self._active_kind
        )
        self.kpi_loose.set_value(str(stats["loose"]), "Loose / messy files")
        self.kpi_loose.set_active(self._active_view == "loose" or self._active_kind == "loose")
        self.kpi_admin.set_value(str(stats["admin_docs"]), "KRS / KTP / CV / Docs")
        self.kpi_admin.set_active(self._active_view == "admin")
        drive_sub = (
            "Auto-Sync ON"
            if (self.settings["drive_sync_enabled"] and self.settings["drive_folder_id"])
            else ("Folder bound" if self.settings["drive_folder_id"] else "Not connected")
        )
        self.kpi_synced.set_value(str(stats["synced"]), drive_sub)

        # Highlight Auto-Sort button when messy files exist
        if stats["loose"] > 0:
            self.btn_autosort.setText(f"Sort ({stats['loose']})")
            self.btn_autosort.setToolTip(
                f"{stats['loose']} loose/messy file(s) detected — preview & Auto-Sort with 1-click Undo (Ctrl+Shift+S)"
            )
        else:
            self.btn_autosort.setText("Auto-Sort")
            self.btn_autosort.setToolTip("Smart Auto-Sort organizer with preview & 1-click Undo (Ctrl+Shift+S)")

        # Update contextual Messy-Files Tidy Banner
        vault_path_str = self.settings["vault_path"]
        vault_ready = bool(vault_path_str and Path(vault_path_str).is_dir())
        undo_cnt, _undo_ts = auto_organizer.undo_stack_info(
            self.data_dir / "sort_history.json",
            Path(vault_path_str) if vault_ready else None,
        )
        if vault_ready and stats["loose"] > 0:
            self.lbl_tidy_msg.setText(
                f"{stats['loose']} loose file{'s' if stats['loose'] != 1 else ''} — organize in 1 click!"
            )
            self.btn_tidy_go.setVisible(True)
            self.btn_tidy_undo.setVisible(undo_cnt > 0)
            self.btn_tidy_undo.setText(f"Undo ({undo_cnt})" if undo_cnt else "Undo")
            self.tidy_banner.setVisible(True)
        elif vault_ready and undo_cnt > 0:
            self.lbl_tidy_msg.setText(
                f"Vault tidy! Last sort moved {undo_cnt} file(s) — Undo anytime."
            )
            self.btn_tidy_go.setVisible(False)
            self.btn_tidy_undo.setVisible(True)
            self.btn_tidy_undo.setText(f"Undo ({undo_cnt})")
            self.tidy_banner.setVisible(True)
        else:
            self.tidy_banner.setVisible(False)

        # Sync PARA & Type Filter Chips active states
        for p_name, pb in self._para_buttons.items():
            pb.setProperty("active", "true" if self._active_para == p_name else "false")
            pb.style().unpolish(pb)
            pb.style().polish(pb)

        for k_key, kb in self._kind_buttons.items():
            kb.setProperty("active", "true" if self._active_kind == k_key else "false")
            kb.style().unpolish(kb)
            kb.style().polish(kb)

        # Tab 1: Academic Semesters & Courses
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

        # Tab 2: Disk Folders Tree
        self.folder_tree.clear()
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            folders = list_vault_folders(Path(vault), self.settings["ignore_patterns"])
            nodes: dict[str, QTreeWidgetItem] = {}
            for rel_f in folders:
                parts = rel_f.split("/")
                node = QTreeWidgetItem([parts[-1]])
                node.setData(0, Qt.ItemDataRole.UserRole, rel_f)
                if len(parts) == 1:
                    self.folder_tree.addTopLevelItem(node)
                else:
                    parent_node = nodes.get("/".join(parts[:-1]))
                    if parent_node is not None:
                        parent_node.addChild(node)
                    else:
                        self.folder_tree.addTopLevelItem(node)
                nodes[rel_f] = node

        # Tab 3: Auto-Classified Smart Categories
        self.category_list.clear()
        for cat, cnt in self.db.get_smart_categories():
            marker = "▸ " if cat == self._active_category else ""
            li = QListWidgetItem(f"{marker}{cat}  ({cnt})")
            li.setData(Qt.ItemDataRole.UserRole, cat)
            self.category_list.addItem(li)

        # Tab 4: Tags
        self.tags_list.clear()
        for tag, cnt in self.db.get_all_tags():
            marker = "▸ " if tag == self._active_tag else ""
            li = QListWidgetItem(f"{marker}#{tag}  ({cnt})")
            li.setData(Qt.ItemDataRole.UserRole, tag)
            self.tags_list.addItem(li)

    def _direct_subfolders_merged(self, parent_folder: str) -> list[tuple[str, str, int]]:
        """Merge indexed subfolder counts with any empty subfolders on disk."""
        by_rel: dict[str, tuple[str, int]] = {
            rel: (name, cnt) for rel, name, cnt in self.db.get_direct_subfolders(parent_folder)
        }
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            prefix = parent_folder.strip("/")
            for rel_f in list_vault_folders(Path(vault), self.settings["ignore_patterns"]):
                if prefix:
                    if not rel_f.startswith(prefix + "/"):
                        continue
                    rem = rel_f[len(prefix) + 1:]
                    if "/" in rem:
                        continue
                    child_name = rem
                else:
                    if "/" in rel_f:
                        continue
                    child_name = rel_f
                if rel_f not in by_rel:
                    by_rel[rel_f] = (child_name, 0)
        return sorted(
            [(rel, nm, cnt) for rel, (nm, cnt) in by_rel.items()],
            key=lambda x: x[1].lower(),
        )

    def _group_items_for_display(self, items: list[dict], group_by: str) -> list[tuple[str, list[dict], bool]]:
        """Organize flat query results into clean scannable P3R sections."""
        if not items:
            return []
        if group_by == "smart":
            if self._active_view == "loose" or self._active_kind == "loose":
                buckets: dict[str, list[dict]] = {}
                for it in items:
                    cat = it.get("smart_category") or "Other Files"
                    buckets.setdefault(cat, []).append(it)
                ordered = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
                return [(f"Loose · {cat}", lst, True) for cat, lst in ordered]

            pinned_list: list[dict] = []
            loose_list: list[dict] = []
            by_cat: dict[str, list[dict]] = {}
            for it in items:
                if it.get("pinned") and self._active_view != "pinned":
                    pinned_list.append(it)
                elif it.get("is_messy") and self._active_view == "all" and not self._active_category:
                    loose_list.append(it)
                else:
                    cat = it.get("smart_category") or "Archives & Other"
                    by_cat.setdefault(cat, []).append(it)

            out: list[tuple[str, list[dict], bool]] = []
            if pinned_list:
                out.append(("★ Pinned Favorites", pinned_list, False))
            if loose_list:
                out.append(("Needs Sorting · Loose Files", loose_list, True))
            cat_order = (
                "Admin & Essentials",
                "Academic & Courses",
                "Notes & Study",
                "Slides & PDFs",
                "Spreadsheets & Docs",
                "Code & Projects",
                "Media & Assets",
                "Archives & Other",
            )
            seen: set[str] = set()
            for cname in cat_order:
                if cname in by_cat:
                    out.append((cname, by_cat[cname], False))
                    seen.add(cname)
            for cname, lst in sorted(by_cat.items()):
                if cname not in seen:
                    out.append((cname, lst, False))
            return out

        if group_by == "course":
            buckets: dict[str, list[dict]] = {}
            warn_keys: set[str] = set()
            for it in items:
                if it.get("course"):
                    key = f"{it['semester']} · {it['course']}" if it.get("semester") else it["course"]
                elif it.get("semester"):
                    key = f"{it['semester']} · General / Loose"
                    if it.get("is_messy"):
                        warn_keys.add(key)
                elif it.get("is_admin"):
                    key = "Admin & Essentials"
                else:
                    key = "Unassigned / Loose Files"
                    warn_keys.add(key)
                buckets.setdefault(key, []).append(it)
            return [
                (k, buckets[k], k in warn_keys)
                for k in sorted(buckets.keys(), key=lambda s: (1 if s in warn_keys else 0, s.lower()))
            ]

        if group_by == "folder":
            buckets = {}
            warn_keys = set()
            for it in items:
                key = it.get("folder_rel") or "(Vault Root)"
                buckets.setdefault(key, []).append(it)
                if it.get("is_messy"):
                    warn_keys.add(key)
            return [(k, buckets[k], k in warn_keys) for k in sorted(buckets.keys(), key=str.lower)]

        if group_by == "type":
            kind_labels = {
                "pdf": "PDF Documents",
                "note": "Markdown Notes",
                "office": "Office Docs & Slides",
                "code": "Code & Scripts",
                "image": "Images & Media",
                "file": "Other Files",
            }
            buckets = {}
            for it in items:
                lbl = kind_labels.get(it.get("doc_kind") or "file", "Other Files")
                buckets.setdefault(lbl, []).append(it)
            return [(k, buckets[k], False) for k in sorted(buckets.keys())]

        return [("", items, False)]

    def _refresh_file_list(self) -> None:
        query = self.omnibox.text().strip()
        group_by = str(self.cmb_group.currentData() or "smart")
        sort_by = str(self.cmb_sort.currentData() or "newest")

        # Determine if we should show direct clickable subfolder tiles like a modern explorer
        pure_folder_browse = (
            bool(self._active_folder)
            and not query
            and not self._active_kind
            and not self._active_category
            and not self._active_tag
            and not self._active_para
        )
        root_folder_browse = (
            group_by == "folder"
            and not self._active_folder
            and self._active_view == "all"
            and not query
            and not self._active_semester
            and not self._active_course
            and not self._active_category
            and not self._active_tag
            and not self._active_para
            and not self._active_kind
        )
        show_subfolders = pure_folder_browse or root_folder_browse

        items = self.db.query_files(
            search=query,
            view=self._active_view,
            folder_prefix=self._active_folder,
            folder_exact=show_subfolders,
            semester=self._active_semester,
            course=self._active_course,
            para=self._active_para,
            tag=self._active_tag,
            doc_kind=self._active_kind,
            smart_category=self._active_category,
            sort_by=sort_by,
            limit=500,
        )

        # Update interactive Breadcrumb bar
        vault = self.settings["vault_path"]
        root_lbl = Path(vault).name.upper() if (vault and Path(vault).name) else "VAULT"
        view_names = {
            "loose": "Needs Sorting",
            "admin": "Admin & Essentials",
            "pinned": "Pinned Favorites",
            "recent": "Recently Modified",
        }
        ctx_parts: list[str] = []
        if query:
            ctx_parts.append(f"SEARCH: {query}")
        elif self._active_course:
            ctx_parts.append(f"{self._active_semester} · {self._active_course}")
        elif self._active_semester:
            ctx_parts.append(self._active_semester)
        elif self._active_category:
            ctx_parts.append(self._active_category)
        elif self._active_view in view_names:
            ctx_parts.append(view_names[self._active_view])
        if self._active_para:
            ctx_parts.append(f"PARA: {self._active_para}")
        if self._active_tag:
            ctx_parts.append(f"#{self._active_tag}")
        if self._active_kind:
            ctx_parts.append(self._active_kind.upper())

        self.breadcrumb.set_path(
            self._active_folder,
            root_label=root_lbl,
            context_label=" · ".join(ctx_parts),
        )
        self.breadcrumb.set_nav_enabled(
            can_back=bool(self._nav_history),
            can_up=bool(self._active_folder),
        )

        subfolders = self._direct_subfolders_merged(self._active_folder) if show_subfolders else []
        if subfolders:
            self.lbl_list_count.setText(f"{len(subfolders)} dir · {len(items)} file{'s' if len(items) != 1 else ''}")
        else:
            self.lbl_list_count.setText(f"{len(items)} item{'s' if len(items) != 1 else ''}")

        cur_rel = self._current_item["rel_path"] if self._current_item else ""
        self.file_list.blockSignals(True)
        self.file_list.clear()
        select_row = -1

        def _add_group_row(title: str, count: int, warn: bool = False) -> None:
            hdr = QListWidgetItem(title)
            hdr.setFlags(Qt.ItemFlag.NoItemFlags)
            hdr.setData(ROLE_ROW_KIND, "group")
            hdr.setData(ROLE_ITEM_DICT, {"title": title, "count": count, "warn": warn})
            self.file_list.addItem(hdr)

        def _add_file_row(it: dict) -> None:
            nonlocal select_row
            enriched = dict(it)
            enriched["_size_str"] = _fmt_size(it["size"])
            enriched["_date_str"] = _fmt_mtime(it["mtime"])
            enriched["_roman"] = to_roman(it["semester_num"])
            li = QListWidgetItem(it["name"])
            li.setData(ROLE_ROW_KIND, "file")
            li.setData(ROLE_REL_PATH, it["rel_path"])
            li.setData(ROLE_ITEM_DICT, enriched)
            self.file_list.addItem(li)
            if it["rel_path"] == cur_rel:
                select_row = self.file_list.count() - 1

        if subfolders:
            _add_group_row("Folders", len(subfolders), warn=False)
            for child_rel, child_name, cnt in subfolders:
                fi = QListWidgetItem(child_name)
                fi.setData(ROLE_ROW_KIND, "folder")
                fi.setData(ROLE_REL_PATH, child_rel)
                fi.setData(ROLE_ITEM_DICT, {"name": child_name, "rel_folder": child_rel, "count": cnt})
                self.file_list.addItem(fi)

        use_flat = bool(query) or group_by == "none" or (show_subfolders and len(items) <= 4)
        if use_flat:
            if subfolders and items:
                _add_group_row("Files in This Folder", len(items), warn=any(i.get("is_messy") for i in items))
            for it in items:
                _add_file_row(it)
        else:
            groups = self._group_items_for_display(items, group_by)
            for g_title, g_items, g_warn in groups:
                if g_title:
                    _add_group_row(g_title, len(g_items), warn=g_warn)
                for it in g_items:
                    _add_file_row(it)

        if select_row >= 0:
            self.file_list.setCurrentRow(select_row)
        self.file_list.blockSignals(False)
        self._on_selection_changed()

    def _toggle_sfx_quick(self) -> None:
        new_state = not bool(self.settings["sound_enabled"])
        self.settings.set(sound_enabled=new_state)
        audio_manager.set_sound_enabled(new_state)
        if new_state:
            audio_manager.play_sfx("select")
        self._refresh_status_strip()
        self.notify("P3R Sound Effects ON" if new_state else "P3R Sound Effects MUTED", tone="velvet", ms=1400)

    def _refresh_status_strip(self) -> None:
        stats = self.db.stats_summary()
        vault_hint = f"  ·  {self.settings['vault_path']}" if self.settings["vault_path"] else ""
        loose_hint = f"  ·  {stats['loose']} loose" if stats["loose"] else ""
        self.lbl_stats.setText(
            f"{stats['total_files']} files  ·  {stats['courses']} courses{loose_hint}  ·  "
            f"{stats['synced']} Drive synced{vault_hint}"
        )

        sfx_on = bool(self.settings["sound_enabled"])
        self.btn_status_sfx.setText(f"SFX: {self.settings['sfx_volume']}%" if sfx_on else "SFX: MUTE")
        self.btn_status_sfx.setProperty("active", "true" if sfx_on else "false")
        self.btn_status_sfx.style().unpolish(self.btn_status_sfx)
        self.btn_status_sfx.style().polish(self.btn_status_sfx)

        email = self.settings["drive_account_email"]
        fid = self.settings["drive_folder_id"]
        auto_on = bool(self.settings["drive_sync_enabled"])
        if email and fid:
            mode_txt = "Auto ON" if auto_on else "Ready"
            folder_tail = self.settings["drive_folder_name"].split("/")[-1].strip()
            self.btn_status_drive.setText(f"Drive: {mode_txt} ({folder_tail})")
            self.btn_status_drive.setProperty("active", "true" if auto_on else "false")
            self.btn_drive.set_variant("mint" if auto_on else "soft")
        elif email:
            self.btn_status_drive.setText("Drive: Pick Folder")
            self.btn_status_drive.setProperty("active", "false")
            self.btn_drive.set_variant("gold")
        else:
            self.btn_status_drive.setText("Drive: Not Connected")
            self.btn_status_drive.setProperty("active", "false")
            self.btn_drive.set_variant("soft")
        self.btn_status_drive.style().unpolish(self.btn_status_drive)
        self.btn_status_drive.style().polish(self.btn_status_drive)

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
    # Sidebar, Breadcrumb, Filter & Explorer Controls
    # ------------------------------------------------------------------
    def _snapshot_nav_state(self) -> dict:
        return {
            "view": self._active_view,
            "folder": self._active_folder,
            "semester": self._active_semester,
            "course": self._active_course,
            "para": self._active_para,
            "tag": self._active_tag,
            "kind": self._active_kind,
            "category": self._active_category,
        }

    def _push_nav_history(self) -> None:
        snap = self._snapshot_nav_state()
        if not self._nav_history or self._nav_history[-1] != snap:
            self._nav_history.append(snap)
            if len(self._nav_history) > 30:
                self._nav_history = self._nav_history[-30:]

    def _navigate_back(self) -> None:
        if not self._nav_history:
            return
        prev = self._nav_history.pop()
        self._active_view = prev["view"]
        self._active_folder = prev["folder"]
        self._active_semester = prev["semester"]
        self._active_course = prev["course"]
        self._active_para = prev["para"]
        self._active_tag = prev["tag"]
        self._active_kind = prev["kind"]
        self._active_category = prev["category"]
        self._refresh_sidebar()
        self._refresh_file_list()

    def _navigate_up(self) -> None:
        if not self._active_folder:
            return
        parent = self._active_folder.rsplit("/", 1)[0] if "/" in self._active_folder else ""
        self._navigate_to_folder(parent)

    def _navigate_to_folder(self, rel_folder: str) -> None:
        clean = (rel_folder or "").strip("/")
        if clean == self._active_folder and self._active_view == "all" and not self._active_semester and not self._active_course and not self._active_category:
            return
        self._push_nav_history()
        self._active_view = "all"
        self._active_semester = ""
        self._active_course = ""
        self._active_category = ""
        self._active_folder = clean
        self._refresh_sidebar()
        self._refresh_file_list()

    def _select_sidebar_tab(self, idx: int, *, quiet: bool = False) -> None:
        idx = max(0, min(self.nav_stack.count() - 1, int(idx)))
        if not quiet:
            audio_manager.play_sfx("select")
        self.nav_stack.setCurrentIndex(idx)
        for i, btn in enumerate(self._nav_tab_btns):
            btn.setProperty("active", "true" if i == idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _focus_search(self) -> None:
        self.omnibox.setFocus()
        self.omnibox.selectAll()

    def _select_view(self, view: str) -> None:
        self._push_nav_history()
        self._active_view = view
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_category = ""
        self._refresh_sidebar()
        self._refresh_file_list()

    def _select_kind_filter(self, kind: str) -> None:
        audio_manager.play_sfx("select")
        self._active_kind = "" if (kind and self._active_kind == kind) else kind
        self._refresh_sidebar()
        self._refresh_file_list()

    def _toggle_para_filter(self, para: str) -> None:
        audio_manager.play_sfx("select")
        self._active_para = "" if self._active_para == para else para
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_academic_clicked(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        audio_manager.play_sfx("select")
        self._push_nav_history()
        kind, sem, course = data
        self._active_view = "all"
        self._active_folder = ""
        self._active_category = ""
        self._active_semester = sem
        self._active_course = course if kind == "course" else ""
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_folder_clicked(self, item: QTreeWidgetItem) -> None:
        rel_f = item.data(0, Qt.ItemDataRole.UserRole)
        if rel_f is None:
            return
        audio_manager.play_sfx("select")
        self._navigate_to_folder(str(rel_f))

    def _on_category_clicked(self, item: QListWidgetItem) -> None:
        cat = item.data(Qt.ItemDataRole.UserRole)
        if not cat:
            return
        audio_manager.play_sfx("select")
        self._push_nav_history()
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_category = "" if self._active_category == cat else str(cat)
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_tag_clicked(self, item: QListWidgetItem) -> None:
        tag = item.data(Qt.ItemDataRole.UserRole)
        if not tag:
            return
        audio_manager.play_sfx("select")
        self._active_tag = "" if self._active_tag == tag else str(tag)
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_group_changed(self) -> None:
        val = str(self.cmb_group.currentData() or "smart")
        self.settings.set(explorer_group_by=val)
        self._refresh_file_list()

    def _on_sort_changed(self) -> None:
        val = str(self.cmb_sort.currentData() or "newest")
        self.settings.set(explorer_sort_by=val)
        self._refresh_file_list()

    def _sync_density_label(self) -> None:
        is_compact = self.settings["explorer_view_mode"] == "compact"
        self.btn_density.setText("Compact" if is_compact else "Cards")
        self.btn_density.set_active(not is_compact, active_variant="gold")

    def _toggle_density(self) -> None:
        cur = self.settings["explorer_view_mode"]
        nxt = "cards" if cur == "compact" else "compact"
        self.settings.set(explorer_view_mode=nxt)
        self._card_delegate.set_compact(nxt == "compact")
        self._sync_density_label()
        self.file_list.doItemsLayout()
        self.file_list.viewport().update()

    def _toggle_wide_explorer(self) -> None:
        self._wide_mode = not self._wide_mode
        self.detail_panel.setVisible(not self._wide_mode)
        self.btn_wide.set_active(self._wide_mode, active_variant="gold")
        if self._wide_mode:
            self.notify("Wide Explorer ON — full width file browsing", tone="velvet", ms=1500)
        else:
            self.splitter.setSizes([250, 480, 570])

    def _clear_filters(self) -> None:
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_para = ""
        self._active_tag = ""
        self._active_kind = ""
        self._active_category = ""
        self.omnibox.clear()
        self._refresh_sidebar()
        self._refresh_file_list()

    # ------------------------------------------------------------------
    # Selecting, Multi-Select, Auto-Sort, Editing & Inspecting Items
    # ------------------------------------------------------------------
    def _selected_file_paths(self) -> list[str]:
        out: list[str] = []
        for it in self.file_list.selectedItems():
            if it.data(ROLE_ROW_KIND) == "file":
                rp = str(it.data(ROLE_REL_PATH) or "")
                if rp:
                    out.append(rp)
        return out

    def _on_selection_changed(self) -> None:
        paths = self._selected_file_paths()
        if len(paths) >= 2:
            self.lbl_bulk_cnt.setText(f"{len(paths)} files selected")
            self.bulk_bar.setVisible(True)
        else:
            self.bulk_bar.setVisible(False)

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        if not item:
            return
        if item.data(ROLE_ROW_KIND) == "folder":
            target = str(item.data(ROLE_REL_PATH) or "")
            audio_manager.play_sfx("select")
            QTimer.singleShot(0, lambda t=target: self._navigate_to_folder(t))

    def _on_list_item_double_clicked(self, item: QListWidgetItem) -> None:
        if not item:
            return
        kind = item.data(ROLE_ROW_KIND)
        if kind == "file":
            self._open_selected_external()

    def _on_file_selected(self, current: QListWidgetItem | None, _prev) -> None:
        self._save_active_note()
        self._save_margin_note()
        if not current or current.data(ROLE_ROW_KIND) != "file":
            return
        rel = current.data(ROLE_REL_PATH)
        if not rel:
            return
        audio_manager.play_sfx("select")
        self.open_vault_item(str(rel))

    def open_vault_item(self, rel_path: str, *, reveal_panel: bool = False) -> None:
        self._save_active_note()
        self._save_margin_note()
        item = self.db.get_file(rel_path)
        if not item:
            return
        self._current_item = item
        self.db.touch_opened(rel_path)
        self.settings.set(save=False, last_selected_rel_path=rel_path)
        self.btn_hub.set_active(False)

        # Keep center file_list highlight synced with currently opened item
        cur = self.file_list.currentItem()
        if cur is None or cur.data(ROLE_ROW_KIND) != "file" or cur.data(ROLE_REL_PATH) != rel_path:
            self.file_list.blockSignals(True)
            for row in range(self.file_list.count()):
                li = self.file_list.item(row)
                if li is not None and li.data(ROLE_ROW_KIND) == "file" and li.data(ROLE_REL_PATH) == rel_path:
                    self.file_list.setCurrentRow(row)
                    break
            self.file_list.blockSignals(False)

        if reveal_panel and self._wide_mode:
            self._wide_mode = False
            self.detail_panel.setVisible(True)
            self.btn_wide.set_active(False)

        vault = self.settings["vault_path"]
        abs_path = resolve_safe_vault_path(Path(vault), rel_path) if vault else None

        if item["ext"] in NOTE_EXTENSIONS and abs_path and abs_path.is_file():
            self.pdf_preview.clear()
            self._load_note_editor(item, abs_path)
            self.detail_stack.setCurrentIndex(1)
        else:
            self._load_inspector(item, abs_path)
            self.detail_stack.setCurrentIndex(2)

    @staticmethod
    def _sync_study_button(btn: VelvetFluidButton, status: str) -> None:
        st = status if status in STUDY_STATUSES else "unread"
        if st == "mastered":
            btn.setText("Mastered")
            btn.set_active(True, active_variant="mint")
        elif st == "reading":
            btn.setText("Reading")
            btn.set_active(True, active_variant="gold")
        else:
            btn.setText("Unread")
            btn.set_active(False)

    def _populate_related_chips(self, container_widget: QWidget, lay: QHBoxLayout, rel_path: str) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        related = self.db.find_related_files(rel_path, limit=4)
        if not related:
            container_widget.setVisible(False)
            return
        for rit in related:
            lbl = rit["name"]
            if len(lbl) > 26:
                lbl = lbl[:24] + "…"
            b = QPushButton(f"↗ {lbl.replace('&', '&&')}")
            b.setObjectName("pillBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"Open related file: {rit['rel_path']}")
            b.clicked.connect(
                lambda _=False, target=rit["rel_path"]: (audio_manager.play_sfx("select"), self.open_vault_item(target, reveal_panel=True))
            )
            lay.addWidget(b)
        lay.addStretch(1)
        container_widget.setVisible(True)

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
        self.btn_note_pin.setText("Pinned" if item["pinned"] else "Pin")
        self.btn_note_pin.set_active(bool(item["pinned"]), active_variant="gold")
        self._sync_study_button(self.btn_note_study, item.get("study_status", "unread"))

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
        self._populate_related_chips(self.note_related_bar, self._note_rel_lay, item["rel_path"])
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
                smart_category=self._current_item.get("smart_category", ""),
                is_messy=bool(self._current_item.get("is_messy", False)),
            )
            self._note_dirty = False
            self.note_save_lbl.setText(f"Saved · {len(text.split())} words")
        except OSError as exc:
            self.note_save_lbl.setText(f"Save error: {exc}")

    def _load_inspector(self, item: dict, abs_path: Path | None) -> None:
        self._loading_editor = True
        self._margin_dirty = False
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

        self.btn_insp_pin.setText("Pinned" if item["pinned"] else "Pin")
        self.btn_insp_pin.set_active(bool(item["pinned"]), active_variant="gold")
        self._sync_study_button(self.btn_insp_study, item.get("study_status", "unread"))

        para_idx = PARA_BUCKETS.index(item["para_bucket"]) if item["para_bucket"] in PARA_BUCKETS else 0
        self.cmb_insp_para.setCurrentIndex(para_idx)
        self.edit_insp_tags.setText(", ".join(item["tags"]))

        # Choose the right high-impact interactive previewer!
        if item["ext"] == ".pdf":
            self.preview_stack.setCurrentIndex(0)
            self.pdf_preview.load_pdf(
                abs_path,
                start_page=int(item.get("last_page") or 0),
                extracted_text=item.get("extracted_text") or "",
                summary_text=item.get("summary") or "",
            )
        elif item["ext"] in IMAGE_EXTENSIONS:
            self.pdf_preview.clear()
            self.preview_stack.setCurrentIndex(1)
            self.img_preview.load_image(abs_path)
        else:
            self.pdf_preview.clear()
            self.preview_stack.setCurrentIndex(2)
            sections: list[str] = []
            if item.get("summary"):
                sections.append(f"## Velvet AI Summary\n\n{item['summary']}\n\n---")
            extracted = (item.get("extracted_text") or "").strip()
            if extracted:
                sections.append(f"## Indexed Content Preview\n\n{extracted[:12000]}")
            elif item["size"] == 0:
                sections.append("*This file is 0 bytes (empty file).*")
            else:
                sections.append("*No searchable text extracted from this binary/media file. Click **Open** to launch in Windows.*")
            doc = QTextDocument()
            doc.setMarkdown("\n\n".join(sections))
            self.insp_text.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))

        # Populate per-file Margin Study Notes & Auto-Discovered Related Files
        self.insp_margin_note.setPlainText(item.get("custom_note") or "")
        self.lbl_margin_state.setText("Saved" if item.get("custom_note") else "Empty")
        self._populate_related_chips(self.insp_related_row, self._insp_rel_lay, item["rel_path"])
        self._loading_editor = False

    def _on_pdf_page_changed(self, page_idx: int) -> None:
        if not self._current_item or self._current_item.get("ext") != ".pdf":
            return
        rel = self._current_item["rel_path"]
        self.db.set_overlay(rel, last_page=page_idx)
        self._current_item["last_page"] = page_idx

    def _on_margin_note_changed(self) -> None:
        if self._loading_editor or not self._current_item:
            return
        self._margin_dirty = True
        self.lbl_margin_state.setText("Saving...")
        self._margin_timer.start()

    def _save_margin_note(self) -> None:
        if not self._margin_dirty or not self._current_item:
            return
        rel = self._current_item["rel_path"]
        txt = self.insp_margin_note.toPlainText().strip()
        self.db.set_overlay(rel, custom_note=txt)
        self._current_item["custom_note"] = txt
        self._margin_dirty = False
        self.lbl_margin_state.setText("Saved & indexed" if txt else "Cleared")
        self._refresh_file_list()

    def _cycle_study_status(self) -> None:
        if not self._current_item:
            return
        rel = self._current_item["rel_path"]
        cur = self._current_item.get("study_status") or "unread"
        idx = STUDY_STATUSES.index(cur) if cur in STUDY_STATUSES else 0
        nxt = STUDY_STATUSES[(idx + 1) % len(STUDY_STATUSES)]
        self.db.set_overlay(rel, study_status=nxt)
        self._current_item["study_status"] = nxt
        self._sync_study_button(self.btn_note_study, nxt)
        self._sync_study_button(self.btn_insp_study, nxt)
        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_command_hub()
        if nxt == "mastered":
            audio_manager.play_sfx("pin")
            anchor = self.btn_note_study if self.detail_stack.currentIndex() == 1 else self.btn_insp_study
            self.celebrate(anchor, tone="velvet")
            self.notify(f"Marked '{self._current_item['name']}' as MASTERED!", tone="ok", quiet=True)
        else:
            self.notify(f"Study status -> {nxt.upper()}", tone="velvet", ms=1400)

    def _copy_file_clipboard(self, explicit_rel: str = "") -> None:
        rel = explicit_rel or (self._current_item["rel_path"] if self._current_item else "")
        vault = self.settings["vault_path"]
        if not rel or not vault:
            return
        abs_p = resolve_safe_vault_path(Path(vault), rel)
        if abs_p and copy_file_to_clipboard(abs_p):
            audio_manager.play_sfx("sync_done")
            self.notify(f"Copied '{abs_p.name}' — press Ctrl+V in WhatsApp, Chrome, or Explorer!", tone="ok", quiet=True)
        else:
            self.notify("Could not copy file to clipboard.", tone="err")

    def _toggle_current_pin(self) -> None:
        if not self._current_item:
            return
        rel = self._current_item["rel_path"]
        new_pin = not bool(self._current_item["pinned"])
        self.db.set_overlay(rel, pinned=new_pin)
        self._current_item = self.db.get_file(rel)
        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_command_hub()
        if self._current_item:
            self.btn_note_pin.setText("Pinned" if new_pin else "Pin")
            self.btn_note_pin.set_active(new_pin, active_variant="gold")
            self.btn_insp_pin.setText("Pinned" if new_pin else "Pin")
            self.btn_insp_pin.set_active(new_pin, active_variant="gold")
        if new_pin:
            audio_manager.play_sfx("pin")
            anchor = self.btn_note_pin if self.detail_stack.currentIndex() == 1 else self.btn_insp_pin
            self.celebrate(anchor, tone="velvet")
            self.notify(f"Pinned '{self._current_item['name']}'", tone="gold", quiet=True)
        else:
            audio_manager.play_sfx("cancel")
            self.notify("Removed from Pinned Favorites", tone="velvet", ms=1700, quiet=True)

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
    # Power Tools (Spotlight Quick Jump, Duplicate Cleaner, Cheat-Sheet) & Auto-Sort
    # ------------------------------------------------------------------
    def _open_quick_jump(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        dlg = QuickJumpDialog(self.settings, self.db, self.ui_scale, self)
        dlg.open_file_requested.connect(lambda rp: self.open_vault_item(rp, reveal_panel=True))
        dlg.exec()

    def _open_duplicate_finder(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        self.pdf_preview.clear()
        dlg = DuplicateFinderDialog(self.settings, self.ui_scale, self)
        dlg.vault_mutated.connect(lambda: self._trigger_scan(force=False, announce=False))
        dlg.exec()

    def _open_cheatsheet_compiler(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        dlg = CheatSheetDialog(self.settings, self.db, self.ui_scale, self)

        def _on_done(rel: str) -> None:
            self._pending_open_rel = rel
            self.celebrate(self.btn_hub, tone="velvet")
            self.notify("Exam Cheat-Sheet compiled!", tone="ok", quiet=True)
            self._trigger_scan(force=False, announce=False)

        dlg.cheatsheet_created.connect(_on_done)
        dlg.exec()

    def _open_auto_sort_dialog(
        self,
        *,
        scope_folder: str | None = None,
        only_rel_paths: list[str] | None = None,
    ) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        self.pdf_preview.clear()
        dlg = AutoSortDialog(
            self.settings,
            self.db,
            self.data_dir,
            scope_folder=self._active_folder if scope_folder is None else scope_folder,
            only_rel_paths=only_rel_paths,
            ui_scale=self.ui_scale,
            parent=self,
        )
        dlg.sort_applied.connect(self._on_sort_applied)
        dlg.exec()
        self._refresh_sidebar()

    def _on_sort_applied(self, rep: auto_organizer.SortExecutionReport) -> None:
        vault = self.settings["vault_path"]
        if self._current_item and vault:
            cur_abs = resolve_safe_vault_path(Path(vault), self._current_item["rel_path"])
            if not cur_abs or not cur_abs.is_file():
                self._current_item = None
                self.detail_stack.setCurrentIndex(3)
        self.celebrate(self.btn_autosort, tone="velvet")
        self.header.pulse_shimmer()
        self.notify(rep.message or f"Organized {rep.moved} file(s) cleanly!", tone="ok", quiet=True)
        self._trigger_scan(force=False, announce=False)

    def _undo_last_sort_quick(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        self._save_active_note()
        self._save_margin_note()
        self.pdf_preview.clear()
        rep = auto_organizer.undo_last_sort(Path(vault), self.db, self.data_dir / "sort_history.json")
        if rep.ok and rep.moved > 0:
            audio_manager.play_sfx("sync_done")
            self._on_sort_applied(rep)
        else:
            self.notify(rep.message or "No Auto-Sort batch to undo.", tone="warn")

    def _auto_sort_selected(self) -> None:
        paths = self._selected_file_paths()
        if paths:
            self._open_auto_sort_dialog(only_rel_paths=paths)

    def _move_selected_files(self, explicit_paths: list[str] | None = None) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        paths = list(explicit_paths) if explicit_paths is not None else self._selected_file_paths()
        if not paths and self._current_item:
            paths = [self._current_item["rel_path"]]
        if not paths:
            return
        self._save_active_note()
        self._save_margin_note()
        self.pdf_preview.clear()
        dlg = MoveFilesDialog(self.settings, self.db, paths, self.ui_scale, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        dest_dir = dlg.target_folder.strip("/")
        proposals: list[auto_organizer.MoveProposal] = []
        for rp in paths:
            fname = rp.rsplit("/", 1)[-1]
            dst_rel = f"{dest_dir}/{fname}" if dest_dir else fname
            proposals.append(auto_organizer.MoveProposal(
                src_rel=rp,
                dst_rel=dst_rel,
                category="Manual Move",
                reason=f"Moved to {dest_dir or 'Vault Root'}",
                confidence=100,
                selected=True,
            ))
        rep = auto_organizer.apply_sort_plan(
            Path(vault),
            self.db,
            proposals,
            self.data_dir / "sort_history.json",
            strategy="manual_move",
        )
        if rep.moved > 0:
            audio_manager.play_sfx("sync_done")
            self._on_sort_applied(rep)
        else:
            self.notify(rep.message or "No files were moved.", tone="warn")

    def _target_folder_for_creation(self) -> str:
        if self._active_folder:
            return self._active_folder
        if self._active_semester and self._active_course:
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
            self.notify(err or "Error creating note.", tone="err")
            return
        rel = created.relative_to(Path(vault).resolve()).as_posix()
        self._pending_open_rel = rel
        self.notify(f"Created '{created.name}'", tone="ok")
        self.celebrate(self.btn_new_note, tone="velvet")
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
            self._refresh_file_list()
            self.notify(f"Created folder '{clean}'", tone="velvet")
        except OSError as exc:
            self.notify(f"Create folder failed: {exc}", tone="err")

    def _import_files_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Import Files into Vault")
        if not files:
            return
        self._import_files_with_routing([Path(f) for f in files])

    def _open_selected_external(self) -> None:
        if not self._current_item or not self.settings["vault_path"]:
            return
        abs_p = resolve_safe_vault_path(Path(self.settings["vault_path"]), self._current_item["rel_path"])
        if abs_p:
            ok, err = app_paths.open_with_default_app(abs_p)
            if not ok:
                self.notify(err, tone="err")

    def _reveal_selected_explorer(self) -> None:
        if not self._current_item or not self.settings["vault_path"]:
            return
        abs_p = resolve_safe_vault_path(Path(self.settings["vault_path"]), self._current_item["rel_path"])
        if abs_p:
            ok, err = app_paths.reveal_in_explorer(abs_p)
            if not ok:
                self.notify(err, tone="err")

    def _file_context_menu(self, pos) -> None:
        li = self.file_list.itemAt(pos)
        if not li:
            return
        row_kind = li.data(ROLE_ROW_KIND)
        if row_kind == "group":
            return
        if row_kind == "folder":
            rel_f = str(li.data(ROLE_REL_PATH) or "")
            if not rel_f or not self.settings["vault_path"]:
                return
            menu = QMenu(self)
            menu.addAction("Open Folder", lambda: self._navigate_to_folder(rel_f))
            menu.addAction("Auto-Sort This Folder...", lambda: self._open_auto_sort_dialog(scope_folder=rel_f))
            menu.addAction(
                "Show Folder in Explorer",
                lambda: app_paths.reveal_in_explorer(Path(self.settings["vault_path"]) / rel_f),
            )
            menu.exec(self.file_list.mapToGlobal(pos))
            return

        rel = str(li.data(ROLE_REL_PATH) or "")
        item = self.db.get_file(rel)
        if not item:
            return
        selected_paths = self._selected_file_paths()
        multi = len(selected_paths) >= 2 and rel in selected_paths
        if not multi:
            self.open_vault_item(rel)

        menu = QMenu(self)
        if multi:
            menu.addAction(f"Auto-Sort {len(selected_paths)} Selected Files...", lambda: self._open_auto_sort_dialog(only_rel_paths=selected_paths))
            menu.addAction(f"Move {len(selected_paths)} Selected Files...", lambda: self._move_selected_files(selected_paths))
            menu.addSeparator()
        else:
            menu.addAction("Copy File (Ctrl+V Ready)", lambda: self._copy_file_clipboard(rel))
            menu.addAction("Open in Default Windows App", self._open_selected_external)
            menu.addAction("Show in Windows Explorer", self._reveal_selected_explorer)
            menu.addSeparator()
            menu.addAction(f"Cycle Study Status ({(item.get('study_status') or 'unread').title()})", self._cycle_study_status)
            menu.addAction("Unpin Favorite" if item["pinned"] else "Pin Favorite", self._toggle_current_pin)
            menu.addSeparator()
            menu.addAction("Auto-Sort This File...", lambda: self._open_auto_sort_dialog(only_rel_paths=[rel]))
            menu.addAction("Move to Folder...", lambda: self._move_selected_files([rel]))
            menu.addSeparator()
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
        menu.addAction("Auto-Sort This Folder...", lambda: self._open_auto_sort_dialog(scope_folder=rel_f))
        menu.addSeparator()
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
            self.notify("A file with that name already exists.", tone="warn")
            return
        self.pdf_preview.clear()
        try:
            old_abs.rename(new_abs)
            new_rel = new_abs.relative_to(vault.resolve()).as_posix()
            self.db.rename_rel_path(item["rel_path"], new_rel)
            self._pending_open_rel = new_rel
            self.notify(f"Renamed to '{new_abs.name}'", tone="ok")
            self._trigger_scan(force=False)
        except OSError as exc:
            self.notify(f"Rename failed: {exc}", tone="err")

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
        self.pdf_preview.clear()
        try:
            abs_p.unlink()
            self._current_item = None
            self.detail_stack.setCurrentIndex(3)
            self.notify(f"Deleted '{item['name']}'", tone="warn")
            self._trigger_scan(force=False)
        except OSError as exc:
            self.notify(f"Delete failed: {exc}", tone="err")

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
            self.notify("Enable AI Compendium & add Gemini key in Settings first.", tone="warn")
            return
        rel = self._current_item["rel_path"]
        name = self._current_item["name"]
        text = self._current_item.get("extracted_text") or ""
        if self.detail_stack.currentIndex() == 1:
            text = self.note_editor.toPlainText()
        if not text.strip():
            self.notify("No extractable text in this file.", tone="warn")
            return
        self.lbl_stats.setText(f"Velvet Compendium generating {mode} for {name}...")
        self.notify(f"Distilling '{name}' with Velvet AI...", tone="velvet")

        def _job() -> None:
            res = ai_service.distill_document(name, text, cfg, mode=mode)
            self._signals.ai_done.emit(rel, mode, res, name)

        threading.Thread(target=_job, daemon=True, name="velvet-ai-distill").start()

    def _on_ai_distill_done(self, rel: str, mode: str, res: ai_service.AIResponse, name: str) -> None:
        self._refresh_status_strip()
        if not res.ok:
            self.notify(f"AI Distill failed: {res.error}", tone="err")
            return
        if mode == "summary":
            self.db.save_summary(rel, res.text)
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
            audio_manager.play_sfx("sync_done")
            self.celebrate(tone="velvet")
            self.notify(f"AI Summary saved for '{name}' (+Knowledge)!", tone="gold", quiet=True)
        else:
            dlg = VelvetFluidDialog(f"STUDY QUIZ — {name[:26]}", QSize(620, 500), self.ui_scale, self, accent_badge="QUIZ")
            tb = QTextBrowser()
            doc = QTextDocument()
            doc.setMarkdown(res.text)
            tb.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))
            dlg.body.addWidget(tb, 1)
            btn = VelvetFluidButton("Close", variant="gold", scale=self.ui_scale)
            btn.clicked.connect(dlg.accept)
            dlg.body.addWidget(btn)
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
            audio_manager.play_sfx("sync_done")
            self.celebrate(self.btn_capture, tone="velvet")
            self.notify("Captured to Velvet Storage!", tone="ok", quiet=True)
            self._trigger_scan(force=False)

    def _open_ask_vault(self) -> None:
        dlg = AskVaultDialog(self.settings, self.db, self.ui_scale, self)
        dlg.open_file_requested.connect(lambda rel: self.open_vault_item(rel, reveal_panel=True))
        dlg.exec()

    def _open_drive_dialog(self) -> None:
        dlg = DriveSyncDialog(self.settings, self.db, self.data_dir, self.ui_scale, self)
        dlg.sync_completed.connect(self._on_manual_drive_done)
        dlg.exec()
        self._configure_timers()
        self._refresh_sidebar()
        self._refresh_status_strip()

    def _on_manual_drive_done(self, res) -> None:
        if res and res.ok:
            self.celebrate(self.btn_drive, tone="velvet")
            self.kpi_synced.pulse()
        self._trigger_scan(force=False)

    def _open_morgana_dialog(self, prefill_item: dict | None = None) -> None:
        dlg = MorganaBridgeDialog(
            self.settings, self.bridge_server, prefill_item, self.ui_scale, self
        )
        dlg.vault_mutated.connect(lambda: self._trigger_scan(force=False))
        dlg.bridge_settings_changed.connect(self._restart_bridge)
        dlg.morgana_action_done.connect(lambda msg: (self.celebrate(self.btn_morgana, tone="morgana"), self.notify(msg, tone="morgana")))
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
            self.notify("Settings saved.", tone="ok")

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
        self._refresh_sidebar()
        self._refresh_status_strip()
        if res and (res.downloaded or res.uploaded or res.updated_remote):
            audio_manager.play_sfx("sync_done")
            self.kpi_synced.pulse()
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
        self.notify("New note captured from Morgana!", tone="morgana")
        self.celebrate(self.btn_morgana, tone="morgana")
        self._trigger_scan(force=False)

    def _on_bridge_open(self, rel: str) -> None:
        self._restore_from_tray()
        self.open_vault_item(rel, reveal_panel=True)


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
