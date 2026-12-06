# -*- coding: utf-8 -*-
"""Filesystem scanner, academic hierarchy detector, and multi-format text extractor (Qt-free).

Designed to mount existing Windows college folders (e.g. `D:\\Kuliah\\Semester_3\\JarKom`)
in-place without forcing migration:
  * Auto-detects Semesters (`Semester 1`, `Semester 2`, `Semester_3`, `Sem 4`) + Roman numerals
  * Auto-detects Course folders inside each Semester (`AI`, `Basis Data`, `JarKom`, `OS`, ...)
  * Auto-flags Admin & Essential files (`KRS`, `KUTS`, `KTP`, `CV`, `Jadwal`, `Beasiswa`, `RPKPS`)
  * Extracts searchable text from Markdown, plain text, source code, PDF (`pypdf`), and
    Office Open XML (`.docx`, `.pptx`, `.xlsx`) using pure Python stdlib (`zipfile` + XML)
  * Safely skips executables (`*.exe`), temp files (`~$*`), and huge/corrupt/0-byte files.
"""
from __future__ import annotations

import fnmatch
import logging
import os
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from settings_store import DEFAULT_IGNORE_PATTERNS
from vault_db import VaultDB

log = logging.getLogger("velvet.indexer")

MAX_TEXT_CHARS = 48_000          # cap per-file indexed text so SQLite stays lean & fast
MAX_EXTRACT_BYTES = 25 * 1024 * 1024  # skip text extraction on >25 MB docs
MAX_XML_UNCOMPRESSED = 12 * 1024 * 1024

TEXT_EXTENSIONS: frozenset[str] = frozenset({
    ".md", ".markdown", ".txt", ".rst", ".csv", ".tsv", ".log",
    ".py", ".c", ".cpp", ".cc", ".h", ".hpp", ".cs", ".java", ".kt",
    ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".css", ".scss",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sql", ".sh", ".bat", ".ps1", ".tex",
    ".glsl", ".vert", ".frag", ".geom", ".comp", ".hlsl", ".wgsl",
})
IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})
OFFICE_EXTENSIONS: frozenset[str] = frozenset({".docx", ".pptx", ".xlsx"})
NOTE_EXTENSIONS: frozenset[str] = frozenset({".md", ".markdown", ".txt"})

# Study-focused extension sets (tailored for CS students who want PDFs/Docs/PPTs without coding clutter!)
STRICT_ACADEMIC_EXTENSIONS: frozenset[str] = frozenset({
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".odt", ".odp", ".rtf",
})
ACADEMIC_DOC_EXTENSIONS: frozenset[str] = (
    STRICT_ACADEMIC_EXTENSIONS
    | frozenset({".xlsx", ".xls", ".ods"})
    | IMAGE_EXTENSIONS
)

_CODE_PROJECT_MARKER_FILES: frozenset[str] = frozenset({
    "cmakelists.txt",
    "makefile",
    "gnumakefile",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "meson.build",
    "composer.json",
    "pubspec.yaml",
    "glad.c",
})
_CODE_PROJECT_MARKER_DIRS: frozenset[str] = frozenset({
    ".git",
    ".vs",
    "venv",
    ".venv",
    "node_modules",
    "__pycache__",
})
_CODE_PROJECT_MARKER_EXTS: frozenset[str] = frozenset({
    ".sln",
    ".vcxproj",
    ".csproj",
    ".xcodeproj",
    ".pro",
})

