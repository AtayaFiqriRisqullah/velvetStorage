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
from drive_browser import DriveBrowserPage
from velvet_notes_hub import VelvetNotesHubPage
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
from motion import FluidTransitionOverlay
from preview_widgets import (
    VelvetCommandHubWidget,
    VelvetImagePreviewWidget,
    VelvetPdfPreviewWidget,
    copy_file_to_clipboard,
)
from settings_store import (
    FILE_FILTER_LABELS,
    FILE_FILTER_PROFILES,
    FILE_FILTER_SHORT_LABELS,
    SettingsStore,
    UI_SCALE_PRESETS,
)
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
from vault_db import STUDY_STATUSES, VaultDB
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
    """Main 3-pane Persona 3 Reload academic organizer focused on study documents (PDF/Word/PPT/Images)."""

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

        # Navigation & Explorer state (clean, zero clutter)
        self._active_view = "all"     # "all" | "loose" | "important"
        self._showing_home = True
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_kind = ""        # "" | "pdf" | "office" | "image"
        self._nav_history: list[dict] = []
        self._wide_mode = False
        self._current_item: dict | None = None
        self._pending_open_rel = ""
        self._note_dirty = False
        self._margin_dirty = False
        self._margin_expanded = False
        self._loading_editor = False
        self._scan_busy = False
        self._drive_busy = False
        self._quitting = False
        self._last_skipped_code = 0

        # Track scaled fluid widgets for live UI scale updates
        self._fluid_buttons: list[VelvetFluidButton] = []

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

        # --- Top Persona 3 Reload Header (Clean & Spacious: Search + Rapikan + Tools + Drive + Morgana + HUD) ---
        self.header = VelvetHeaderBanner()
        h_lay = QHBoxLayout(self.header)
        h_lay.setContentsMargins(14, 8, 12, 8)
        h_lay.setSpacing(7)

        self.emblem = VelvetButterflyEmblem(38)
        self.emblem.setToolTip("Velvet Storage — Persona 3 Reload Edition")
        self.emblem.clicked.connect(lambda: (self.celebrate(self.emblem, tone="velvet"), self.header.pulse_shimmer()))
        h_lay.addWidget(self.emblem)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        self.lbl_brand = QLabel("VELVET STORAGE")
        self.lbl_brand.setObjectName("brandTitle")
        self.lbl_vault_sub = QLabel("ORGANIZER KULIAH")
        self.lbl_vault_sub.setObjectName("brandSubtitle")
        self.lbl_vault_sub.setMaximumWidth(sp(175, self.ui_scale, 130))
        brand_col.addWidget(self.lbl_brand)
        brand_col.addWidget(self.lbl_vault_sub)
        h_lay.addLayout(brand_col)

        h_lay.addSpacing(28)
        self.btn_switch_vault = self._fbtn("", variant="soft", icon="folder")
        self.btn_switch_vault.setToolTip("Pilih / Ganti Folder Kuliah (mis. D:\\Kuliah)")
        self.btn_switch_vault.clicked.connect(self._choose_vault_folder)
        h_lay.addWidget(self.btn_switch_vault)

        self.omnibox = QLineEdit()
        self.omnibox.setObjectName("omnibox")
        self.omnibox.setMinimumWidth(sp(190, self.ui_scale, 130))
        self.omnibox.setClearButtonEnabled(True)
        self.omnibox.setPlaceholderText("Cari judul atau isi PDF, Word, PPT, catatan... (Ctrl+K)")
        self.omnibox.textChanged.connect(lambda: self._search_debounce.start())
        h_lay.addWidget(self.omnibox, 1)

        self.btn_autosort = self._fbtn("Rapikan", variant="gold", icon="sort", display=True)
        self.btn_autosort.setToolTip("Rapikan dokumen lepas otomatis dengan preview & Undo (Ctrl+Shift+S)")
        self.btn_autosort.clicked.connect(lambda: self._open_auto_sort_dialog())

        self.btn_tools = self._fbtn("Tools ▾", variant="soft", icon="sparkle", display=True)
        self.btn_tools.setToolTip("Alat Tambahan: Quick Jump, Buat Catatan, Bersihkan Duplikat, Cheat-Sheet & AI")
        self.btn_tools.clicked.connect(self._show_tools_menu)

        self.btn_drive = self._fbtn("Drive", variant="soft", icon="cloud", display=True)
        self.btn_drive.setToolTip("Google Drive Auto-Sync")
        self.btn_drive.clicked.connect(self._open_drive_dialog)

        self.btn_morgana = self._fbtn("Morgana", variant="morgana", icon="morgana", display=True)
        self.btn_morgana.setToolTip("Hubungkan dengan Morgana Companion")
        self.btn_morgana.clicked.connect(lambda: self._open_morgana_dialog(None))

        self.btn_settings = self._fbtn("", variant="soft", icon="gear")
        self.btn_settings.setToolTip("Pengaturan Folder, Filter File & Audio SFX")
        self.btn_settings.clicked.connect(self._open_settings)

        for b in (
            self.btn_autosort,
            self.btn_tools,
            self.btn_drive,
            self.btn_morgana,
            self.btn_settings,
        ):
            h_lay.addWidget(b)

        # Iconic Persona 3 Reload top-right Date / Time-of-Day / Moon Phase HUD
        self.p3r_hud = P3RDateMoonHud(scale=self.ui_scale)
        self.p3r_hud.clicked.connect(lambda: (self.celebrate(self.p3r_hud, tone="velvet"), self.header.pulse_shimmer()))
        h_lay.addWidget(self.p3r_hud)

        root_lay.addWidget(self.header)

        # --- Main 3-Pane Splitter ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # PANE 1: Left Persona 3 Reload Camp-Menu (4 Clear Views + Full-Height Mata Kuliah / Folder Tree)
        self.rail = QWidget()
        self.rail.setObjectName("railPanel")
        self.rail.setMinimumWidth(226)
        r_lay = QVBoxLayout(self.rail)
        r_lay.setContentsMargins(10, 10, 10, 8)
        r_lay.setSpacing(6)

        sec_views = QLabel("MENU UTAMA")
        sec_views.setObjectName("sectionLabel")
        r_lay.addWidget(sec_views)

        self._nav_buttons: dict[str, VelvetNavButton] = {}
        for idx, (key, label, icon) in enumerate((
            ("home", "Beranda", "hub"),
            ("all", "Semua Dokumen", "folder"),
            ("loose", "Perlu Dirapikan", "sort"),
            ("important", "Dokumen Penting", "pin"),
            ("notes", "Velvet Notes", "pen"),
            ("drive", "Google Drive", "cloud"),
        )):
            btn = VelvetNavButton(label, icon=icon, scale=self.ui_scale, color_index=idx)
            if key == "home":
                btn.clicked.connect(self._show_command_hub)
            elif key == "notes":
                btn.clicked.connect(self._show_velvet_notes)
            elif key == "drive":
                btn.clicked.connect(self._show_drive_browser)
            else:
                btn.clicked.connect(lambda _=False, k=key: self._select_view(k))
            r_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        r_lay.addWidget(VelvetDivider())

        # Clean 2-Pill Navigator: Mata Kuliah | Folder (maximum breathing room for courses!)
        tab_bar = QHBoxLayout()
        tab_bar.setSpacing(4)
        self._nav_tab_btns: list[QPushButton] = []
        for t_idx, t_lbl in enumerate(("Mata Kuliah", "Folder")):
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

        r_lay.addWidget(self.nav_stack, 1)
        self._select_sidebar_tab(0, quiet=True)
        self.splitter.addWidget(self.rail)

        # PANE 2: Center Clean Document Explorer (ONLY 2 Compact Rows above the File List!)
        self.list_panel = QWidget()
        self.list_panel.setObjectName("listPanel")
        self.list_panel.setMinimumWidth(365)
        l_lay = QVBoxLayout(self.list_panel)
        l_lay.setContentsMargins(10, 8, 10, 8)
        l_lay.setSpacing(6)

        # Row 1: Breadcrumb Navigation + Document Count + Compact Sort + Wide Toggle
        bc_row = QHBoxLayout()
        bc_row.setSpacing(5)
        self.breadcrumb = P3RBreadcrumbBar(scale=self.ui_scale)
        self.breadcrumb.folder_clicked.connect(self._navigate_to_folder)
        self.breadcrumb.back_clicked.connect(self._navigate_back)
        self.breadcrumb.up_clicked.connect(self._navigate_up)
        bc_row.addWidget(self.breadcrumb, 1)

        self.lbl_list_count = QLabel("0 dok")
        self.lbl_list_count.setObjectName("badgeCobalt")
        bc_row.addWidget(self.lbl_list_count)

        self.cmb_sort = VelvetComboBox()
        self.cmb_sort.setToolTip("Urutkan dokumen")
        self.cmb_sort.setFixedWidth(sp(102, self.ui_scale, 86))
        for s_key, s_lbl in (
            ("newest", "Terbaru"),
            ("name_asc", "A → Z"),
            ("name_desc", "Z → A"),
            ("type", "Tipe"),
            ("size_desc", "Terbesar"),
        ):
            self.cmb_sort.addItem(s_lbl, s_key)
        s_idx = self.cmb_sort.findData(self.settings["explorer_sort_by"])
        if s_idx >= 0:
            self.cmb_sort.setCurrentIndex(s_idx)
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        bc_row.addWidget(self.cmb_sort)

        self.btn_wide = self._fbtn("", variant="soft", icon="wide", px=10)
        self.btn_wide.setToolTip("Perlebar daftar file (sembunyikan / tampilkan panel kanan)")
        self.btn_wide.clicked.connect(self._toggle_wide_explorer)
        bc_row.addWidget(self.btn_wide)
        l_lay.addLayout(bc_row)

        # Row 2: 4 Clean Study-Document Filter Chips + Import & Rescan
        chip_row = QHBoxLayout()
        chip_row.setSpacing(4)
        self._kind_buttons: dict[str, QPushButton] = {}
        for k_key, k_lbl in (
            ("", "Semua"),
            ("pdf", "PDF"),
            ("office", "Word && PPT"),
            ("image", "Gambar"),
        ):
            kb = QPushButton(k_lbl)
            kb.setObjectName("pillBtn")
            kb.setCursor(Qt.CursorShape.PointingHandCursor)
            kb.clicked.connect(lambda _=False, kk=k_key: self._select_kind_filter(kk))
            chip_row.addWidget(kb)
            self._kind_buttons[k_key] = kb

        chip_row.addStretch(1)
        btn_import = self._fbtn("", variant="soft", icon="import", px=10)
        btn_import.setToolTip("Import dokumen ke folder kuliah (otomatis diarahkan ke matkul)")
        btn_import.clicked.connect(self._import_files_prompt)
        self.btn_scan = self._fbtn("", variant="soft", icon="refresh", px=10)
        self.btn_scan.setToolTip("Scan ulang folder kuliah")
        self.btn_scan.clicked.connect(lambda: self._trigger_scan(force=False, announce=True))
        chip_row.addWidget(btn_import)
        chip_row.addWidget(self.btn_scan)
        l_lay.addLayout(chip_row)

        # Conditional 1-Line Tidy Banner (appears ONLY when loose documents exist or Undo is ready)
        self.tidy_banner = QFrame()
        self.tidy_banner.setObjectName("velvetGoldCard")
        tb_lay = QHBoxLayout(self.tidy_banner)
        tb_lay.setContentsMargins(10, 5, 8, 5)
        tb_lay.setSpacing(6)
        self.lbl_tidy_msg = QLabel("Ada dokumen lepas — rapikan otomatis?")
        self.lbl_tidy_msg.setObjectName("muted")
        self.lbl_tidy_msg.setWordWrap(False)
        self.btn_tidy_go = self._fbtn("Rapikan", variant="primary", icon="sort", px=10)
        self.btn_tidy_go.clicked.connect(lambda: self._open_auto_sort_dialog())
        self.btn_tidy_undo = self._fbtn("Undo", variant="soft", icon="undo", px=10)
        self.btn_tidy_undo.setVisible(False)
        self.btn_tidy_undo.clicked.connect(self._undo_last_sort_quick)
        tb_lay.addWidget(self.lbl_tidy_msg, 1)
        tb_lay.addWidget(self.btn_tidy_undo)
        tb_lay.addWidget(self.btn_tidy_go)
        self.tidy_banner.setVisible(False)
        l_lay.addWidget(self.tidy_banner)

        # High-Density Clean Document List (Subfolders + Smart Sections + Compact Cards)
        self.file_list = QListWidget()
        self.file_list.setObjectName("vaultList")
        self.file_list.setMouseTracking(True)
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._card_delegate = VelvetFileCardDelegate(self.file_list, scale=self.ui_scale, compact=True)
        self.file_list.setItemDelegate(self._card_delegate)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._file_context_menu)
        self.file_list.currentItemChanged.connect(self._on_file_selected)
        self.file_list.itemSelectionChanged.connect(self._on_selection_changed)
        self.file_list.itemClicked.connect(self._on_list_item_clicked)
        self.file_list.itemDoubleClicked.connect(self._on_list_item_double_clicked)
        l_lay.addWidget(self.file_list, 1)

        # Contextual Multi-Select Bulk Action Bar (hidden until 2+ files selected)
        self.bulk_bar = QFrame()
        self.bulk_bar.setObjectName("velvetGoldCard")
        bk_lay = QHBoxLayout(self.bulk_bar)
        bk_lay.setContentsMargins(10, 5, 8, 5)
        bk_lay.setSpacing(6)
        self.lbl_bulk_cnt = QLabel("0 dipilih")
        self.lbl_bulk_cnt.setObjectName("sectionLabel")
        btn_bulk_sort = self._fbtn("Rapikan", variant="primary", icon="sort", px=10)
        btn_bulk_sort.clicked.connect(self._auto_sort_selected)
        btn_bulk_move = self._fbtn("Pindah...", variant="gold", icon="move", px=10)
        btn_bulk_move.clicked.connect(self._move_selected_files)
        btn_bulk_clear = self._fbtn("Batal", variant="soft", px=10)
        btn_bulk_clear.clicked.connect(self.file_list.clearSelection)
        bk_lay.addWidget(self.lbl_bulk_cnt, 1)
        bk_lay.addWidget(btn_bulk_sort)
        bk_lay.addWidget(btn_bulk_move)
        bk_lay.addWidget(btn_bulk_clear)
        self.bulk_bar.setVisible(False)
        l_lay.addWidget(self.bulk_bar)

        self.splitter.addWidget(self.list_panel)

        # PANE 3: Right Spacious Workspace (Welcome / Note Editor / Visual Preview / Guided Beranda Hub)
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
        self._build_drive_browser_page()
        self._build_velvet_notes_page()
        self.detail_stack.currentChanged.connect(self._on_detail_page_changed)
        self._detail_transition = FluidTransitionOverlay(self.detail_stack)
        d_lay.addWidget(self.detail_stack, 1)
        self.splitter.addWidget(self.detail_panel)

        self.splitter.setSizes([236, 444, 620])
        root_lay.addWidget(self.splitter, 1)

        # --- Bottom Status Strip (Clean Summary + Filter Mode + SFX + Compact Scale Dropdown) ---
        self.status_strip = QWidget()
        self.status_strip.setObjectName("statusStrip")
        st_lay = QHBoxLayout(self.status_strip)
        st_lay.setContentsMargins(12, 5, 12, 5)
        st_lay.setSpacing(8)

        self.lbl_stats = QLabel("Siap")
        self.lbl_stats.setObjectName("muted")
        st_lay.addWidget(self.lbl_stats, 1)

        self.btn_filter_mode = QPushButton("Mode: Dokumen Kuliah ▾")
        self.btn_filter_mode.setObjectName("pillBtn")
        self.btn_filter_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter_mode.setToolTip("Ganti jenis file yang ditampilkan (default: abaikan file coding & repo)")
        self.btn_filter_mode.clicked.connect(self._show_filter_mode_menu)
        st_lay.addWidget(self.btn_filter_mode)

        self.btn_status_sfx = QPushButton("SFX: ON")
        self.btn_status_sfx.setObjectName("pillBtn")
        self.btn_status_sfx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_status_sfx.setToolTip("Aktifkan / matikan efek suara Persona 3 Reload")
        self.btn_status_sfx.clicked.connect(self._toggle_sfx_quick)
        st_lay.addWidget(self.btn_status_sfx)

        self.btn_scale_menu = QPushButton("Scale: 100% ▾")
        self.btn_scale_menu.setObjectName("pillBtn")
        self.btn_scale_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scale_menu.setToolTip("Ubah ukuran tampilan UI (85% - 130%)")
        self.btn_scale_menu.clicked.connect(self._show_scale_menu)
        st_lay.addWidget(self.btn_scale_menu)

        root_lay.addWidget(self.status_strip)

    def _build_welcome_page(self) -> None:
        page = VelvetWelcomeCanvas()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("velvetGoldCard")
        card.setMaximumWidth(520)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 24, 28, 24)
        cl.setSpacing(12)

        em_row = QHBoxLayout()
        em_row.addStretch()
        em_row.addWidget(VelvetButterflyEmblem(68))
        em_row.addStretch()
        cl.addLayout(em_row)

        h = QLabel("VELVET STORAGE")
        h.setObjectName("heading")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(h)

        sub = QLabel(
            "Organizer dokumen kuliah khusus mahasiswa.\n"
            "Fokus pada PDF, Word, PPT, dan gambar — file coding (OpenGL/Python/.md) diabaikan otomatis.\n"
            "Preview instan, 1-klik Copy File ke WhatsApp/Chrome, Auto-Sort + Undo & Google Drive Sync."
        )
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        cl.addWidget(sub)
        cl.addWidget(VelvetDivider())

        b1 = self._fbtn("Pilih Folder Kuliah (mis. D:\\Kuliah)", variant="primary", icon="folder", display=True)
        b1.clicked.connect(self._choose_vault_folder)
        cl.addWidget(b1)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(8)
        b2 = self._fbtn("Google Drive Sync", variant="soft", icon="cloud")
        b2.clicked.connect(self._open_drive_dialog)
        b3 = self._fbtn("Hubungkan Morgana", variant="soft", icon="morgana")
        b3.clicked.connect(lambda: self._open_morgana_dialog(None))
        sec_row.addWidget(b2, 1)
        sec_row.addWidget(b3, 1)
        cl.addLayout(sec_row)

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
        self.note_save_lbl = QLabel("Tersimpan")
        self.note_save_lbl.setObjectName("muted")
        top.addWidget(self.note_title_lbl, 1)
        top.addWidget(self.note_course_badge)
        top.addWidget(self.note_save_lbl)
        lay.addLayout(top)

        # Clean Single-Row Action Bar
        act = QHBoxLayout()
        act.setSpacing(6)
        btn_copy = self._fbtn("Copy File", variant="gold", icon="copy", px=10)
        btn_copy.setToolTip("Salin file ke clipboard (Ctrl+V di WhatsApp, Chrome, Explorer)")
        btn_copy.clicked.connect(lambda: self._copy_file_clipboard())
        btn_open = self._fbtn("Buka", variant="soft", icon="open", px=10)
        btn_open.clicked.connect(self._open_selected_external)
        btn_move = self._fbtn("Pindah", variant="soft", icon="move", px=10)
        btn_move.clicked.connect(lambda: self._move_selected_files([self._current_item["rel_path"]] if self._current_item else []))
        self.btn_note_more = self._fbtn("Lainnya ▾", variant="soft", px=10)
        self.btn_note_more.clicked.connect(lambda: self._show_item_more_menu(self.btn_note_more))

        self.cmb_note_mode = VelvetComboBox()
        self.cmb_note_mode.addItems(["Split", "Edit", "Preview"])
        self.cmb_note_mode.currentIndexChanged.connect(self._update_note_view_mode)

        for b in (btn_copy, btn_open, btn_move, self.btn_note_more):
            act.addWidget(b)
        act.addStretch(1)
        act.addWidget(self.cmb_note_mode)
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

        # Compact Related Files Strip
        self.note_related_bar = QFrame()
        self.note_related_bar.setObjectName("velvetCard")
        nrl = QHBoxLayout(self.note_related_bar)
        nrl.setContentsMargins(8, 4, 8, 4)
        nrl.setSpacing(5)
        nr_lbl = QLabel("TERKAIT:")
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

        # Clean Compact Document Header
        top = QHBoxLayout()
        top.setSpacing(6)
        self.insp_title = QLabel("Dokumen")
        self.insp_title.setObjectName("heading")
        self.insp_title.setWordWrap(True)
        self.insp_status_badge = QLabel("")
        self.insp_status_badge.setObjectName("badgeCobalt")
        self.insp_status_badge.setVisible(False)
        top.addWidget(self.insp_title, 1)
        top.addWidget(self.insp_status_badge)
        lay.addLayout(top)

        self.insp_path_lbl = QLabel("")
        self.insp_path_lbl.setObjectName("muted")
        self.insp_path_lbl.setWordWrap(True)
        lay.addWidget(self.insp_path_lbl)

        # Single Ultra-Clean Action Bar (ONLY 4 controls: Copy File, Buka, Pindah, Lainnya ▾)
        act = QHBoxLayout()
        act.setSpacing(6)
        self.btn_insp_copy = self._fbtn("Copy File", variant="gold", icon="copy", px=10)
        self.btn_insp_copy.setToolTip("Salin file ke clipboard (langsung Ctrl+V ke WhatsApp, Chrome, atau Explorer)")
        self.btn_insp_copy.clicked.connect(lambda: self._copy_file_clipboard())
        self.btn_insp_open = self._fbtn("Buka", variant="primary", icon="open", px=10)
        self.btn_insp_open.setToolTip("Buka dengan aplikasi bawaan Windows")
        self.btn_insp_open.clicked.connect(self._open_selected_external)
        self.btn_insp_annotate = self._fbtn("Anotasi", variant="primary", icon="pen", px=10)
        self.btn_insp_annotate.setToolTip("Coret & anotasi PDF ini langsung di Velvet Notes (sinkron dengan Android)")
        self.btn_insp_annotate.clicked.connect(self._annotate_current_pdf)
        self.btn_insp_annotate.setVisible(False)
        self.btn_insp_move = self._fbtn("Pindah", variant="soft", icon="move", px=10)
        self.btn_insp_move.setToolTip("Pindahkan dokumen ini ke folder lain")
        self.btn_insp_move.clicked.connect(lambda: self._move_selected_files([self._current_item["rel_path"]] if self._current_item else []))
        self.btn_insp_more = self._fbtn("Lainnya ▾", variant="soft", px=10)
        self.btn_insp_more.setToolTip("Pin, Status Belajar, Explorer, AI Ringkas, Quiz, Morgana, Rename & Hapus")
        self.btn_insp_more.clicked.connect(lambda: self._show_item_more_menu(self.btn_insp_more))

        for b in (self.btn_insp_copy, self.btn_insp_open, self.btn_insp_annotate, self.btn_insp_move, self.btn_insp_more):
            act.addWidget(b)
        act.addStretch(1)
        lay.addLayout(act)

        # HUGE Visual PDF / Image / Document Preview Canvas (~85% of right pane!)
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
        self.preview_stack.addWidget(self.insp_text)    # 2: Word / PPT / Excel Text Preview
        lay.addWidget(self.preview_stack, 1)

        # Collapsible 1-Line Bottom Drawer ("Catatan Saya" — collapsed by default unless file has a note!)
        self.margin_drawer = QFrame()
        self.margin_drawer.setObjectName("velvetCard")
        sd_lay = QVBoxLayout(self.margin_drawer)
        sd_lay.setContentsMargins(10, 5, 10, 5)
        sd_lay.setSpacing(5)

        sd_hdr = QHBoxLayout()
        sd_hdr.setSpacing(6)
        self.btn_margin_toggle = QPushButton("▸ Catatan Saya (klik untuk tambah catatan)")
        self.btn_margin_toggle.setObjectName("pillBtn")
        self.btn_margin_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_margin_toggle.setStyleSheet("text-align: left; padding-left: 6px;")
        self.btn_margin_toggle.clicked.connect(self._toggle_margin_drawer)
        self.lbl_margin_state = QLabel("")
        self.lbl_margin_state.setObjectName("muted")
        sd_hdr.addWidget(self.btn_margin_toggle, 1)
        sd_hdr.addWidget(self.lbl_margin_state)
        sd_lay.addLayout(sd_hdr)

        self.insp_margin_note = QPlainTextEdit()
        self.insp_margin_note.setPlaceholderText(
            "Tulis catatan penting, halaman ujian, atau rumus untuk dokumen ini (bisa dicari lewat Ctrl+K / Ctrl+P)..."
        )
        self.insp_margin_note.setFixedHeight(sp(96, self.ui_scale, 72))
        self.insp_margin_note.textChanged.connect(self._on_margin_note_changed)
        self.insp_margin_note.setVisible(False)
        sd_lay.addWidget(self.insp_margin_note)

        self.insp_related_row = QWidget()
        irl = QHBoxLayout(self.insp_related_row)
        irl.setContentsMargins(0, 0, 0, 0)
        irl.setSpacing(5)
        ir_lbl = QLabel("TERKAIT:")
        ir_lbl.setObjectName("sectionLabel")
        irl.addWidget(ir_lbl)
        self._insp_rel_lay = QHBoxLayout()
        self._insp_rel_lay.setSpacing(4)
        irl.addLayout(self._insp_rel_lay, 1)
        self.insp_related_row.setVisible(False)
        sd_lay.addWidget(self.insp_related_row)

        lay.addWidget(self.margin_drawer)
        self.detail_stack.addWidget(page)  # index 2

    def _build_command_hub_page(self) -> None:
        self.command_hub = VelvetCommandHubWidget(ui_scale=self.ui_scale)
        self.command_hub.open_file_requested.connect(lambda rp: self.open_vault_item(rp, reveal_panel=True))
        self.command_hub.copy_file_requested.connect(self._copy_file_clipboard)
        self.command_hub.open_course_requested.connect(self._jump_to_course)
        self.command_hub.quick_jump_requested.connect(self._open_quick_jump)
        self.command_hub.auto_sort_requested.connect(lambda: self._open_auto_sort_dialog())
        self.command_hub.choose_vault_requested.connect(self._choose_vault_folder)
        self.detail_stack.addWidget(self.command_hub)  # index 3

    def _build_drive_browser_page(self) -> None:
        self._prev_detail_index = 3
        self.drive_page = DriveBrowserPage(self.settings, self.data_dir, self.ui_scale)
        self.drive_page.connect_requested.connect(self._open_drive_dialog)
        self.drive_page.settings_requested.connect(self._open_drive_dialog)
        self.drive_page.sync_requested.connect(self._drive_page_sync)
        self.drive_page.open_in_vault_requested.connect(self._drive_page_open_in_vault)
        self.drive_page.open_external_requested.connect(self._drive_page_open_external)
        self.drive_page.status_message.connect(lambda msg, tone: self.notify(msg, tone=tone))
        self.detail_stack.addWidget(self.drive_page)  # index 4

    def _build_velvet_notes_page(self) -> None:
        self.velvet_notes_page = VelvetNotesHubPage(self.settings, self.ui_scale)
        self.velvet_notes_page.vault_mutated.connect(lambda: self._trigger_scan(force=False))
        self.velvet_notes_page.choose_vault_requested.connect(self._choose_vault_folder)
        self.velvet_notes_page.open_pdf_external.connect(self._drive_page_open_external)
        self.velvet_notes_page.status_message.connect(lambda msg, tone: self.notify(msg, tone=tone))
        self.detail_stack.addWidget(self.velvet_notes_page)  # index 5

    def _switch_detail_page(self, idx: int, *, direction: int | None = None) -> None:
        cur = self.detail_stack.currentIndex()
        if cur == idx:
            return
        if direction is None:
            direction = 1 if idx >= cur else -1
        if hasattr(self, "_detail_transition"):
            self._detail_transition.switch_to(idx, direction=direction)
        else:
            self.detail_stack.setCurrentIndex(idx)

    def _on_detail_page_changed(self, idx: int) -> None:
        # Google Drive (4) and Velvet Notes (5) use the full width; restore explorer list elsewhere.
        self.list_panel.setVisible(idx not in (4, 5))

    def _show_drive_browser(self) -> None:
        self._save_active_note()
        self._save_margin_note()
        if hasattr(self, "velvet_notes_page"):
            self.velvet_notes_page.save_if_editing()
        if self.detail_stack.currentIndex() not in (4, 5):
            self._prev_detail_index = self.detail_stack.currentIndex()
        if self._wide_mode:
            self._wide_mode = False
            self.detail_panel.setVisible(True)
            self.btn_wide.set_active(False)
        self._showing_home = False
        self._switch_detail_page(4, direction=1)
        self.drive_page.activate()
        self._refresh_sidebar()

    def _show_velvet_notes(self) -> None:
        self._save_active_note()
        self._save_margin_note()
        if self.detail_stack.currentIndex() not in (4, 5):
            self._prev_detail_index = self.detail_stack.currentIndex()
        if self._wide_mode:
            self._wide_mode = False
            self.detail_panel.setVisible(True)
            self.btn_wide.set_active(False)
        self._showing_home = False
        self._switch_detail_page(5, direction=1)
        self.velvet_notes_page.activate()
        self._refresh_sidebar()

    def _annotate_current_pdf(self) -> None:
        if not self._current_item or self._current_item.get("ext") != ".pdf":
            return
        rel = self._current_item["rel_path"]
        self._show_velvet_notes()
        self.velvet_notes_page.open_pdf_for_annotation(rel)

    def _leave_drive_tab(self) -> None:
        cur = self.detail_stack.currentIndex()
        if cur in (4, 5):
            if cur == 5 and hasattr(self, "velvet_notes_page"):
                self.velvet_notes_page.save_if_editing()
            idx = self._prev_detail_index if self._prev_detail_index not in (4, 5) else 3
            self._switch_detail_page(idx, direction=-1)

    def _drive_page_sync(self) -> None:
        if not self.settings["drive_folder_id"]:
            self._open_drive_dialog()
            return
        self.notify("Sinkronisasi Google Drive dimulai…", tone="velvet", ms=1600)
        self._trigger_bg_drive_sync()

    def _drive_page_open_in_vault(self, rel_path: str) -> None:
        self._leave_drive_tab()
        self._pending_open_rel = rel_path
        self._trigger_scan(force=False)

    def _drive_page_open_external(self, abs_path: str) -> None:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(abs_path))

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
        if hasattr(self, "velvet_notes_page"):
            self.velvet_notes_page.save_if_editing()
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
    # Live UI Scale (75% - 150%) & Compact Pop-up Menus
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
        self.omnibox.setMinimumWidth(sp(190, self.ui_scale, 130))
        self.cmb_sort.setFixedWidth(sp(102, self.ui_scale, 86))
        self.rail.setMinimumWidth(sp(226, self.ui_scale, 194))
        self.list_panel.setMinimumWidth(sp(365, self.ui_scale, 300))
        self.header.set_banner_width(sp(218, self.ui_scale, 182))
        self.note_editor.setFont(velvet_mono_font(13, self.ui_scale))
        self.insp_margin_note.setFixedHeight(sp(96, self.ui_scale, 72))
        self._card_delegate.set_scale(self.ui_scale)
        self.file_list.doItemsLayout()
        for btn in self._fluid_buttons:
            btn.set_scale(self.ui_scale)
        for nav in self._nav_buttons.values():
            nav.set_scale(self.ui_scale)
        if hasattr(self, "_toast"):
            self._toast.set_scale(self.ui_scale)
        self.btn_scale_menu.setText(f"Scale: {pct}% ▾")
        if self._current_item and self.detail_stack.currentIndex() == 1:
            self._render_note_preview()
        if persist:
            self.notify(f"Skala tampilan diubah ke {pct}%", tone="velvet", ms=1500)

    def _show_tools_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Cari Cepat / Quick Jump (Ctrl+P)", self._open_quick_jump)
        menu.addAction("Buat Catatan Baru (Ctrl+N)", self._create_note_prompt)
        menu.addAction("Quick Capture Catatan (Ctrl+Shift+V)", self._open_quick_capture)
        menu.addSeparator()
        menu.addAction("Bersihkan File Duplikat...", self._open_duplicate_finder)
        menu.addAction("Buat Rangkuman Ujian (Cheat-Sheet)...", self._open_cheatsheet_compiler)
        menu.addAction("Tanya AI Compendium...", self._open_ask_vault)
        pos = self.btn_tools.mapToGlobal(self.btn_tools.rect().bottomLeft())
        menu.exec(pos)

    def _show_filter_mode_menu(self) -> None:
        menu = QMenu(self)
        cur = self.settings["file_filter_profile"]
        for prof in FILE_FILTER_PROFILES:
            act = menu.addAction(FILE_FILTER_LABELS.get(prof, prof))
            act.setCheckable(True)
            act.setChecked(prof == cur)
            act.triggered.connect(lambda _=False, p=prof: self._set_filter_profile(p))
        pos = self.btn_filter_mode.mapToGlobal(self.btn_filter_mode.rect().topLeft())
        menu.exec(pos)

    def _set_filter_profile(self, profile: str) -> None:
        if profile not in FILE_FILTER_PROFILES:
            return
        if profile == self.settings["file_filter_profile"]:
            return
        audio_manager.play_sfx("select")
        self.settings.set(file_filter_profile=profile)
        self._refresh_status_strip()
        self._trigger_scan(force=False, announce=True)

    def _show_scale_menu(self) -> None:
        menu = QMenu(self)
        cur = int(round(self.ui_scale * 100))
        for sc in UI_SCALE_PRESETS:
            act = menu.addAction(f"{sc}%")
            act.setCheckable(True)
            act.setChecked(sc == cur)
            act.triggered.connect(lambda _=False, val=sc: self._apply_ui_scale(val, persist=True))
        pos = self.btn_scale_menu.mapToGlobal(self.btn_scale_menu.rect().topLeft())
        menu.exec(pos)

    def _show_item_more_menu(self, anchor: QWidget) -> None:
        if not self._current_item:
            return
        item = self._current_item
        menu = QMenu(self)
        menu.addAction(
            "Lepas Pin dari Dokumen Penting" if item.get("pinned") else "Pin ke Dokumen Penting",
            self._toggle_current_pin,
        )

        st_menu = menu.addMenu("Status Belajar")
        cur_st = item.get("study_status") or "unread"
        for st_key, st_lbl in (
            ("unread", "Belum Dibaca"),
            ("reading", "Sedang Dibaca"),
            ("mastered", "Sudah Paham (Mastered)"),
        ):
            a = st_menu.addAction(st_lbl)
            a.setCheckable(True)
            a.setChecked(cur_st == st_key)
            a.triggered.connect(lambda _=False, s=st_key: self._set_study_status(s))

        menu.addAction("Buka Lokasi di Windows Explorer", self._reveal_selected_explorer)
        menu.addSeparator()
        menu.addAction("AI Ringkas Dokumen -> .md", lambda: self._distill_current("summary"))
        menu.addAction("AI Buat Latihan Soal (Quiz)", lambda: self._distill_current("quiz"))
        menu.addAction("Kirim Tugas Belajar ke Morgana...", lambda: self._open_morgana_dialog(item))
        menu.addSeparator()
        menu.addAction("Ubah Nama File...", lambda: self._rename_file(item))
        menu.addAction("Hapus File...", lambda: self._delete_file(item))
        pos = anchor.mapToGlobal(anchor.rect().bottomLeft())
        menu.exec(pos)

    def _set_margin_drawer_expanded(self, expanded: bool) -> None:
        self._margin_expanded = bool(expanded)
        self.insp_margin_note.setVisible(self._margin_expanded)
        has_note = bool(self.insp_margin_note.toPlainText().strip())
        if self._margin_expanded:
            self.btn_margin_toggle.setText("▾ Catatan Saya (tersimpan otomatis && bisa dicari)")
        elif has_note:
            preview_line = self.insp_margin_note.toPlainText().strip().splitlines()[0][:52]
            self.btn_margin_toggle.setText(f"▸ Catatan Saya: {preview_line.replace('&', '&&')}")
        else:
            self.btn_margin_toggle.setText("▸ Catatan Saya (klik untuk tambah catatan dokumen ini)")

    def _toggle_margin_drawer(self) -> None:
        audio_manager.play_sfx("select")
        self._set_margin_drawer_expanded(not self._margin_expanded)
        if self._margin_expanded:
            self.insp_margin_note.setFocus()

    # ------------------------------------------------------------------
    # Vault Selection, Scanning & Smart Drag-Drop
    # ------------------------------------------------------------------
    def _choose_vault_folder(self) -> None:
        start_dir = self.settings["vault_path"] or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder Kuliah (mis. D:\\Kuliah)", start_dir)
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
        self._showing_home = True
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
        self.lbl_stats.setText("Memindai dokumen kuliah...")
        patterns = list(self.settings["ignore_patterns"])
        profile = str(self.settings["file_filter_profile"])
        inbox_folder = str(self.settings["notes_inbox_folder"] or "Velvet Notes")

        def _job() -> None:
            rep = scan_vault(
                Path(vault),
                self.db,
                patterns,
                file_filter_profile=profile,
                notes_inbox_folder=inbox_folder,
                force_reindex=force,
                progress_cb=lambda n, rp: self._signals.scan_progress.emit(n, rp),
            )
            self._signals.scan_done.emit(rep)

        threading.Thread(target=_job, daemon=True, name="velvet-scan").start()

    def _on_scan_progress(self, count: int, rel_path: str) -> None:
        self.lbl_stats.setText(f"Memindai ({count})... {rel_path}")

    def _on_scan_done(self, rep: ScanReport) -> None:
        self._scan_busy = False
        self.btn_scan.setEnabled(True)
        self._last_skipped_code = int(rep.skipped_code_or_filtered)
        self._refresh_all_views()
        if self._pending_open_rel:
            target = self._pending_open_rel
            self._pending_open_rel = ""
            self.open_vault_item(target)
        if rep.error:
            self.lbl_stats.setText(f"Gagal scan: {rep.error}")
            self.notify(f"Scan error: {rep.error}", tone="err")
        elif getattr(self, "_announce_scan", False):
            skip_msg = (
                f" · {rep.skipped_code_or_filtered} file coding diabaikan"
                if rep.skipped_code_or_filtered
                else ""
            )
            self.notify(
                f"Scan selesai: {rep.total_seen} dokumen kuliah{skip_msg}",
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
            verb = "Diarahkan otomatis" if auto_route else "Diimpor"
            self.notify(f"{verb}: {imported} dokumen -> {dest_preview}", tone="ok")
            self.celebrate(self.file_list, tone="velvet")
            self._trigger_scan(force=False)

    def dropEvent(self, event) -> None:  # noqa: N802
        local_files = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.toLocalFile()]
        if local_files:
            self._import_files_with_routing(local_files)

    # ------------------------------------------------------------------
    # Refreshing Sidebar, Clean Explorer List, Guided Hub & Status Strip
    # ------------------------------------------------------------------
    def _refresh_all_views(self) -> None:
        vault = self.settings["vault_path"]
        if vault and Path(vault).is_dir():
            vp = Path(vault)
            short_lbl = f"FOLDER // {vp.name.upper()}" if vp.name else vault
            self.lbl_vault_sub.setText(short_lbl)
            self.lbl_vault_sub.setToolTip(vault)
            if self._current_item is None and self.detail_stack.currentIndex() == 0:
                self._showing_home = True
                self.detail_stack.setCurrentIndex(3)
        else:
            self.lbl_vault_sub.setText("ORGANIZER KULIAH")
            self.lbl_vault_sub.setToolTip("Belum ada folder kuliah — klik ikon Folder")
            self.detail_stack.setCurrentIndex(0)

        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_status_strip()
        self._refresh_command_hub()
        if (
            hasattr(self, "velvet_notes_page")
            and self.detail_stack.currentIndex() == 5
            and not self.velvet_notes_page.is_editing()
        ):
            self.velvet_notes_page.refresh_library()

    def _refresh_command_hub(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        prof = str(self.settings["file_filter_profile"])
        self.command_hub.refresh(
            stats=self.db.stats_summary(),
            essentials=self.db.get_quick_essentials(limit=5),
            recent=self.db.get_recently_opened(limit=4),
            readiness=self.db.get_course_readiness(),
            vault_name=Path(vault).name or vault,
            filter_label=FILE_FILTER_SHORT_LABELS.get(prof, "Dokumen Kuliah"),
            skipped_code_count=self._last_skipped_code,
        )

    def _show_command_hub(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        self._save_active_note()
        self._save_margin_note()
        if hasattr(self, "velvet_notes_page"):
            self.velvet_notes_page.save_if_editing()
        if self._wide_mode:
            self._wide_mode = False
            self.detail_panel.setVisible(True)
            self.btn_wide.set_active(False)
        self._showing_home = True
        self._refresh_command_hub()
        self._switch_detail_page(3, direction=-1)
        self._refresh_sidebar()

    def _jump_to_course(self, semester: str, course: str) -> None:
        self._leave_drive_tab()
        self._push_nav_history()
        self._showing_home = False
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = semester
        self._active_course = course
        self._refresh_sidebar()
        self._refresh_file_list()

    def _refresh_sidebar(self) -> None:
        stats = self.db.stats_summary()
        counts = {
            "home": None,
            "all": stats["total_files"],
            "loose": stats["loose"],
            "important": stats["important"],
        }
        no_subfilter = not self._active_folder and not self._active_semester and not self._active_course
        on_drive = hasattr(self, "drive_page") and self.detail_stack.currentIndex() == 4
        on_notes = hasattr(self, "velvet_notes_page") and self.detail_stack.currentIndex() == 5
        for key, btn in self._nav_buttons.items():
            btn.set_count(counts.get(key))
            if key == "drive":
                is_act = on_drive
            elif key == "notes":
                is_act = on_notes
            elif on_drive or on_notes:
                is_act = False
            elif key == "home":
                is_act = self._showing_home and no_subfilter and self._active_view == "all"
            else:
                is_act = (not self._showing_home) and self._active_view == key and no_subfilter
            btn.set_active(is_act)

        # Highlight Rapikan button when loose documents exist
        if stats["loose"] > 0:
            self.btn_autosort.setText(f"Rapikan ({stats['loose']})")
            self.btn_autosort.set_variant("gold")
            self.btn_autosort.setToolTip(
                f"{stats['loose']} dokumen lepas terdeteksi — preview & rapikan otomatis dengan Undo (Ctrl+Shift+S)"
            )
        else:
            self.btn_autosort.setText("Rapikan")
            self.btn_autosort.set_variant("soft")
            self.btn_autosort.setToolTip("Semua dokumen rapi! Klik untuk cek opsi Auto-Sort (Ctrl+Shift+S)")

        # Contextual 1-line Tidy Banner
        vault_path_str = self.settings["vault_path"]
        vault_ready = bool(vault_path_str and Path(vault_path_str).is_dir())
        undo_cnt, _undo_ts = auto_organizer.undo_stack_info(
            self.data_dir / "sort_history.json",
            Path(vault_path_str) if vault_ready else None,
        )
        if vault_ready and stats["loose"] > 0:
            self.lbl_tidy_msg.setText(
                f"{stats['loose']} dokumen lepas — rapikan otomatis?"
            )
            self.btn_tidy_go.setVisible(True)
            self.btn_tidy_undo.setVisible(undo_cnt > 0)
            self.btn_tidy_undo.setText(f"Undo ({undo_cnt})" if undo_cnt else "Undo")
            self.tidy_banner.setVisible(True)
        elif vault_ready and undo_cnt > 0:
            self.lbl_tidy_msg.setText(
                f"Rapi! {undo_cnt} dokumen dipindah — bisa Undo."
            )
            self.btn_tidy_go.setVisible(False)
            self.btn_tidy_undo.setVisible(True)
            self.btn_tidy_undo.setText(f"Undo ({undo_cnt})")
            self.tidy_banner.setVisible(True)
        else:
            self.tidy_banner.setVisible(False)

        # Sync 4 Document Filter Chips
        for k_key, kb in self._kind_buttons.items():
            kb.setProperty("active", "true" if self._active_kind == k_key else "false")
            kb.style().unpolish(kb)
            kb.style().polish(kb)

        # Tab 1: Mata Kuliah (Semester -> Course, cleanly excluding messy dump folders like `malas mode`!)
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

        # Tab 2: Disk Folders Tree (skips internal OpenGL/Python code subtrees in doc modes!)
        self.folder_tree.clear()
        vault = self.settings["vault_path"]
        skip_code = self.settings["file_filter_profile"] != "all_files"
        if vault and Path(vault).is_dir():
            folders = list_vault_folders(
                Path(vault),
                self.settings["ignore_patterns"],
                skip_code_subtrees=skip_code,
            )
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

    def _direct_subfolders_merged(self, parent_folder: str) -> list[tuple[str, str, int]]:
        """Merge indexed subfolder counts with clean disk subfolders."""
        by_rel: dict[str, tuple[str, int]] = {
            rel: (name, cnt) for rel, name, cnt in self.db.get_direct_subfolders(parent_folder)
        }
        vault = self.settings["vault_path"]
        skip_code = self.settings["file_filter_profile"] != "all_files"
        if vault and Path(vault).is_dir():
            prefix = parent_folder.strip("/")
            for rel_f in list_vault_folders(
                Path(vault),
                self.settings["ignore_patterns"],
                skip_code_subtrees=skip_code,
            ):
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

    def _group_items_for_display(self, items: list[dict]) -> list[tuple[str, list[dict], bool]]:
        """Organize documents into clean, automatic scannable sections."""
        if not items:
            return []
        if self._active_view == "loose":
            buckets: dict[str, list[dict]] = {}
            for it in items:
                cat = it.get("smart_category") or "Dokumen Lainnya"
                buckets.setdefault(cat, []).append(it)
            ordered = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            return [(f"Perlu Dirapikan · {cat}", lst, True) for cat, lst in ordered]

        if self._active_view == "important":
            pinned_list = [it for it in items if it.get("pinned")]
            admin_list = [it for it in items if not it.get("pinned")]
            out: list[tuple[str, list[dict], bool]] = []
            if pinned_list:
                out.append(("★ Dipin", pinned_list, False))
            if admin_list:
                out.append(("Administrasi & Penting (KTP / CV / KRS / Jadwal)", admin_list, False))
            return out

        pinned_list: list[dict] = []
        loose_list: list[dict] = []
        by_cat: dict[str, list[dict]] = {}
        for it in items:
            if it.get("pinned"):
                pinned_list.append(it)
            elif it.get("is_messy") and self._active_view == "all" and not self._active_course:
                loose_list.append(it)
            else:
                cat = it.get("smart_category") or "Dokumen Lainnya"
                by_cat.setdefault(cat, []).append(it)

        out = []
        if pinned_list:
            out.append(("★ Dipin", pinned_list, False))
        if loose_list:
            out.append(("Perlu Dirapikan · Dokumen Lepas", loose_list, True))
        cat_order = (
            "Admin & Essentials",
            "Academic & Courses",
            "Slides & PDFs",
            "Spreadsheets & Docs",
            "Notes & Study",
            "Media & Assets",
            "Code & Projects",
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

    def _refresh_file_list(self) -> None:
        query = self.omnibox.text().strip()
        sort_by = str(self.cmb_sort.currentData() or "newest")

        # Show clickable subfolder tiles when browsing inside a specific disk folder
        show_subfolders = bool(self._active_folder) and not query and not self._active_kind

        items = self.db.query_files(
            search=query,
            view=self._active_view,
            folder_prefix=self._active_folder,
            folder_exact=show_subfolders,
            semester=self._active_semester,
            course=self._active_course,
            doc_kind=self._active_kind,
            sort_by=sort_by,
            limit=500,
        )

        # Update interactive Breadcrumb bar
        vault = self.settings["vault_path"]
        root_lbl = Path(vault).name.upper() if (vault and Path(vault).name) else "KULIAH"
        view_names = {
            "loose": "Perlu Dirapikan",
            "important": "Dokumen Penting",
        }
        kind_names = {
            "pdf": "PDF",
            "office": "Word & PPT",
            "image": "Gambar",
        }
        ctx_parts: list[str] = []
        if query:
            ctx_parts.append(f"CARI: {query}")
        elif self._active_course:
            ctx_parts.append(f"{self._active_semester} · {self._active_course}")
        elif self._active_semester:
            ctx_parts.append(self._active_semester)
        elif self._active_view in view_names:
            ctx_parts.append(view_names[self._active_view])
        if self._active_kind:
            ctx_parts.append(kind_names.get(self._active_kind, self._active_kind.upper()))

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
            self.lbl_list_count.setText(f"{len(subfolders)} folder · {len(items)} dok")
        else:
            self.lbl_list_count.setText(f"{len(items)} dok")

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
            _add_group_row("Folder", len(subfolders), warn=False)
            for child_rel, child_name, cnt in subfolders:
                fi = QListWidgetItem(child_name)
                fi.setData(ROLE_ROW_KIND, "folder")
                fi.setData(ROLE_REL_PATH, child_rel)
                fi.setData(ROLE_ITEM_DICT, {"name": child_name, "rel_folder": child_rel, "count": cnt})
                self.file_list.addItem(fi)

        use_flat = bool(query) or bool(self._active_course) or (show_subfolders and len(items) <= 6)
        if use_flat:
            if subfolders and items:
                _add_group_row("Dokumen di Folder Ini", len(items), warn=any(i.get("is_messy") for i in items))
            for it in items:
                _add_file_row(it)
        else:
            groups = self._group_items_for_display(items)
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
        self.notify("Efek suara P3R AKTIF" if new_state else "Efek suara P3R NONAKTIF", tone="velvet", ms=1400)

    def _refresh_status_strip(self) -> None:
        stats = self.db.stats_summary()
        vault_hint = f"  ·  {self.settings['vault_path']}" if self.settings["vault_path"] else ""
        if self._last_skipped_code > 0:
            self.lbl_stats.setText(
                f"{stats['total_files']} dokumen  ·  {self._last_skipped_code} file coding diabaikan{vault_hint}"
            )
        else:
            self.lbl_stats.setText(
                f"{stats['total_files']} dokumen  ·  {stats['courses']} matkul{vault_hint}"
            )

        prof = str(self.settings["file_filter_profile"])
        self.btn_filter_mode.setText(f"Mode: {FILE_FILTER_SHORT_LABELS.get(prof, 'Dokumen Kuliah')} ▾")
        self.btn_filter_mode.setProperty("active", "true" if prof != "all_files" else "false")
        self.btn_filter_mode.style().unpolish(self.btn_filter_mode)
        self.btn_filter_mode.style().polish(self.btn_filter_mode)

        sfx_on = bool(self.settings["sound_enabled"])
        self.btn_status_sfx.setText(f"SFX: {self.settings['sfx_volume']}%" if sfx_on else "SFX: MUTE")
        self.btn_status_sfx.setProperty("active", "true" if sfx_on else "false")
        self.btn_status_sfx.style().unpolish(self.btn_status_sfx)
        self.btn_status_sfx.style().polish(self.btn_status_sfx)

        # Keep header Drive & Morgana buttons visually informative via variant + tooltip
        email = self.settings["drive_account_email"]
        fid = self.settings["drive_folder_id"]
        auto_on = bool(self.settings["drive_sync_enabled"])
        if email and fid:
            folder_tail = self.settings["drive_folder_name"].split("/")[-1].strip()
            self.btn_drive.set_variant("mint" if auto_on else "soft")
            self.btn_drive.setToolTip(
                f"Google Drive: {'Auto-Sync AKTIF' if auto_on else 'Siap'} ({folder_tail} · {email})"
            )
        elif email:
            self.btn_drive.set_variant("gold")
            self.btn_drive.setToolTip(f"Google Drive: {email} — klik untuk pilih folder target")
        else:
            self.btn_drive.set_variant("soft")
            self.btn_drive.setToolTip("Google Drive Auto-Sync (belum terhubung)")

        m_ok = morgana_bridge.is_valid_morgana_dir(self.settings["morgana_data_dir"])
        b_on = bool(self.bridge_server and self.bridge_server.running)
        if m_ok and b_on:
            self.btn_morgana.setToolTip(f"Morgana Companion Terhubung · API :{self.bridge_server.port}")
        elif m_ok:
            self.btn_morgana.setToolTip("Morgana Companion Terhubung")
        elif b_on:
            self.btn_morgana.setToolTip(f"Morgana API aktif di port {self.bridge_server.port} — klik untuk tautkan folder")
        else:
            self.btn_morgana.setToolTip("Hubungkan dengan Morgana Companion")

    # ------------------------------------------------------------------
    # Sidebar, Breadcrumb, Filter & Explorer Controls
    # ------------------------------------------------------------------
    def _snapshot_nav_state(self) -> dict:
        return {
            "view": self._active_view,
            "home": self._showing_home,
            "folder": self._active_folder,
            "semester": self._active_semester,
            "course": self._active_course,
            "kind": self._active_kind,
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
        self._showing_home = bool(prev.get("home", False))
        self._active_folder = prev["folder"]
        self._active_semester = prev["semester"]
        self._active_course = prev["course"]
        self._active_kind = prev["kind"]
        self._refresh_sidebar()
        self._refresh_file_list()

    def _navigate_up(self) -> None:
        if not self._active_folder:
            return
        parent = self._active_folder.rsplit("/", 1)[0] if "/" in self._active_folder else ""
        self._navigate_to_folder(parent)

    def _navigate_to_folder(self, rel_folder: str) -> None:
        self._leave_drive_tab()
        clean = (rel_folder or "").strip("/")
        if clean == self._active_folder and self._active_view == "all" and not self._active_semester and not self._active_course:
            return
        self._push_nav_history()
        self._showing_home = False
        self._active_view = "all"
        self._active_semester = ""
        self._active_course = ""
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
        self._leave_drive_tab()
        self.omnibox.setFocus()
        self.omnibox.selectAll()

    def _select_view(self, view: str) -> None:
        self._leave_drive_tab()
        self._push_nav_history()
        self._showing_home = False
        self._active_view = view
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._refresh_sidebar()
        self._refresh_file_list()

    def _select_kind_filter(self, kind: str) -> None:
        audio_manager.play_sfx("select")
        self._active_kind = "" if (kind and self._active_kind == kind) else kind
        self._refresh_sidebar()
        self._refresh_file_list()

    def _on_academic_clicked(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        audio_manager.play_sfx("select")
        self._leave_drive_tab()
        self._push_nav_history()
        kind, sem, course = data
        self._showing_home = False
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
        audio_manager.play_sfx("select")
        self._navigate_to_folder(str(rel_f))

    def _on_sort_changed(self) -> None:
        val = str(self.cmb_sort.currentData() or "newest")
        self.settings.set(explorer_sort_by=val)
        self._refresh_file_list()

    def _toggle_wide_explorer(self) -> None:
        self._wide_mode = not self._wide_mode
        self.detail_panel.setVisible(not self._wide_mode)
        self.btn_wide.set_active(self._wide_mode, active_variant="gold")
        if self._wide_mode:
            self.notify("Mode Daftar Lebar AKTIF", tone="velvet", ms=1400)
        else:
            self.splitter.setSizes([236, 444, 620])

    def _clear_filters(self) -> None:
        self._active_view = "all"
        self._active_folder = ""
        self._active_semester = ""
        self._active_course = ""
        self._active_kind = ""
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
            self.lbl_bulk_cnt.setText(f"{len(paths)} dokumen dipilih")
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
        if hasattr(self, "velvet_notes_page"):
            self.velvet_notes_page.save_if_editing()
        item = self.db.get_file(rel_path)
        if not item:
            return
        self._current_item = item
        self._showing_home = False
        self.db.touch_opened(rel_path)
        self.settings.set(save=False, last_selected_rel_path=rel_path)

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
            self._switch_detail_page(1)
        else:
            self._load_inspector(item, abs_path)
            self._switch_detail_page(2)
        self._refresh_sidebar()

    def _sync_inspector_badge(self, item: dict) -> None:
        st = (item.get("study_status") or "unread").lower()
        sync_st = (item.get("sync_status") or "unsynced").upper()
        if st == "mastered":
            self.insp_status_badge.setText("PAHAM")
            self.insp_status_badge.setObjectName("badgeMint")
            self.insp_status_badge.setVisible(True)
        elif st == "reading":
            self.insp_status_badge.setText("DIBACA")
            self.insp_status_badge.setObjectName("badgeGold")
            self.insp_status_badge.setVisible(True)
        elif item.get("pinned"):
            self.insp_status_badge.setText("★ PIN")
            self.insp_status_badge.setObjectName("badgeGold")
            self.insp_status_badge.setVisible(True)
        elif sync_st == "SYNCED":
            self.insp_status_badge.setText("SYNCED")
            self.insp_status_badge.setObjectName("badgeMint")
            self.insp_status_badge.setVisible(True)
        else:
            self.insp_status_badge.setVisible(False)
        self.insp_status_badge.style().unpolish(self.insp_status_badge)
        self.insp_status_badge.style().polish(self.insp_status_badge)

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
            b.setToolTip(f"Buka dokumen terkait: {rit['rel_path']}")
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
            else (item["folder_rel"] or "Folder Utama")
        )
        self.note_course_badge.setText(badge_txt)

        try:
            text = abs_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = f"(Gagal membaca file: {exc})"
        self.note_editor.setPlainText(text)
        self._render_note_preview()
        self.note_save_lbl.setText(f"Tersimpan · {len(text.split())} kata")
        self._populate_related_chips(self.note_related_bar, self._note_rel_lay, item["rel_path"])
        self._loading_editor = False

    def _on_note_text_changed(self) -> None:
        if self._loading_editor:
            return
        self._note_dirty = True
        words = len(self.note_editor.toPlainText().split())
        self.note_save_lbl.setText(f"Menyimpan... · {words} kata")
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
            self.note_save_lbl.setText(f"Tersimpan · {len(text.split())} kata")
        except OSError as exc:
            self.note_save_lbl.setText(f"Gagal simpan: {exc}")

    def _load_inspector(self, item: dict, abs_path: Path | None) -> None:
        self._loading_editor = True
        self._margin_dirty = False
        self.insp_title.setText(item["name"])
        self._sync_inspector_badge(item)

        meta_parts = [item["rel_path"], _fmt_size(item["size"]), _fmt_mtime(item["mtime"])]
        if item["semester"]:
            meta_parts.append(item["semester"])
        if item["course"]:
            meta_parts.append(item["course"])
        if item["is_admin"]:
            meta_parts.append("Dokumen Penting")
        self.insp_path_lbl.setText("  ·  ".join(p for p in meta_parts if p))

        # Choose the right interactive previewer!
        self.btn_insp_annotate.setVisible(item["ext"] == ".pdf")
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
                sections.append(f"## Ringkasan AI\n\n{item['summary']}\n\n---")
            extracted = (item.get("extracted_text") or "").strip()
            if extracted:
                sections.append(f"## Isi Dokumen Terindeks\n\n{extracted[:12000]}")
            elif item["size"] == 0:
                sections.append("*File ini berukuran 0 byte (kosong).*")
            else:
                sections.append("*Tidak ada teks yang diekstrak dari file ini. Klik **Buka** untuk membukanya di Windows.*")
            doc = QTextDocument()
            doc.setMarkdown("\n\n".join(sections))
            self.insp_text.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))

        # Collapsible Margin Study Notes: auto-open ONLY if this document already has a saved note!
        note_txt = (item.get("custom_note") or "").strip()
        self.insp_margin_note.setPlainText(note_txt)
        self.lbl_margin_state.setText("Tersimpan" if note_txt else "")
        self._set_margin_drawer_expanded(bool(note_txt))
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
        self.lbl_margin_state.setText("Menyimpan...")
        self._margin_timer.start()

    def _save_margin_note(self) -> None:
        if not self._margin_dirty or not self._current_item:
            return
        rel = self._current_item["rel_path"]
        txt = self.insp_margin_note.toPlainText().strip()
        self.db.set_overlay(rel, custom_note=txt)
        self._current_item["custom_note"] = txt
        self._margin_dirty = False
        self.lbl_margin_state.setText("Tersimpan" if txt else "")
        self._refresh_file_list()

    def _set_study_status(self, new_status: str) -> None:
        if not self._current_item or new_status not in STUDY_STATUSES:
            return
        rel = self._current_item["rel_path"]
        self.db.set_overlay(rel, study_status=new_status)
        self._current_item["study_status"] = new_status
        self._sync_inspector_badge(self._current_item)
        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_command_hub()
        labels = {"unread": "Belum Dibaca", "reading": "Sedang Dibaca", "mastered": "Sudah Paham"}
        if new_status == "mastered":
            audio_manager.play_sfx("pin")
            anchor = self.btn_note_more if self.detail_stack.currentIndex() == 1 else self.btn_insp_more
            self.celebrate(anchor, tone="velvet")
            self.notify(f"'{self._current_item['name']}' ditandai SUDAH PAHAM!", tone="ok", quiet=True)
        else:
            self.notify(f"Status belajar -> {labels.get(new_status, new_status)}", tone="velvet", ms=1400)

    def _cycle_study_status(self) -> None:
        if not self._current_item:
            return
        cur = self._current_item.get("study_status") or "unread"
        idx = STUDY_STATUSES.index(cur) if cur in STUDY_STATUSES else 0
        nxt = STUDY_STATUSES[(idx + 1) % len(STUDY_STATUSES)]
        self._set_study_status(nxt)

    def _copy_file_clipboard(self, explicit_rel: str = "") -> None:
        rel = explicit_rel or (self._current_item["rel_path"] if self._current_item else "")
        vault = self.settings["vault_path"]
        if not rel or not vault:
            return
        abs_p = resolve_safe_vault_path(Path(vault), rel)
        if abs_p and copy_file_to_clipboard(abs_p):
            audio_manager.play_sfx("sync_done")
            self.notify(f"'{abs_p.name}' disalin — tekan Ctrl+V di WhatsApp, Chrome, atau Explorer!", tone="ok", quiet=True)
        else:
            self.notify("Gagal menyalin file ke clipboard.", tone="err")

    def _toggle_current_pin(self) -> None:
        if not self._current_item:
            return
        rel = self._current_item["rel_path"]
        new_pin = not bool(self._current_item["pinned"])
        self.db.set_overlay(rel, pinned=new_pin)
        self._current_item = self.db.get_file(rel)
        if self._current_item:
            self._sync_inspector_badge(self._current_item)
        self._refresh_sidebar()
        self._refresh_file_list()
        self._refresh_command_hub()
        if new_pin and self._current_item:
            audio_manager.play_sfx("pin")
            anchor = self.btn_note_more if self.detail_stack.currentIndex() == 1 else self.btn_insp_more
            self.celebrate(anchor, tone="velvet")
            self.notify(f"'{self._current_item['name']}' ditambahkan ke Dokumen Penting", tone="gold", quiet=True)
        else:
            audio_manager.play_sfx("cancel")
            self.notify("Pin dilepas", tone="velvet", ms=1500, quiet=True)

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
            self.celebrate(self.btn_tools, tone="velvet")
            self.notify("Rangkuman Ujian (Cheat-Sheet) berhasil dibuat!", tone="ok", quiet=True)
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
                self._showing_home = True
                self.detail_stack.setCurrentIndex(3)
        self.celebrate(self.btn_autosort, tone="velvet")
        self.header.pulse_shimmer()
        self.notify(rep.message or f"Berhasil merapikan {rep.moved} dokumen!", tone="ok", quiet=True)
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
            self.notify(rep.message or "Tidak ada riwayat Rapikan untuk di-Undo.", tone="warn")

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
            self.notify(rep.message or "Tidak ada file yang dipindahkan.", tone="warn")

    def _target_folder_for_creation(self, *, for_note: bool = False) -> str:
        inbox = self.settings["notes_inbox_folder"] or "Velvet Notes"
        if for_note and self.settings["file_filter_profile"] != "all_files":
            return inbox
        if self._active_folder:
            return self._active_folder
        if self._active_semester and self._active_course:
            vault = self.settings["vault_path"]
            if vault:
                for f in list_vault_folders(Path(vault), self.settings["ignore_patterns"], skip_code_subtrees=True):
                    if f.lower().endswith(f"/{self._active_course.lower()}"):
                        return f
        return inbox

    def _create_note_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        target_dir = self._target_folder_for_creation(for_note=True)
        title, ok = QInputDialog.getText(
            self, "Buat Catatan Baru", f"Judul catatan (disimpan di '{target_dir}'):"
        )
        if not ok or not title.strip():
            return
        created, err = create_markdown_note(Path(vault), target_dir, title.strip())
        if err or created is None:
            self.notify(err or "Gagal membuat catatan.", tone="err")
            return
        rel = created.relative_to(Path(vault).resolve()).as_posix()
        self._pending_open_rel = rel
        self.notify(f"Catatan '{created.name}' dibuat", tone="ok")
        self.celebrate(self.btn_tools, tone="velvet")
        self._trigger_scan(force=False)

    def _create_subfolder_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            return
        parent_rel = self._active_folder
        name, ok = QInputDialog.getText(
            self, "Buat Folder Baru",
            f"Nama subfolder di dalam '{parent_rel or '(Folder Utama)'}':",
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
            self.notify(f"Folder '{clean}' dibuat", tone="velvet")
        except OSError as exc:
            self.notify(f"Gagal membuat folder: {exc}", tone="err")

    def _import_files_prompt(self) -> None:
        vault = self.settings["vault_path"]
        if not vault or not Path(vault).is_dir():
            self._choose_vault_folder()
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Import Dokumen ke Folder Kuliah")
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
            menu.addAction("Buka Folder", lambda: self._navigate_to_folder(rel_f))
            menu.addAction("Rapikan Folder Ini...", lambda: self._open_auto_sort_dialog(scope_folder=rel_f))
            menu.addAction(
                "Buka di Windows Explorer",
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
            menu.addAction(f"Rapikan {len(selected_paths)} Dokumen Terpilih...", lambda: self._open_auto_sort_dialog(only_rel_paths=selected_paths))
            menu.addAction(f"Pindahkan {len(selected_paths)} Dokumen Terpilih...", lambda: self._move_selected_files(selected_paths))
            menu.addSeparator()
        else:
            menu.addAction("Copy File (Siap Ctrl+V)", lambda: self._copy_file_clipboard(rel))
            menu.addAction("Buka di Aplikasi Windows", self._open_selected_external)
            menu.addAction("Buka Lokasi di Windows Explorer", self._reveal_selected_explorer)
            menu.addSeparator()
            menu.addAction(f"Ganti Status Belajar ({(item.get('study_status') or 'unread').title()})", self._cycle_study_status)
            menu.addAction("Lepas Pin" if item["pinned"] else "Pin ke Dokumen Penting", self._toggle_current_pin)
            menu.addSeparator()
            menu.addAction("Rapikan Dokumen Ini...", lambda: self._open_auto_sort_dialog(only_rel_paths=[rel]))
            menu.addAction("Pindah ke Folder...", lambda: self._move_selected_files([rel]))
            menu.addSeparator()
            menu.addAction("AI Ringkas -> .md", lambda: self._distill_current("summary"))
            menu.addAction("Kirim Tugas Belajar ke Morgana...", lambda: self._open_morgana_dialog(item))
            menu.addSeparator()
            menu.addAction("Ubah Nama File...", lambda: self._rename_file(item))
            menu.addAction("Hapus File...", lambda: self._delete_file(item))
        menu.exec(self.file_list.mapToGlobal(pos))

    def _folder_context_menu(self, pos) -> None:
        node = self.folder_tree.itemAt(pos)
        if not node or not self.settings["vault_path"]:
            return
        rel_f = str(node.data(0, Qt.ItemDataRole.UserRole) or "")
        menu = QMenu(self)
        menu.addAction("Rapikan Folder Ini...", lambda: self._open_auto_sort_dialog(scope_folder=rel_f))
        menu.addSeparator()
        menu.addAction("Buat Subfolder Baru...", lambda: (setattr(self, "_active_folder", rel_f), self._create_subfolder_prompt()))
        menu.addAction("Buka di Windows Explorer", lambda: app_paths.reveal_in_explorer(Path(self.settings["vault_path"]) / rel_f))
        menu.exec(self.folder_tree.mapToGlobal(pos))

    def _rename_file(self, item: dict) -> None:
        vault = Path(self.settings["vault_path"])
        old_abs = resolve_safe_vault_path(vault, item["rel_path"])
        if not old_abs or not old_abs.is_file():
            return
        new_name, ok = QInputDialog.getText(self, "Ubah Nama File", "Nama file baru:", text=old_abs.name)
        if not ok or not new_name.strip() or new_name.strip() == old_abs.name:
            return
        new_abs = old_abs.with_name(safe_filename(Path(new_name).stem) + (Path(new_name).suffix or old_abs.suffix))
        if new_abs.exists():
            self.notify("File dengan nama itu sudah ada.", tone="warn")
            return
        self.pdf_preview.clear()
        try:
            old_abs.rename(new_abs)
            new_rel = new_abs.relative_to(vault.resolve()).as_posix()
            self.db.rename_rel_path(item["rel_path"], new_rel)
            self._pending_open_rel = new_rel
            self.notify(f"Nama diubah menjadi '{new_abs.name}'", tone="ok")
            self._trigger_scan(force=False)
        except OSError as exc:
            self.notify(f"Gagal mengubah nama: {exc}", tone="err")

    def _delete_file(self, item: dict) -> None:
        vault = Path(self.settings["vault_path"])
        abs_p = resolve_safe_vault_path(vault, item["rel_path"])
        if not abs_p or not abs_p.is_file():
            return
        ans = QMessageBox.question(
            self, "Hapus File",
            f"Hapus permanen '{item['name']}' dari folder lokalmu?\n({abs_p})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.pdf_preview.clear()
        try:
            abs_p.unlink()
            self._current_item = None
            self._showing_home = True
            self.detail_stack.setCurrentIndex(3)
            self.notify(f"Menghapus '{item['name']}'", tone="warn")
            self._trigger_scan(force=False)
        except OSError as exc:
            self.notify(f"Gagal menghapus: {exc}", tone="err")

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
            self.notify("Aktifkan AI Compendium & masukkan API key di Pengaturan dulu.", tone="warn")
            return
        rel = self._current_item["rel_path"]
        name = self._current_item["name"]
        text = self._current_item.get("extracted_text") or ""
        if self.detail_stack.currentIndex() == 1:
            text = self.note_editor.toPlainText()
        if not text.strip():
            self.notify("Tidak ada teks yang bisa diekstrak dari dokumen ini.", tone="warn")
            return
        self.lbl_stats.setText(f"AI sedang membuat {mode} untuk {name}...")
        self.notify(f"Memproses '{name}' dengan Velvet AI...", tone="velvet")

        def _job() -> None:
            res = ai_service.distill_document(name, text, cfg, mode=mode)
            self._signals.ai_done.emit(rel, mode, res, name)

        threading.Thread(target=_job, daemon=True, name="velvet-ai-distill").start()

    def _on_ai_distill_done(self, rel: str, mode: str, res: ai_service.AIResponse, name: str) -> None:
        self._refresh_status_strip()
        if not res.ok:
            self.notify(f"AI gagal: {res.error}", tone="err")
            return
        if mode == "summary":
            self.db.save_summary(rel, res.text)
            vault = self.settings["vault_path"]
            if self.settings["file_filter_profile"] != "all_files":
                folder = self.settings["notes_inbox_folder"] or "Velvet Notes"
            else:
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
            self.notify(f"Ringkasan AI tersimpan untuk '{name}' (+Knowledge)!", tone="gold", quiet=True)
        else:
            dlg = VelvetFluidDialog(f"LATIHAN SOAL — {name[:26]}", QSize(620, 500), self.ui_scale, self, accent_badge="QUIZ")
            tb = QTextBrowser()
            doc = QTextDocument()
            doc.setMarkdown(res.text)
            tb.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))
            dlg.body.addWidget(tb, 1)
            btn = VelvetFluidButton("Tutup", variant="gold", scale=self.ui_scale)
            btn.clicked.connect(dlg.accept)
            dlg.body.addWidget(btn)
            dlg.exec()

    # ------------------------------------------------------------------
    # Dialog Launchers & Background Auto-Sync / Bridge
    # ------------------------------------------------------------------
    def _open_quick_capture(self) -> None:
        dlg = QuickCaptureDialog(
            self.settings, self.db, self._target_folder_for_creation(for_note=True), self.ui_scale, self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_rel_path:
            self._pending_open_rel = dlg.created_rel_path
            audio_manager.play_sfx("sync_done")
            self.celebrate(self.btn_tools, tone="velvet")
            self.notify("Catatan tersimpan di Velvet Storage!", tone="ok", quiet=True)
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
        self.drive_page.activate()
        if self.detail_stack.currentIndex() == 4 and self.drive_page.is_connected():
            self.drive_page.reload()

    def _on_manual_drive_done(self, res) -> None:
        if res and res.ok:
            self.celebrate(self.btn_drive, tone="velvet")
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
        prev_profile = self.settings["file_filter_profile"]
        prev_ignore = list(self.settings["ignore_patterns"])
        dlg = SettingsDialog(self.settings, self.ui_scale, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_ui_scale(int(self.settings["ui_scale"]), persist=False)
            self._configure_timers()
            if self.settings["vault_path"] != prev_vault:
                self.db.clear_files()
                self._trigger_scan(force=False, announce=True)
            elif (
                self.settings["file_filter_profile"] != prev_profile
                or list(self.settings["ignore_patterns"]) != prev_ignore
            ):
                self._trigger_scan(force=False, announce=True)
            self._refresh_all_views()
            self.notify("Pengaturan tersimpan.", tone="ok")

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
        self.btn_drive.setToolTip("Google Drive: sedang menyinkronkan...")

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
                    selected_folders=list(self.settings["drive_sync_folders"]),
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
            self.celebrate(self.btn_drive, tone="velvet")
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
