"""Live Google Drive folder browser page ("Google Drive" tab) for Velvet Storage Windows.

All network calls run on background threads; results are delivered to the UI thread via
Qt signals so the window never freezes. The page is Qt-light: Drive logic lives in
`drive_sync.py` (`list_drive_folder_contents`, `download_drive_file_by_id`).
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import drive_sync
from indexer import resolve_safe_vault_path
from settings_store import SettingsStore
from theme import sp
from velvet_widgets import VelvetFluidButton

log = logging.getLogger("velvet.drive_browser")

ROLE_ENTRY = Qt.ItemDataRole.UserRole


def _fmt_size(n: int) -> str:
    if n <= 0:
        return ""
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.0f} {unit}" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024
    return ""


def _fmt_time(ts: str) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return ts[:10]


class _Relay(QObject):
    listed = pyqtSignal(int, object, str)       # token, entries, error
    downloaded = pyqtSignal(str, str, bool, str)  # abs_path, rel_path, in_vault, error
    folder_created = pyqtSignal(str)            # error ("" on success)


class DriveBrowserPage(QWidget):
    """Browse the connected Google Drive (folders + files) and open files in Velvet Storage."""

    connect_requested = pyqtSignal()
    sync_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    open_in_vault_requested = pyqtSignal(str)   # vault-relative path (already downloaded)
    open_external_requested = pyqtSignal(str)   # absolute path of a downloaded preview copy
    status_message = pyqtSignal(str, str)       # message, tone

    def __init__(
        self,
        settings: SettingsStore,
        data_dir: Path,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.data_dir = Path(data_dir)
        self.ui_scale = ui_scale
        self._stack: list[tuple[str, str]] = [("root", "My Drive")]
        self._entries: list[drive_sync.DriveBrowserEntry] = []
        self._token = 0
        self._loaded_once = False
        self._busy = False
        self._relay = _Relay(self)
        self._relay.listed.connect(self._on_listed)
        self._relay.downloaded.connect(self._on_downloaded)
        self._relay.folder_created.connect(self._on_folder_created)
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        sc = self.ui_scale
        root = QVBoxLayout(self)
        root.setContentsMargins(sp(16, sc), sp(14, sc), sp(16, sc), sp(12, sc))
        root.setSpacing(sp(8, sc))

        head = QHBoxLayout()
        title = QLabel("GOOGLE DRIVE")
        title.setObjectName("sectionLabel")
        head.addWidget(title)
        self.lbl_account = QLabel("")
        self.lbl_account.setObjectName("muted")
        head.addWidget(self.lbl_account, 1)
        self.btn_sync = VelvetFluidButton("Sync Sekarang", variant="primary", icon="refresh", scale=sc)
        self.btn_sync.clicked.connect(self.sync_requested.emit)
        self.btn_settings = VelvetFluidButton("Pengaturan Drive", variant="soft", icon="gear", scale=sc)
        self.btn_settings.clicked.connect(self.settings_requested.emit)
        head.addWidget(self.btn_sync)
        head.addWidget(self.btn_settings)
        root.addLayout(head)

        # --- Not connected empty state ---
        self.empty_card = QWidget()
        e_lay = QVBoxLayout(self.empty_card)
        e_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_title = QLabel("Google Drive belum terhubung")
        e_title.setObjectName("heading")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_sub = QLabel("Hubungkan akun Google untuk menelusuri folder & membuka file Drive langsung di sini.")
        e_sub.setObjectName("muted")
        e_sub.setWordWrap(True)
        e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_connect = VelvetFluidButton("Hubungkan Google Drive…", variant="primary", icon="cloud", scale=sc)
        self.btn_connect.clicked.connect(self.connect_requested.emit)
        e_lay.addStretch(1)
        e_lay.addWidget(e_title)
        e_lay.addWidget(e_sub)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn_connect)
        row.addStretch(1)
        e_lay.addLayout(row)
        e_lay.addStretch(1)
        root.addWidget(self.empty_card, 1)

        # --- Browser (connected) ---
        self.browser = QWidget()
        b_lay = QVBoxLayout(self.browser)
        b_lay.setContentsMargins(0, 0, 0, 0)
        b_lay.setSpacing(sp(8, sc))

        nav = QHBoxLayout()
        self.btn_up = VelvetFluidButton("Naik", variant="soft", icon="up", scale=sc)
        self.btn_up.clicked.connect(self._go_up)
        nav.addWidget(self.btn_up)
        self.lbl_path = QLabel("My Drive")
        self.lbl_path.setObjectName("badgeCobalt")
        self.lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        nav.addWidget(self.lbl_path, 1)
        self.btn_synced = VelvetFluidButton("Folder Sync", variant="soft", icon="folder", scale=sc)
        self.btn_synced.clicked.connect(self._go_synced_folder)
        nav.addWidget(self.btn_synced)
        self.btn_new_folder = VelvetFluidButton("Folder Baru", variant="soft", icon="plus", scale=sc)
        self.btn_new_folder.clicked.connect(self._create_folder)
        nav.addWidget(self.btn_new_folder)
        self.btn_refresh = VelvetFluidButton("Refresh", variant="soft", icon="refresh", scale=sc)
        self.btn_refresh.clicked.connect(self.reload)
        nav.addWidget(self.btn_refresh)
        b_lay.addLayout(nav)

        filt = QHBoxLayout()
        self.edit_filter = QLineEdit()
        self.edit_filter.setPlaceholderText("Filter nama di folder ini…")
        self.edit_filter.textChanged.connect(self._apply_filter)
        filt.addWidget(self.edit_filter, 1)
        self.chk_hidden = QCheckBox("Tampilkan .velvet")
        self.chk_hidden.toggled.connect(lambda _on: self.reload())
        filt.addWidget(self.chk_hidden)
        b_lay.addLayout(filt)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Nama", "Tipe", "Ukuran", "Diubah", "Status Lokal"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setColumnWidth(0, sp(320, sc))
        self.tree.setColumnWidth(1, sp(90, sc))
        self.tree.setColumnWidth(2, sp(80, sc))
        self.tree.setColumnWidth(3, sp(130, sc))
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        b_lay.addWidget(self.tree, 1)

        foot = QHBoxLayout()
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("muted")
        foot.addWidget(self.lbl_status, 1)
        self.btn_open = VelvetFluidButton("Buka & Preview", variant="primary", icon="open", scale=sc)
        self.btn_open.clicked.connect(self._open_selected)
        foot.addWidget(self.btn_open)
        b_lay.addLayout(foot)
        root.addWidget(self.browser, 1)

        self._update_connected_ui()

    # ------------------------------------------------------------- helpers
    def _token_path(self) -> Path:
        return self.data_dir / "drive_token.json"

    def is_connected(self) -> bool:
        return self._token_path().is_file()

    def _update_connected_ui(self) -> None:
        connected = self.is_connected()
        self.empty_card.setVisible(not connected)
        self.browser.setVisible(connected)
        self.btn_sync.setVisible(connected)
        email = str(self.settings["drive_account_email"] or "")
        folder = str(self.settings["drive_folder_name"] or "")
        if connected:
            parts = [email] if email else ["Akun Google terhubung"]
            parts.append(f"Folder sync: {folder}" if folder else "Folder sync: belum dipilih")
            self.lbl_account.setText("  ·  ".join(parts))
        else:
            self.lbl_account.setText("")
        self.btn_synced.setVisible(bool(self.settings["drive_folder_id"]))

    def activate(self) -> None:
        """Called whenever the tab becomes visible."""
        self._update_connected_ui()
        if self.is_connected() and not self._loaded_once:
            self.reload()

    def _current_id(self) -> str:
        return self._stack[-1][0]

    def _rel_prefix(self) -> tuple[str, bool]:
        """Return (vault-relative prefix of current folder, inside_synced_folder?)."""
        fid = str(self.settings["drive_folder_id"] or "")
        if not fid:
            return "", False
        for idx, (cid, _name) in enumerate(self._stack):
            if cid == fid:
                return "/".join(n for _i, n in self._stack[idx + 1:]), True
        return "", False

    def _update_path_label(self) -> None:
        self.lbl_path.setText(" / ".join(name for _id, name in self._stack))
        self.btn_up.setEnabled(len(self._stack) > 1)

    def _set_status(self, text: str) -> None:
        self.lbl_status.setText(text)

    # ------------------------------------------------------------- listing
    def reload(self) -> None:
        if not self.is_connected():
            self._update_connected_ui()
            return
        self._token += 1
        token = self._token
        folder_id = self._current_id()
        prefix, _in_sync = self._rel_prefix()
        include_hidden = self.chk_hidden.isChecked()
        self._update_path_label()
        self._set_status("Memuat isi folder…")
        self.tree.clear()
        token_path = self._token_path()

        def _job() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_path)
                if not creds:
                    raise RuntimeError("Sesi Google kedaluwarsa. Hubungkan ulang di Pengaturan Drive.")
                svc = drive_sync.build_drive_service(creds)
                entries = drive_sync.list_drive_folder_contents(
                    svc, folder_id, rel_prefix=prefix, include_hidden=include_hidden
                )
                self._relay.listed.emit(token, entries, "")
            except Exception as exc:  # network / auth errors shown inline
                log.warning("Drive listing failed: %s", exc)
                self._relay.listed.emit(token, [], str(exc))

        threading.Thread(target=_job, daemon=True, name="velvet-drive-browse").start()

    def _on_listed(self, token: int, entries: object, error: str) -> None:
        if token != self._token:
            return  # superseded by a newer navigation
        self._loaded_once = True
        if error:
            self._entries = []
            self._set_status(f"Gagal memuat Drive: {error}")
            self.status_message.emit(f"Drive: {error}", "err")
            return
        self._entries = list(entries)  # type: ignore[arg-type]
        self._populate_tree()

    def _local_status(self, e: drive_sync.DriveBrowserEntry) -> str:
        if e.is_folder:
            return ""
        _prefix, in_sync = self._rel_prefix()
        vault = self.settings["vault_path"]
        if not in_sync or not vault or e.is_exportable_google_doc or e.is_native_google_file:
            return ""
        abs_path = resolve_safe_vault_path(Path(vault), e.rel_path)
        if abs_path and abs_path.is_file():
            return "Tersinkron"
        return "Hanya di Drive"

    def _populate_tree(self) -> None:
        self.tree.clear()
        for e in self._entries:
            if e.is_folder:
                kind = "Folder"
            elif e.is_pdf:
                kind = "PDF"
            elif e.is_exportable_google_doc:
                kind = "Google Doc"
            elif e.is_native_google_file:
                kind = "Google"
            else:
                kind = (Path(e.name).suffix.lstrip(".") or "File").upper()[:8]
            item = QTreeWidgetItem([
                ("📁 " if e.is_folder else "📄 ") + e.name,
                kind,
                _fmt_size(e.size),
                _fmt_time(e.modified_time),
                self._local_status(e),
            ])
            item.setData(0, ROLE_ENTRY, e)
            self.tree.addTopLevelItem(item)
        self._apply_filter()
        n_f = sum(1 for e in self._entries if e.is_folder)
        self._set_status(f"{n_f} folder · {len(self._entries) - n_f} file — klik dua kali untuk membuka")

    def _apply_filter(self) -> None:
        needle = self.edit_filter.text().strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            entry = it.data(0, ROLE_ENTRY)
            it.setHidden(bool(needle) and needle not in entry.name.lower())

    # ----------------------------------------------------------- navigation
    def _go_up(self) -> None:
        if len(self._stack) > 1:
            self._stack.pop()
            self.edit_filter.clear()
            self.reload()

    def _go_synced_folder(self) -> None:
        fid = str(self.settings["drive_folder_id"] or "")
        if not fid:
            return
        name = str(self.settings["drive_folder_name"] or "Folder Sync").split("/")[-1].strip() or "Folder Sync"
        self._stack = [("root", "My Drive"), (fid, name)]
        self.edit_filter.clear()
        self.reload()

    def _enter_folder(self, e: drive_sync.DriveBrowserEntry) -> None:
        self._stack.append((e.id, e.name))
        self.edit_filter.clear()
        self.reload()

    def _on_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        e = item.data(0, ROLE_ENTRY)
        if e is None:
            return
        if e.is_folder:
            self._enter_folder(e)
        else:
            self._open_entry(e)

    def _open_selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            self._set_status("Pilih file atau folder dulu.")
            return
        self._on_double_click(item, 0)

    # --------------------------------------------------------- new folder
    def _create_folder(self) -> None:
        name, ok = QInputDialog.getText(self, "Folder Baru", "Nama folder di Google Drive:")
        name = (name or "").strip()
        if not ok or not name:
            return
        parent_id = self._current_id()
        token_path = self._token_path()

        def _job() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_path)
                if not creds:
                    raise RuntimeError("Sesi Google kedaluwarsa.")
                svc = drive_sync.build_drive_service(creds)
                drive_sync.create_drive_folder(svc, name, parent_id)
                self._relay.folder_created.emit("")
            except Exception as exc:
                self._relay.folder_created.emit(str(exc))

        threading.Thread(target=_job, daemon=True, name="velvet-drive-mkdir").start()

    def _on_folder_created(self, error: str) -> None:
        if error:
            self.status_message.emit(f"Gagal membuat folder: {error}", "err")
            self._set_status(f"Gagal membuat folder: {error}")
            return
        self.status_message.emit("Folder Drive dibuat.", "ok")
        self.reload()

    # ----------------------------------------------------------- download
    def _open_entry(self, e: drive_sync.DriveBrowserEntry) -> None:
        if self._busy:
            return
        if e.is_native_google_file:
            self._set_status("Jenis file Google ini tidak bisa diunduh. Buka lewat browser.")
            return
        vault = str(self.settings["vault_path"] or "")
        _prefix, in_sync = self._rel_prefix()
        in_vault = bool(in_sync and vault and Path(vault).is_dir() and not e.is_exportable_google_doc)
        rel = ""
        if in_vault:
            dest = resolve_safe_vault_path(Path(vault), e.rel_path)
            if dest is None:
                self._set_status("Nama file Drive tidak aman, dibatalkan.")
                return
            rel = e.rel_path
        else:
            safe = "".join(c if c not in '<>:"/\\|?*' else "_" for c in e.local_name)
            dest = self.data_dir / "drive_preview" / f"{e.id[:10]}_{safe}"

        token_path = self._token_path()
        self._busy = True
        self._set_status(f"Mengunduh {e.name}…")

        def _job() -> None:
            try:
                creds = drive_sync.load_saved_credentials(token_path)
                if not creds:
                    raise RuntimeError("Sesi Google kedaluwarsa.")
                svc = drive_sync.build_drive_service(creds)
                already = dest.is_file() and in_vault and e.md5 and drive_sync.compute_file_md5(dest) == e.md5
                if not already:
                    drive_sync.download_drive_file_by_id(svc, e.id, dest, export_mime=e.export_mime)
                self._relay.downloaded.emit(str(dest), rel, in_vault, "")
            except Exception as exc:
                log.warning("Drive download failed: %s", exc)
                self._relay.downloaded.emit("", rel, in_vault, str(exc))

        threading.Thread(target=_job, daemon=True, name="velvet-drive-dl").start()

    def _on_downloaded(self, abs_path: str, rel: str, in_vault: bool, error: str) -> None:
        self._busy = False
        if error:
            self._set_status(f"Gagal mengunduh: {error}")
            self.status_message.emit(f"Gagal mengunduh: {error}", "err")
            return
        self._set_status("Selesai.")
        if in_vault and rel:
            self.open_in_vault_requested.emit(rel)
        else:
            self.open_external_requested.emit(abs_path)
        if in_vault:
            self._populate_tree()
