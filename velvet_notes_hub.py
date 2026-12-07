"""Velvet Notes Library & Editor Host Page ("Velvet Notes" tab in Velvet Storage Windows).

Mirrors Android's `HomeScreen.kt` + seamless full-width switch into `VelvetNotesEditorWidget`:
- Filter pills (`Semua`, `Catatan`, `Anotasi PDF`) & live search
- Visual card grid with live paper/template/ink miniature thumbnails
- `+ Catatan Baru` (same dialog options as Android) & `Import PDF` for direct annotation
- Right-click / quick actions: Buka, Ubah Nama / Pindah Folder, Hapus
- `open_pdf_for_annotation(rel_path)` so clicking "Anotasi" on any vault PDF opens it directly!
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from indexer import list_vault_folders
from motion import FluidTransitionOverlay, FrameTicker, Spring, clamp
from settings_store import SettingsStore
from theme import lerp_color, sp
from velvet_notes_editor import NewNoteDialog, VelvetNotesEditorWidget, _chip_btn
from velvet_notes_model import (
    NoteDocument,
    NoteSummary,
    PageMode,
    PaperColor,
    PaperTemplate,
    VelvetNotesRepo,
)
from velvet_notes_render import (
    export_note_to_pdf,
    inspect_pdf_pages,
    render_note_thumbnail,
)
from velvet_widgets import VelvetFluidButton


def _fmt_ms(ts_ms: int) -> str:
    if not ts_ms:
        return ""
    try:
        return datetime.fromtimestamp(ts_ms / 1000.0).strftime("%d %b %Y · %H:%M")
    except (OSError, ValueError):
        return ""


class _RenameMoveNoteDialog(QDialog):
    def __init__(
        self,
        title: str,
        folder: str,
        existing_folders: list[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ubah Nama / Pindah Catatan")
        self.setMinimumWidth(420)
        self.new_title = title
        self.new_folder = folder

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        lay.addWidget(QLabel("Judul Catatan:"))
        self._ed_title = QLineEdit(title)
        lay.addWidget(self._ed_title)
        lay.addWidget(QLabel("Folder Tujuan (Sync Drive & Android):"))
        self._ed_folder = QLineEdit(folder)
        lay.addWidget(self._ed_folder)
        if existing_folders:
            row = QHBoxLayout()
            for f in existing_folders[:5]:
                b = _chip_btn(f, checkable=False)
                b.clicked.connect(lambda _=False, p=f: self._ed_folder.setText(p))
                row.addWidget(b)
            row.addStretch(1)
            lay.addLayout(row)
        btns = QHBoxLayout()
        btns.addStretch(1)
        b_c = QPushButton("Batal")
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("Simpan")
        b_ok.setObjectName("primaryBtn")
        b_ok.clicked.connect(self._ok)
        btns.addWidget(b_c)
        btns.addWidget(b_ok)
        lay.addLayout(btns)

    def _ok(self) -> None:
        self.new_title = self._ed_title.text().strip() or self.new_title
        self.new_folder = self._ed_folder.text().strip()
        self.accept()


class _NoteCard(QFrame):
    open_clicked = pyqtSignal(str)
    rename_clicked = pyqtSignal(str)
    delete_clicked = pyqtSignal(str)

    def __init__(self, summary: NoteSummary, thumb_pixmap, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary = summary
        self.setObjectName("velvetCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(262, 272)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet("QFrame#velvetCard { background: transparent; border: none; }")

        self._hover_spring = Spring(0.0, stiffness=420.0)
        self._press_spring = Spring(0.0, stiffness=560.0)
        self._ticker = FrameTicker(self._on_anim_frame, self, interval_ms=8)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 11, 11, 11)
        lay.setSpacing(6)

        thumb_lbl = QLabel()
        thumb_lbl.setFixedSize(240, 146)
        thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb_lbl.setStyleSheet("border: 1px solid #14428A; border-radius: 9px; background: #041029;")
        if thumb_pixmap is not None:
            thumb_lbl.setPixmap(thumb_pixmap)
        lay.addWidget(thumb_lbl)

        title = QLabel(summary.title)
        title.setStyleSheet("color: #FFFFFF; font-weight: 800; font-size: 13px; background: transparent;")
        title.setWordWrap(False)
        lay.addWidget(title)

        folder_text = summary.folder_rel_path or "(Root Vault)"
        badge = QLabel(f"{summary.mode.label} · {summary.page_count} hal · {folder_text}")
        badge.setStyleSheet("color: #7DE6FD; font-size: 11px; font-weight: 600; background: transparent;")
        lay.addWidget(badge)

        meta = QLabel(f"{summary.stroke_count} elemen  ·  {_fmt_ms(summary.updated_at_ms)}")
        meta.setStyleSheet("color: #6598C9; font-size: 10.5px; background: transparent;")
        lay.addWidget(meta)

        row = QHBoxLayout()
        row.setSpacing(5)
        b_open = _chip_btn("Buka", checkable=False)
        b_open.clicked.connect(lambda: self.open_clicked.emit(summary.note_id))
        b_ren = _chip_btn("Pindah", checkable=False)
        b_ren.clicked.connect(lambda: self.rename_clicked.emit(summary.note_id))
        b_del = _chip_btn("Hapus", checkable=False)
        b_del.setStyleSheet("""
            QPushButton {
                background: #3C0C22;
                color: #FFA6B8;
                border: 1px solid #FF1E42;
                border-radius: 12px;
                padding: 4px 9px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover { background: #5E1233; }
        """)
        b_del.clicked.connect(lambda: self.delete_clicked.emit(summary.note_id))
        row.addWidget(b_open, 1)
        row.addWidget(b_ren)
        row.addWidget(b_del)
        lay.addLayout(row)

    def _on_anim_frame(self, dt: float) -> bool:
        m1 = self._hover_spring.step(dt)
        m2 = self._press_spring.step(dt)
        self.update()
        return m1 or m2

    def enterEvent(self, event) -> None:
        self._hover_spring.target = 1.0
        self._ticker.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_spring.target = 0.0
        self._press_spring.target = 0.0
        self._ticker.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._press_spring.target = 1.0
        self._ticker.start()
        self._click_pressed = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._press_spring.target = 0.0
        self._ticker.start()
        was_pressed = getattr(self, "_click_pressed", False)
        self._click_pressed = False
        if (
            was_pressed
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.open_clicked.emit(self.summary.note_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def hideEvent(self, event) -> None:
        self._ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hv = clamp(self._hover_spring.value, 0.0, 1.0)
        pr = clamp(self._press_spring.value, 0.0, 1.0)

        inset = 1.0 + pr * 1.4
        lift_y = -hv * 1.2 + pr * 1.0
        rect = QRectF(inset, inset + max(0.0, lift_y), self.width() - inset * 2.0, self.height() - inset * 2.0 - max(0.0, lift_y))

        # Subtle outer electric-cyan bloom on hover
        if hv > 0.02:
            p.setPen(QPen(QColor(22, 207, 251, int(round(58 * hv))), 3.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), 14.5, 14.5)

        bg_top = lerp_color(QColor("#071D4E"), QColor("#0E3582"), hv)
        bg_bot = lerp_color(QColor("#05153A"), QColor("#08235C"), hv)
        grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(1.0, bg_bot)

        border_col = lerp_color(QColor("#14428A"), QColor("#16CFFB"), hv)
        p.setBrush(grad)
        p.setPen(QPen(border_col, 1.5 + 0.5 * hv))
        p.drawRoundedRect(rect, 14.0, 14.0)

        # Crisp P3R top rim caustic sheen
        if hv > 0.02:
            sheen = QLinearGradient(rect.left() + 18.0, rect.top(), rect.right() - 18.0, rect.top())
            sheen.setColorAt(0.0, QColor(119, 254, 252, 0))
            sheen.setColorAt(0.5, QColor(119, 254, 252, int(round(140 * hv))))
            sheen.setColorAt(1.0, QColor(119, 254, 252, 0))
            p.setPen(QPen(sheen, 1.6))
            p.drawLine(int(rect.left() + 16), int(rect.top() + 1), int(rect.right() - 16), int(rect.top() + 1))

        p.end()

    def mouseDoubleClickEvent(self, event) -> None:
        # Single-click already opens the note; absorb double-click to avoid duplicate opens
        event.accept()


class VelvetNotesHubPage(QWidget):
    """Top-level Velvet Notes tab combining the Note Library Grid (idx 0) and Editor (idx 1)."""

    vault_mutated = pyqtSignal()
    choose_vault_requested = pyqtSignal()
    open_pdf_external = pyqtSignal(str)
    status_message = pyqtSignal(str, str)

    def __init__(
        self,
        settings: SettingsStore,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.ui_scale = ui_scale
        self._filter_mode: str = "all"  # "all" | "notes" | "pdf"
        self._notes: list[NoteSummary] = []
        self._last_cols: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self._build_library_page()
        self.editor = VelvetNotesEditorWidget(self.settings)
        self.editor.back_requested.connect(self._on_editor_back)
        self.editor.document_saved.connect(lambda _rel: self.vault_mutated.emit())
        self.editor.open_pdf_external.connect(self.open_pdf_external.emit)
        self.editor.status_feedback.connect(self.status_message.emit)
        self.stack.addWidget(self.editor)  # index 1
        self._stack_transition = FluidTransitionOverlay(self.stack)

    def _build_library_page(self) -> None:
        sc = self.ui_scale
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(sp(16, sc), sp(14, sc), sp(16, sc), sp(12, sc))
        lay.setSpacing(sp(10, sc))

        # Top header bar
        head = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        t = QLabel("VELVET NOTES — CATATAN TULIS TANGAN & ANOTASI PDF")
        t.setObjectName("sectionLabel")
        sub = QLabel("100% kompatibel dengan Velvet Notes Android (.velvet/ + PDF vektor via Google Drive)")
        sub.setObjectName("muted")
        title_col.addWidget(t)
        title_col.addWidget(sub)
        head.addLayout(title_col, 1)

        self.btn_tablet_shortcuts = VelvetFluidButton("Shortcut Tablet", variant="soft", icon="pen", scale=sc)
        self.btn_tablet_shortcuts.setToolTip("Atur shortcut Pen Tablet (VEIKK / Wacom / Huion) & Keyboard")
        self.btn_tablet_shortcuts.clicked.connect(lambda: self.editor.open_shortcuts_dialog())
        self.btn_import_pdf = VelvetFluidButton("Import PDF", variant="soft", icon="import", scale=sc)
        self.btn_import_pdf.clicked.connect(self._import_pdf_for_annotation)
        self.btn_new_note = VelvetFluidButton("Catatan Baru", variant="primary", icon="plus", scale=sc)
        self.btn_new_note.clicked.connect(self.prompt_create_new_note)
        self.btn_refresh = VelvetFluidButton("Refresh", variant="soft", icon="refresh", scale=sc)
        self.btn_refresh.clicked.connect(self.refresh_library)
        head.addWidget(self.btn_tablet_shortcuts)
        head.addWidget(self.btn_import_pdf)
        head.addWidget(self.btn_new_note)
        head.addWidget(self.btn_refresh)
        lay.addLayout(head)

        # Filter + Search bar
        filt = QHBoxLayout()
        filt.setSpacing(6)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in (("all", "Semua"), ("notes", "Catatan"), ("pdf", "Anotasi PDF")):
            b = _chip_btn(label)
            b.setChecked(key == "all")
            b.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            filt.addWidget(b)
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("Cari judul catatan atau folder mata kuliah…")
        self.edit_search.textChanged.connect(lambda _t: self._render_grid())
        filt.addWidget(self.edit_search, 1)
        lay.addLayout(filt)

        # Empty / No-Vault state
        self.empty_box = QWidget()
        e_lay = QVBoxLayout(self.empty_box)
        e_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_title = QLabel("Belum ada catatan Velvet Notes")
        self.lbl_empty_title.setObjectName("heading")
        self.lbl_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_sub = QLabel(
            "Buat catatan tulis tangan (Buku Berhalaman / Kanvas Bebas) atau impor PDF kuliah untuk dicoret langsung."
        )
        self.lbl_empty_sub.setObjectName("muted")
        self.lbl_empty_sub.setWordWrap(True)
        self.lbl_empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_empty_action = VelvetFluidButton("Buat Catatan Pertama", variant="primary", icon="plus", scale=sc)
        self.btn_empty_action.clicked.connect(self._on_empty_action)
        e_lay.addStretch(1)
        e_lay.addWidget(self.lbl_empty_title)
        e_lay.addWidget(self.lbl_empty_sub)
        erow = QHBoxLayout()
        erow.addStretch(1)
        erow.addWidget(self.btn_empty_action)
        erow.addStretch(1)
        e_lay.addLayout(erow)
        e_lay.addStretch(1)
        lay.addWidget(self.empty_box, 1)

        # Scrollable cards grid (dark P3R viewport)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll.viewport().setObjectName("scrollViewport")
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self._grid_host = QWidget()
        self._grid_host.setObjectName("scrollBody")
        self._grid_host.setStyleSheet("background: transparent;")
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(2, 6, 2, 16)
        self._grid.setSpacing(14)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self._grid_host)
        lay.addWidget(self.scroll, 1)

        self.stack.addWidget(page)  # index 0

    # ------------------------------------------------------------ Helpers
    def _repo(self) -> VelvetNotesRepo | None:
        vp = str(self.settings["vault_path"] or "")
        if not vp or not Path(vp).is_dir():
            return None
        return VelvetNotesRepo(Path(vp))

    def _existing_folders(self) -> list[str]:
        vp = str(self.settings["vault_path"] or "")
        if not vp or not Path(vp).is_dir():
            return ["Velvet Notes"]
        folders = list_vault_folders(Path(vp), self.settings["ignore_patterns"])
        if "Velvet Notes" not in folders:
            folders.insert(0, "Velvet Notes")
        return folders

    def activate(self) -> None:
        if self.stack.currentIndex() == 0:
            self.refresh_library()

    def is_editing(self) -> bool:
        return self.stack.currentIndex() == 1

    def save_if_editing(self) -> None:
        if self.stack.currentIndex() == 1:
            self.editor.save_if_dirty()

    def refresh_library(self) -> None:
        repo = self._repo()
        if repo is None:
            self._notes = []
            self.scroll.setVisible(False)
            self.empty_box.setVisible(True)
            self.lbl_empty_title.setText("Pilih Folder Kuliah (Vault) dulu")
            self.lbl_empty_sub.setText(
                "Velvet Notes menyimpan catatan (.velvet/ & .pdf) langsung di dalam folder kuliah agar otomatis tersinkron ke Android."
            )
            self.btn_empty_action.setText("Pilih Folder Kuliah…")
            return
        self._notes = repo.list_notes()
        self._render_grid()

    def _set_filter(self, key: str) -> None:
        self._filter_mode = key
        for k, b in self._filter_btns.items():
            b.setChecked(k == key)
        self._render_grid()

    def _compute_cols(self) -> int:
        avail = max(560, self.scroll.viewport().width() or self.width() - 40)
        return max(1, avail // 278)

    def _render_grid(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        repo = self._repo()
        if repo is None:
            return

        needle = self.edit_search.text().strip().lower()
        filtered: list[NoteSummary] = []
        for n in self._notes:
            if self._filter_mode == "notes" and n.mode == PageMode.PDF_ANNOTATION:
                continue
            if self._filter_mode == "pdf" and n.mode != PageMode.PDF_ANNOTATION:
                continue
            if needle and needle not in n.title.lower() and needle not in n.folder_rel_path.lower():
                continue
            filtered.append(n)

        if not filtered:
            self.scroll.setVisible(False)
            self.empty_box.setVisible(True)
            self.lbl_empty_title.setText(
                "Tidak ada catatan yang cocok" if self._notes else "Belum ada catatan Velvet Notes"
            )
            self.lbl_empty_sub.setText(
                "Buat catatan tulis tangan (Buku Berhalaman / Kanvas Bebas) atau impor PDF kuliah untuk dicoret langsung."
            )
            self.btn_empty_action.setText("Buat Catatan Baru")
            return

        self.empty_box.setVisible(False)
        self.scroll.setVisible(True)

        cols = self._compute_cols()
        self._last_cols = cols
        for idx, summary in enumerate(filtered):
            doc = repo.load_note(summary.note_id)
            thumb = None
            if doc is not None:
                orig = repo.get_original_pdf_file(doc.pdf_original_sha256) if doc.mode == PageMode.PDF_ANNOTATION else None
                thumb = render_note_thumbnail(doc, repo.paths.assets_dir, orig_pdf_path=orig, width=240, height=146)
            card = _NoteCard(summary, thumb, self._grid_host)
            card.open_clicked.connect(self.open_note_by_id)
            card.rename_clicked.connect(self._rename_note)
            card.delete_clicked.connect(self._delete_note)
            self._grid.addWidget(card, idx // cols, idx % cols)
            card.show()
        self._grid.activate()
        self._grid_host.adjustSize()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.stack.currentIndex() == 0 and self._notes:
            new_cols = self._compute_cols()
            if new_cols != self._last_cols:
                self._render_grid()

    # ------------------------------------------------------------ Actions
    def _on_empty_action(self) -> None:
        if self._repo() is None:
            self.choose_vault_requested.emit()
        else:
            self.prompt_create_new_note()

    def prompt_create_new_note(self) -> None:
        repo = self._repo()
        if repo is None:
            self.choose_vault_requested.emit()
            return
        try:
            def_tpl = PaperTemplate(str(self.settings["velvet_notes_default_template"]))
        except Exception:
            def_tpl = PaperTemplate.LINED
        try:
            def_paper = PaperColor(str(self.settings["velvet_notes_default_paper"]))
        except Exception:
            def_paper = PaperColor.CREAM

        dlg = NewNoteDialog(
            existing_folders=self._existing_folders(),
            initial_folder=self._existing_folders()[0],
            default_template=def_tpl,
            default_paper=def_paper,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_payload:
            return
        p = dlg.result_payload
        doc = repo.create_new_note(
            title=p["title"],
            folder_rel_path=p["folder"],
            mode=p["mode"],
            page_size_preset=p["page_size"],
            template=p["template"],
            export_midnight_as_light=bool(self.settings["velvet_notes_export_light"]),
            pdf_exporter=export_note_to_pdf,
        )
        self.vault_mutated.emit()
        self._open_in_editor(repo, doc)

    def _import_pdf_for_annotation(self) -> None:
        repo = self._repo()
        if repo is None:
            self.choose_vault_requested.emit()
            return
        src, _ = QFileDialog.getOpenFileName(self, "Import PDF Kuliah untuk Dianotasi", "", "PDF (*.pdf)")
        if not src:
            return
        try:
            doc = repo.import_external_pdf(
                Path(src),
                target_folder_rel_path=self._existing_folders()[0],
                page_dims_fn=inspect_pdf_pages,
            )
            self.vault_mutated.emit()
            self._open_in_editor(repo, doc)
        except Exception as exc:
            self.status_message.emit(f"Gagal impor PDF: {exc}", "err")

    def open_note_by_id(self, note_id: str) -> None:
        repo = self._repo()
        if repo is None:
            return
        doc = repo.load_note(note_id)
        if doc is None:
            self.status_message.emit("Catatan tidak ditemukan.", "err")
            return
        self._open_in_editor(repo, doc)

    def open_pdf_for_annotation(self, rel_path: str) -> None:
        """Open any vault PDF directly inside Velvet Notes PDF Annotation editor!"""
        repo = self._repo()
        if repo is None:
            self.choose_vault_requested.emit()
            return
        try:
            doc = repo.open_or_init_pdf_annotation(rel_path, page_dims_fn=inspect_pdf_pages)
            self._open_in_editor(repo, doc)
        except Exception as exc:
            self.status_message.emit(f"Gagal membuka anotasi PDF: {exc}", "err")

    def _open_in_editor(self, repo: VelvetNotesRepo, doc: NoteDocument) -> None:
        self.editor.open_document(repo, doc)
        self._stack_transition.switch_to(1, direction=1)

    def _on_editor_back(self) -> None:
        self._stack_transition.switch_to(0, direction=-1)
        self.refresh_library()

    def _rename_note(self, note_id: str) -> None:
        repo = self._repo()
        if repo is None:
            return
        doc = repo.load_note(note_id)
        if doc is None:
            return
        dlg = _RenameMoveNoteDialog(doc.title, doc.folder_rel_path, self._existing_folders(), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if repo.rename_or_move_note(note_id, dlg.new_title, dlg.new_folder):
                self.status_message.emit("Catatan diperbarui.", "ok")
                self.vault_mutated.emit()
                self.refresh_library()

    def _delete_note(self, note_id: str) -> None:
        repo = self._repo()
        if repo is None:
            return
        doc = repo.load_note(note_id)
        if doc is None:
            return
        ans = QMessageBox.question(
            self,
            "Hapus Catatan Velvet Notes",
            f"Hapus catatan '{doc.title}' beserta file PDF-nya?\n({doc.linked_pdf_rel_path})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        repo.delete_note(note_id, delete_linked_pdf=True)
        self.status_message.emit(f"Catatan '{doc.title}' dihapus.", "ok")
        self.vault_mutated.emit()
        self.refresh_library()