_SEMESTER_RE = re.compile(r"^(?:semester|sem|smt)[\s_\-]*(\d{1,2})\b", re.IGNORECASE)
_ADMIN_KEYWORDS: tuple[str, ...] = (
    "krs", "kartu rencana studi", "kuts", "kuas", "kartu ujian",
    "ktp", "cv", "resume", "jadwal", "beasiswa", "rapot", "rapor",
    "transkrip", "surat", "rpkps", "silabus", "sertifikat", "ijazah", "ktm",
)
_ROMAN_NUMERALS: tuple[tuple[int, str], ...] = (
    (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
)


def to_roman(num: int) -> str:
    """Convert small positive semester integers (1..20) to Persona-style Roman numerals."""
    n = int(num)
    if n <= 0 or n > 39:
        return ""
    out: list[str] = []
    for val, sym in _ROMAN_NUMERALS:
        while n >= val:
            out.append(sym)
            n -= val
    return "".join(out)


def is_ignored_path(rel_posix: str, ignore_patterns: list[str] | tuple[str, ...] | None = None) -> bool:
    """Return True if any path component or filename matches an ignore pattern."""
    patterns = ignore_patterns if ignore_patterns is not None else DEFAULT_IGNORE_PATTERNS
    parts = [p for p in rel_posix.strip("/").split("/") if p]
    if not parts:
        return False
    fname = parts[-1]
    for pat in patterns:
        p = pat.strip()
        if not p:
            continue
        p_low = p.lower()
        if fnmatch.fnmatch(fname.lower(), p_low):
            return True
        for seg in parts:
            if fnmatch.fnmatch(seg.lower(), p_low):
                return True
    return False


def is_code_project_dir(dir_path: Path) -> bool:
    """Return True if `dir_path` looks like a software/OpenGL/Python/Web repository or IDE project."""
    try:
        with os.scandir(dir_path) as it:
            for entry in it:
                low = entry.name.lower()
                if entry.is_dir(follow_symlinks=False):
                    if low in _CODE_PROJECT_MARKER_DIRS:
                        return True
                else:
                    if low in _CODE_PROJECT_MARKER_FILES:
                        return True
                    for ext in _CODE_PROJECT_MARKER_EXTS:
                        if low.endswith(ext):
                            return True
    except OSError:
        return False
    return False


def should_include_file(
    rel_posix: str,
    ext: str,
    *,
    profile: str = "academic_docs",
    notes_inbox_folder: str = "Velvet Notes",
    in_code_project: bool = False,
) -> bool:
    """Decide whether a file should be indexed under the active CS-friendly filter profile.

    Profiles:
      * `academic_docs` (default): PDF, Word, PPT, Excel & Images (outside code repos) + user notes
        created inside `notes_inbox_folder` (`Velvet Notes`). Inside detected code projects, ONLY
        strict study docs (PDF, Word, PPT) are included so reports aren't missed while OpenGL/Python
        source, shaders, textures, and repo README.md files stay completely out of the way.
      * `strict_docs`: Strictly PDF, Word, PPT + user notes inside `notes_inbox_folder`.
      * `all_files`: Include every non-ignored file (including code & all `.md` files).
    """
    prof = (profile or "academic_docs").strip().lower()
    if prof == "all_files":
        return True

    e = (ext or "").lower()
    inbox = (notes_inbox_folder or "Velvet Notes").replace("\\", "/").strip("/").lower()
    low_rel = (rel_posix or "").replace("\\", "/").strip("/").lower()
    if inbox and low_rel.startswith(inbox + "/") and e in NOTE_EXTENSIONS:
        return True

    if prof == "strict_docs":
        return e in STRICT_ACADEMIC_EXTENSIONS

    # Default: `academic_docs`
    if in_code_project:
        return e in STRICT_ACADEMIC_EXTENSIONS
    return e in ACADEMIC_DOC_EXTENSIONS


def detect_academic_metadata(rel_posix: str) -> tuple[str, int, str, bool]:
    """Infer `(semester_label, semester_num, course_name, is_admin)` from relative POSIX path.

    Examples matching real user folder layout:
      * `Semester_3/JarKom/Modul_1.pdf` -> `("Semester 3", 3, "JarKom", False)`
      * `Semester 1/Basis Data/ERD.md`  -> `("Semester 1", 1, "Basis Data", False)`
      * `Semester_3/Kartu Rencana Studi.pdf` -> `("Semester 3", 3, "", True)`
      * `KTP Ataya Fiqri Risqullah.pdf` -> `("", 0, "", True)`
      * `Beasiswa Jardine/Essay.docx`   -> `("", 0, "", True)`
    """
    parts = [p for p in rel_posix.strip("/").split("/") if p]
    dirs = parts[:-1]
    fname = parts[-1] if parts else ""

    semester = ""
    semester_num = 0
    course = ""
    for idx, folder in enumerate(dirs):
        m = _SEMESTER_RE.match(folder.strip())
        if m:
            semester_num = int(m.group(1))
            semester = f"Semester {semester_num}"
            if idx + 1 < len(dirs):
                course = dirs[idx + 1].strip()
            break

    low_path = rel_posix.lower()
    low_name = fname.lower()
    is_admin = any(
        re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low_name)
        or (kw in ("beasiswa", "rpkps") and kw in low_path)
        for kw in _ADMIN_KEYWORDS
    )
    return semester, semester_num, course, is_admin


