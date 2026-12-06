# -*- coding: utf-8 -*-
"""Smart Auto-Classifier, Folder Auto-Sorter, and Undo Engine for Velvet Storage (Qt-free).

Solves messy local folders (such as a cluttered `D:\\Kuliah` with loose PDFs, KRS/KTP/CV,
screenshots, mixed lecture notes, and `malas mode` / root dumps) in two complementary ways:
  1. **Zero-Touch Virtual Auto-Sorting**: Automatically assigns every indexed file a clean
     `smart_category` and infers its most likely course/bucket from filename, path, and
     extracted text so users can browse cleanly by Smart Category immediately.
  2. **Safe Physical Auto-Sort with Preview & 1-Click Undo**: Generates an inspectable move
     plan (`MoveProposal`s), executes atomic collision-safe moves inside `vault_root`, carries
     SQLite pins/tags/PARA/Drive state along via `db.rename_rel_path()`, and records every
     batch in `sort_history.json` for 1-click full Undo.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from indexer import (
    ARCHIVE_EXTENSIONS,
    DOCUMENT_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MEDIA_EXTENSIONS,
    MESSY_FOLDER_NAMES,
    NOTE_EXTENSIONS,
    OFFICE_EXTENSIONS,
    SLIDE_EXTENSIONS,
    SMART_CATEGORIES,
    SPREADSHEET_EXTENSIONS,
    TEXT_EXTENSIONS,
    classify_doc_kind,
    classify_smart_category,
    detect_academic_metadata,
    is_code_project_dir,
    is_ignored_path,
    is_messy_location,
    list_vault_folders,
    resolve_safe_vault_path,
)
from settings_store import write_json_atomic
from vault_db import VaultDB

log = logging.getLogger("velvet.organizer")

MAX_UNDO_BATCHES = 20

# Built-in Computer Science & Indonesian college subject keyword hints
# Maps canonical keyword groups -> regex tokens to match against existing vault course folders
_COURSE_KEYWORD_HINTS: dict[str, tuple[str, ...]] = {
    "jarkom": ("jarkom", "jaringan komputer", "ospf", "tcp", "udp", "subnet", "routing", "cisco", "wireshark", "vlan", "bgp", "ip address", "socket"),
    "os": ("operating system", "sistem operasi", "deadlock", "coffman", "mutex", "semaphore", "paging", "virtual memory", "scheduler", "thread", "linux kernel"),
    "basis data": ("basis data", "basdat", "database", "bcnf", "normalisasi", "erd", "sql", "relational", "ddl", "dml", "transaksi", "acid"),
    "daa": ("daa", "desain analisis algoritma", "dynamic programming", "greedy", "dijkstra", "divide and conquer", "np-complete", "big o", "mst", "kruskal"),
    "grafkom": ("grafkom", "grafika komputer", "opengl", "webgl", "shader", "raster", "bezier", "raytracing", "transformasi 3d", "vulkan"),
    "ai": ("kecerdasan buatan", "artificial intelligence", "a star", "astar", "minimax", "heuristik", "machine learning", "neural", "search tree", "prolog"),
    "metnum": ("metnum", "metode numerik", "newton raphson", "interpolasi", "gauss", "runge kutta", "simpson", "bisection", "regula falsi"),
    "alpro": ("alpro", "algoritma pemrograman", "dasar pemrograman", "pointer", "rekursi", "flowchart"),
    "struktur data": ("struktur data", "strukdat", "linked list", "binary search tree", "bst", "avl", "hash table", "stack", "queue", "heap"),
    "penulisan": ("penulisan", "karya ilmiah", "paper", "sitasi", "abstrak", "daftar pustaka", "latex"),
    "kki": ("kki", "komunikasi", "interpersonal", "presentasi"),
    "rpkps": ("rpkps", "silabus", "rps", "rencana pembelajaran"),
}

_ADMIN_SUBGROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Admin & Essentials/Akademik & Ujian", ("krs", "kartu rencana studi", "kuts", "kuas", "kartu ujian", "jadwal", "transkrip", "rapot", "rapor", "rpkps", "silabus")),
    ("Admin & Essentials/Identitas & CV", ("ktp", "ktm", "cv", "resume", "ijazah", "sertifikat", "portfolio")),
    ("Admin & Essentials/Beasiswa & Surat", ("beasiswa", "surat", "rekomendasi", "permohonan", "proposal")),
)

SORT_STRATEGIES: tuple[tuple[str, str], ...] = (
    ("smart_college", "Smart College & Second Brain (Recommended)"),
    ("by_type", "By File Type (PDFs, Notes, Docs, Code, Media)"),
    ("by_para", "By PARA Method (Projects, Areas, Resources, Archives)"),
    ("tidy_folder", "Tidy Loose Files in Current Folder Only"),
)


@dataclass
class MoveProposal:
    src_rel: str
    dst_rel: str
    category: str
    reason: str
    confidence: int = 85  # 0..100
    selected: bool = True


@dataclass
class SortExecutionReport:
    ok: bool = True
    moved: int = 0
    skipped: int = 0
    errors: list[str] | None = None
    batch_id: str = ""
    message: str = ""

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


def _is_inside_code_project(vault_root: Path, folder_rel: str, cache: dict[str, bool]) -> bool:
    """Return True if `folder_rel` or any of its non-root parent folders is a code repository/project."""
    clean = (folder_rel or "").strip("/")
    if not clean:
        return False
    parts = [p for p in clean.split("/") if p]
    cur = ""
    for part in parts:
        cur = f"{cur}/{part}" if cur else part
        hit = cache.get(cur)
        if hit is None:
            hit = is_code_project_dir(vault_root / cur)
            cache[cur] = hit
        if hit:
            return True
    return False


def _discover_course_targets(vault_root: Path, db: VaultDB, ignore_patterns: list[str] | None = None) -> list[tuple[str, str, int]]:
    """Return `[(folder_rel, course_name_lower, semester_num), ...]` sorted newest semester first."""
    targets: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    for rel_f in list_vault_folders(vault_root, ignore_patterns, skip_code_subtrees=True):
        parts = [p for p in rel_f.split("/") if p]
        if len(parts) == 2:
            sem, sem_num, course, _ = detect_academic_metadata(f"{rel_f}/_probe.txt")
            if sem and course and course.lower() not in MESSY_FOLDER_NAMES:
                key = rel_f.lower()
                if key not in seen:
                    seen.add(key)
                    targets.append((rel_f, course.lower(), sem_num))
    # Sort highest semester first so matches prefer the current/latest semester
    targets.sort(key=lambda t: (-t[2], t[0].lower()))
    return targets


def _match_course_folder(
    name: str,
    extracted_text: str,
    course_targets: list[tuple[str, str, int]],
    prefer_sem_num: int = 0,
) -> tuple[str, str, int]:
    """Match a loose file to an existing course folder inside the vault.

    Returns `(target_folder_rel, matched_course_label, confidence)` or `("", "", 0)`.
    """
    if not course_targets:
        return "", "", 0
    low_name = (name or "").lower()
    low_text = (extracted_text or "")[:3000].lower()

    ordered = list(course_targets)
    if prefer_sem_num > 0:
        ordered.sort(key=lambda t: (0 if t[2] == prefer_sem_num else 1, -t[2], t[0].lower()))

    best: tuple[int, str, str] = (0, "", "")
    for folder_rel, cname, _sem_num in ordered:
        score = 0
        # 1. Exact course folder token in filename (strongest signal!)
        if len(cname) >= 2 and re.search(rf"(?<![a-z0-9]){re.escape(cname)}(?![a-z0-9])", low_name):
            score += 95
        elif len(cname) >= 3 and cname in low_name:
            score += 80

        # 2. Check domain keyword hints linked to this course name
        for hint_key, keywords in _COURSE_KEYWORD_HINTS.items():
            if hint_key == cname or hint_key in cname or cname in hint_key:
                for kw in keywords:
                    if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low_name):
                        score = max(score, 90)
                    elif len(kw) >= 4 and re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low_text):
                        score = max(score, 78)

        # 3. Course name token inside extracted document text
        if score == 0 and len(cname) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(cname)}(?![a-z0-9])", low_text):
            score = 72

        if score > best[0]:
            best = (score, folder_rel, folder_rel.split("/")[-1])

    if best[0] >= 72:
        return best[1], best[2], min(98, best[0])
    return "", "", 0


def _admin_target_folder(name: str, rel_path: str) -> str:
    low = f"{rel_path} {name}".lower()
    for folder, kws in _ADMIN_SUBGROUPS:
        for kw in kws:
            if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
                return folder
    return "Admin & Essentials"


def _type_target_folder(ext: str, base_prefix: str = "") -> tuple[str, str]:
    e = (ext or "").lower()
    if e in NOTE_EXTENSIONS:
        sub, cat = "Notes", "Notes & Study"
    elif e == ".pdf":
        sub, cat = "PDFs", "Slides & PDFs"
    elif e in SLIDE_EXTENSIONS:
        sub, cat = "Slides", "Slides & PDFs"
    elif e in SPREADSHEET_EXTENSIONS:
        sub, cat = "Spreadsheets", "Spreadsheets & Docs"
    elif e in DOCUMENT_EXTENSIONS:
        sub, cat = "Documents", "Spreadsheets & Docs"
    elif e in TEXT_EXTENSIONS:
        sub, cat = "Code", "Code & Projects"
    elif e in MEDIA_EXTENSIONS:
        sub, cat = "Media", "Media & Assets"
    elif e in ARCHIVE_EXTENSIONS:
        sub, cat = "Archives", "Archives & Other"
    else:
        sub, cat = "Other Files", "Archives & Other"
    return (f"{base_prefix}/{sub}" if base_prefix else sub), cat


def suggest_folder_for_file(
    vault_root: Path,
    db: VaultDB,
    filename: str,
    extracted_text: str = "",
    *,
    ignore_patterns: list[str] | None = None,
    fallback_folder: str = "Velvet Notes",
) -> tuple[str, str]:
    """Suggest the cleanest target folder inside `vault_root` for a newly dropped/imported file.

    Returns `(dest_folder_rel, reason)`.
    """
    ext = Path(filename).suffix.lower()
    _, _, _, is_admin = detect_academic_metadata(filename)
    if is_admin:
        return _admin_target_folder(filename, filename), "Admin / Essential document"

    course_targets = _discover_course_targets(vault_root, db, ignore_patterns)
    c_folder, c_name, conf = _match_course_folder(filename, extracted_text, course_targets)
    if c_folder:
        return c_folder, f"Matched course '{c_name}' ({conf}%)"

    if ext in NOTE_EXTENSIONS:
        return (fallback_folder or "Velvet Notes"), "Markdown / text note"
    folder, cat = _type_target_folder(ext, "Sorted")
    return folder, f"Auto-sorted by type ({cat})"


def build_sort_plan(
    vault_root: Path,
    db: VaultDB,
    *,
    strategy: str = "smart_college",
    scope_folder: str = "",
    only_rel_paths: list[str] | None = None,
    ignore_patterns: list[str] | None = None,
) -> list[MoveProposal]:
    """Analyze indexed files and generate a safe, reviewable auto-sort plan without modifying disk."""
    root = Path(vault_root)
    if not root.is_dir():
        return []

    course_targets = _discover_course_targets(root, db, ignore_patterns)
    all_items = db.query_files(folder_prefix=scope_folder if strategy == "tidy_folder" else "", limit=1000)

    if only_rel_paths is not None:
        wanted = set(only_rel_paths)
        all_items = [it for it in all_items if it["rel_path"] in wanted]

    proposals: list[MoveProposal] = []
    reserved_dsts: set[str] = set()
    code_proj_cache: dict[str, bool] = {}

    for it in all_items:
        src_rel = it["rel_path"]
        name = it["name"]
        ext = it["ext"]
        folder_rel = it["folder_rel"]
        sem = it["semester"]
        sem_num = int(it["semester_num"] or 0)
        course = it["course"]
        is_admin = bool(it["is_admin"])
        para = it.get("para_bucket") or ""
        extracted = it.get("extracted_text") or ""

        if is_ignored_path(src_rel, ignore_patterns):
            continue
        # Never move files inside a detected OpenGL / Python / Git / IDE code project!
        if _is_inside_code_project(root, folder_rel, code_proj_cache):
            continue

        dest_folder = ""
        category = ""
        reason = ""
        conf = 85

        if strategy == "smart_college":
            # Only touch messy/loose files unless specific files were explicitly requested!
            messy = is_messy_location(folder_rel, sem, course, is_admin)
            if not messy and only_rel_paths is None:
                continue

            if is_admin:
                dest_folder = _admin_target_folder(name, src_rel)
                category = "Admin & Essentials"
                reason = "Detected Admin / Essential document"
                conf = 96
            else:
                c_folder, c_name, c_conf = _match_course_folder(name, extracted, course_targets, prefer_sem_num=sem_num)
                if c_folder:
                    dest_folder = c_folder
                    category = "Academic & Courses"
                    reason = f"Matched existing course '{c_name}'"
                    conf = c_conf
                elif sem and folder_rel:
                    # Loose file inside Semester root or `Semester_3/malas mode` -> sort by type inside that semester
                    sem_root = folder_rel.split("/")[0]
                    dest_folder, category = _type_target_folder(ext, f"{sem_root}/General")
                    reason = f"Tidied inside {sem} ({category})"
                    conf = 84
                elif para:
                    para_map = {
                        "Project": "01_Projects",
                        "Area": "02_Areas",
                        "Resource": "03_Resources",
                        "Archive": "04_Archives",
                    }
                    dest_folder = para_map.get(para, "Sorted")
                    category = f"PARA: {para}"
                    reason = f"Matched PARA bucket '{para}'"
                    conf = 92
                else:
                    dest_folder, category = _type_target_folder(ext, "Library")
                    reason = f"Auto-sorted loose file ({category})"
                    conf = 82

        elif strategy == "by_type":
            if is_admin:
                dest_folder = _admin_target_folder(name, src_rel)
                category = "Admin & Essentials"
                reason = "Admin / Essential document"
                conf = 95
            else:
                dest_folder, category = _type_target_folder(ext, "By Type")
                reason = f"Grouped by extension ({ext or 'file'})"
                conf = 90

        elif strategy == "by_para":
            para_map = {
                "Project": "01_Projects",
                "Area": "02_Areas",
                "Resource": "03_Resources",
                "Archive": "04_Archives",
            }
            if para in para_map:
                dest_folder = para_map[para]
                category = f"PARA: {para}"
                reason = f"Assigned PARA '{para}'"
                conf = 96
            elif is_admin:
                dest_folder = "02_Areas/Admin & Essentials"
                category = "Admin & Essentials"
                reason = "Ongoing essential area"
                conf = 90
            elif sem and course:
                dest_folder = f"02_Areas/{sem}/{course}"
                category = "Academic & Courses"
                reason = f"Active course area ({course})"
                conf = 88
            elif ext in NOTE_EXTENSIONS or ext == ".pdf":
                dest_folder = "03_Resources/Study & References"
                category = "Slides & PDFs"
                reason = "Reference material"
                conf = 82
            else:
                dest_folder = "03_Resources/Files"
                category = classify_smart_category(src_rel, ext)
                reason = "General resource"
                conf = 78

        elif strategy == "tidy_folder":
            # Only tidy direct children of `scope_folder` (don't disturb deeper subfolders)
            if folder_rel.strip("/") != scope_folder.strip("/"):
                continue
            base = scope_folder.strip("/")
            if is_admin:
                dest_folder = f"{base}/Admin" if base else _admin_target_folder(name, src_rel)
                category = "Admin & Essentials"
                reason = "Admin document inside folder"
                conf = 94
            else:
                dest_folder, category = _type_target_folder(ext, base)
                reason = f"Tidied by type inside '{base or 'Vault Root'}'"
                conf = 88

        dest_folder = dest_folder.strip("/")
        if not dest_folder or dest_folder.lower() == folder_rel.strip("/").lower():
            continue

        dst_rel = f"{dest_folder}/{name}"
        if dst_rel.lower() == src_rel.lower():
            continue

        # Ensure unique planned destination inside the batch
        stem = Path(name).stem
        cand_dst = dst_rel
        idx = 2
        while cand_dst.lower() in reserved_dsts:
            cand_dst = f"{dest_folder}/{stem} ({idx}){ext}"
            idx += 1
        reserved_dsts.add(cand_dst.lower())

        proposals.append(MoveProposal(
            src_rel=src_rel,
            dst_rel=cand_dst,
            category=category,
            reason=reason,
            confidence=conf,
            selected=True,
        ))

    proposals.sort(key=lambda pr: (pr.category, pr.dst_rel.lower()))
    return proposals


def _load_history(history_path: Path) -> list[dict]:
    if not history_path.is_file():
        return []
    try:
        raw = json.loads(history_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []


def undo_stack_info(history_path: Path, vault_root: Path | None = None) -> tuple[int, str]:
    """Return `(num_files_in_latest_batch, timestamp_str)` for `vault_root` (or latest), else `(0, '')`."""
    hist = _load_history(history_path)
    if not hist:
        return 0, ""
    target_vault = str(Path(vault_root).resolve()) if vault_root is not None else ""
    for batch in reversed(hist):
        if target_vault and batch.get("vault") and batch.get("vault") != target_vault:
            continue
        moves = batch.get("moves") or []
        return len(moves), str(batch.get("ts") or "")
    return 0, ""


def move_single_vault_file(
    vault_root: Path,
    db: VaultDB,
    src_rel: str,
    dest_folder_rel: str,
) -> tuple[str, str]:
    """Safely move one file inside `vault_root` to `dest_folder_rel`, returning `(new_rel, error)`."""
    root = Path(vault_root).resolve()
    src_abs = resolve_safe_vault_path(root, src_rel)
    if src_abs is None or not src_abs.is_file():
        return "", "Source file not found."
    dest_dir = resolve_safe_vault_path(root, dest_folder_rel)
    if dest_dir is None:
        return "", "Invalid destination folder outside vault."

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_abs = dest_dir / src_abs.name
        if dest_abs.resolve() == src_abs.resolve():
            return src_rel, ""
        stem, ext = src_abs.stem, src_abs.suffix
        idx = 2
        while dest_abs.exists():
            dest_abs = dest_dir / f"{stem} ({idx}){ext}"
            idx += 1
        shutil.move(str(src_abs), str(dest_abs))
        new_rel = dest_abs.relative_to(root).as_posix()
        db.rename_rel_path(src_rel, new_rel)
        return new_rel, ""
    except OSError as exc:
        return "", str(exc)


def apply_sort_plan(
    vault_root: Path,
    db: VaultDB,
    proposals: list[MoveProposal],
    history_path: Path,
    *,
    strategy: str = "smart_college",
) -> SortExecutionReport:
    """Execute all selected `MoveProposal`s safely on disk and record an Undo batch."""
    rep = SortExecutionReport()
    root = Path(vault_root).resolve()
    if not root.is_dir():
        rep.ok = False
        rep.message = "Vault folder does not exist."
        return rep

    completed_moves: list[dict] = []
    for pr in proposals:
        if not pr.selected:
            rep.skipped += 1
            continue
        src_abs = resolve_safe_vault_path(root, pr.src_rel)
        dst_abs = resolve_safe_vault_path(root, pr.dst_rel)
        if src_abs is None or dst_abs is None or not src_abs.is_file():
            rep.skipped += 1
            continue
        if src_abs.resolve() == dst_abs.resolve():
            rep.skipped += 1
            continue
        try:
            dst_abs.parent.mkdir(parents=True, exist_ok=True)
            final_dst = dst_abs
            idx = 2
            while final_dst.exists():
                final_dst = dst_abs.with_name(f"{dst_abs.stem} ({idx}){dst_abs.suffix}")
                idx += 1
            shutil.move(str(src_abs), str(final_dst))
            actual_rel = final_dst.relative_to(root).as_posix()
            db.rename_rel_path(pr.src_rel, actual_rel)
            completed_moves.append({"src": pr.src_rel, "dst": actual_rel})
            rep.moved += 1
        except OSError as exc:
            rep.errors.append(f"{pr.src_rel}: {exc}")

    if completed_moves:
        batch_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        rep.batch_id = batch_id
        hist = _load_history(history_path)
        hist.append({
            "batch_id": batch_id,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "vault": str(root),
            "strategy": strategy,
            "moves": completed_moves,
        })
        write_json_atomic(history_path, hist[-MAX_UNDO_BATCHES:])

    rep.ok = len(rep.errors) == 0
    verb = "Moved" if strategy == "manual_move" else "Auto-sorted"
    rep.message = (
        f"{verb} {rep.moved} file(s) cleanly"
        + (f" ({rep.skipped} skipped)" if rep.skipped else "")
        + (f" · {len(rep.errors)} error(s)" if rep.errors else "")
    )
    return rep


def undo_last_sort(vault_root: Path, db: VaultDB, history_path: Path) -> SortExecutionReport:
    """Revert the most recent auto-sort batch for `vault_root` back to original locations."""
    rep = SortExecutionReport()
    root = Path(vault_root).resolve()
    hist = _load_history(history_path)
    match_idx = -1
    for i in range(len(hist) - 1, -1, -1):
        b_vault = hist[i].get("vault") or ""
        if not b_vault or b_vault == str(root):
            match_idx = i
            break
    if match_idx < 0:
        rep.ok = False
        rep.message = "No previous Auto-Sort batch for this vault to undo."
        return rep

    batch = hist.pop(match_idx)
    moves = list(reversed(batch.get("moves") or []))
    touched_dirs: set[Path] = set()

    for mv in moves:
        orig_rel = mv.get("src", "")
        cur_rel = mv.get("dst", "")
        cur_abs = resolve_safe_vault_path(root, cur_rel)
        orig_abs = resolve_safe_vault_path(root, orig_rel)
        if cur_abs is None or orig_abs is None or not cur_abs.is_file():
            rep.skipped += 1
            continue
        try:
            touched_dirs.add(cur_abs.parent)
            orig_abs.parent.mkdir(parents=True, exist_ok=True)
            final_orig = orig_abs
            idx = 2
            while final_orig.exists():
                final_orig = orig_abs.with_name(f"{orig_abs.stem} (restored {idx}){orig_abs.suffix}")
                idx += 1
            shutil.move(str(cur_abs), str(final_orig))
            restored_rel = final_orig.relative_to(root).as_posix()
            db.rename_rel_path(cur_rel, restored_rel)
            rep.moved += 1
        except OSError as exc:
            rep.errors.append(f"{cur_rel}: {exc}")

    # Prune empty directories created by the reverted sort (never removes vault root!)
    for d in sorted(touched_dirs, key=lambda p: len(p.parts), reverse=True):
        cur_d = d
        while cur_d != root and root in cur_d.parents:
            try:
                if cur_d.is_dir() and not any(cur_d.iterdir()):
                    cur_d.rmdir()
                    cur_d = cur_d.parent
                else:
                    break
            except OSError:
                break

    write_json_atomic(history_path, hist)
    rep.ok = len(rep.errors) == 0
    rep.message = f"Undid Auto-Sort: restored {rep.moved} file(s) to original paths."
    return rep
