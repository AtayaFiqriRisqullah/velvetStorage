# -*- coding: utf-8 -*-
"""Second Brain Power Tools for Velvet Storage (Qt-free).

Features Windows File Explorer simply cannot do:
  1. Fast 2-pass Duplicate File Finder (`find_duplicate_files`) — finds exact byte-identical
     copies across messy folders (`malas mode`, `Downloads`, root dumps) and recommends
     keeping the cleanest organized copy while reclaiming wasted space.
  2. 1-Click Exam Cheat-Sheet Compiler (`compile_study_cheatsheet`) — merges Markdown notes,
     personal Margin Study Notes attached to PDFs/slides/images, and AI Summaries for any
     Course or Tag into a single structured study sheet `.md`.
"""
from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from indexer import (
    NOTE_EXTENSIONS,
    create_markdown_note,
    detect_academic_metadata,
    is_code_project_dir,
    is_ignored_path,
    is_messy_location,
    resolve_safe_vault_path,
    should_include_file,
)
from vault_db import VaultDB

log = logging.getLogger("velvet.tools")

_HASH_CHUNK = 65536


@dataclass
class DuplicateGroup:
    digest: str
    size: int
    keep_rel: str
    redundant_rels: list[str] = field(default_factory=list)

    @property
    def all_rels(self) -> list[str]:
        return [self.keep_rel, *self.redundant_rels]

    @property
    def wasted_bytes(self) -> int:
        return self.size * len(self.redundant_rels)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_HASH_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _cleanliness_rank(rel_path: str) -> tuple[int, int, str]:
    """Lower tuple = better copy to KEEP (clean course folder > non-messy > shorter name without `(1)`)."""
    folder_rel = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
    sem, _snum, course, is_admin = detect_academic_metadata(rel_path)
    messy = is_messy_location(folder_rel, sem, course, is_admin)
    name = rel_path.rsplit("/", 1)[-1].lower()
    looks_copy = 1 if ("copy" in name or "(1)" in name or "(2)" in name or "salinan" in name) else 0
    in_course = 0 if (sem and course and not messy) else 1
    return (1 if messy else 0, in_course, looks_copy, len(rel_path), rel_path.lower())


def find_duplicate_files(
    vault_root: Path,
    ignore_patterns: list[str] | None = None,
    *,
    min_bytes: int = 1,
    file_filter_profile: str = "academic_docs",
    notes_inbox_folder: str = "Velvet Notes",
) -> list[DuplicateGroup]:
    """Find byte-identical duplicate study files inside `vault_root` using fast size-first hashing.

    Respects `file_filter_profile` and skips code project subtrees so boilerplate source/shader
    files inside OpenGL/Python/Git repositories are never mistakenly flagged for deletion.
    """
    root = Path(vault_root).resolve()
    if not root.is_dir():
        return []

    by_size: dict[int, list[tuple[str, Path]]] = {}
    code_project_roots: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        rel_dir = dp.relative_to(root)
        rel_dir_posix = "" if str(rel_dir) == "." else rel_dir.as_posix()

        in_code_project = False
        if rel_dir_posix:
            if any(rel_dir_posix == cp or rel_dir_posix.startswith(cp + "/") for cp in code_project_roots):
                in_code_project = True
            elif is_code_project_dir(dp):
                code_project_roots.add(rel_dir_posix)
                in_code_project = True

        kept: list[str] = []
        for dn in sorted(dirnames):
            sub_rel = (dp / dn).relative_to(root).as_posix()
            if not is_ignored_path(sub_rel, ignore_patterns):
                kept.append(dn)
        dirnames[:] = kept

        for fn in sorted(filenames):
            fp = dp / fn
            try:
                if fp.is_symlink() or not fp.is_file():
                    continue
                rel = fp.relative_to(root).as_posix()
                if is_ignored_path(rel, ignore_patterns):
                    continue
                if not should_include_file(
                    rel,
                    fp.suffix.lower(),
                    profile=file_filter_profile,
                    notes_inbox_folder=notes_inbox_folder,
                    in_code_project=in_code_project,
                ):
                    continue
                sz = fp.stat().st_size
                if sz < min_bytes:
                    continue
                by_size.setdefault(sz, []).append((rel, fp))
            except OSError:
                continue

    groups: list[DuplicateGroup] = []
    for sz, candidates in by_size.items():
        if len(candidates) < 2:
            continue
        by_hash: dict[str, list[str]] = {}
        for rel, fp in candidates:
            try:
                dig = _sha256_file(fp)
            except OSError:
                continue
            by_hash.setdefault(dig, []).append(rel)

        for dig, rels in by_hash.items():
            if len(rels) < 2:
                continue
            ordered = sorted(rels, key=_cleanliness_rank)
            groups.append(DuplicateGroup(digest=dig, size=sz, keep_rel=ordered[0], redundant_rels=ordered[1:]))

    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size, g.keep_rel.lower()))
    return groups


