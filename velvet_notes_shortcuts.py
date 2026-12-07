"""Customizable Pen Tablet & Keyboard Shortcut Engine + Settings Dialog for Velvet Notes Windows.

Built for zero-friction compatibility with VEIKK, Wacom, Huion, and XP-Pen graphic tablets
(Express Keys, Dial wheels, and Stylus barrel buttons) while letting the user rebind any
shortcut directly by pressing their tablet key or keyboard combo:

- Default preset (`veikk_csp`) works out-of-the-box with VEIKK / Clip Studio Paint hotkeys:
  Space (Pan), I / Hold Alt (Eyedropper), Ctrl+Z (Undo), Ctrl+Shift+Z / Ctrl+Y (Redo),
  L / M (Lasso), [ / ] (Pen Size), Ctrl+[ / Ctrl+] (Rotate Canvas 15°), Ctrl+` (Reset Display),
  Ctrl+= / Ctrl+Num+ (Zoom In), Ctrl+- / Ctrl+Num- (Zoom Out), Ctrl+0 (Fit), Ctrl+Alt+0 (100%),
  Ctrl+S (Save), B (Pulpen), P (Pensil), F (Fountain), H (Stabilo), E (Penghapus), X (Pen/Erase),
  T (Teks), C / Shift+I (Panel Pena & Warna).
- Hardware controls for Dial/Wheel mode, Hold-Alt (Stylus Button 1), and Right-Click / Stylus Button 2.
- Live Pen Tablet Tester banner inside `PenTabletShortcutsDialog` so every Express Key and Dial
  step can be verified immediately.
"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QKeySequence
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from settings_store import SettingsStore


# ---------------------------------------------------------------------------
# Shortcut Action Metadata & Presets (Pure Python — Qt-free logic testable!)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ShortcutActionSpec:
    action_id: str
    category: str       # "tools" | "brush" | "view" | "edit"
    label: str
    description: str


CATEGORY_LABELS: dict[str, str] = {
    "all": "Semua",
    "tools": "Alat",
    "brush": "Ukuran & Warna",
    "view": "Tampilan & Kanvas",
    "edit": "Edit & Halaman",
}

PRESET_LABELS: dict[str, str] = {
    "veikk_csp": "VEIKK / Clip Studio (Default)",
    "photoshop": "Photoshop / Wacom",
    "minimal": "Velvet Ringkas",
}

WHEEL_MODE_OPTIONS: list[tuple[str, str]] = [
    ("scroll_ctrl_zoom", "Scroll Halaman (Ctrl+Wheel = Zoom)"),
    ("zoom", "Zoom Kanvas Langsung (Dial / Wheel)"),
    ("brush_size", "Ubah Ukuran Pena / Penghapus (Dial / Wheel)"),
]

ALT_HOLD_OPTIONS: list[tuple[str, str]] = [
    ("eyedropper", "Pipet Warna / Eyedropper"),
    ("pan", "Geser Kanvas (Hand Pan)"),
    ("eraser_stroke", "Penghapus Coretan Sementara"),
    ("eraser_area", "Penghapus Area Sementara"),
    ("none", "Nonaktif"),
]

RIGHT_CLICK_OPTIONS: list[tuple[str, str]] = [
    ("pan", "Geser Kanvas (Hand Pan)"),
    ("eraser_stroke", "Tahan untuk Hapus Coretan"),
    ("eraser_area", "Tahan untuk Hapus Area"),
    ("pen_erase_toggle", "Tukar Pena ↔ Penghapus (Pen/Erase)"),
    ("eyedropper", "Pipet Warna (Eyedropper)"),
]

SHORTCUT_ACTIONS: tuple[ShortcutActionSpec, ...] = (
    # --- Tools ---
    ShortcutActionSpec("tool_ballpoint", "tools", "Pulpen (Ballpoint / Brush)", "Aktifkan pena pulpen halus"),
    ShortcutActionSpec("tool_fountain", "tools", "Fountain Pen", "Aktifkan pena kaligrafi sensitif tekanan"),
    ShortcutActionSpec("tool_pencil", "tools", "Pensil (Sketch)", "Aktifkan pensil bertekstur sensitif kemiringan"),
    ShortcutActionSpec("tool_highlighter", "tools", "Stabilo (Highlighter)", "Aktifkan stabilo transparan untuk catatan & PDF"),
    ShortcutActionSpec("tool_eraser_toggle", "tools", "Penghapus (Coretan / Area)", "Aktifkan penghapus atau ganti mode coretan/area"),
    ShortcutActionSpec("tool_pen_eraser_swap", "tools", "Tukar Pena ↔ Penghapus", "Cepat bolak-balik antara pena terakhir dan penghapus"),
    ShortcutActionSpec("tool_lasso", "tools", "Lasso / Seleksi", "Lingkari coretan untuk geser, ubah ukuran, atau ganti warna"),
    ShortcutActionSpec("tool_text", "tools", "Kotak Teks", "Klik kanvas untuk menyisipkan kotak teks"),
    ShortcutActionSpec("tool_eyedropper", "tools", "Pipet Warna (Eyedropper)", "Ambil warna langsung dari coretan, gambar, atau PDF"),
    ShortcutActionSpec("tool_hand", "tools", "Geser Kanvas (Hand)", "Mode tangan (tahan Spasi juga selalu bisa untuk pan)"),

    # --- Brush & Color ---
    ShortcutActionSpec("brush_size_dec", "brush", "Perkecil Ukuran Pena / Hapus", "Kurangi ketebalan alat aktif (VEIKK K9)"),
    ShortcutActionSpec("brush_size_inc", "brush", "Perbesar Ukuran Pena / Hapus", "Tambah ketebalan alat aktif (VEIKK K10)"),
    ShortcutActionSpec("toggle_pen_popover", "brush", "Buka / Tutup Panel Pena & Warna", "Buka pengaturan pena, stabilizer & HSV Color Picker"),
    ShortcutActionSpec("cycle_quick_color", "brush", "Ganti Warna Cepat", "Berpindah ke warna cepat berikutnya di toolbar"),
    ShortcutActionSpec("toggle_auto_shape", "brush", "Toggle Auto-Shape", "Aktif/nonaktifkan Hold-to-Snap bentuk otomatis"),

    # --- View & Canvas (matches Clip Studio Paint / VEIKK Dial) ---
    ShortcutActionSpec("rotate_left", "view", "Putar Kanvas Kiri (-15°)", "Putar tampilan kanvas berlawanan arah jarum jam (VEIKK K7/Dial)"),
    ShortcutActionSpec("rotate_right", "view", "Putar Kanvas Kanan (+15°)", "Putar tampilan kanvas searah jarum jam (VEIKK K8/Dial)"),
    ShortcutActionSpec("zoom_in", "view", "Zoom In (Perbesar)", "Perbesar tampilan kanvas dengan animasi 120Hz"),
    ShortcutActionSpec("zoom_out", "view", "Zoom Out (Perkecil)", "Perkecil tampilan kanvas dengan animasi 120Hz"),
    ShortcutActionSpec("zoom_100", "view", "Zoom 100%", "Atur skala tampilan kanvas tepat ke 100%"),
    ShortcutActionSpec("zoom_200", "view", "Zoom 200%", "Perbesar cepat ke skala 200%"),
    ShortcutActionSpec("fit_screen", "view", "Fit to Screen (Pas Layar)", "Paskan halaman di tengah layar dengan mulus"),
    ShortcutActionSpec("reset_display", "view", "Reset Tampilan (0° + Fit)", "Kembalikan rotasi ke 0° dan paskan halaman ke layar"),

    # --- Edit, File & Pages ---
    ShortcutActionSpec("undo", "edit", "Undo", "Batalkan langkah terakhir (VEIKK K4)"),
    ShortcutActionSpec("redo", "edit", "Redo", "Ulangi langkah yang dibatalkan (VEIKK K3)"),
    ShortcutActionSpec("save_pdf", "edit", "Simpan & Ekspor PDF", "Simpan catatan dan perbarui file PDF sekarang (VEIKK K11)"),
    ShortcutActionSpec("copy_lasso", "edit", "Salin Seleksi Lasso", "Salin coretan/teks/gambar terpilih untuk ditempel ke halaman lain"),
    ShortcutActionSpec("cut_lasso", "edit", "Potong Seleksi Lasso", "Potong coretan/teks/gambar terpilih untuk dipindah ke halaman lain"),
    ShortcutActionSpec("paste_image", "edit", "Tempel Coretan / Gambar (Clipboard)", "Tempel coretan hasil salin/potong antar halaman atau screenshot"),
    ShortcutActionSpec("delete_lasso", "edit", "Hapus Seleksi Lasso", "Hapus coretan/teks yang sedang dipilih Lasso"),
    ShortcutActionSpec("prev_page", "edit", "Halaman Sebelumnya", "Pindah ke halaman sebelumnya"),
    ShortcutActionSpec("next_page", "edit", "Halaman Berikutnya", "Pindah ke halaman berikutnya"),
    ShortcutActionSpec("add_page", "edit", "Tambah Halaman Baru", "Sisipkan halaman baru setelah halaman saat ini"),
    ShortcutActionSpec("toggle_page_strip", "edit", "Buka / Tutup Strip Halaman", "Tampilkan atau sembunyikan navigator halaman"),
    ShortcutActionSpec("toggle_toolbar", "edit", "Lipat / Buka Toolbar", "Mode layar penuh bebas gangguan"),
)

ACTION_BY_ID: dict[str, ShortcutActionSpec] = {a.action_id: a for a in SHORTCUT_ACTIONS}

SHORTCUT_PRESETS: dict[str, dict[str, list[str]]] = {
    "veikk_csp": {
        "tool_ballpoint": ["B"],
        "tool_fountain": ["F"],
        "tool_pencil": ["P"],
        "tool_highlighter": ["H"],
        "tool_eraser_toggle": ["E"],
        "tool_pen_eraser_swap": ["X"],
        "tool_lasso": ["L", "M"],
        "tool_text": ["T"],
        "tool_eyedropper": ["I"],
        "tool_hand": ["Shift+H"],
        "brush_size_dec": ["["],
        "brush_size_inc": ["]"],
        "toggle_pen_popover": ["C", "Shift+I"],
        "cycle_quick_color": ["Shift+C"],
        "toggle_auto_shape": ["Shift+A"],
        "rotate_left": ["Ctrl+["],
        "rotate_right": ["Ctrl+]"],
        "zoom_in": ["Ctrl+=", "Ctrl++"],
        "zoom_out": ["Ctrl+-"],
        "zoom_100": ["Ctrl+Alt+0"],
        "zoom_200": [],
        "fit_screen": ["Ctrl+0"],
        "reset_display": ["Ctrl+`"],
        "undo": ["Ctrl+Z"],
        "redo": ["Ctrl+Shift+Z", "Ctrl+Y"],
        "save_pdf": ["Ctrl+S"],
        "copy_lasso": ["Ctrl+C"],
        "cut_lasso": ["Ctrl+X"],
        "paste_image": ["Ctrl+V"],
        "delete_lasso": ["Delete"],
        "prev_page": ["PgUp"],
        "next_page": ["PgDown"],
        "add_page": ["Ctrl+Shift+N"],
        "toggle_page_strip": ["Shift+P"],
        "toggle_toolbar": ["Tab"],
    },
    "photoshop": {
        "tool_ballpoint": ["B"],
        "tool_fountain": ["Shift+B"],
        "tool_pencil": ["P"],
        "tool_highlighter": ["N"],
        "tool_eraser_toggle": ["E"],
        "tool_pen_eraser_swap": ["X"],
        "tool_lasso": ["L", "M"],
        "tool_text": ["T"],
        "tool_eyedropper": ["I"],
        "tool_hand": ["H"],
        "brush_size_dec": ["["],
        "brush_size_inc": ["]"],
        "toggle_pen_popover": ["F6", "C"],
        "cycle_quick_color": ["Shift+C"],
        "toggle_auto_shape": ["Shift+A"],
        "rotate_left": ["Ctrl+["],
        "rotate_right": ["Ctrl+]"],
        "zoom_in": ["Ctrl+=", "Ctrl++"],
        "zoom_out": ["Ctrl+-"],
        "zoom_100": ["Ctrl+1", "Ctrl+Alt+0"],
        "zoom_200": ["Ctrl+2"],
        "fit_screen": ["Ctrl+0"],
        "reset_display": ["Ctrl+`"],
        "undo": ["Ctrl+Z"],
        "redo": ["Ctrl+Shift+Z", "Ctrl+Y"],
        "save_pdf": ["Ctrl+S"],
        "copy_lasso": ["Ctrl+C"],
        "cut_lasso": ["Ctrl+X"],
        "paste_image": ["Ctrl+V"],
        "delete_lasso": ["Delete", "Backspace"],
        "prev_page": ["PgUp"],
        "next_page": ["PgDown"],
        "add_page": ["Ctrl+Shift+N"],
        "toggle_page_strip": ["F7"],
        "toggle_toolbar": ["Tab"],
    },
    "minimal": {
        "tool_ballpoint": ["1", "B"],
        "tool_fountain": ["2"],
        "tool_pencil": ["3", "P"],
        "tool_highlighter": ["4", "H"],
        "tool_eraser_toggle": ["5", "E"],
        "tool_pen_eraser_swap": ["X"],
        "tool_lasso": ["6", "L"],
        "tool_text": ["7", "T"],
        "tool_eyedropper": ["I"],
        "tool_hand": [],
        "brush_size_dec": ["["],
        "brush_size_inc": ["]"],
        "toggle_pen_popover": ["C"],
        "cycle_quick_color": [],
        "toggle_auto_shape": ["Shift+A"],
        "rotate_left": ["Ctrl+["],
        "rotate_right": ["Ctrl+]"],
        "zoom_in": ["Ctrl+=", "Ctrl++"],
        "zoom_out": ["Ctrl+-"],
        "zoom_100": ["Ctrl+Alt+0"],
        "zoom_200": [],
        "fit_screen": ["Ctrl+0"],
        "reset_display": ["Ctrl+`"],
        "undo": ["Ctrl+Z"],
        "redo": ["Ctrl+Y", "Ctrl+Shift+Z"],
        "save_pdf": ["Ctrl+S"],
        "copy_lasso": ["Ctrl+C"],
        "cut_lasso": ["Ctrl+X"],
        "paste_image": ["Ctrl+V"],
        "delete_lasso": ["Delete"],
        "prev_page": ["PgUp"],
        "next_page": ["PgDown"],
        "add_page": ["Ctrl+Shift+N"],
        "toggle_page_strip": ["Shift+P"],
        "toggle_toolbar": ["Tab"],
    },
}


# ---------------------------------------------------------------------------
# Portable Shortcut Normalization & KeyEvent Matching
# ---------------------------------------------------------------------------
_SPECIAL_KEY_NAMES: dict[int, str] = {
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_BraceLeft): "[",
    int(Qt.Key.Key_BraceRight): "]",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Plus): "+",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Underscore): "-",
    int(Qt.Key.Key_QuoteLeft): "`",
    int(Qt.Key.Key_AsciiTilde): "`",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_Backslash): "\\",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Apostrophe): "'",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Backtab): "Tab",
    int(Qt.Key.Key_Delete): "Delete",
    int(Qt.Key.Key_Backspace): "Backspace",
    int(Qt.Key.Key_PageUp): "PgUp",
    int(Qt.Key.Key_PageDown): "PgDown",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Return): "Return",
    int(Qt.Key.Key_Enter): "Return",
}

_MODIFIER_ONLY_KEYS: frozenset[int] = frozenset({
    int(Qt.Key.Key_Control),
    int(Qt.Key.Key_Shift),
    int(Qt.Key.Key_Alt),
    int(Qt.Key.Key_Meta),
    int(Qt.Key.Key_AltGr),
    int(Qt.Key.Key_CapsLock),
    int(Qt.Key.Key_NumLock),
    int(Qt.Key.Key_ScrollLock),
    int(Qt.Key.Key_unknown),
})

_KEY_ALIASES: dict[str, str] = {
    "pageup": "PgUp",
    "pgup": "PgUp",
    "pagedown": "PgDown",
    "pgdown": "PgDown",
    "del": "Delete",
    "delete": "Delete",
    "bs": "Backspace",
    "backspace": "Backspace",
    "tab": "Tab",
    "return": "Return",
    "enter": "Return",
    "esc": "Esc",
    "escape": "Esc",
    "num+": "+",
    "num-": "-",
    "plus": "+",
    "minus": "-",
    "equal": "=",
    "backtick": "`",
    "grave": "`",
    "quoteleft": "`",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "home": "Home",
    "end": "End",
}


def normalize_shortcut_str(seq: str) -> str:
    """Normalize any shortcut string (`ctrl+shift+z`, `Ctrl+Num+`, `[`) into canonical portable form."""
    raw = str(seq or "").strip()
    if not raw:
        return ""

    # Handle bare "+" or trailing "+" cleanly (e.g., "Ctrl++", "Ctrl+Num+")
    if raw == "+":
        return "+"

    tokens: list[str] = []
    cur = ""
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "+" and cur:
            tokens.append(cur)
            cur = ""
            # Trailing "+" means the literal key is "+" (e.g. "Ctrl++")
            if i == len(raw) - 1:
                tokens.append("+")
                break
            if i + 1 < len(raw) and raw[i + 1] == "+":
                tokens.append("+")
                i += 2
                continue
        else:
            cur += ch
        i += 1
    if cur:
        tokens.append(cur)

    has_ctrl = False
    has_alt = False
    has_shift = False
    key_part = ""

    for idx, tok in enumerate(tokens):
        low = tok.strip().lower()
        is_last = idx == len(tokens) - 1
        if not is_last and low in ("ctrl", "control"):
            has_ctrl = True
        elif not is_last and low in ("alt", "option"):
            has_alt = True
        elif not is_last and low == "shift":
            has_shift = True
        else:
            if low in _KEY_ALIASES:
                key_part = _KEY_ALIASES[low]
            elif low.startswith("num") and len(low) == 4:
                # e.g. Num+ / Num- / Num0
                key_part = _KEY_ALIASES.get(low, low[3].upper())
            elif len(tok) == 1:
                key_part = tok.upper() if tok.isalpha() else tok
            elif low.startswith("f") and low[1:].isdigit():
                key_part = low.upper()
            else:
                key_part = tok.strip()

    if not key_part:
        return ""

    # Shift+"=" is physically "+" on US keyboards; normalize Shift++ -> +
    if key_part == "+" and has_shift and has_ctrl:
        has_shift = False

    parts: list[str] = []
    if has_ctrl:
        parts.append("Ctrl")
    if has_alt:
        parts.append("Alt")
    if has_shift:
        parts.append("Shift")
    parts.append(key_part)
    return "+".join(parts)


def key_event_to_portable(event: QKeyEvent) -> str:
    """Convert a Qt `QKeyEvent` (keyboard OR pen tablet Express Key/Dial) into canonical shortcut string."""
    key = int(event.key())
    if key in _MODIFIER_ONLY_KEYS or key == int(Qt.Key.Key_Space):
        return ""

    mods = event.modifiers()
    has_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
    has_alt = bool(mods & Qt.KeyboardModifier.AltModifier)
    has_shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

    if key in _SPECIAL_KEY_NAMES:
        key_name = _SPECIAL_KEY_NAMES[key]
        # Avoid Shift+Plus when user holds Ctrl+Shift+= (physically '+')
        if key == int(Qt.Key.Key_Plus) and has_ctrl:
            has_shift = False
        # Avoid Shift+[ when Key_BraceLeft already carries Shift
        if key in (int(Qt.Key.Key_BraceLeft), int(Qt.Key.Key_BraceRight), int(Qt.Key.Key_AsciiTilde), int(Qt.Key.Key_Underscore)):
            has_shift = True
    elif int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z):
        key_name = chr(key)
    elif int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
        key_name = chr(key)
    elif int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F12):
        key_name = f"F{key - int(Qt.Key.Key_F1) + 1}"
    else:
        seq = QKeySequence(key).toString(QKeySequence.SequenceFormat.PortableText).strip()
        if not seq:
            return ""
        key_name = seq

    parts: list[str] = []
    if has_ctrl:
        parts.append("Ctrl")
    if has_alt:
        parts.append("Alt")
    if has_shift:
        parts.append("Shift")
    parts.append(key_name)
    return normalize_shortcut_str("+".join(parts))


def resolve_shortcuts(preset: str, overrides: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Return effective normalized action_id -> list[str] shortcut map."""
    base = SHORTCUT_PRESETS.get(preset, SHORTCUT_PRESETS["veikk_csp"])
    result: dict[str, list[str]] = {}
    for spec in SHORTCUT_ACTIONS:
        raw_list = base.get(spec.action_id, [])
        normed = []
        for s in raw_list:
            ns = normalize_shortcut_str(s)
            if ns and ns not in normed:
                normed.append(ns)
        result[spec.action_id] = normed

    if overrides:
        for aid, raw_list in overrides.items():
            if aid not in ACTION_BY_ID:
                continue
            if isinstance(raw_list, str):
                raw_list = [raw_list]
            normed = []
            for s in raw_list:
                ns = normalize_shortcut_str(s)
                if ns and ns not in normed:
                    normed.append(ns)
            result[aid] = normed[:2]
    return result