ARCHIVE_EXTENSIONS: frozenset[str] = frozenset({".zip", ".rar", ".7z", ".tar", ".gz"})
SLIDE_EXTENSIONS: frozenset[str] = frozenset({".ppt", ".pptx", ".key"})
SPREADSHEET_EXTENSIONS: frozenset[str] = frozenset({".xlsx", ".xls", ".csv", ".tsv", ".ods"})
DOCUMENT_EXTENSIONS: frozenset[str] = frozenset({".doc", ".docx", ".odt", ".rtf"})
MEDIA_EXTENSIONS: frozenset[str] = IMAGE_EXTENSIONS | frozenset({".svg", ".mp4", ".mkv", ".mov", ".mp3", ".wav"})

SMART_CATEGORIES: tuple[str, ...] = (
    "Academic & Courses",
    "Admin & Essentials",
    "Notes & Study",
    "Slides & PDFs",
    "Spreadsheets & Docs",
    "Code & Projects",
    "Media & Assets",
    "Archives & Other",
)

MESSY_FOLDER_NAMES: frozenset[str] = frozenset({
    "malas mode",
    "misc",
    "other",
    "others",
    "unsorted",
    "temp",
    "tmp",
    "new folder",
    "new folder (2)",
    "downloads",
    "download",
    "random",
    "lainnya",
    "campur",
    "sementara",
    "inbox",
    "dump",
    "berantakan",
})


def classify_doc_kind(ext: str) -> str:
    e = (ext or "").lower()
    if e in NOTE_EXTENSIONS:
        return "note"
    if e == ".pdf":
        return "pdf"
    if e in OFFICE_EXTENSIONS or e in SLIDE_EXTENSIONS or e in SPREADSHEET_EXTENSIONS or e in DOCUMENT_EXTENSIONS:
        return "office"
    if e in IMAGE_EXTENSIONS:
        return "image"
    if e in TEXT_EXTENSIONS:
        return "code"
    return "file"


def is_messy_location(folder_rel: str, semester: str, course: str, is_admin: bool) -> bool:
    """Return True if a file sits in vault root or a dump folder (`malas mode`, `misc`, etc.) without clean home."""
    clean_f = (folder_rel or "").strip("/")
    if not clean_f:
        return True
    parts = [p.strip().lower() for p in clean_f.split("/") if p.strip()]
    if any(p in MESSY_FOLDER_NAMES for p in parts):
        return True
    if semester and not course and not is_admin:
        return True
    if is_admin and parts[0] not in ("admin & essentials", "00_admin", "admin", "beasiswa jardine") and not parts[0].startswith("beasiswa"):
        return True
    return False