def delete_duplicate_files(
    vault_root: Path,
    rel_paths: list[str],
) -> tuple[int, int, list[str]]:
    """Safely delete selected duplicate paths inside `vault_root`.

    Returns `(deleted_count, reclaimed_bytes, errors)`.
    """
    root = Path(vault_root).resolve()
    deleted = 0
    reclaimed = 0
    errors: list[str] = []
    for rp in rel_paths:
        abs_p = resolve_safe_vault_path(root, rp)
        if abs_p is None or not abs_p.is_file():
            continue
        try:
            sz = abs_p.stat().st_size
            abs_p.unlink()
            deleted += 1
            reclaimed += sz
        except OSError as exc:
            errors.append(f"{rp}: {exc}")
    return deleted, reclaimed, errors


def compile_study_cheatsheet(
    vault_root: Path,
    db: VaultDB,
    *,
    title: str = "",
    semester: str = "",
    course: str = "",
    tag: str = "",
    dest_folder: str = "",
) -> tuple[Path | None, int, str]:
    """Compile all notes, PDF/Doc Margin Study Notes, and AI Summaries for a Course or Tag into 1 `.md`.

    Returns `(created_path, included_sources_count, error_message)`.
    """
    root = Path(vault_root).resolve()
    if not root.is_dir():
        return None, 0, "Vault folder does not exist."

    items = db.query_files(
        semester=semester,
        course=course,
        tag=tag,
        sort_by="name_asc",
        limit=400,
    )
    if not items:
        return None, 0, "No indexed files matched this Course / Tag filter."

    scope_label = (
        f"{semester} · {course}" if (semester and course)
        else (course or semester or (f"#{tag}" if tag else "All Vault"))
    )
    clean_title = (title or f"Cheat-Sheet - {scope_label}").strip()
    target_dir = dest_folder.strip("/")
    if not target_dir:
        if items and items[0].get("folder_rel"):
            target_dir = items[0]["folder_rel"]
        else:
            target_dir = "Velvet Notes"

    status_marks = {"mastered": "[x] MASTERED", "reading": "[-] READING", "unread": "[ ] UNREAD"}
    lines: list[str] = [
        f"# {clean_title}",
        "",
        f"> Compiled by **Velvet Storage** on {datetime.now().strftime('%Y-%m-%d %H:%M')} · Scope: `{scope_label}`",
        "",
        "## Study Checklist",
        "",
    ]

    for it in items:
        mark = status_marks.get(it.get("study_status", "unread"), "[ ] UNREAD")
        note_hint = " *(has margin notes)*" if (it.get("custom_note") or "").strip() else ""
        lines.append(f"- {mark} **{it['name']}** (`{it['rel_path']}`){note_hint}")

    lines.extend(["", "---", ""])

    included = 0
    for it in items:
        sections: list[str] = []
        margin = (it.get("custom_note") or "").strip()
        summary = (it.get("summary") or "").strip()

        if margin:
            sections.append(f"### My Study Notes\n\n{margin}")
        if summary:
            sections.append(f"### AI Summary\n\n{summary}")

        if it["ext"] in NOTE_EXTENSIONS:
            abs_p = resolve_safe_vault_path(root, it["rel_path"])
            if abs_p and abs_p.is_file():
                try:
                    raw = abs_p.read_text(encoding="utf-8", errors="replace").strip()
                    if raw:
                        sections.append(raw[:8000])
                except OSError:
                    pass

        if sections:
            included += 1
            lines.append(f"## {it['name']}")
            lines.append(f"*Source: `{it['rel_path']}`*")
            lines.append("")
            lines.extend(sections)
            lines.extend(["", "---", ""])

    if included == 0:
        lines.append("*No Markdown notes, PDF Margin Notes, or AI Summaries found in this scope yet — add Margin Study Notes to your PDFs/slides to include them automatically!*")

    tags = ["cheatsheet", "study"]
    if course:
        tags.append(course.lower().replace(" ", "-"))
    if tag:
        tags.append(tag.lower())

    created, err = create_markdown_note(
        root,
        target_dir,
        clean_title,
        "\n".join(lines).rstrip() + "\n",
        tags=tags,
    )
    if err or created is None:
        return None, 0, err or "Failed to write cheat-sheet."
    return created, included, ""