def build_reverse_lookup(effective_map: dict[str, list[str]]) -> dict[str, str]:
    """Build normalized_shortcut -> action_id fast lookup table."""
    rev: dict[str, str] = {}
    for aid, seqs in effective_map.items():
        for s in seqs:
            ns = normalize_shortcut_str(s)
            if ns and ns not in rev:
                rev[ns] = aid
    return rev


def match_shortcut_action(portable_seq: str, effective_map: dict[str, list[str]]) -> str | None:
    """Resolve a canonical shortcut string to its bound action_id (with keypad `+`/`=` resilience)."""
    ns = normalize_shortcut_str(portable_seq)
    if not ns:
        return None
    rev = build_reverse_lookup(effective_map)
    if ns in rev:
        return rev[ns]
    # Seamless fallback: Ctrl++ matches Ctrl+= if user only bound one of them
    if ns == "Ctrl++" and "Ctrl+=" in rev:
        return rev["Ctrl+="]
    if ns == "Ctrl+=" and "Ctrl++" in rev:
        return rev["Ctrl++"]
    return None


def format_shortcut_badge(seqs: list[str]) -> str:
    if not seqs:
        return "—"
    return "  /  ".join(seqs)


# ---------------------------------------------------------------------------
# Pen Tablet & Keyboard Shortcut Customizer Dialog (CSP / VEIKK Inspired)
# ---------------------------------------------------------------------------
class PenTabletShortcutsDialog(QDialog):
    """Interactive Pen Tablet & Keyboard Shortcut Settings Dialog with Live Key Recorder."""

    shortcuts_applied = pyqtSignal()

    def __init__(self, settings: SettingsStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Shortcut Pen Tablet & Keyboard — Velvet Notes")
        self.setMinimumSize(780, 620)
        self.resize(840, 670)

        self._preset: str = str(settings["velvet_notes_shortcut_preset"] or "veikk_csp")
        self._effective: dict[str, list[str]] = resolve_shortcuts(
            self._preset, settings["velvet_notes_shortcuts"]
        )
        self._category: str = "all"
        self._recording: tuple[str, int] | None = None  # (action_id, slot_idx 0 or 1)
        self._row_actions: list[str] = []

        self._build_ui()
        self._populate_table()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        # Header + Preset selector
        head = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        hdr = QLabel("Shortcut Pen Tablet & Keyboard")
        hdr.setObjectName("heading")
        sub = QLabel(
            "Kompatibel langsung dengan VEIKK, Wacom, Huion, & XP-Pen. "
            "Klik slot shortcut lalu tekan tombol Express Key / Dial / Keyboard untuk merekam."
        )
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        title_col.addWidget(hdr)
        title_col.addWidget(sub)
        head.addLayout(title_col, 1)

        preset_col = QVBoxLayout()
        preset_col.setSpacing(3)
        lbl_p = QLabel("Preset:")
        lbl_p.setObjectName("muted")
        self.cmb_preset = QComboBox()
        for key, label in PRESET_LABELS.items():
            self.cmb_preset.addItem(label, key)
        p_idx = max(0, self.cmb_preset.findData(self._preset))
        self.cmb_preset.setCurrentIndex(p_idx)
        self.cmb_preset.currentIndexChanged.connect(self._on_preset_changed)
        preset_col.addWidget(lbl_p)
        preset_col.addWidget(self.cmb_preset)
        head.addLayout(preset_col)
        lay.addLayout(head)

        # Pen Tablet Hardware Controls Panel (Dial/Wheel + Stylus Buttons 1 & 2)
        hw_frame = QFrame()
        hw_frame.setStyleSheet("""
            QFrame {
                background: #071D4E;
                border: 1.5px solid #14428A;
                border-radius: 12px;
            }
            QLabel { background: transparent; border: none; color: #DCEEFF; font-size: 11.5px; font-weight: 700; }
        """)
        hw_lay = QHBoxLayout(hw_frame)
        hw_lay.setContentsMargins(12, 10, 12, 10)
        hw_lay.setSpacing(12)

        def _combo_col(title: str, options: list[tuple[str, str]], cur_val: str) -> QComboBox:
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(QLabel(title))
            cb = QComboBox()
            for val, lbl in options:
                cb.addItem(lbl, val)
            idx = max(0, cb.findData(cur_val))
            cb.setCurrentIndex(idx)
            col.addWidget(cb)
            hw_lay.addLayout(col, 1)
            return cb

        self.cmb_wheel = _combo_col("Mode Dial / Wheel (D0)", WHEEL_MODE_OPTIONS, str(self.settings["velvet_notes_wheel_mode"]))
        self.cmb_alt = _combo_col("Tahan Alt / Tombol Pena 1", ALT_HOLD_OPTIONS, str(self.settings["velvet_notes_alt_hold_action"]))
        self.cmb_rclick = _combo_col("Klik Kanan / Tombol Pena 2", RIGHT_CLICK_OPTIONS, str(self.settings["velvet_notes_right_click_action"]))
        lay.addWidget(hw_frame)

        # Live Pen Tablet Input Tester Banner
        self._tester_banner = QFrame()
        self._tester_banner.setStyleSheet("""
            QFrame {
                background: #041029;
                border: 1.5px solid #16CFFB;
                border-radius: 10px;
            }
            QLabel { background: transparent; border: none; }
        """)
        tb_lay = QHBoxLayout(self._tester_banner)
        tb_lay.setContentsMargins(12, 7, 12, 7)
        self._lbl_tester = QLabel(
            "Tes Langsung Pen Tablet: Tekan tombol Express Key (K1–K12), putar Dial, atau keyboard untuk cek deteksi."
        )
        self._lbl_tester.setStyleSheet("color: #77FEFC; font-weight: 700; font-size: 12px;")
        tb_lay.addWidget(self._lbl_tester, 1)
        self.btn_cancel_rec = QPushButton("Batal Rekam (Esc)")
        self.btn_cancel_rec.setVisible(False)
        self.btn_cancel_rec.clicked.connect(self._cancel_recording)
        tb_lay.addWidget(self.btn_cancel_rec)
        lay.addWidget(self._tester_banner)

        # Category Filter Pills + Search Box
        filt_row = QHBoxLayout()
        filt_row.setSpacing(6)
        self._cat_btns: dict[str, QPushButton] = {}
        for cat_key, cat_lbl in CATEGORY_LABELS.items():
            b = QPushButton(cat_lbl.replace("&", "&&"))
            b.setCheckable(True)
            b.setChecked(cat_key == "all")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet("""
                QPushButton {
                    background: #0B296B; color: #DCEEFF; border: 1px solid #14428A;
                    border-radius: 11px; padding: 5px 11px; font-size: 11.5px; font-weight: 600;
                }
                QPushButton:hover { border-color: #2EA9E8; background: #10378C; }
                QPushButton:checked { background: #16CFFB; color: #041029; border-color: #77FEFC; font-weight: 800; }
            """)
            b.clicked.connect(lambda _=False, k=cat_key: self._select_category(k))
            self._cat_btns[cat_key] = b
            filt_row.addWidget(b)

        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("Cari aksi atau shortcut (mis. Rotate, Zoom, Ctrl+[)…")
        self.edit_search.textChanged.connect(lambda _t: self._populate_table())
        filt_row.addWidget(self.edit_search, 1)
        lay.addLayout(filt_row)

        # Shortcut Mapping Table (CSP-style clean grid with Primary & Secondary columns)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Aksi / Fitur", "Utama (Klik untuk Rekam)", "Alternatif", "Hapus"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background: #041029;
                color: #F0FAFF;
                border: 1px solid #14428A;
                border-radius: 10px;
                gridline-color: #0E2E6D;
                font-size: 12px;
            }
            QHeaderView::section {
                background: #071D4E;
                color: #77FEFC;
                font-weight: 800;
                padding: 7px 10px;
                border: none;
                border-bottom: 1.5px solid #14428A;
            }
            QTableWidget::item {
                padding: 6px 8px;
            }
            QTableWidget::item:selected {
                background: rgba(22, 207, 251, 34);
                color: #FFFFFF;
            }
        """)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 175)
        self.table.setColumnWidth(2, 155)
        self.table.setColumnWidth(3, 62)
        self.table.cellClicked.connect(self._on_cell_clicked)
        lay.addWidget(self.table, 1)

        # Footnote hint for Space & Stylus Tail Eraser
        note_lbl = QLabel(
            "Tip: Tahan Spasi selalu aktif untuk Geser Kanvas (Pan), dan tombol Pen/Erase bawaan stylus VEIKK/Wacom otomatis dikenali Windows Ink."
        )
        note_lbl.setObjectName("muted")
        note_lbl.setWordWrap(True)
        lay.addWidget(note_lbl)

        # Bottom Action Row
        btns = QHBoxLayout()
        self.btn_reset = QPushButton("Reset ke Default Preset")
        self.btn_reset.clicked.connect(self._reset_to_preset)
        btns.addWidget(self.btn_reset)
        btns.addStretch(1)
        btn_cancel = QPushButton("Batal")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Simpan && Terapkan")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(self._save_and_accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

    def _select_category(self, cat_key: str) -> None:
        self._category = cat_key
        for k, b in self._cat_btns.items():
            b.setChecked(k == cat_key)
        self._cancel_recording()
        self._populate_table()

    def _on_preset_changed(self) -> None:
        preset_key = str(self.cmb_preset.currentData() or "veikk_csp")
        self._preset = preset_key
        self._effective = resolve_shortcuts(preset_key, None)
        self._cancel_recording()
        self._populate_table()
        self._lbl_tester.setText(f"Preset '{PRESET_LABELS.get(preset_key, preset_key)}' dimuat. Klik Simpan untuk menerapkan.")

    def _reset_to_preset(self) -> None:
        self._effective = resolve_shortcuts(self._preset, None)
        self._cancel_recording()
        self._populate_table()
        self._lbl_tester.setText("Shortcut dikembalikan ke default preset.")

    def _populate_table(self) -> None:
        needle = self.edit_search.text().strip().lower()
        visible_specs: list[ShortcutActionSpec] = []
        for spec in SHORTCUT_ACTIONS:
            if self._category != "all" and spec.category != self._category:
                continue
            seqs = self._effective.get(spec.action_id, [])
            if needle:
                hay = f"{spec.label} {spec.description} {' '.join(seqs)}".lower()
                if needle not in hay:
                    continue
            visible_specs.append(spec)

        self._row_actions = [s.action_id for s in visible_specs]
        self.table.setRowCount(len(visible_specs))

        for row, spec in enumerate(visible_specs):
            self.table.setRowHeight(row, 38)
            seqs = self._effective.get(spec.action_id, [])
            s0 = seqs[0] if len(seqs) > 0 else ""
            s1 = seqs[1] if len(seqs) > 1 else ""

            it_name = QTableWidgetItem(f"{spec.label}")
            it_name.setToolTip(spec.description)
            self.table.setItem(row, 0, it_name)

            for slot, text in ((0, s0), (1, s1)):
                is_rec = self._recording == (spec.action_id, slot)
                disp = "● Tekan Tombol..." if is_rec else (text or "—")
                it = QTableWidgetItem(disp)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if is_rec:
                    it.setBackground(Qt.GlobalColor.cyan)
                    it.setForeground(Qt.GlobalColor.black)
                elif text:
                    it.setForeground(Qt.GlobalColor.white)
                else:
                    it.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(row, slot + 1, it)

            btn_clr = QPushButton("✕")
            btn_clr.setToolTip("Kosongkan shortcut untuk aksi ini")
            btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_clr.setStyleSheet("""
                QPushButton { background: transparent; color: #FF4D6D; border: none; font-weight: 800; }
                QPushButton:hover { background: rgba(255, 30, 66, 40); border-radius: 6px; }
            """)
            btn_clr.clicked.connect(lambda _=False, aid=spec.action_id: self._clear_action(aid))
            self.table.setCellWidget(row, 3, btn_clr)

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if row < 0 or row >= len(self._row_actions):
            return
        if col in (1, 2):
            aid = self._row_actions[row]
            self.start_recording(aid, col - 1)

    def start_recording(self, action_id: str, slot: int = 0) -> None:
        self._recording = (action_id, max(0, min(1, int(slot))))
        self.edit_search.clearFocus()
        self.setFocus()
        spec = ACTION_BY_ID.get(action_id)
        slot_lbl = "Utama" if slot == 0 else "Alternatif"
        self._lbl_tester.setText(
            f"MEREKAM [{spec.label if spec else action_id} — {slot_lbl}]: Tekan tombol Pen Tablet / Keyboard sekarang… (Esc batal)"
        )
        self.btn_cancel_rec.setVisible(True)
        self._populate_table()

    def _cancel_recording(self) -> None:
        if self._recording is not None:
            self._recording = None
            self.btn_cancel_rec.setVisible(False)
            self._populate_table()

    def _clear_action(self, action_id: str) -> None:
        self._effective[action_id] = []
        self._cancel_recording()
        self._populate_table()
        spec = ACTION_BY_ID.get(action_id)
        self._lbl_tester.setText(f"Shortcut untuk '{spec.label if spec else action_id}' dikosongkan.")

    def assign_recorded_shortcut(self, action_id: str, slot: int, portable_seq: str) -> None:
        """Bind `portable_seq` into `(action_id, slot)` and remove any duplicate binding cleanly."""
        ns = normalize_shortcut_str(portable_seq)
        if not ns or action_id not in self._effective:
            return
        # Remove conflict from any other action
        conflict_label = ""
        for other_id, seqs in self._effective.items():
            if other_id != action_id and ns in seqs:
                self._effective[other_id] = [x for x in seqs if x != ns]
                conflict_label = ACTION_BY_ID[other_id].label

        cur = list(self._effective.get(action_id, []))
        if ns in cur:
            cur.remove(ns)
        if slot == 0:
            if cur:
                cur[0] = ns
            else:
                cur = [ns]
        else:
            if not cur:
                cur = [ns]
            elif len(cur) == 1:
                cur.append(ns)
            else:
                cur[1] = ns
        self._effective[action_id] = cur[:2]
        self._recording = None
        self.btn_cancel_rec.setVisible(False)
        self._populate_table()

        spec = ACTION_BY_ID[action_id]
        extra = f" (dipindahkan dari '{conflict_label}')" if conflict_label else ""
        self._lbl_tester.setText(f"Terpasang: {ns}  →  {spec.label}{extra}")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Don't steal typing while user is actively typing in the search bar (unless recording!)
        if self.edit_search.hasFocus() and self._recording is None:
            super().keyPressEvent(event)
            return

        if event.key() == Qt.Key.Key_Escape:
            if self._recording is not None:
                self._cancel_recording()
                self._lbl_tester.setText("Perekaman dibatalkan.")
                event.accept()
                return
            super().keyPressEvent(event)
            return

        if event.key() == Qt.Key.Key_Space and self._recording is None:
            self._lbl_tester.setText("Terdeteksi: Space  →  Geser Kanvas (Hand Pan — tahan Spasi)")
            event.accept()
            return

        if event.key() == Qt.Key.Key_Alt and self._recording is None:
            alt_lbl = self.cmb_alt.currentText()
            self._lbl_tester.setText(f"Terdeteksi: Alt (Tombol Pena 1)  →  {alt_lbl}")
            event.accept()
            return

        portable = key_event_to_portable(event)
        if not portable:
            return

        if self._recording is not None:
            aid, slot = self._recording
            self.assign_recorded_shortcut(aid, slot, portable)
            event.accept()
            return

        # Live Pen Tablet Key Tester mode
        matched_id = match_shortcut_action(portable, self._effective)
        if matched_id and matched_id in ACTION_BY_ID:
            self._lbl_tester.setText(f"Terdeteksi: {portable}  →  {ACTION_BY_ID[matched_id].label}")
        else:
            self._lbl_tester.setText(f"Terdeteksi: {portable}  (belum dipetakan — klik baris tabel untuk memasang)")
        event.accept()

    def _save_and_accept(self) -> None:
        base = resolve_shortcuts(self._preset, None)
        overrides: dict[str, list[str]] = {}
        for aid, seqs in self._effective.items():
            if seqs != base.get(aid, []):
                overrides[aid] = list(seqs)

        self.settings.set(
            velvet_notes_shortcut_preset=self._preset,
            velvet_notes_shortcuts=overrides,
            velvet_notes_wheel_mode=str(self.cmb_wheel.currentData() or "scroll_ctrl_zoom"),
            velvet_notes_alt_hold_action=str(self.cmb_alt.currentData() or "eyedropper"),
            velvet_notes_right_click_action=str(self.cmb_rclick.currentData() or "pan"),
        )
        self.shortcuts_applied.emit()
        self.accept()
