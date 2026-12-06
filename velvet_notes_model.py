"""Velvet Notes data models, Android-compatible `.vnote.json` codec, and vault repository.

100% schema-compatible with Velvet Notes Android (`NoteModels.kt` / `VNoteCodec.kt` /
`VaultStoragePaths.kt` / `PdfMetadataHelper.kt`) so handwritten notes and PDF annotations
sync seamlessly two-way via Google Drive with zero loss of vector stroke editability:

    <vault_root>/
    ├── Semester_3/JarKom/Catatan_OSPF.pdf        <-- Flattened PDF (+ %VELVET_NOTE_ID trailer)
    └── .velvet/
        ├── index.json                            <-- Sync manifest
        ├── strokes/<note_id>.vnote.json          <-- Editable vector strokes / images / text
        ├── assets/<sha256>.webp                  <-- Embedded photos / screenshots
        └── pdf_originals/<sha256>.pdf            <-- Untouched lecture PDF backup
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

CURRENT_VNOTE_VERSION = 1

VELVET_HIDDEN_DIR = ".velvet"
VELVET_STROKES_DIR = ".velvet/strokes"
VELVET_ASSETS_DIR = ".velvet/assets"
VELVET_PDF_ORIGINALS_DIR = ".velvet/pdf_originals"
VELVET_INDEX_FILE = ".velvet/index.json"

_MARKER_PREFIX = "%VELVET_NOTE_ID:"
_MARKER_RE = re.compile(r"%VELVET_NOTE_ID:([0-9a-fA-F\-]{8,64})")


# ---------------------------------------------------------------------------
# Signed 32-bit ARGB Helpers (Kotlin kotlinx.serialization `Int` compatibility)
# ---------------------------------------------------------------------------
def argb_to_signed_i32(argb: int) -> int:
    """Convert unsigned 0xAARRGGBB int into signed 32-bit int matching Kotlin `Int`."""
    v = int(argb) & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def signed_i32_to_argb(val: int) -> int:
    """Normalize either signed 32-bit Kotlin `Int` or unsigned 0xAARRGGBB to 0..0xFFFFFFFF."""
    return int(val) & 0xFFFFFFFF


def now_ms() -> int:
    return int(time.time() * 1000)


def sanitize_note_filename(name: str, default: str = "Catatan Baru") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", (name or "").strip())
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" .")
    return (cleaned or default)[:120]


def normalize_rel_path(rel_path: str) -> str:
    parts = [p for p in (rel_path or "").replace("\\", "/").split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Unsafe relative path: {rel_path}")
    return "/".join(parts)


# ---------------------------------------------------------------------------
# Enums & Curated Palettes (1:1 parity with Android NoteModels.kt & VelvetTheme.kt)
# ---------------------------------------------------------------------------
class PageMode(str, Enum):
    PAGED = "paged"
    INFINITE = "infinite"
    PDF_ANNOTATION = "pdf_annotation"

    @property
    def label(self) -> str:
        return {
            PageMode.PAGED: "Buku Berhalaman",
            PageMode.INFINITE: "Kanvas Bebas",
            PageMode.PDF_ANNOTATION: "Anotasi PDF",
        }[self]


class PageSizePreset(str, Enum):
    A4_PORTRAIT = "a4_portrait"
    A4_LANDSCAPE = "a4_landscape"
    B5_PORTRAIT = "b5_portrait"
    B5_LANDSCAPE = "b5_landscape"
    INFINITE = "infinite"

    @property
    def label(self) -> str:
        return {
            PageSizePreset.A4_PORTRAIT: "A4 Portrait",
            PageSizePreset.A4_LANDSCAPE: "A4 Landscape",
            PageSizePreset.B5_PORTRAIT: "B5 Portrait",
            PageSizePreset.B5_LANDSCAPE: "B5 Landscape",
            PageSizePreset.INFINITE: "Kanvas Bebas",
        }[self]

    @property
    def width_pt(self) -> float:
        return {
            PageSizePreset.A4_PORTRAIT: 595.0,
            PageSizePreset.A4_LANDSCAPE: 842.0,
            PageSizePreset.B5_PORTRAIT: 499.0,
            PageSizePreset.B5_LANDSCAPE: 709.0,
            PageSizePreset.INFINITE: 1600.0,
        }[self]

    @property
    def height_pt(self) -> float:
        return {
            PageSizePreset.A4_PORTRAIT: 842.0,
            PageSizePreset.A4_LANDSCAPE: 595.0,
            PageSizePreset.B5_PORTRAIT: 709.0,
            PageSizePreset.B5_LANDSCAPE: 499.0,
            PageSizePreset.INFINITE: 2200.0,
        }[self]


class InfiniteExportMode(str, Enum):
    SINGLE_PAGE = "single_page"
    TILED_A4 = "tiled_a4"

    @property
    def label(self) -> str:
        return {
            InfiniteExportMode.SINGLE_PAGE: "1 Halaman Penuh (Proporsional)",
            InfiniteExportMode.TILED_A4: "Pecah per Halaman A4",
        }[self]


class PenTool(str, Enum):
    BALLPOINT = "ballpoint"
    FOUNTAIN = "fountain"
    PENCIL = "pencil"
    HIGHLIGHTER = "highlighter"
    ERASER_STROKE = "eraser_stroke"
    ERASER_AREA = "eraser_area"

    @property
    def label(self) -> str:
        return {
            PenTool.BALLPOINT: "Pulpen",
            PenTool.FOUNTAIN: "Fountain",
            PenTool.PENCIL: "Pensil",
            PenTool.HIGHLIGHTER: "Stabilo",
            PenTool.ERASER_STROKE: "Hapus Coretan",
            PenTool.ERASER_AREA: "Hapus Area",
        }[self]

    @property
    def is_eraser(self) -> bool:
        return self in (PenTool.ERASER_STROKE, PenTool.ERASER_AREA)


class PaperTemplate(str, Enum):
    BLANK = "blank"
    LINED = "lined"
    GRID = "grid"
    DOTTED = "dotted"
    CORNELL = "cornell"

    @property
    def label(self) -> str:
        return {
            PaperTemplate.BLANK: "Polos",
            PaperTemplate.LINED: "Bergaris",
            PaperTemplate.GRID: "Kotak / Grid",
            PaperTemplate.DOTTED: "Titik",
            PaperTemplate.CORNELL: "Cornell Notes",
        }[self]


class PaperColor(str, Enum):
    WHITE = "white"
    CREAM = "cream"
    MIDNIGHT = "midnight"

    @property
    def label(self) -> str:
        return {
            PaperColor.WHITE: "Putih Bersih",
            PaperColor.CREAM: "Krem Eye-Care",
            PaperColor.MIDNIGHT: "Gelap Midnight",
        }[self]

    @property
    def bg_argb(self) -> int:
        return {
            PaperColor.WHITE: 0xFFFFFFFF,
            PaperColor.CREAM: 0xFFFAF5E8,
            PaperColor.MIDNIGHT: 0xFF0B162C,
        }[self]

    @property
    def line_argb(self) -> int:
        return {
            PaperColor.WHITE: 0xFFD9E2EC,
            PaperColor.CREAM: 0xFFE2D6BC,
            PaperColor.MIDNIGHT: 0xFF1D355E,
        }[self]

    @property
    def margin_argb(self) -> int:
        return {
            PaperColor.WHITE: 0xFFF28B82,
            PaperColor.CREAM: 0xFFE07A5F,
            PaperColor.MIDNIGHT: 0xFF16CFFB,
        }[self]

    @property
    def default_ink_argb(self) -> int:
        return {
            PaperColor.WHITE: 0xFF102A43,
            PaperColor.CREAM: 0xFF231F20,
            PaperColor.MIDNIGHT: 0xFFF0FAFF,
        }[self]

    @property
    def is_dark(self) -> bool:
        return self == PaperColor.MIDNIGHT


class CanvasInteractionMode(str, Enum):
    DRAW = "draw"
    LASSO = "lasso"
    TEXT_PLACE = "text_place"
    HAND_PAN = "hand_pan"
    EYEDROPPER = "eyedropper"


INK_PRESETS_LIGHT_PAPER: list[int] = [
    0xFF102A43,  # Deep Navy Black
    0xFF0E52E8,  # P3R Cobalt Blue
    0xFFE11D48,  # Crimson Correction Red
    0xFF0F766E,  # Academic Teal Green
    0xFF7C3AED,  # Violet Note Ink
    0xFFD97706,  # Warm Ochre
    0xFF475569,  # Graphite Gray
]

INK_PRESETS_DARK_PAPER: list[int] = [
    0xFFF0FAFF,  # Pure Ice White
    0xFF16CFFB,  # P3R Electric Cyan
    0xFFFF4D6D,  # Luminous Crimson
    0xFF4CF0C4,  # Aqua Mint
    0xFFFDE047,  # Bright Lemon
    0xFFC084FC,  # Lavender Glow
    0xFF9AD3F5,  # Sky Slate
]

HIGHLIGHTER_PRESETS: list[int] = [
    0xFFFDE047,  # Classic Yellow
    0xFF51EEFC,  # P3R Cyan Glow
    0xFF86EFAC,  # Pastel Mint
    0xFFFDA4AF,  # Rose Pink
    0xFFFDBA74,  # Soft Peach
    0xFFD8B4FE,  # Soft Violet
]


# ---------------------------------------------------------------------------
# Document Dataclasses
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StrokePoint:
    x: float
    y: float
    pressure: float = 0.5
    tilt: float = 0.0
    dt_ms: int = 0

    def to_compact(self) -> list[float]:
        return [
            round(self.x, 1),
            round(self.y, 1),
            round(max(0.0, min(2.0, self.pressure)), 3),
            round(max(0.0, min(1.6, self.tilt)), 3),
            float(max(0, int(self.dt_ms))),
        ]

    @staticmethod
    def from_compact(arr: list | tuple) -> StrokePoint:
        n = len(arr)
        return StrokePoint(
            x=float(arr[0]) if n > 0 else 0.0,
            y=float(arr[1]) if n > 1 else 0.0,
            pressure=float(arr[2]) if n > 2 else 0.5,
            tilt=float(arr[3]) if n > 3 else 0.0,
            dt_ms=max(0, int(round(float(arr[4])))) if n > 4 else 0,
        )


@dataclass
class VectorStroke:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    tool: PenTool = PenTool.BALLPOINT
    color_argb: int = 0xFF102A43
    base_width: float = 2.8
    opacity: float = 1.0
    points: list[StrokePoint] = field(default_factory=list)
    is_auto_shape: bool = False

    def clone(self) -> VectorStroke:
        return VectorStroke(
            id=self.id,
            tool=self.tool,
            color_argb=self.color_argb,
            base_width=self.base_width,
            opacity=self.opacity,
            points=list(self.points),
            is_auto_shape=self.is_auto_shape,
        )


@dataclass
class CanvasImageItem:
    asset_sha256: str
    x: float
    y: float
    width: float
    height: float
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    local_rel_path: str = ""
    rotation_deg: float = 0.0

    def clone(self) -> CanvasImageItem:
        return CanvasImageItem(
            id=self.id,
            asset_sha256=self.asset_sha256,
            local_rel_path=self.local_rel_path,
            x=self.x,
            y=self.y,
            width=self.width,
            height=self.height,
            rotation_deg=self.rotation_deg,
        )


@dataclass
class CanvasTextBox:
    text: str
    x: float
    y: float
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    width: float = 240.0
    font_size_sp: float = 16.0
    color_argb: int = 0xFF102A43
    is_bold: bool = False

    def clone(self) -> CanvasTextBox:
        return CanvasTextBox(
            id=self.id,
            text=self.text,
            x=self.x,
            y=self.y,
            width=self.width,
            font_size_sp=self.font_size_sp,
            color_argb=self.color_argb,
            is_bold=self.is_bold,
        )


@dataclass
class PageTemplateConfig:
    style: PaperTemplate = PaperTemplate.LINED
    paper_color: PaperColor = PaperColor.CREAM
    spacing_mm: float = 7.0


@dataclass
class NotePage:
    index: int = 0
    width_pt: float = PageSizePreset.A4_PORTRAIT.width_pt
    height_pt: float = PageSizePreset.A4_PORTRAIT.height_pt
    pdf_page_index: int | None = None
    strokes: list[VectorStroke] = field(default_factory=list)
    images: list[CanvasImageItem] = field(default_factory=list)
    text_boxes: list[CanvasTextBox] = field(default_factory=list)

    def clone(self) -> NotePage:
        return NotePage(
            index=self.index,
            width_pt=self.width_pt,
            height_pt=self.height_pt,
            pdf_page_index=self.pdf_page_index,
            strokes=[s.clone() for s in self.strokes],
            images=[i.clone() for i in self.images],
            text_boxes=[t.clone() for t in self.text_boxes],
        )

    @property
    def item_count(self) -> int:
        return len(self.strokes) + len(self.images) + len(self.text_boxes)


@dataclass
class NoteDocument:
    version: int = CURRENT_VNOTE_VERSION
    note_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = "Catatan Baru"
    linked_pdf_rel_path: str = ""
    mode: PageMode = PageMode.PAGED
    page_size_preset: PageSizePreset = PageSizePreset.A4_PORTRAIT
    pdf_original_sha256: str = ""
    template: PageTemplateConfig = field(default_factory=PageTemplateConfig)
    export_midnight_as_light: bool = False
    infinite_export_mode: InfiniteExportMode = InfiniteExportMode.SINGLE_PAGE
    created_at_ms: int = field(default_factory=now_ms)
    updated_at_ms: int = field(default_factory=now_ms)
    pages: list[NotePage] = field(default_factory=lambda: [NotePage(index=0)])

    @staticmethod
    def create_new(
        title: str,
        folder_rel_path: str = "Velvet Notes",
        mode: PageMode = PageMode.PAGED,
        page_size_preset: PageSizePreset = PageSizePreset.A4_PORTRAIT,
        template: PageTemplateConfig | None = None,
        export_midnight_as_light: bool = False,
    ) -> NoteDocument:
        clean_title = (title or "").strip() or "Catatan Baru"
        safe_file = sanitize_note_filename(clean_title) + ".pdf"
        clean_folder = normalize_rel_path(folder_rel_path) if folder_rel_path.strip() else ""
        linked_rel = f"{clean_folder}/{safe_file}" if clean_folder else safe_file
        preset = PageSizePreset.INFINITE if mode == PageMode.INFINITE else page_size_preset
        ts = now_ms()
        return NoteDocument(
            version=CURRENT_VNOTE_VERSION,
            note_id=str(uuid.uuid4()),
            title=clean_title,
            linked_pdf_rel_path=linked_rel,
            mode=mode,
            page_size_preset=preset,
            template=template or PageTemplateConfig(),
            export_midnight_as_light=export_midnight_as_light,
            created_at_ms=ts,
            updated_at_ms=ts,
            pages=[NotePage(index=0, width_pt=preset.width_pt, height_pt=preset.height_pt)],
        )

    @property
    def folder_rel_path(self) -> str:
        rel = normalize_rel_path(self.linked_pdf_rel_path) if self.linked_pdf_rel_path else ""
        return rel.rsplit("/", 1)[0] if "/" in rel else ""

    @property
    def total_items(self) -> int:
        return sum(p.item_count for p in self.pages)


@dataclass
class CanvasToolState:
    interaction_mode: CanvasInteractionMode = CanvasInteractionMode.DRAW
    pen_tool: PenTool = PenTool.BALLPOINT
    color_argb: int = 0xFF102A43
    stroke_width: float = 2.8
    ink_opacity: float = 1.0
    stabilizer_level: float = 0.35
    highlighter_width: float = 16.0
    highlighter_opacity: float = 0.34
    eraser_radius: float = 16.0
    auto_shape_hold_to_snap: bool = True
    highlighter_auto_straight: bool = True


# ---------------------------------------------------------------------------
# JSON Codec (100% compatible with Android VNoteCodec.kt)
# ---------------------------------------------------------------------------
def _enum_or(enum_cls, raw, default):
    try:
        return enum_cls(str(raw))
    except Exception:
        return default


def encode_note(doc: NoteDocument) -> str:
    pages_out = []
    for idx, p in enumerate(doc.pages):
        p_dict: dict = {
            "index": idx,
            "width": float(p.width_pt),
            "height": float(p.height_pt),
            "strokes": [
                {
                    "id": s.id,
                    "tool": s.tool.value,
                    "color": argb_to_signed_i32(s.color_argb),
                    "width": float(s.base_width),
                    "opacity": float(s.opacity),
                    "points": [pt.to_compact() for pt in s.points],
                    "auto_shape": bool(s.is_auto_shape),
                }
                for s in p.strokes
            ],
            "images": [
                {
                    "id": img.id,
                    "asset_sha256": img.asset_sha256,
                    "local_rel_path": img.local_rel_path,
                    "x": float(img.x),
                    "y": float(img.y),
                    "width": float(img.width),
                    "height": float(img.height),
                    "rotation_deg": float(img.rotation_deg),
                }
                for img in p.images
            ],
            "text_boxes": [
                {
                    "id": tb.id,
                    "text": tb.text,
                    "x": float(tb.x),
                    "y": float(tb.y),
                    "width": float(tb.width),
                    "font_size_sp": float(tb.font_size_sp),
                    "color": argb_to_signed_i32(tb.color_argb),
                    "bold": bool(tb.is_bold),
                }
                for tb in p.text_boxes
            ],
        }
        if p.pdf_page_index is not None:
            p_dict["pdf_page_index"] = int(p.pdf_page_index)
        pages_out.append(p_dict)

    payload = {
        "version": CURRENT_VNOTE_VERSION,
        "note_id": doc.note_id,
        "title": doc.title,
        "linked_pdf_rel_path": doc.linked_pdf_rel_path,
        "mode": doc.mode.value,
        "page_size": doc.page_size_preset.value,
        "pdf_original_sha256": doc.pdf_original_sha256,
        "template": {
            "style": doc.template.style.value,
            "paper_color": doc.template.paper_color.value,
            "spacing_mm": float(doc.template.spacing_mm),
        },
        "export_midnight_as_light": bool(doc.export_midnight_as_light),
        "infinite_export_mode": doc.infinite_export_mode.value,
        "created_at_ms": int(doc.created_at_ms),
        "updated_at_ms": int(doc.updated_at_ms),
        "pages": pages_out,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def decode_note(raw_json: str) -> NoteDocument:
    data = json.loads(raw_json)
    if not isinstance(data, dict):
        raise ValueError("Invalid .vnote.json root")
    version = int(data.get("version", 1))
    if not (1 <= version <= CURRENT_VNOTE_VERSION):
        raise ValueError(f"Unsupported .vnote.json schema version: {version}")
    note_id = str(data.get("note_id") or "").strip()
    if not note_id:
        raise ValueError("Missing note_id in .vnote.json")

    tpl_raw = data.get("template") or {}
    template = PageTemplateConfig(
        style=_enum_or(PaperTemplate, tpl_raw.get("style"), PaperTemplate.LINED),
        paper_color=_enum_or(PaperColor, tpl_raw.get("paper_color"), PaperColor.CREAM),
        spacing_mm=float(tpl_raw.get("spacing_mm", 7.0)),
    )

    pages: list[NotePage] = []
    for idx, p in enumerate(data.get("pages") or []):
        strokes: list[VectorStroke] = []
        for s in p.get("strokes") or []:
            pts = [StrokePoint.from_compact(pt) for pt in (s.get("points") or []) if isinstance(pt, (list, tuple))]
            strokes.append(VectorStroke(
                id=str(s.get("id") or uuid.uuid4()),
                tool=_enum_or(PenTool, s.get("tool"), PenTool.BALLPOINT),
                color_argb=signed_i32_to_argb(s.get("color", 0xFF102A43)),
                base_width=float(s.get("width", 2.8)),
                opacity=float(s.get("opacity", 1.0)),
                points=pts,
                is_auto_shape=bool(s.get("auto_shape", False)),
            ))
        images: list[CanvasImageItem] = []
        for img in p.get("images") or []:
            images.append(CanvasImageItem(
                id=str(img.get("id") or uuid.uuid4()),
                asset_sha256=str(img.get("asset_sha256") or ""),
                local_rel_path=str(img.get("local_rel_path") or ""),
                x=float(img.get("x", 0.0)),
                y=float(img.get("y", 0.0)),
                width=float(img.get("width", 120.0)),
                height=float(img.get("height", 120.0)),
                rotation_deg=float(img.get("rotation_deg", 0.0)),
            ))
        text_boxes: list[CanvasTextBox] = []
        for tb in p.get("text_boxes") or []:
            text_boxes.append(CanvasTextBox(
                id=str(tb.get("id") or uuid.uuid4()),
                text=str(tb.get("text") or ""),
                x=float(tb.get("x", 0.0)),
                y=float(tb.get("y", 0.0)),
                width=float(tb.get("width", 240.0)),
                font_size_sp=float(tb.get("font_size_sp", 16.0)),
                color_argb=signed_i32_to_argb(tb.get("color", 0xFF102A43)),
                is_bold=bool(tb.get("bold", False)),
            ))
        pdf_idx_raw = p.get("pdf_page_index")
        pages.append(NotePage(
            index=int(p.get("index", idx)),
            width_pt=float(p.get("width", PageSizePreset.A4_PORTRAIT.width_pt)),
            height_pt=float(p.get("height", PageSizePreset.A4_PORTRAIT.height_pt)),
            pdf_page_index=int(pdf_idx_raw) if pdf_idx_raw is not None else None,
            strokes=strokes,
            images=images,
            text_boxes=text_boxes,
        ))
    if not pages:
        pages = [NotePage(index=0)]

    return NoteDocument(
        version=version,
        note_id=note_id,
        title=str(data.get("title") or "Catatan Baru"),
        linked_pdf_rel_path=str(data.get("linked_pdf_rel_path") or ""),
        mode=_enum_or(PageMode, data.get("mode"), PageMode.PAGED),
        page_size_preset=_enum_or(PageSizePreset, data.get("page_size"), PageSizePreset.A4_PORTRAIT),
        pdf_original_sha256=str(data.get("pdf_original_sha256") or ""),
        template=template,
        export_midnight_as_light=bool(data.get("export_midnight_as_light", False)),
        infinite_export_mode=_enum_or(
            InfiniteExportMode, data.get("infinite_export_mode"), InfiniteExportMode.SINGLE_PAGE
        ),
        created_at_ms=int(data.get("created_at_ms") or now_ms()),
        updated_at_ms=int(data.get("updated_at_ms") or now_ms()),
        pages=pages,
    )


def write_note_atomic(path: Path, doc: NoteDocument) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = encode_note(doc)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(encoded, encoding="utf-8")
    os.replace(tmp, path)
    return encoded


def read_note(path: Path) -> NoteDocument | None:
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return decode_note(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def file_md5_hex(path: Path) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def file_sha256_hex(path: Path) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def bytes_sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# PDF Velvet Note ID Trailer Helper (1:1 with Android PdfMetadataHelper.kt)
# ---------------------------------------------------------------------------
def append_velvet_note_id(pdf_path: Path, note_id: str) -> None:
    p = Path(pdf_path)
    nid = (note_id or "").strip()
    if not p.is_file() or not nid:
        return
    if extract_velvet_note_id(p) == nid:
        return
    with p.open("ab") as fh:
        fh.write(f"\n{_MARKER_PREFIX}{nid}\n".encode("ascii"))


def extract_velvet_note_id(pdf_path: Path) -> str | None:
    p = Path(pdf_path)
    if not p.is_file():
        return None
    try:
        size = p.stat().st_size
        if size <= 0:
            return None
        with p.open("rb") as fh:
            fh.seek(max(0, size - 1024))
            tail = fh.read(1024)
        return extract_velvet_note_id_from_bytes(tail)
    except OSError:
        return None


def extract_velvet_note_id_from_bytes(data: bytes) -> str | None:
    text = data.decode("latin-1", errors="ignore")
    matches = _MARKER_RE.findall(text)
    return matches[-1].strip() if matches else None


# ---------------------------------------------------------------------------
# Vault Storage Paths & High-Level Repository
# ---------------------------------------------------------------------------
class VaultNotesPaths:
    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir)

    @property
    def velvet_dir(self) -> Path:
        return self.root_dir / VELVET_HIDDEN_DIR

    @property
    def strokes_dir(self) -> Path:
        return self.root_dir / VELVET_STROKES_DIR

    @property
    def assets_dir(self) -> Path:
        return self.root_dir / VELVET_ASSETS_DIR

    @property
    def pdf_originals_dir(self) -> Path:
        return self.root_dir / VELVET_PDF_ORIGINALS_DIR

    @property
    def index_file(self) -> Path:
        return self.root_dir / VELVET_INDEX_FILE

    def ensure_dirs(self) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.strokes_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.pdf_originals_dir.mkdir(parents=True, exist_ok=True)

    def vnote_file(self, note_id: str) -> Path:
        return self.strokes_dir / f"{note_id}.vnote.json"

    def asset_file(self, sha256: str, ext: str = "webp") -> Path:
        return self.assets_dir / f"{sha256}.{ext}"

    def asset_rel_path(self, sha256: str, ext: str = "webp") -> str:
        return f"{VELVET_ASSETS_DIR}/{sha256}.{ext}"

    def pdf_original_file(self, sha256: str) -> Path:
        return self.pdf_originals_dir / f"{sha256}.pdf"

    def pdf_file_for_rel_path(self, rel_posix: str) -> Path:
        norm = normalize_rel_path(rel_posix)
        return self.root_dir / norm


@dataclass
class NoteSummary:
    note_id: str
    title: str
    linked_pdf_rel_path: str
    folder_rel_path: str
    mode: PageMode
    template_style: PaperTemplate
    paper_color: PaperColor
    page_count: int
    stroke_count: int
    updated_at_ms: int
    created_at_ms: int
    pdf_exists: bool


class VelvetNotesRepo:
    """Offline-first repository managing `.velvet/` notes & exported `.pdf` files in the Windows vault."""

    def __init__(self, vault_root: Path) -> None:
        self.paths = VaultNotesPaths(vault_root)
        self.paths.ensure_dirs()

    def list_notes(self) -> list[NoteSummary]:
        self.paths.ensure_dirs()
        # Scan PDFs in vault once for relinking moved PDFs by %VELVET_NOTE_ID trailer
        pdf_by_note_id: dict[str, str] = {}
        notes: list[NoteSummary] = []

        for vf in sorted(self.paths.strokes_dir.glob("*.vnote.json")):
            doc = read_note(vf)
            if doc is None:
                continue
            pdf_rel = doc.linked_pdf_rel_path
            pdf_file = self.paths.pdf_file_for_rel_path(pdf_rel) if pdf_rel else None
            if pdf_file is None or not pdf_file.is_file():
                # Lazy-scan vault PDFs only if a linked PDF moved (e.g., via Windows Auto-Sort)
                if not pdf_by_note_id:
                    pdf_by_note_id = self._scan_pdf_note_ids()
                moved_rel = pdf_by_note_id.get(doc.note_id)
                if moved_rel and moved_rel != pdf_rel:
                    doc.linked_pdf_rel_path = moved_rel
                    doc.title = Path(moved_rel).stem.replace("_", " ").strip() or doc.title
                    write_note_atomic(vf, doc)
                    pdf_rel = moved_rel
                    pdf_file = self.paths.pdf_file_for_rel_path(pdf_rel)

            notes.append(NoteSummary(
                note_id=doc.note_id,
                title=doc.title,
                linked_pdf_rel_path=pdf_rel,
                folder_rel_path=doc.folder_rel_path,
                mode=doc.mode,
                template_style=doc.template.style,
                paper_color=doc.template.paper_color,
                page_count=max(1, len(doc.pages)),
                stroke_count=doc.total_items,
                updated_at_ms=doc.updated_at_ms,
                created_at_ms=doc.created_at_ms,
                pdf_exists=bool(pdf_file and pdf_file.is_file()),
            ))

        notes.sort(key=lambda n: n.updated_at_ms, reverse=True)
        return notes

    def _scan_pdf_note_ids(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        root = self.paths.root_dir
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if not fn.lower().endswith(".pdf"):
                    continue
                fp = Path(dirpath) / fn
                nid = extract_velvet_note_id(fp)
                if nid:
                    mapping[nid] = fp.relative_to(root).as_posix()
        return mapping

    def find_note_id_for_pdf(self, rel_path: str) -> str | None:
        norm = normalize_rel_path(rel_path)
        pdf_path = self.paths.pdf_file_for_rel_path(norm)
        embedded = extract_velvet_note_id(pdf_path)
        if embedded and self.paths.vnote_file(embedded).is_file():
            return embedded
        for vf in self.paths.strokes_dir.glob("*.vnote.json"):
            doc = read_note(vf)
            if doc and normalize_rel_path(doc.linked_pdf_rel_path).lower() == norm.lower():
                return doc.note_id
        return None

    def load_note(self, note_id: str) -> NoteDocument | None:
        return read_note(self.paths.vnote_file(note_id))

    def ensure_unique_pdf_rel_path(self, desired_rel: str) -> str:
        norm = normalize_rel_path(desired_rel)
        if not self.paths.pdf_file_for_rel_path(norm).exists():
            return norm
        parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
        name = norm.rsplit("/", 1)[-1]
        stem = name[:-4] if name.lower().endswith(".pdf") else name
        for i in range(2, 1000):
            cand = f"{parent}/{stem} ({i}).pdf" if parent else f"{stem} ({i}).pdf"
            if not self.paths.pdf_file_for_rel_path(cand).exists():
                return cand
        suffix = uuid.uuid4().hex[:6]
        return f"{parent}/{stem}_{suffix}.pdf" if parent else f"{stem}_{suffix}.pdf"

    def create_new_note(
        self,
        title: str,
        folder_rel_path: str = "Velvet Notes",
        mode: PageMode = PageMode.PAGED,
        page_size_preset: PageSizePreset = PageSizePreset.A4_PORTRAIT,
        template: PageTemplateConfig | None = None,
        export_midnight_as_light: bool = False,
        pdf_exporter: Callable[[NoteDocument, Path, Path, Path | None], bool] | None = None,
    ) -> NoteDocument:
        self.paths.ensure_dirs()
        doc = NoteDocument.create_new(
            title=title,
            folder_rel_path=folder_rel_path,
            mode=mode,
            page_size_preset=page_size_preset,
            template=template,
            export_midnight_as_light=export_midnight_as_light,
        )
        doc.linked_pdf_rel_path = self.ensure_unique_pdf_rel_path(doc.linked_pdf_rel_path)
        self.save_note(doc, pdf_exporter=pdf_exporter)
        return doc

    def open_or_init_pdf_annotation(
        self,
        pdf_rel_path: str,
        page_dims_fn: Callable[[Path], list[tuple[float, float]]] | None = None,
    ) -> NoteDocument:
        """Open an existing Velvet Note linked to `pdf_rel_path` OR initialize PDF annotation mode."""
        self.paths.ensure_dirs()
        norm = normalize_rel_path(pdf_rel_path)
        existing_id = self.find_note_id_for_pdf(norm)
        if existing_id:
            existing_doc = self.load_note(existing_id)
            if existing_doc is not None:
                if existing_doc.linked_pdf_rel_path != norm:
                    existing_doc.linked_pdf_rel_path = norm
                    write_note_atomic(self.paths.vnote_file(existing_doc.note_id), existing_doc)
                return existing_doc

        pdf_file = self.paths.pdf_file_for_rel_path(norm)
        if not pdf_file.is_file():
            raise FileNotFoundError(f"PDF not found in vault: {norm}")

        sha = file_sha256_hex(pdf_file)
        backup = self.paths.pdf_original_file(sha)
        if not backup.is_file():
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pdf_file, backup)

        dims = page_dims_fn(backup) if page_dims_fn else []
        if dims:
            pages = [
                NotePage(index=i, width_pt=max(72.0, float(w)), height_pt=max(72.0, float(h)), pdf_page_index=i)
                for i, (w, h) in enumerate(dims)
            ]
        else:
            pages = [
                NotePage(
                    index=0,
                    width_pt=PageSizePreset.A4_PORTRAIT.width_pt,
                    height_pt=PageSizePreset.A4_PORTRAIT.height_pt,
                    pdf_page_index=0,
                )
            ]

        title = Path(norm).stem.replace("_", " ").strip() or "Dokumen PDF"
        ts = now_ms()
        doc = NoteDocument(
            version=CURRENT_VNOTE_VERSION,
            note_id=str(uuid.uuid4()),
            title=title,
            linked_pdf_rel_path=norm,
            mode=PageMode.PDF_ANNOTATION,
            page_size_preset=PageSizePreset.A4_PORTRAIT,
            pdf_original_sha256=sha,
            template=PageTemplateConfig(style=PaperTemplate.BLANK, paper_color=PaperColor.WHITE),
            created_at_ms=ts,
            updated_at_ms=ts,
            pages=pages,
        )
        write_note_atomic(self.paths.vnote_file(doc.note_id), doc)
        self.write_index_manifest()
        return doc

    def import_external_pdf(
        self,
        source_pdf: Path,
        target_folder_rel_path: str = "Velvet Notes",
        page_dims_fn: Callable[[Path], list[tuple[float, float]]] | None = None,
    ) -> NoteDocument:
        src = Path(source_pdf)
        if not src.is_file():
            raise FileNotFoundError(f"Source PDF not found: {src}")
        clean_name = sanitize_note_filename(src.stem) + ".pdf"
        folder = normalize_rel_path(target_folder_rel_path) if target_folder_rel_path.strip() else ""
        desired = f"{folder}/{clean_name}" if folder else clean_name
        unique_rel = self.ensure_unique_pdf_rel_path(desired)
        dest = self.paths.pdf_file_for_rel_path(unique_rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return self.open_or_init_pdf_annotation(unique_rel, page_dims_fn=page_dims_fn)

    def save_image_asset_from_bytes(self, raw_bytes: bytes) -> tuple[str, int, int, Path]:
        """Compress an image to WebP (max 1920px, quality 82) matching Android NoteRepository."""
        import io
        from PIL import Image

        self.paths.ensure_dirs()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            w, h = img.size
            longest = max(w, h)
            if longest > 1920:
                ratio = 1920.0 / float(longest)
                img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.Resampling.LANCZOS)
                w, h = img.size
            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=82)
            webp_bytes = buf.getvalue()

        sha = bytes_sha256_hex(webp_bytes)
        dest = self.paths.asset_file(sha, "webp")
        if not dest.is_file():
            dest.write_bytes(webp_bytes)
        return sha, w, h, dest

    def save_note(
        self,
        doc: NoteDocument,
        pdf_exporter: Callable[[NoteDocument, Path, Path, Path | None], bool] | None = None,
    ) -> bool:
        self.paths.ensure_dirs()
        doc.updated_at_ms = now_ms()
        write_note_atomic(self.paths.vnote_file(doc.note_id), doc)

        exported = True
        if pdf_exporter is not None and doc.linked_pdf_rel_path:
            out_pdf = self.paths.pdf_file_for_rel_path(doc.linked_pdf_rel_path)
            orig_pdf = None
            if doc.mode == PageMode.PDF_ANNOTATION and doc.pdf_original_sha256:
                cand = self.paths.pdf_original_file(doc.pdf_original_sha256)
                if cand.is_file():
                    orig_pdf = cand
            exported = bool(pdf_exporter(doc, out_pdf, self.paths.assets_dir, orig_pdf))

        self.write_index_manifest()
        return exported

    def rename_or_move_note(self, note_id: str, new_title: str, new_folder_rel_path: str) -> bool:
        doc = self.load_note(note_id)
        if doc is None:
            return False
        clean_title = (new_title or "").strip() or doc.title
        safe_file = sanitize_note_filename(clean_title) + ".pdf"
        norm_folder = normalize_rel_path(new_folder_rel_path) if new_folder_rel_path.strip() else ""
        desired = f"{norm_folder}/{safe_file}" if norm_folder else safe_file
        if desired == doc.linked_pdf_rel_path:
            new_rel = desired
        else:
            new_rel = self.ensure_unique_pdf_rel_path(desired)

        old_pdf = self.paths.pdf_file_for_rel_path(doc.linked_pdf_rel_path) if doc.linked_pdf_rel_path else None
        new_pdf = self.paths.pdf_file_for_rel_path(new_rel)
        if old_pdf and old_pdf.is_file() and old_pdf.resolve() != new_pdf.resolve():
            new_pdf.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_pdf), str(new_pdf))

        doc.title = clean_title
        doc.linked_pdf_rel_path = new_rel
        doc.updated_at_ms = now_ms()
        write_note_atomic(self.paths.vnote_file(doc.note_id), doc)
        self.write_index_manifest()
        return True

    def delete_note(self, note_id: str, *, delete_linked_pdf: bool = True) -> bool:
        vf = self.paths.vnote_file(note_id)
        doc = read_note(vf)
        if vf.is_file():
            vf.unlink()
        if delete_linked_pdf and doc and doc.linked_pdf_rel_path:
            pdf = self.paths.pdf_file_for_rel_path(doc.linked_pdf_rel_path)
            if pdf.is_file():
                try:
                    pdf.unlink()
                except OSError:
                    pass
        self.write_index_manifest()
        return doc is not None

    def get_original_pdf_file(self, sha256: str) -> Path | None:
        if not sha256:
            return None
        p = self.paths.pdf_original_file(sha256)
        return p if p.is_file() else None

    def write_index_manifest(self) -> None:
        self.paths.ensure_dirs()
        entries = []
        for vf in sorted(self.paths.strokes_dir.glob("*.vnote.json")):
            doc = read_note(vf)
            if doc is None:
                continue
            pdf_file = self.paths.pdf_file_for_rel_path(doc.linked_pdf_rel_path) if doc.linked_pdf_rel_path else None
            entries.append({
                "note_id": doc.note_id,
                "title": doc.title,
                "linked_pdf_rel_path": doc.linked_pdf_rel_path,
                "mode": doc.mode.value,
                "pdf_original_sha256": doc.pdf_original_sha256,
                "updated_at_ms": int(doc.updated_at_ms),
                "vnote_md5": file_md5_hex(vf),
                "pdf_md5": file_md5_hex(pdf_file) if pdf_file and pdf_file.is_file() else "",
            })
        manifest = {
            "version": 1,
            "updated_at_ms": now_ms(),
            "notes": entries,
        }
        tmp = self.paths.index_file.with_name(self.paths.index_file.name + ".tmp")
        tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.paths.index_file)