def classify_smart_category(
    rel_posix: str,
    ext: str,
    *,
    semester: str = "",
    course: str = "",
    is_admin: bool = False,
) -> str:
    """Assign a human-friendly Smart Category to any file for effortless grouped exploration."""
    e = (ext or "").lower()
    if is_admin:
        return "Admin & Essentials"
    if course and course.strip().lower() not in MESSY_FOLDER_NAMES:
        return "Academic & Courses"
    if e in NOTE_EXTENSIONS:
        return "Notes & Study"
    if e == ".pdf" or e in SLIDE_EXTENSIONS:
        return "Slides & PDFs"
    if e in SPREADSHEET_EXTENSIONS or e in DOCUMENT_EXTENSIONS or e in OFFICE_EXTENSIONS:
        return "Spreadsheets & Docs"
    if e in TEXT_EXTENSIONS:
        return "Code & Projects"
    if e in MEDIA_EXTENSIONS:
        return "Media & Assets"
    if semester:
        return "Academic & Courses"
    return "Archives & Other"


def extract_file_text(path: Path, *, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Safely extract searchable text from Markdown, code, PDF, DOCX, PPTX, or XLSX.

    Never raises on corrupt, encrypted, 0-byte, or oversized files.
    """
    try:
        st = path.stat()
    except OSError:
        return ""
    if st.st_size <= 0 or st.st_size > MAX_EXTRACT_BYTES:
        return ""

    cap = max(256, min(MAX_TEXT_CHARS, int(max_chars)))
    ext = path.suffix.lower()
    if ext in TEXT_EXTENSIONS:
        return _extract_plain_text(path)[:cap]
    if ext == ".pdf":
        return _extract_pdf_text(path)[:cap]
    if ext == ".docx":
        return _extract_docx_text(path)[:cap]
    if ext == ".pptx":
        return _extract_pptx_text(path)[:cap]
    if ext == ".xlsx":
        return _extract_xlsx_text(path)[:cap]
    return ""


def _extract_plain_text(path: Path) -> str:
    try:
        raw = path.read_bytes()[: MAX_TEXT_CHARS * 3]
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                return raw.decode(enc)[:MAX_TEXT_CHARS]
            except UnicodeDecodeError:
                continue
    except OSError:
        pass
    return ""


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # optional-safe import
    except Exception:
        return ""
    try:
        with open(path, "rb") as fh:
            reader = PdfReader(fh, strict=False)
            if getattr(reader, "is_encrypted", False):
                try:
                    reader.decrypt("")
                except Exception:
                    return ""
            chunks: list[str] = []
            total = 0
            for page in reader.pages[:120]:
                txt = (page.extract_text() or "").strip()
                if txt:
                    chunks.append(txt)
                    total += len(txt) + 1
                    if total >= MAX_TEXT_CHARS:
                        break
            return "\n".join(chunks)[:MAX_TEXT_CHARS]
    except Exception as exc:
        log.debug("PDF extraction skipped for %s: %s", path.name, exc)
        return ""


def _read_zip_xml_safe(zf: zipfile.ZipFile, member: str) -> bytes:
    try:
        info = zf.getinfo(member)
        if info.file_size > MAX_XML_UNCOMPRESSED:
            return b""
        return zf.read(info)
    except (KeyError, zipfile.BadZipFile, OSError):
        return b""


def _extract_docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            data = _read_zip_xml_safe(zf, "word/document.xml")
            if not data:
                return ""
            root = ET.fromstring(data)
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            return " ".join(texts)[:MAX_TEXT_CHARS]
    except Exception as exc:
        log.debug("DOCX extraction skipped for %s: %s", path.name, exc)
        return ""


def _extract_pptx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            slides = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )
            chunks: list[str] = []
            total = 0
            for slide in slides[:120]:
                data = _read_zip_xml_safe(zf, slide)
                if not data:
                    continue
                root = ET.fromstring(data)
                s_txt = " ".join(
                    el.text for el in root.iter() if el.tag.endswith("}t") and el.text
                ).strip()
                if s_txt:
                    chunks.append(s_txt)
                    total += len(s_txt) + 1
                    if total >= MAX_TEXT_CHARS:
                        break
            return "\n".join(chunks)[:MAX_TEXT_CHARS]
    except Exception as exc:
        log.debug("PPTX extraction skipped for %s: %s", path.name, exc)
        return ""


def _extract_xlsx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            data = _read_zip_xml_safe(zf, "xl/sharedStrings.xml")
            if not data:
                return ""
            root = ET.fromstring(data)
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            return " ".join(texts)[:MAX_TEXT_CHARS]
    except Exception as exc:
        log.debug("XLSX extraction skipped for %s: %s", path.name, exc)
        return ""


@dataclass
class ScanReport:
    total_seen: int = 0
    indexed: int = 0
    skipped_unchanged: int = 0
    skipped_ignored: int = 0
    skipped_code_or_filtered: int = 0
    removed_stale: int = 0
    error: str = ""


def scan_vault(
    vault_root: Path,
    db: VaultDB,
    ignore_patterns: list[str] | None = None,
    *,
    file_filter_profile: str = "academic_docs",
    notes_inbox_folder: str = "Velvet Notes",
    force_reindex: bool = False,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> ScanReport:
    """Incrementally index `vault_root` into `db` without touching or modifying user files."""
    report = ScanReport()
    root = Path(vault_root)
    if not root.is_dir():
        report.error = f"Vault folder does not exist: {root}"
        return report

    known = {} if force_reindex else db.get_mtime_size_map()
    seen_rel: set[str] = set()
    patterns = ignore_patterns if ignore_patterns is not None else DEFAULT_IGNORE_PATTERNS
    code_project_roots: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        if cancel_check and cancel_check():
            return report

        dp = Path(dirpath)
        rel_dir = dp.relative_to(root)
        rel_dir_posix = "" if str(rel_dir) == "." else rel_dir.as_posix()

        # Detect code repositories / OpenGL / Python / Node projects (never flag vault root itself)
        in_code_project = False
        if rel_dir_posix:
            if any(rel_dir_posix == cp or rel_dir_posix.startswith(cp + "/") for cp in code_project_roots):
                in_code_project = True
            elif is_code_project_dir(dp):
                code_project_roots.add(rel_dir_posix)
                in_code_project = True

        # Prune ignored directories in-place so os.walk never enters .git / venv / build / node_modules
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            d_rel = f"{rel_dir_posix}/{d}" if rel_dir_posix else d
            if is_ignored_path(d_rel, patterns):
                report.skipped_ignored += 1
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if cancel_check and cancel_check():
                return report
            rel_posix = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
            if is_ignored_path(rel_posix, patterns):
                report.skipped_ignored += 1
                continue

            fpath = dp / fname
            ext = fpath.suffix.lower()
            if not should_include_file(
                rel_posix,
                ext,
                profile=file_filter_profile,
                notes_inbox_folder=notes_inbox_folder,
                in_code_project=in_code_project,
            ):
                report.skipped_code_or_filtered += 1
                continue

            try:
                st = fpath.stat()
            except OSError:
                continue

            seen_rel.add(rel_posix)
            report.total_seen += 1

            prev = known.get(rel_posix)
            if prev is not None and abs(prev[0] - st.st_mtime) < 0.01 and prev[1] == st.st_size:
                report.skipped_unchanged += 1
                continue

            semester, sem_num, course, is_admin = detect_academic_metadata(rel_posix)
            doc_kind = classify_doc_kind(ext)
            smart_cat = classify_smart_category(
                rel_posix, ext, semester=semester, course=course, is_admin=is_admin
            )
            messy = False if in_code_project else is_messy_location(rel_dir_posix, semester, course, is_admin)
            extracted = extract_file_text(fpath)

            db.upsert_file(
                rel_path=rel_posix,
                name=fname,
                ext=ext,
                size=st.st_size,
                mtime=st.st_mtime,
                folder_rel=rel_dir_posix,
                semester=semester,
                semester_num=sem_num,
                course=course,
                is_admin=is_admin,
                doc_kind=doc_kind,
                extracted_text=extracted,
                smart_category=smart_cat,
                is_messy=messy,
            )
            report.indexed += 1
            if progress_cb and (report.indexed % 10 == 0 or report.indexed == 1):
                progress_cb(report.indexed, rel_posix)

    report.removed_stale = db.remove_missing_files(seen_rel)
    return report


def list_vault_folders(
    vault_root: Path,
    ignore_patterns: list[str] | None = None,
    *,
    skip_code_subtrees: bool = False,
) -> list[str]:
    """Return sorted list of relative POSIX directory paths inside `vault_root`."""
    root = Path(vault_root)
    if not root.is_dir():
        return []
    patterns = ignore_patterns if ignore_patterns is not None else DEFAULT_IGNORE_PATTERNS
    folders: list[str] = []
    for dirpath, dirnames, _ in os.walk(root):
        dp = Path(dirpath)
        rel_dir = dp.relative_to(root)
        rel_posix = "" if str(rel_dir) == "." else rel_dir.as_posix()
        kept: list[str] = []
        for d in sorted(dirnames):
            cand = f"{rel_posix}/{d}" if rel_posix else d
            if is_ignored_path(cand, patterns):
                continue
            folders.append(cand)
            if skip_code_subtrees and is_code_project_dir(dp / d):
                # Keep top-level project folder visible, but don't flood folder tree with src/include/shaders!
                continue
            kept.append(d)
        dirnames[:] = kept
    return folders


def resolve_safe_vault_path(vault_root: Path, rel_path: str) -> Path | None:
    """Resolve `rel_path` strictly inside `vault_root`; return None on path traversal."""
    root = Path(vault_root).resolve()
    clean = (rel_path or "").replace("\\", "/").strip("/")
    if not clean:
        return root
    try:
        candidate = (root / clean).resolve()
        candidate.relative_to(root)
        return candidate
    except (ValueError, OSError):
        return None


def safe_filename(title: str, default: str = "Untitled Note") -> str:
    """Sanitize a user title into a clean Windows-safe filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", (title or "").strip())
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" .")
    return (cleaned or default)[:120]


