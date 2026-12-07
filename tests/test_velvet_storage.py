# -*- coding: utf-8 -*-
"""Comprehensive QA test suite for Velvet Storage (core, indexer, Drive sync, Morgana bridge, UI)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_service
import auto_organizer
import drive_sync
import indexer
import morgana_bridge
import vault_tools
from settings_store import SettingsStore
from vault_db import VaultDB, sanitize_fts_query


# ---------------------------------------------------------------------------
# Helpers: valid minimal Office, PDF, PNG files & Fake Google Drive v3 API service
# ---------------------------------------------------------------------------
def _make_sample_pdf(path: Path, title: str, pages: int = 2) -> None:
    """Create a real multi-page PDF with crisp typography using Pillow so PDFium renders it visually."""
    try:
        from PIL import Image, ImageDraw
        imgs = []
        for idx in range(pages):
            im = Image.new("RGB", (620, 840), (248, 252, 255))
            d = ImageDraw.Draw(im)
            d.rectangle([0, 0, 620, 96], fill=(7, 29, 78))
            d.rectangle([0, 92, 620, 98], fill=(22, 207, 251))
            d.text((34, 34), f"{title}  -  PAGE {idx + 1} / {pages}", fill=(255, 255, 255))
            for line_i in range(8):
                y = 140 + line_i * 56
                d.rectangle([36, y, 584, y + 34], fill=(232, 244, 255), outline=(180, 214, 245))
                d.text((52, y + 10), f"Section {idx + 1}.{line_i + 1}: Velvet Storage Academic Material Preview", fill=(10, 38, 96))
            imgs.append(im)
        imgs[0].save(path, format="PDF", save_all=True, append_images=imgs[1:])
    except Exception:
        path.write_bytes(b"%PDF-1.4\n%%EOF\n")


def _make_sample_png(path: Path, label: str = "UGM") -> None:
    """Create a real crisp PNG image for testing VelvetImagePreviewWidget."""
    try:
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (480, 320), (8, 35, 93))
        d = ImageDraw.Draw(im)
        d.rectangle([16, 16, 464, 304], outline=(22, 207, 251), width=4)
        d.ellipse([155, 70, 325, 240], fill=(255, 255, 255), outline=(255, 30, 66), width=5)
        d.text((195, 146), label, fill=(5, 21, 56))
        im.save(path, format="PNG")
    except Exception:
        path.write_bytes(b"")


def _make_docx(path: Path, text: str) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def _make_pptx(path: Path, slides: list[str]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for idx, txt in enumerate(slides, start=1):
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f'<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{txt}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", xml)


def _make_xlsx(path: Path, strings: list[str]) -> None:
    items = "".join(f"<si><t>{s}</t></si>" for s in strings)
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{items}</sst>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", xml)


class _FakeReq:
    def __init__(self, payload):
        self._payload = payload

    def execute(self):
        return self._payload


class _FakeDriveService:
    """In-memory Google Drive v3 API mock supporting folders, MD5 uploads, updates & downloads."""

    def __init__(self) -> None:
        self._seq = 1
        self.items: dict[str, dict] = {
            "root": {"id": "root", "name": "My Drive", "mimeType": drive_sync.FOLDER_MIME, "parents": []},
        }
        self.blobs: dict[str, bytes] = {}

    def add_folder(self, name: str, parent_id: str = "root") -> str:
        fid = f"fld_{self._seq}"
        self._seq += 1
        self.items[fid] = {
            "id": fid,
            "name": name,
            "mimeType": drive_sync.FOLDER_MIME,
            "parents": [parent_id],
            "modifiedTime": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trashed": False,
        }
        return fid

    def add_file(self, name: str, parent_id: str, data: bytes, mtime: str | None = None) -> str:
        fid = f"fil_{self._seq}"
        self._seq += 1
        self.blobs[fid] = data
        self.items[fid] = {
            "id": fid,
            "name": name,
            "mimeType": "application/octet-stream",
            "parents": [parent_id],
            "md5Checksum": hashlib.md5(data).hexdigest(),
            "size": str(len(data)),
            "modifiedTime": mtime or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trashed": False,
        }
        return fid

    def files(self):
        svc = self

        class _FilesResource:
            def list(self, q="", **_kw):
                # Parse simple parent query `'id' in parents` + optional mimeType filter
                parent = None
                if "in parents" in q:
                    parent = q.split("'")[1]
                folders_only = drive_sync.FOLDER_MIME in q
                matched = []
                for it in svc.items.values():
                    if it.get("trashed"):
                        continue
                    if parent is not None and parent not in (it.get("parents") or []):
                        continue
                    if folders_only and it.get("mimeType") != drive_sync.FOLDER_MIME:
                        continue
                    matched.append(dict(it))
                return _FakeReq({"files": matched})

            def create(self, body=None, media_body=None, **_kw):
                body = body or {}
                name = body.get("name", "untitled")
                parent_id = (body.get("parents") or ["root"])[0]
                if body.get("mimeType") == drive_sync.FOLDER_MIME:
                    fid = svc.add_folder(name, parent_id)
                else:
                    data = Path(media_body._filename).read_bytes() if media_body else b""
                    fid = svc.add_file(name, parent_id, data)
                return _FakeReq(dict(svc.items[fid]))

            def update(self, fileId="", media_body=None, **_kw):
                data = Path(media_body._filename).read_bytes() if media_body else b""
                svc.blobs[fileId] = data
                svc.items[fileId]["md5Checksum"] = hashlib.md5(data).hexdigest()
                svc.items[fileId]["size"] = str(len(data))
                svc.items[fileId]["modifiedTime"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                return _FakeReq(dict(svc.items[fileId]))

            def export_media(self, fileId="", mimeType=""):
                return self.get_media(fileId)

            def get_media(self, fileId=""):
                raw = svc.blobs[fileId]

                class _MediaReq:
                    def __init__(self, content: bytes):
                        self._content = content
                        self.headers = {}
                        self.uri = f"https://fake.drive/{fileId}"

                    @property
                    def http(self):
                        content = self._content

                        class _FakeResp:
                            status = 200
                            def get(self, k, d=None):
                                if k == "content-range":
                                    return f"bytes 0-{max(0, len(content)-1)}/{len(content)}"
                                return d
                            def __getitem__(self, k):
                                return self.get(k, "")
                            def __contains__(self, k):
                                return k == "content-range"

                        class _Http:
                            def request(self, *_a, **_k):
                                return _FakeResp(), content

                        return _Http()

                return _MediaReq(raw)

        return _FilesResource()


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------
class VelvetCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.vault = self.base / "Kuliah"
        self._populate_realistic_kuliah_vault(self.vault)
        self.db = VaultDB(self.base / "velvet_index.db")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _populate_realistic_kuliah_vault(self, root: Path) -> None:
        """Mirror a real CS student's Windows folder (PDF/DOCX/PPTX + OpenGL/Python/MD clutter)."""
        for rel in (
            "Beasiswa Jardine",
            "logo ugm",
            "Velvet Notes",
            "Semester 1/Alpro",
            "Semester 2/Struktur Data",
            "Semester_3/AI",
            "Semester_3/AI/venv",
            "Semester_3/Basis Data",
            "Semester_3/DAA",
            "Semester_3/GrafKom",
            "Semester_3/GrafKom/OpenGL_Project/shaders",
            "Semester_3/GrafKom/OpenGL_Project/textures",
            "Semester_3/JarKom",
            "Semester_3/KKI",
            "Semester_3/malas mode",
            "Semester_3/Metnum",
            "Semester_3/OS",
            "Semester_3/Penulisan",
            "Semester_3/rpkps",
        ):
            (root / rel).mkdir(parents=True, exist_ok=True)

        # Study documents (PDF, DOCX, PPTX, XLSX, Images) — MUST BE INDEXED in default `academic_docs` mode!
        _make_sample_pdf(root / "Semester_3/JarKom/Modul_OSPF_TCP.pdf", "MODUL JARKOM OSPF & TCP", pages=2)
        _make_pptx(
            root / "Semester_3/OS/Slide_Deadlock_OS.pptx",
            ["Operating Systems: Deadlock", "4 Coffman conditions: Mutual Exclusion, Hold and Wait, No Preemption, Circular Wait."],
        )
        _make_docx(
            root / "Semester_3/Basis Data/Normalisasi_BCNF.docx",
            "Normalisasi Basis Data 1NF 2NF 3NF BCNF menghilangkan anomali redundansi.",
        )
        _make_sample_pdf(root / "Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf", "KARTU RENCANA STUDI 2026", pages=2)
        (root / "Semester_3/KARTU UJIAN TENGAH SEMESTER.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        _make_docx(root / "Semester 1/Alpro/Modul_Pointer_C.docx", "Dasar Pemrograman Pointer dan Array C.")
        _make_pptx(root / "Semester 2/Struktur Data/BST_Tree.pptx", ["Binary Search Tree", "O(log n) average lookup"])
        _make_sample_png(root / "logo ugm/Logo_UGM_Biru.png", "LOGO UGM")

        # User study note inside `Velvet Notes` (MUST BE INCLUDED even in default mode!)
        (root / "Velvet Notes/Ringkasan_OSPF.md").write_text(
            "# Jaringan Komputer — OSPF & TCP\n\nTCP bersifat connection-oriented dengan 3-way handshake, "
            "sedangkan UDP bersifat connectionless dan cepat.\n",
            encoding="utf-8",
        )

        # Realistic CS Coding Clutter: OpenGL C++ repo + Python scripts + random README.md!
        # ALL code/shader/texture/README files MUST BE IGNORED in default `academic_docs` mode,
        # while the student's actual `Laporan_GrafKom_OpenGL.pdf` inside the project MUST BE KEPT!
        (root / "Semester_3/GrafKom/OpenGL_Project/CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.16)\n", encoding="utf-8")
        (root / "Semester_3/GrafKom/OpenGL_Project/main.cpp").write_text("#include <glad/glad.h>\nint main(){return 0;}\n", encoding="utf-8")
        (root / "Semester_3/GrafKom/OpenGL_Project/glad.c").write_text("/* glad loader */\n", encoding="utf-8")
        (root / "Semester_3/GrafKom/OpenGL_Project/shaders/vertex.vert").write_text("#version 330 core\nvoid main(){}\n", encoding="utf-8")
        (root / "Semester_3/GrafKom/OpenGL_Project/shaders/fragment.frag").write_text("#version 330 core\nout vec4 FragColor;\n", encoding="utf-8")
        _make_sample_png(root / "Semester_3/GrafKom/OpenGL_Project/textures/brick.png", "TEX")
        (root / "Semester_3/GrafKom/OpenGL_Project/README.md").write_text("# OpenGL Project\nRun cmake.\n", encoding="utf-8")
        _make_sample_pdf(root / "Semester_3/GrafKom/OpenGL_Project/Laporan_GrafKom_OpenGL.pdf", "LAPORAN GRAFKOM OPENGL", pages=1)

        (root / "Semester_3/AI/A_Star.py").write_text("def astar(start, goal): return []\n", encoding="utf-8")
        (root / "Semester_3/AI/train.py").write_text("import math\nprint('train')\n", encoding="utf-8")
        (root / "Semester_3/AI/venv/site.py").write_text("# virtualenv file\n", encoding="utf-8")
        (root / "Semester_3/AI/README.md").write_text("# AI Scripts\n", encoding="utf-8")
        (root / "README.md").write_text("# Root random readme\n", encoding="utf-8")

        # Root admin/personal files + edge cases
        (root / "KTP Ataya Fiqri Risqullah.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "CV_Resume English pdf.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "Jadwal Kuliah Semester Genap.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "PPT First Gathering Diksar.pdf").write_bytes(b"")  # 0-byte PDF edge case!
        (root / "PDFmd.exe").write_bytes(b"MZ" + b"\x00" * 512)    # executable MUST be ignored!
        _make_docx(root / "Beasiswa Jardine/Surat Rekomendasi.docx", "Surat rekomendasi beasiswa Jardine UGM")
        _make_xlsx(root / "nilai rapot sma.xlsx", ["Matematika", "Fisika", "Nilai Rata-rata 95"])

        # Messy dump files inside `malas mode` to test Smart Auto-Sorter!
        (root / "Semester_3/malas mode/Latihan_Routing_OSPF.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        _make_docx(
            root / "Semester_3/malas mode/Tugas_Deadlock_OS.docx",
            "Tugas Sistem Operasi tentang Mutual Exclusion dan Coffman deadlock.",
        )

    def test_settings_store_corrupt_recovery_and_validation(self) -> None:
        cfg_path = self.base / "settings.json"
        cfg_path.write_text("{corrupt json!!!", encoding="utf-8")
        store = SettingsStore(cfg_path)
        self.assertEqual(store["ui_scale"], 100)
        self.assertEqual(store["file_filter_profile"], "academic_docs")
        self.assertTrue(len(store["morgana_bridge_token"]) >= 16)
        backups = list(self.base.glob("settings.json.corrupt-*"))
        self.assertEqual(len(backups), 1)

        store.set(ui_scale=999, drive_sync_interval_min=0, drive_sync_mode="invalid", file_filter_profile="bogus")
        self.assertEqual(store["ui_scale"], 150)
        self.assertEqual(store["drive_sync_interval_min"], 1)
        self.assertEqual(store["drive_sync_mode"], "two_way")
        self.assertEqual(store["file_filter_profile"], "academic_docs")

        store.set(file_filter_profile="strict_docs")
        self.assertEqual(store["file_filter_profile"], "strict_docs")

    def test_indexer_cs_filter_profiles_academic_detection_and_fts5(self) -> None:
        # 1) Default `academic_docs` mode: study docs IN, OpenGL/Python/random .md/repo textures OUT!
        rep = indexer.scan_vault(self.vault, self.db)
        self.assertEqual(rep.error, "")
        self.assertGreaterEqual(rep.indexed, 14)
        self.assertGreaterEqual(rep.skipped_code_or_filtered, 10)

        # CS coding clutter MUST be skipped by default!
        for skipped_rel in (
            "PDFmd.exe",
            "README.md",
            "Semester_3/AI/A_Star.py",
            "Semester_3/AI/train.py",
            "Semester_3/AI/venv/site.py",
            "Semester_3/AI/README.md",
            "Semester_3/GrafKom/OpenGL_Project/CMakeLists.txt",
            "Semester_3/GrafKom/OpenGL_Project/main.cpp",
            "Semester_3/GrafKom/OpenGL_Project/glad.c",
            "Semester_3/GrafKom/OpenGL_Project/shaders/fragment.frag",
            "Semester_3/GrafKom/OpenGL_Project/textures/brick.png",
            "Semester_3/GrafKom/OpenGL_Project/README.md",
        ):
            self.assertIsNone(self.db.get_file(skipped_rel), f"Should be ignored in academic_docs: {skipped_rel}")

        # Student PDF report INSIDE OpenGL project + Velvet Notes + Logo + Office docs MUST BE KEPT!
        self.assertIsNotNone(self.db.get_file("Semester_3/GrafKom/OpenGL_Project/Laporan_GrafKom_OpenGL.pdf"))
        self.assertIsNotNone(self.db.get_file("Velvet Notes/Ringkasan_OSPF.md"))
        self.assertIsNotNone(self.db.get_file("logo ugm/Logo_UGM_Biru.png"))
        zero_pdf = self.db.get_file("PPT First Gathering Diksar.pdf")
        self.assertIsNotNone(zero_pdf)
        self.assertEqual(zero_pdf["size"], 0)

        # Academic semester/course auto-detection MUST exclude `malas mode`!
        tree = self.db.get_academic_tree()
        sem_names = [s["semester"] for s in tree]
        self.assertEqual(sem_names, ["Semester 3", "Semester 2", "Semester 1"])
        self.assertEqual(indexer.to_roman(3), "III")
        sem3_courses = {c["name"] for c in tree[0]["courses"]}
        self.assertIn("JarKom", sem3_courses)
        self.assertIn("Basis Data", sem3_courses)
        self.assertIn("OS", sem3_courses)
        self.assertIn("GrafKom", sem3_courses)
        self.assertNotIn("malas mode", sem3_courses)

        # Admin & Essentials auto-flagging + unified `important` view (Admin + Pinned)
        admin_items = self.db.query_files(view="admin")
        admin_names = {i["name"] for i in admin_items}
        self.assertIn("Kartu Rencana Studi Semester Gasal 2026.pdf", admin_names)
        self.assertIn("KTP Ataya Fiqri Risqullah.pdf", admin_names)
        self.assertIn("Surat Rekomendasi.docx", admin_names)

        # Full-text extraction across Velvet Notes MD, DOCX, PPTX, and XLSX
        self.assertTrue(any("Ringkasan_OSPF" in i["name"] for i in self.db.query_files(search="connection-oriented")))
        self.assertTrue(any("Surat Rekomendasi" in i["name"] for i in self.db.query_files(search="Jardine")))
        self.assertTrue(any("Slide_Deadlock_OS" in i["name"] for i in self.db.query_files(search="Coffman")))
        self.assertTrue(any("nilai rapot" in i["name"] for i in self.db.query_files(search="Matematika")))

        # Second Brain overlay (pin, PARA, tags) + unified `important` view
        self.db.set_overlay("Semester_3/JarKom/Modul_OSPF_TCP.pdf", pinned=True, para_bucket="Area", tags=["uas", "jarkom"])
        self.assertEqual(len(self.db.query_files(view="pinned")), 1)
        imp_rels = {i["rel_path"] for i in self.db.query_files(view="important")}
        self.assertIn("Semester_3/JarKom/Modul_OSPF_TCP.pdf", imp_rels)
        self.assertIn("KTP Ataya Fiqri Risqullah.pdf", imp_rels)
        self.assertEqual(self.db.stats_summary()["important"], len(imp_rels))

        # Tricky FTS5 inputs must never crash
        for tricky in ("", "   ", "C++", "D:\\Kuliah", 'foo:"bar"', "a/b/c", "🔥🚀✨", "NOT OR AND"):
            _ = sanitize_fts_query(tricky)
            _ = self.db.query_files(search=tricky)

        # Path traversal guard
        self.assertIsNone(indexer.resolve_safe_vault_path(self.vault, "../../etc/passwd"))

        # Incremental scan skips unchanged files
        rep2 = indexer.scan_vault(self.vault, self.db)
        self.assertEqual(rep2.indexed, 0)
        self.assertEqual(rep2.skipped_unchanged, rep.indexed)

        # 2) `strict_docs` mode: strictly PDF, Word & PPT (+ Velvet Notes), removes Images & Excel!
        rep_strict = indexer.scan_vault(self.vault, self.db, file_filter_profile="strict_docs")
        self.assertIsNone(self.db.get_file("logo ugm/Logo_UGM_Biru.png"))
        self.assertIsNone(self.db.get_file("nilai rapot sma.xlsx"))
        self.assertIsNotNone(self.db.get_file("Semester_3/OS/Slide_Deadlock_OS.pptx"))
        self.assertIsNotNone(self.db.get_file("Velvet Notes/Ringkasan_OSPF.md"))
        self.assertGreaterEqual(rep_strict.removed_stale, 2)

        # 3) `all_files` mode: includes code & all .md (while still ignoring venv & .exe!)
        rep_all = indexer.scan_vault(self.vault, self.db, file_filter_profile="all_files")
        self.assertIsNotNone(self.db.get_file("Semester_3/AI/A_Star.py"))
        self.assertIsNotNone(self.db.get_file("Semester_3/GrafKom/OpenGL_Project/main.cpp"))
        self.assertIsNone(self.db.get_file("Semester_3/AI/venv/site.py"))
        self.assertIsNone(self.db.get_file("PDFmd.exe"))
        self.assertEqual(rep_all.skipped_code_or_filtered, 0)

        # Switch back to default `academic_docs` and confirm stale code rows are purged cleanly
        rep_back = indexer.scan_vault(self.vault, self.db, file_filter_profile="academic_docs")
        self.assertIsNone(self.db.get_file("Semester_3/AI/A_Star.py"))
        self.assertGreaterEqual(rep_back.removed_stale, 10)

    def test_drive_browser_lists_folders_first_and_downloads_files(self) -> None:
        svc = _FakeDriveService()
        top = drive_sync.create_drive_folder(svc, "Kuliah", "root").id
        drive_sync.create_drive_folder(svc, "Zeta", top)
        drive_sync.create_drive_folder(svc, "alpha", top)
        drive_sync.create_drive_folder(svc, ".velvet", top)
        fid = svc.add_file("Modul.pdf", top, b"%PDF-1.4 fake")
        svc.items[fid]["mimeType"] = "application/pdf"
        gdoc = svc.add_file("Catatan", top, b"%PDF exported")
        svc.items[gdoc]["mimeType"] = "application/vnd.google-apps.document"

        entries = drive_sync.list_drive_folder_contents(svc, top, rel_prefix="Semester 1")
        names = [e.name for e in entries]
        self.assertEqual(names, ["alpha", "Zeta", "Catatan", "Modul.pdf"])  # folders first, A-Z
        self.assertNotIn(".velvet", names)
        self.assertEqual(entries[3].rel_path, "Semester 1/Modul.pdf")
        self.assertTrue(entries[3].is_pdf)
        self.assertTrue(entries[2].is_exportable_google_doc)
        self.assertEqual(entries[2].local_name, "Catatan.pdf")

        with_hidden = drive_sync.list_drive_folder_contents(svc, top, include_hidden=True)
        self.assertIn(".velvet", [e.name for e in with_hidden])

        dest = self.base / "dl" / "Modul.pdf"
        out = drive_sync.download_drive_file_by_id(svc, fid, dest)
        self.assertEqual(out.read_bytes(), b"%PDF-1.4 fake")
        self.assertFalse(list(dest.parent.glob("*.tmp")))

        dest2 = self.base / "dl" / "Catatan.pdf"
        drive_sync.download_drive_file_by_id(svc, gdoc, dest2, export_mime="application/pdf")
        self.assertEqual(dest2.read_bytes(), b"%PDF exported")

    def test_google_drive_folder_picker_and_two_way_conflict_safe_sync(self) -> None:
        svc = _FakeDriveService()
        target_id = drive_sync.create_drive_folder(svc, "Velvet Kuliah Backup", "root").id
        folders = drive_sync.list_drive_folders(svc, "root")
        self.assertTrue(any(f.id == target_id and f.name == "Velvet Kuliah Backup" for f in folders))

        # Add a remote-only file inside Drive target folder
        svc.add_file("From_Phone_Note.md", target_id, b"# Note from phone\nSynced via Drive.\n")

        engine = drive_sync.DriveSyncEngine(svc, self.db)

        # 1) Dry run must NOT modify disk or Drive
        dry = engine.sync(self.vault, target_id, mode="two_way", dry_run=True)
        self.assertTrue(dry.ok)
        self.assertTrue(dry.dry_run)
        self.assertGreater(dry.uploaded, 0)
        self.assertEqual(dry.downloaded, 1)
        self.assertFalse((self.vault / "From_Phone_Note.md").exists())

        # 2) Real Two-Way Sync: uploads local tree (skipping PDFmd.exe!) + downloads remote file
        res1 = engine.sync(self.vault, target_id, mode="two_way", dry_run=False)
        self.assertTrue(res1.ok, res1.message)
        self.assertEqual(res1.downloaded, 1)
        self.assertTrue((self.vault / "From_Phone_Note.md").is_file())
        self.assertFalse(any(it["name"] == "PDFmd.exe" for it in svc.items.values()))

        # 3) Immediate re-sync must skip ALL byte-identical files (0 uploads, 0 downloads)
        res2 = engine.sync(self.vault, target_id, mode="two_way", dry_run=False)
        self.assertTrue(res2.ok)
        self.assertEqual(res2.uploaded, 0)
        self.assertEqual(res2.updated_remote, 0)
        self.assertEqual(res2.downloaded, 0)

        # 4) Conflict safety: modify BOTH local and Drive version of the same file
        local_note = self.vault / "From_Phone_Note.md"
        local_note.write_text("# Local edited version\n", encoding="utf-8")
        # Also mutate remote blob
        remote_id = self.db.all_drive_states()["From_Phone_Note.md"]["drive_file_id"]
        svc.blobs[remote_id] = b"# Remote edited version\n"
        svc.items[remote_id]["md5Checksum"] = hashlib.md5(b"# Remote edited version\n").hexdigest()

        res3 = engine.sync(self.vault, target_id, mode="two_way", dry_run=False)
        self.assertEqual(res3.conflicts, 1)
        # Local file untouched AND conflict copy saved beside it
        self.assertIn("Local edited", local_note.read_text(encoding="utf-8"))
        conflict_copies = list(self.vault.glob("From_Phone_Note (Drive conflict *).md"))
        self.assertEqual(len(conflict_copies), 1)
        self.assertIn("Remote edited", conflict_copies[0].read_text(encoding="utf-8"))

    def test_selective_folder_backup_filtering_and_drive_sync_dialog(self) -> None:
        # 1. Pure path matcher & local folder discovery
        self.assertTrue(drive_sync.is_rel_path_in_selected_folders("Semester_3/JarKom/a.pdf", []))
        self.assertTrue(drive_sync.is_rel_path_in_selected_folders("Semester_3/JarKom/a.pdf", ["Semester_3"]))
        self.assertTrue(drive_sync.is_rel_path_in_selected_folders("Semester_3/JarKom/a.pdf", ["Semester_3/JarKom"]))
        self.assertFalse(drive_sync.is_rel_path_in_selected_folders("Semester_1/Pancasila/a.pdf", ["Semester_3"]))
        self.assertTrue(drive_sync.is_rel_path_in_selected_folders(".velvet/strokes/abc.vnote.json", ["Semester_3"]))
        self.assertTrue(drive_sync.is_rel_path_in_selected_folders("README.md", [drive_sync.ROOT_FILES_TOKEN]))
        self.assertFalse(drive_sync.is_rel_path_in_selected_folders("README.md", ["Semester_3"]))

        # Create two distinct top-level course folders + a hidden .velvet file + a root file
        (self.vault / "Backup_Dipilih").mkdir(exist_ok=True)
        (self.vault / "Backup_Dipilih" / "Catatan_Penting.md").write_text("# Penting\n", encoding="utf-8")
        (self.vault / "Arsip_Lokal_Saja").mkdir(exist_ok=True)
        (self.vault / "Arsip_Lokal_Saja" / "Rahasia_Lokal.md").write_text("# Jangan sync\n", encoding="utf-8")
        (self.vault / ".velvet" / "strokes").mkdir(parents=True, exist_ok=True)
        (self.vault / ".velvet" / "index.json").write_text('{"version":1,"notes":[]}', encoding="utf-8")

        entries = drive_sync.list_local_backup_folders(self.vault)
        rels = [e["rel"] for e in entries]
        self.assertIn("Backup_Dipilih", rels)
        self.assertIn("Arsip_Lokal_Saja", rels)
        self.assertFalse(any(r.startswith(".velvet") for r in rels))

        # 2. Selective two-way DriveSyncEngine.sync uploads & downloads ONLY chosen folders (never deletes unselected)
        svc = _FakeDriveService()
        target_id = drive_sync.create_drive_folder(svc, "Velvet Selective Backup", "root").id
        f_dipilih = drive_sync.create_drive_folder(svc, "Backup_Dipilih", target_id).id
        f_lain = drive_sync.create_drive_folder(svc, "Folder_Drive_Lain", target_id).id
        svc.add_file("Dari_Android.md", f_dipilih, b"# Dari Android\n")
        svc.add_file("Tidak_Diunduh.md", f_lain, b"# Jangan diunduh\n")

        engine = drive_sync.DriveSyncEngine(svc, self.db)
        res = engine.sync(
            self.vault,
            target_id,
            mode="two_way",
            dry_run=False,
            selected_folders=["Backup_Dipilih"],
        )
        self.assertTrue(res.ok, res.message)
        self.assertIn("1 folder terpilih", res.message)

        uploaded_names = {it["name"] for it in svc.items.values() if it["mimeType"] != drive_sync.FOLDER_MIME}
        self.assertIn("Catatan_Penting.md", uploaded_names)
        self.assertIn("index.json", uploaded_names)  # `.velvet/` preserved for synced notes
        self.assertNotIn("Rahasia_Lokal.md", uploaded_names)
        self.assertTrue((self.vault / "Backup_Dipilih" / "Dari_Android.md").is_file())
        self.assertFalse((self.vault / "Folder_Drive_Lain" / "Tidak_Diunduh.md").exists())
        # Unselected local folder was never touched or deleted
        self.assertTrue((self.vault / "Arsip_Lokal_Saja" / "Rahasia_Lokal.md").is_file())

        # 3. Offscreen DriveSyncDialog selective folder checklist persistence & empty-selection guard
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        from settings_store import SettingsStore
        from ui_dialogs import DriveSyncDialog

        app = QApplication.instance() or QApplication([])
        st = SettingsStore(self.base / "settings_drive_sel.json")
        st.set(vault_path=str(self.vault))
        dlg = DriveSyncDialog(st, self.db, self.base / "data_drive_sel", ui_scale=1.0)
        dlg.show()
        app.processEvents()

        # Default: Backup All checked, checklist disabled
        self.assertTrue(dlg.chk_backup_all.isChecked())
        self.assertFalse(dlg.folder_backup_list.isEnabled())

        # Switch to selective mode with 0 folders checked -> must reject save cleanly
        dlg.chk_backup_all.setChecked(False)
        self.assertTrue(dlg.folder_backup_list.isEnabled())
        self.assertFalse(dlg._save_form_to_settings())

        # Check "Backup_Dipilih" -> saves cleanly into SettingsStore
        for i in range(dlg.folder_backup_list.count()):
            it = dlg.folder_backup_list.item(i)
            if it and it.data(Qt.ItemDataRole.UserRole) == "Backup_Dipilih":
                it.setCheckState(Qt.CheckState.Checked)
        self.assertTrue(dlg._save_form_to_settings())
        self.assertEqual(st["drive_sync_folders"], ["Backup_Dipilih"])
        dlg.close()
        app.processEvents()

    def test_morgana_bridge_schema_compatibility_and_loopback_api(self) -> None:
        # Prepare a mock Morgana Companion data folder
        morgana_dir = self.base / "Morgana-Companion"
        morgana_dir.mkdir()
        (morgana_dir / "morgana_list.md").write_text("# Morgana\n", encoding="utf-8")
        (morgana_dir / "settings.json").write_text(json.dumps({
            "ai_provider": "gemini",
            "ai_model": "gemini-3.5-flash-lite",
            "ai_api_key": "test-dummy-key-never-logged",
        }), encoding="utf-8")

        # Push task, note, and Social Stat XP from Velvet Storage -> Morgana
        dl = datetime.now() + timedelta(days=2)
        t, err = morgana_bridge.push_task_to_morgana(morgana_dir, "Review JarKom OSPF", priority="high", deadline=dl, stat="knowledge")
        self.assertEqual(err, "")
        self.assertIsNotNone(t)

        n, err = morgana_bridge.push_note_to_morgana(morgana_dir, "Ringkasan Deadlock", "4 syarat Coffman.", category="Study", tags=["os"])
        self.assertEqual(err, "")
        self.assertIsNotNone(n)

        e, err = morgana_bridge.award_morgana_stat(morgana_dir, stat="knowledge", activity="Distilled OSPF", points=3)
        self.assertEqual(err, "")
        self.assertIsNotNone(e)

        # Cross-verify against REAL Morgana-Companion storage_manager.py if present in workspace!
        real_morgana_repo = Path("/home/antigravity/AtayaFiqriRisqullah/Morgana-Companion")
        if real_morgana_repo.is_dir():
            sys.path.insert(0, str(real_morgana_repo))
            try:
                import storage_manager as real_sm
                ts = real_sm.TaskStore(morgana_dir / "tasks.json")
                ns = real_sm.NoteStore(morgana_dir / "notes.json")
                ss = real_sm.SocialStatsStore(morgana_dir / "social_stats.json")
                self.assertEqual(len(ts.all()), 1)
                self.assertEqual(ts.all()[0]["title"], "Review JarKom OSPF")
                self.assertEqual(ts.all()[0]["stat"], "knowledge")
                self.assertEqual(len(ns.all()), 1)
                self.assertEqual(ss.total_for("knowledge"), 3)
            finally:
                sys.path.remove(str(real_morgana_repo))

        # Promote Morgana Note -> Velvet Vault .md
        snap = morgana_bridge.read_morgana_snapshot(morgana_dir)
        self.assertTrue(snap.connected)
        self.assertEqual(len(snap.pending_tasks), 1)
        self.assertEqual(snap.stat_totals["knowledge"], 3)
        promoted, perr = morgana_bridge.promote_morgana_note_to_vault(snap.active_notes[0], self.vault, "Semester_3/OS")
        self.assertEqual(perr, "")
        self.assertTrue(promoted is not None and promoted.is_file())

        # Live Loopback HTTP Bridge API tests
        indexer.scan_vault(self.vault, self.db)
        captured: list[str] = []
        srv = morgana_bridge.VelvetBridgeServer(
            db=self.db,
            vault_path_getter=lambda: str(self.vault),
            inbox_folder_getter=lambda: "Velvet Notes",
            token="secret-local-token",
            port=0,
            bridge_info_path=self.base / "bridge_info.json",
            on_capture=lambda rel: captured.append(rel),
        )
        self.assertTrue(srv.start())
        try:
            base_url = f"http://127.0.0.1:{srv.port}"
            # Unauthenticated /api/ping -> 200
            with urllib.request.urlopen(f"{base_url}/api/ping", timeout=3) as r:
                self.assertTrue(json.loads(r.read())["ok"])

            # Missing token on /api/search -> 401
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/api/search?q=OSPF", timeout=3)
            self.assertEqual(ctx.exception.code, 401)

            # Authenticated /api/search -> finds OSPF note
            req = urllib.request.Request(f"{base_url}/api/search?q=OSPF", headers={"X-Velvet-Token": "secret-local-token"})
            with urllib.request.urlopen(req, timeout=3) as r:
                data = json.loads(r.read())
                self.assertTrue(data["ok"])
                self.assertTrue(any("OSPF" in x["name"] for x in data["results"]))

            # Authenticated POST /api/capture -> writes Markdown note inside vault
            cap_req = urllib.request.Request(
                f"{base_url}/api/capture",
                data=json.dumps({"title": "Catatan Cepat dari Morgana", "content": "Belajar UAS Jarkom", "folder": "Semester_3/JarKom"}).encode(),
                headers={"X-Velvet-Token": "secret-local-token", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(cap_req, timeout=3) as r:
                cdata = json.loads(r.read())
                self.assertTrue(cdata["ok"])
                self.assertTrue((self.vault / cdata["rel_path"]).is_file())
                self.assertEqual(len(captured), 1)
        finally:
            srv.stop()

    def test_spring_physics_and_idle_stop(self) -> None:
        from motion import Spring
        s = Spring(0.0, stiffness=300.0)
        s.target = 1.0
        steps = 0
        while s.step(1 / 60.0) and steps < 300:
            steps += 1
        self.assertTrue(s.at_rest)
        self.assertAlmostEqual(s.value, 1.0, places=3)
        self.assertLess(steps, 120)

    def test_p3r_audio_engine_and_moon_hud_helpers(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        import audio_manager
        from velvet_widgets import compute_moon_phase, p3r_time_period

        app = QApplication.instance() or QApplication([])
        # All 9 P3R WAV files must exist and load cleanly into RAM PCM
        mgr = audio_manager.init_audio(None, enabled=True, volume_pct=80)
        try:
            self.assertEqual(set(mgr.loaded_keys), set(audio_manager.SFX_FILES.keys()))
            for key in audio_manager.SFX_FILES:
                self.assertGreater(len(mgr._pcm[key]), 1000)
                # Safe silent degradation in offscreen mode (no crash)
                mgr.play(key)
            audio_manager.set_sfx_volume(150)
            self.assertEqual(audio_manager.get_sfx_volume(), 100)
            audio_manager.set_sound_enabled(False)
            self.assertFalse(audio_manager.is_sound_enabled())
            self.assertFalse(audio_manager.play_sfx("select"))
        finally:
            audio_manager.shutdown_audio()

        # Moon phase & Persona 3 Reload time-of-day periods
        cyc, lbl, days = compute_moon_phase(datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc))
        self.assertTrue(0.0 <= cyc < 1.0)
        self.assertTrue(len(lbl) >= 3)
        self.assertTrue(0 <= days <= 30)
        self.assertEqual(p3r_time_period(datetime(2026, 12, 5, 0, 15)), "DARK HOUR")
        self.assertEqual(p3r_time_period(datetime(2026, 12, 5, 16, 0)), "AFTER SCHOOL")
        self.assertEqual(p3r_time_period(datetime(2026, 12, 5, 20, 0)), "EVENING")

    def test_smart_auto_organizer_plan_apply_overlay_and_undo(self) -> None:
        rep = indexer.scan_vault(self.vault, self.db)
        self.assertEqual(rep.error, "")

        # Verify messy/loose detection, smart categories, direct subfolders & sort orders
        stats = self.db.stats_summary()
        self.assertGreaterEqual(stats["loose"], 6)
        loose_items = self.db.query_files(view="loose")
        loose_names = {i["name"] for i in loose_items}
        self.assertIn("Latihan_Routing_OSPF.pdf", loose_names)
        self.assertIn("Tugas_Deadlock_OS.docx", loose_names)
        self.assertIn("KTP Ataya Fiqri Risqullah.pdf", loose_names)
        self.assertNotIn("Modul_OSPF_TCP.pdf", loose_names)
        self.assertNotIn("Laporan_GrafKom_OpenGL.pdf", loose_names)

        cats = dict(self.db.get_smart_categories())
        self.assertIn("Admin & Essentials", cats)
        self.assertIn("Academic & Courses", cats)

        sem3_subs = dict((name, cnt) for _rel, name, cnt in self.db.get_direct_subfolders("Semester_3"))
        self.assertIn("JarKom", sem3_subs)
        self.assertIn("malas mode", sem3_subs)

        for sort_mode in ("newest", "oldest", "name_asc", "name_desc", "size_desc", "type"):
            res_sorted = self.db.query_files(sort_by=sort_mode)
            self.assertGreater(len(res_sorted), 10)

        # Smart folder suggestions for incoming dropped/imported files
        f_admin, _ = auto_organizer.suggest_folder_for_file(self.vault, self.db, "KRS_Semester_4.pdf")
        self.assertEqual(f_admin, "Admin & Essentials/Akademik & Ujian")
        f_jarkom, _ = auto_organizer.suggest_folder_for_file(self.vault, self.db, "Tugas_OSPF_Subnetting.pdf")
        self.assertEqual(f_jarkom, "Semester_3/JarKom")
        f_basdat, _ = auto_organizer.suggest_folder_for_file(
            self.vault, self.db, "catatan_kuliah_hari_ini.docx", "Materi normalisasi BCNF dan SQL transaksi"
        )
        self.assertEqual(f_basdat, "Semester_3/Basis Data")

        # Pin & tag a messy DOCX BEFORE auto-sorting to verify overlay preservation!
        deadlock_src = "Semester_3/malas mode/Tugas_Deadlock_OS.docx"
        self.db.set_overlay(deadlock_src, pinned=True, para_bucket="Area", tags=["penting", "uas"])

        proposals = auto_organizer.build_sort_plan(self.vault, self.db, strategy="smart_college")
        by_src = {p.src_rel: p for p in proposals}
        # Clean course docs & files inside code projects MUST NEVER be disturbed!
        self.assertNotIn("Semester_3/JarKom/Modul_OSPF_TCP.pdf", by_src)
        self.assertNotIn("Semester_3/GrafKom/OpenGL_Project/Laporan_GrafKom_OpenGL.pdf", by_src)
        # Messy files must route to exact semantic destinations!
        self.assertEqual(by_src["KTP Ataya Fiqri Risqullah.pdf"].dst_rel, "Admin & Essentials/Identitas & CV/KTP Ataya Fiqri Risqullah.pdf")
        self.assertEqual(
            by_src["Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf"].dst_rel,
            "Admin & Essentials/Akademik & Ujian/Kartu Rencana Studi Semester Gasal 2026.pdf",
        )
        self.assertEqual(by_src["Semester_3/malas mode/Latihan_Routing_OSPF.pdf"].dst_rel, "Semester_3/JarKom/Latihan_Routing_OSPF.pdf")
        self.assertEqual(by_src[deadlock_src].dst_rel, "Semester_3/OS/Tugas_Deadlock_OS.docx")

        # Even if user switches to `all_files` + `by_type`, Auto-Sort MUST NEVER touch files inside `OpenGL_Project`!
        indexer.scan_vault(self.vault, self.db, file_filter_profile="all_files")
        by_type_props = auto_organizer.build_sort_plan(self.vault, self.db, strategy="by_type")
        self.assertFalse(any("OpenGL_Project/" in p.src_rel for p in by_type_props))
        indexer.scan_vault(self.vault, self.db, file_filter_profile="academic_docs")

        # Apply sort plan safely & verify disk + preserved SQLite overlay
        history_path = self.base / "sort_history.json"
        exec_rep = auto_organizer.apply_sort_plan(self.vault, self.db, proposals, history_path, strategy="smart_college")
        self.assertTrue(exec_rep.ok)
        self.assertEqual(exec_rep.moved, len(proposals))
        self.assertTrue((self.vault / "Semester_3/JarKom/Latihan_Routing_OSPF.pdf").is_file())
        self.assertTrue((self.vault / "Semester_3/OS/Tugas_Deadlock_OS.docx").is_file())
        self.assertFalse((self.vault / deadlock_src).exists())

        indexer.scan_vault(self.vault, self.db)
        moved_item = self.db.get_file("Semester_3/OS/Tugas_Deadlock_OS.docx")
        self.assertIsNotNone(moved_item)
        self.assertTrue(moved_item["pinned"])
        self.assertEqual(moved_item["para_bucket"], "Area")
        self.assertIn("penting", moved_item["tags"])
        self.assertFalse(moved_item["is_messy"])

        undo_cnt, undo_ts = auto_organizer.undo_stack_info(history_path)
        self.assertEqual(undo_cnt, len(proposals))
        self.assertTrue(bool(undo_ts))

        # 1-Click Undo restores EVERY file + SQLite overlay & prunes empty created folders!
        undo_rep = auto_organizer.undo_last_sort(self.vault, self.db, history_path)
        self.assertTrue(undo_rep.ok)
        self.assertEqual(undo_rep.moved, len(proposals))
        self.assertTrue((self.vault / deadlock_src).is_file())
        self.assertTrue((self.vault / "KTP Ataya Fiqri Risqullah.pdf").is_file())
        self.assertFalse((self.vault / "Admin & Essentials").exists())

        indexer.scan_vault(self.vault, self.db)
        restored_item = self.db.get_file(deadlock_src)
        self.assertIsNotNone(restored_item)
        self.assertTrue(restored_item["pinned"])
        self.assertIn("penting", restored_item["tags"])
        self.assertEqual(auto_organizer.undo_stack_info(history_path)[0], 0)

        # Path traversal guard on move_single_vault_file
        _, move_err = auto_organizer.move_single_vault_file(self.vault, self.db, deadlock_src, "../../outside_vault")
        self.assertTrue(bool(move_err))

    def test_vault_tools_duplicates_cheatsheet_and_study_companion(self) -> None:
        # Create an exact duplicate of JarKom PDF inside messy `malas mode`
        # AND an exact duplicate shader inside OpenGL_Project (which MUST be ignored in default mode!)
        src_pdf = self.vault / "Semester_3/JarKom/Modul_OSPF_TCP.pdf"
        dup_pdf = self.vault / "Semester_3/malas mode/Modul_OSPF_TCP (copy).pdf"
        dup_pdf.write_bytes(src_pdf.read_bytes())
        sh_src = self.vault / "Semester_3/GrafKom/OpenGL_Project/shaders/vertex.vert"
        sh_dup = self.vault / "Semester_3/GrafKom/OpenGL_Project/shaders/vertex_copy.vert"
        sh_dup.write_bytes(sh_src.read_bytes())

        indexer.scan_vault(self.vault, self.db)

        # 1) Duplicate Finder keeps clean JarKom PDF, flags messy copy, and IGNORES OpenGL shaders!
        groups = vault_tools.find_duplicate_files(self.vault)
        self.assertTrue(any(
            g.keep_rel == "Semester_3/JarKom/Modul_OSPF_TCP.pdf"
            and "Semester_3/malas mode/Modul_OSPF_TCP (copy).pdf" in g.redundant_rels
            for g in groups
        ))
        self.assertFalse(any("vertex.vert" in g.keep_rel for g in groups))
        deleted, reclaimed, errs = vault_tools.delete_duplicate_files(
            self.vault, ["Semester_3/malas mode/Modul_OSPF_TCP (copy).pdf", "../../etc/passwd"]
        )
        self.assertEqual(deleted, 1)
        self.assertGreater(reclaimed, 50)
        self.assertEqual(errs, [])
        self.assertFalse(dup_pdf.exists())
        self.assertTrue(src_pdf.is_file())
        indexer.scan_vault(self.vault, self.db)

        # 2) Margin Study Notes on a PDF become instantly searchable via FTS5!
        krs_rel = "Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf"
        self.db.set_overlay(
            krs_rel,
            custom_note="Wajib tanda tangan dosen wali sebelum tanggal 15!",
            study_status="reading",
            last_page=1,
        )
        hits = self.db.query_files(search="dosen wali")
        self.assertTrue(any(h["rel_path"] == krs_rel for h in hits))
        krs_loaded = self.db.get_file(krs_rel)
        self.assertEqual(krs_loaded["study_status"], "reading")
        self.assertEqual(krs_loaded["last_page"], 1)

        # 3) Study Status & Course Readiness tracker
        self.db.set_overlay("Semester_3/JarKom/Modul_OSPF_TCP.pdf", study_status="mastered", tags=["uas"])
        readiness = {r["course"]: r for r in self.db.get_course_readiness()}
        self.assertIn("JarKom", readiness)
        self.assertEqual(readiness["JarKom"]["mastered"], 1)
        self.assertEqual(readiness["JarKom"]["percent"], 100)

        # 4) Auto-discovered Related Files across folders!
        related = self.db.find_related_files("Semester_3/JarKom/Modul_OSPF_TCP.pdf", limit=5)
        self.assertTrue(any("OSPF" in r["name"] for r in related))

        # 5) Exam Cheat-Sheet Compiler merges PDF Margin Notes into 1 .md inside `Velvet Notes`!
        self.db.set_overlay(
            "Semester_3/JarKom/Modul_OSPF_TCP.pdf",
            custom_note="Hafalkan LSA type 1-5 untuk UAS!",
        )
        out_path, included, err = vault_tools.compile_study_cheatsheet(
            self.vault, self.db, semester="Semester 3", course="JarKom", dest_folder="Velvet Notes"
        )
        self.assertEqual(err, "")
        self.assertIsNotNone(out_path)
        self.assertTrue(out_path.is_file())
        self.assertGreaterEqual(included, 1)
        cheat_text = out_path.read_text(encoding="utf-8")
        self.assertIn("Hafalkan LSA type 1-5", cheat_text)
        self.assertIn("[x] MASTERED", cheat_text)

    def test_offscreen_ui_dialogs_and_multiscale_render(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        import main as app_main
        import ui_dialogs
        from velvet_widgets import ROLE_ROW_KIND

        app = QApplication.instance() or QApplication([])
        data_dir = self.base / "app_data"
        win = app_main.VelvetMainWindow(data_dir=data_dir)
        win.settings.set(minimize_to_tray=False, morgana_data_dir=str(self.base / "Morgana-Companion"))
        shot_dir = os.environ.get("VELVET_QA_SHOT_DIR", "")

        # Capture P3R Welcome page before mounting vault
        win.show()
        win.header._reveal.snap(1.0)
        app.processEvents()
        if shot_dir:
            Path(shot_dir).mkdir(parents=True, exist_ok=True)
            win.grab().save(str(Path(shot_dir) / "p3r_welcome_100.png"))

        # Mount & index synchronously (default `academic_docs` mode ignores OpenGL/Python/.md clutter!)
        win.settings.record_recent_vault(str(self.vault))
        scan_rep = indexer.scan_vault(
            self.vault,
            win.db,
            win.settings["ignore_patterns"],
            file_filter_profile=win.settings["file_filter_profile"],
            notes_inbox_folder=win.settings["notes_inbox_folder"],
        )
        win._last_skipped_code = scan_rep.skipped_code_or_filtered
        self.assertGreaterEqual(win._last_skipped_code, 10)
        win.db.set_overlay(
            "Semester_3/JarKom/Modul_OSPF_TCP.pdf",
            pinned=True, study_status="mastered",
        )
        win.db.set_overlay(
            "Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf",
            custom_note="Bawa KRS cetak saat ujian UTS & UAS. Cek jadwal ruang lab.",
            study_status="reading",
            last_page=1,
        )
        win.db.touch_opened("Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf")
        win._refresh_all_views()
        app.processEvents()

        # Google Drive tab: not connected -> clean empty state, full-width page, then restore
        self.assertIn("drive", win._nav_buttons)
        win._show_drive_browser()
        app.processEvents()
        self.assertEqual(win.detail_stack.currentIndex(), 4)
        self.assertTrue(win.list_panel.isHidden())
        self.assertFalse(win.drive_page.empty_card.isHidden())
        win._select_view("all")
        app.processEvents()
        self.assertNotEqual(win.detail_stack.currentIndex(), 4)
        self.assertFalse(win.list_panel.isHidden())

        # Verify Guided Home Hub ("Beranda") auto-shows with skipped code count & zero coding noise!
        self.assertEqual(win.detail_stack.currentIndex(), 3)
        self.assertIn("file coding diabaikan", win.lbl_stats.text())
        self.assertTrue(win.tidy_banner.isVisible())
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_hub_100.png"))

        # Test Visual PDF Preview WITHOUT margin note -> margin drawer MUST start collapsed for huge PDF view!
        win.open_vault_item("Semester_3/JarKom/Modul_OSPF_TCP.pdf")
        app.processEvents()
        self.assertEqual(win.detail_stack.currentIndex(), 2)
        self.assertEqual(win.preview_stack.currentIndex(), 0)
        self.assertFalse(win.insp_margin_note.isVisible())
        self.assertTrue(win.insp_related_row.isVisible())
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_pdf_clean_100.png"))

        # Test Visual PDF Preview WITH saved margin note -> remembered page + auto-expanded margin note!
        win.open_vault_item("Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf")
        app.processEvents()
        self.assertEqual(win.pdf_preview._page_count, 2)
        self.assertEqual(win.pdf_preview._current_page, 1)  # Remembered last_page!
        self.assertTrue(win.insp_margin_note.isVisible())
        win.pdf_preview.go_to_page(0)
        app.processEvents()
        self.assertEqual(win.db.get_file("Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf")["last_page"], 0)
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_pdf_preview_100.png"))

        # Test Interactive Image Preview (real PNG + zoom/rotate!)
        win.open_vault_item("logo ugm/Logo_UGM_Biru.png")
        app.processEvents()
        self.assertEqual(win.detail_stack.currentIndex(), 2)
        self.assertEqual(win.preview_stack.currentIndex(), 1)
        self.assertIsNotNone(win.img_preview._base_pix)
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_image_preview_100.png"))

        # Test Velvet Notes Markdown Editor + multi-scale (85%, 100%, 130%)
        win.open_vault_item("Velvet Notes/Ringkasan_OSPF.md")
        self.assertEqual(win.detail_stack.currentIndex(), 1)
        group_rows = [
            win.file_list.item(i) for i in range(win.file_list.count())
            if win.file_list.item(i).data(ROLE_ROW_KIND) == "group"
        ]
        self.assertGreaterEqual(len(group_rows), 2)
        win._on_file_selected(group_rows[0], None)

        # Render Guided Home Hub & PDF view at 85%, 100%, 130% to verify zero clipping
        win._show_command_hub()
        win.notify("14 dokumen kuliah siap — 10+ file coding diabaikan!", tone="velvet")
        win._toast._show.snap(1.0)
        win.celebrate(win.emblem, tone="velvet")
        app.processEvents()

        for sc in (85, 100, 130):
            win._apply_ui_scale(sc, persist=False)
            win._toast._show.snap(1.0)
            win._toast._reposition()
            app.processEvents()
            pix = win.grab()
            self.assertGreater(pix.width(), 600)
            self.assertGreater(pix.height(), 400)
            if shot_dir:
                pix.save(str(Path(shot_dir) / f"p3r_main_{sc}.png"))

        # Exercise sidebar views ("important", "loose") & Folder Breadcrumb Navigation
        win._apply_ui_scale(100, persist=False)
        win._toast.stop_all()
        win._sparkles.stop_all()
        win._select_view("important")
        app.processEvents()
        self.assertGreaterEqual(win.file_list.count(), 5)
        win._navigate_to_folder("Semester_3")
        app.processEvents()
        folder_rows = [
            win.file_list.item(i) for i in range(win.file_list.count())
            if win.file_list.item(i).data(ROLE_ROW_KIND) == "folder"
        ]
        self.assertGreaterEqual(len(folder_rows), 4)
        win._navigate_back()
        win._clear_filters()

        # Open -> close -> reopen lifecycle test on ALL frameless P3R VelvetFluidDialogs
        for dlg_name, factory in (
            ("quickjump", lambda: ui_dialogs.QuickJumpDialog(win.settings, win.db, 1.0, win)),
            ("duplicates", lambda: ui_dialogs.DuplicateFinderDialog(win.settings, 1.0, win)),
            ("cheatsheet", lambda: ui_dialogs.CheatSheetDialog(win.settings, win.db, 1.0, win)),
            ("autosort", lambda: ui_dialogs.AutoSortDialog(win.settings, win.db, data_dir, ui_scale=1.0, parent=win)),
            ("move", lambda: ui_dialogs.MoveFilesDialog(win.settings, win.db, ["Semester_3/malas mode/Latihan_Routing_OSPF.pdf"], 1.0, win)),
            ("drive", lambda: ui_dialogs.DriveSyncDialog(win.settings, win.db, data_dir, 1.0, win)),
            ("morgana", lambda: ui_dialogs.MorganaBridgeDialog(win.settings, win.bridge_server, win._current_item, 1.0, win)),
            ("capture", lambda: ui_dialogs.QuickCaptureDialog(win.settings, win.db, "Velvet Notes", 1.0, win)),
            ("ask", lambda: ui_dialogs.AskVaultDialog(win.settings, win.db, 1.0, win)),
            ("settings", lambda: ui_dialogs.SettingsDialog(win.settings, 1.0, win)),
        ):
            for cycle in range(2):
                dlg = factory()
                dlg.show()
                dlg._open.snap(1.0)
                app.processEvents()
                pix = dlg.grab()
                self.assertGreater(pix.width(), 300)
                if shot_dir and cycle == 0 and dlg_name in ("quickjump", "duplicates", "cheatsheet", "autosort", "settings"):
                    pix.save(str(Path(shot_dir) / f"p3r_dialog_{dlg_name}_100.png"))
                dlg.close()
                app.processEvents()

        win._quitting = True
        win.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