def create_markdown_note(
    vault_root: Path,
    folder_rel: str,
    title: str,
    content: str = "",
    *,
    tags: list[str] | None = None,
) -> tuple[Path | None, str]:
    """Create a new `.md` note inside `vault_root / folder_rel` without overwriting existing files."""
    target_dir = resolve_safe_vault_path(vault_root, folder_rel)
    if target_dir is None:
        return None, "Invalid folder path outside vault."
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        stem = safe_filename(title)
        cand = target_dir / f"{stem}.md"
        idx = 2
        while cand.exists():
            cand = target_dir / f"{stem} ({idx}).md"
            idx += 1

        body = content.strip()
        if not body:
            tag_line = " ".join(f"#{t.lstrip('#')}" for t in (tags or []) if t.strip())
            header = f"# {title.strip() or stem}\n\n"
            meta = f"Created: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            if tag_line:
                meta += f"  |  {tag_line}"
            body = f"{header}{meta}\n\n"
        cand.write_text(body, encoding="utf-8")
        return cand, ""
    except OSError as exc:
        return None, str(exc)


def import_external_file(vault_root: Path, source_path: Path, folder_rel: str = "") -> tuple[Path | None, str]:
    """Copy an external file into `vault_root / folder_rel`, avoiding accidental overwrite."""
    src = Path(source_path)
    if not src.is_file():
        return None, "Source file not found."
    target_dir = resolve_safe_vault_path(vault_root, folder_rel)
    if target_dir is None:
        return None, "Invalid destination folder."
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / src.name
        idx = 2
        while dest.exists():
            dest = target_dir / f"{src.stem} ({idx}){src.suffix}"
            idx += 1
        shutil.copy2(src, dest)
        return dest, ""
    except OSError as exc:
        return None, str(exc)
