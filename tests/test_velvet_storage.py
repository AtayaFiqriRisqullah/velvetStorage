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
from settings_store import SettingsStore
from vault_db import VaultDB, sanitize_fts_query


# ---------------------------------------------------------------------------
# Helpers: valid minimal Office files & Fake Google Drive v3 API service
# ---------------------------------------------------------------------------
def _make_docx(path: Path, text: str) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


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
        """Mirror the user's real Windows folder hierarchy from their two screenshots."""
        for rel in (
            "Beasiswa Jardine",
            "logo ugm",
            "Semester 1/Alpro",
            "Semester 2/Struktur Data",
            "Semester_3/AI",
            "Semester_3/Basis Data",
            "Semester_3/DAA",
            "Semester_3/GrafKom",
            "Semester_3/JarKom",
            "Semester_3/KKI",
            "Semester_3/malas mode",
            "Semester_3/Metnum",
            "Semester_3/OS",
            "Semester_3/Penulisan",
            "Semester_3/rpkps",
        ):
            (root / rel).mkdir(parents=True, exist_ok=True)

        # Notes & docs
        (root / "Semester_3/JarKom/Catatan OSPF & TCP.md").write_text(
            "# Jaringan Komputer — OSPF & TCP\n\nTCP bersifat connection-oriented dengan 3-way handshake, "
            "sedangkan UDP bersifat connectionless dan cepat.\n",
            encoding="utf-8",
        )
        (root / "Semester_3/OS/Deadlock Notes.md").write_text(
            "# Operating Systems — Deadlock\n\n4 Coffman conditions: Mutual Exclusion, Hold and Wait, "
            "No Preemption, Circular Wait.\n",
            encoding="utf-8",
        )
        (root / "Semester_3/Basis Data/Normalisasi BCNF.md").write_text(
            "# Normalisasi Basis Data\n\n1NF -> 2NF -> 3NF -> BCNF menghilangkan anomali redundansi.\n",
            encoding="utf-8",
        )
        (root / "Semester_3/AI/A_Star.py").write_text("def astar(start, goal): return []\n", encoding="utf-8")
        (root / "Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "Semester_3/KARTU UJIAN TENGAH SEMESTER.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "Semester 1/Alpro/Dasar_C.md").write_text("# Dasar Pemrograman\nPointer & array.\n", encoding="utf-8")
        (root / "Semester 2/Struktur Data/BST.md").write_text("# Binary Search Tree\nO(log n) average lookup.\n", encoding="utf-8")

        # Root admin/personal files + edge cases from screenshot 2
        (root / "KTP Ataya Fiqri Risqullah.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "CV_Resume English pdf.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "Jadwal Kuliah Semester Genap.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "PPT First Gathering Diksar.pdf").write_bytes(b"")  # 0-byte PDF edge case!
        (root / "PDFmd.exe").write_bytes(b"MZ" + b"\x00" * 512)    # executable MUST be ignored!
        _make_docx(root / "Beasiswa Jardine/Surat Rekomendasi.docx", "Surat rekomendasi beasiswa Jardine UGM")
        _make_xlsx(root / "nilai rapot sma.xlsx", ["Matematika", "Fisika", "Nilai Rata-rata 95"])
        # Messy dump files inside `malas mode` and root to test Smart Auto-Sorter!
        (root / "Semester_3/malas mode/Latihan_Routing_OSPF.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (root / "Semester_3/malas mode/catatan_deadlock.md").write_text(
            "# Deadlock Cepat\nMutual exclusion dan Coffman deadlock pada sistem operasi.\n",
            encoding="utf-8",
        )
        (root / "catatan_acak_kuliah.md").write_text(
            "# Catatan Cepat\nIde proyek dan pengingat tugas minggu ini.\n",
            encoding="utf-8",
        )

    def test_settings_store_corrupt_recovery_and_validation(self) -> None:
        cfg_path = self.base / "settings.json"
        cfg_path.write_text("{corrupt json!!!", encoding="utf-8")
        store = SettingsStore(cfg_path)
        self.assertEqual(store["ui_scale"], 100)
        self.assertTrue(len(store["morgana_bridge_token"]) >= 16)
        backups = list(self.base.glob("settings.json.corrupt-*"))
        self.assertEqual(len(backups), 1)

        store.set(ui_scale=999, drive_sync_interval_min=0, drive_sync_mode="invalid")
        self.assertEqual(store["ui_scale"], 150)
        self.assertEqual(store["drive_sync_interval_min"], 1)
        self.assertEqual(store["drive_sync_mode"], "two_way")

    def test_indexer_academic_detection_extraction_and_fts5_edge_cases(self) -> None:
        rep = indexer.scan_vault(self.vault, self.db)
        self.assertEqual(rep.error, "")
        self.assertGreaterEqual(rep.indexed, 13)

        # Executable ignored, 0-byte PDF indexed gracefully without crashing
        self.assertIsNone(self.db.get_file("PDFmd.exe"))
        zero_pdf = self.db.get_file("PPT First Gathering Diksar.pdf")
        self.assertIsNotNone(zero_pdf)
        self.assertEqual(zero_pdf["size"], 0)

        # Academic semester/course auto-detection (handles both `Semester 1` and `Semester_3`)
        tree = self.db.get_academic_tree()
        sem_names = [s["semester"] for s in tree]
        self.assertEqual(sem_names, ["Semester 3", "Semester 2", "Semester 1"])
        self.assertEqual(indexer.to_roman(3), "III")
        sem3_courses = {c["name"] for c in tree[0]["courses"]}
        self.assertIn("JarKom", sem3_courses)
        self.assertIn("Basis Data", sem3_courses)
        self.assertIn("OS", sem3_courses)

        # Admin & Essentials auto-flagging
        admin_items = self.db.query_files(view="admin")
        admin_names = {i["name"] for i in admin_items}
        self.assertIn("Kartu Rencana Studi Semester Gasal 2026.pdf", admin_names)
        self.assertIn("KARTU UJIAN TENGAH SEMESTER.pdf", admin_names)
        self.assertIn("KTP Ataya Fiqri Risqullah.pdf", admin_names)
        self.assertIn("CV_Resume English pdf.pdf", admin_names)
        self.assertIn("nilai rapot sma.xlsx", admin_names)
        self.assertIn("Surat Rekomendasi.docx", admin_names)

        # Full-text extraction across Markdown, DOCX, and XLSX
        self.assertTrue(any("OSPF" in i["name"] for i in self.db.query_files(search="connection-oriented")))
        self.assertTrue(any("Surat Rekomendasi" in i["name"] for i in self.db.query_files(search="Jardine")))
        self.assertTrue(any("nilai rapot" in i["name"] for i in self.db.query_files(search="Matematika")))

        # Second Brain overlay (pin, PARA, tags)
        self.db.set_overlay("Semester_3/JarKom/Catatan OSPF & TCP.md", pinned=True, para_bucket="Area", tags=["uas", "jarkom"])
        self.assertEqual(len(self.db.query_files(view="pinned")), 1)
        self.assertEqual(len(self.db.query_files(para="Area")), 1)
        self.assertEqual(len(self.db.query_files(tag="uas")), 1)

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
        self.assertIn("catatan_deadlock.md", loose_names)
        self.assertIn("KTP Ataya Fiqri Risqullah.pdf", loose_names)
        self.assertNotIn("Catatan OSPF & TCP.md", loose_names)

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
            self.vault, self.db, "catatan_kuliah_hari_ini.md", "Materi normalisasi BCNF dan SQL transaksi"
        )
        self.assertEqual(f_basdat, "Semester_3/Basis Data")

        # Pin & tag a messy file BEFORE auto-sorting to verify overlay preservation!
        deadlock_src = "Semester_3/malas mode/catatan_deadlock.md"
        self.db.set_overlay(deadlock_src, pinned=True, para_bucket="Area", tags=["penting", "uas"])

        proposals = auto_organizer.build_sort_plan(self.vault, self.db, strategy="smart_college")
        by_src = {p.src_rel: p for p in proposals}
        # Clean course notes must NOT be disturbed
        self.assertNotIn("Semester_3/JarKom/Catatan OSPF & TCP.md", by_src)
        # Messy files must route to exact semantic destinations!
        self.assertEqual(by_src["KTP Ataya Fiqri Risqullah.pdf"].dst_rel, "Admin & Essentials/Identitas & CV/KTP Ataya Fiqri Risqullah.pdf")
        self.assertEqual(
            by_src["Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf"].dst_rel,
            "Admin & Essentials/Akademik & Ujian/Kartu Rencana Studi Semester Gasal 2026.pdf",
        )
        self.assertEqual(by_src["Semester_3/malas mode/Latihan_Routing_OSPF.pdf"].dst_rel, "Semester_3/JarKom/Latihan_Routing_OSPF.pdf")
        self.assertEqual(by_src[deadlock_src].dst_rel, "Semester_3/OS/catatan_deadlock.md")

        # Apply sort plan safely & verify disk + preserved SQLite overlay
        history_path = self.base / "sort_history.json"
        exec_rep = auto_organizer.apply_sort_plan(self.vault, self.db, proposals, history_path, strategy="smart_college")
        self.assertTrue(exec_rep.ok)
        self.assertEqual(exec_rep.moved, len(proposals))
        self.assertTrue((self.vault / "Semester_3/JarKom/Latihan_Routing_OSPF.pdf").is_file())
        self.assertTrue((self.vault / "Semester_3/OS/catatan_deadlock.md").is_file())
        self.assertFalse((self.vault / deadlock_src).exists())

        indexer.scan_vault(self.vault, self.db)
        moved_item = self.db.get_file("Semester_3/OS/catatan_deadlock.md")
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

        # Capture P3R Underwater Welcome page before mounting vault
        win.show()
        win.header._reveal.snap(1.0)
        app.processEvents()
        if shot_dir:
            Path(shot_dir).mkdir(parents=True, exist_ok=True)
            win.grab().save(str(Path(shot_dir) / "p3r_welcome_100.png"))

        # Mount & index synchronously for deterministic UI snapshot
        win.settings.record_recent_vault(str(self.vault))
        indexer.scan_vault(self.vault, win.db)
        win.db.set_overlay("Semester_3/JarKom/Catatan OSPF & TCP.md", pinned=True, para_bucket="Area", tags=["uas", "jarkom"])
        win._refresh_all_views()
        win.open_vault_item("Semester_3/JarKom/Catatan OSPF & TCP.md")
        self.assertTrue(win.tidy_banner.isVisible())
        # Verify Smart Group headers are rendered & clicking non-file rows never crashes
        group_rows = [
            win.file_list.item(i) for i in range(win.file_list.count())
            if win.file_list.item(i).data(ROLE_ROW_KIND) == "group"
        ]
        self.assertGreaterEqual(len(group_rows), 2)
        win._on_file_selected(group_rows[0], None)

        win.notify("Smart Explorer ready: 9 loose files detected — click Auto-Sort!", tone="velvet")
        win._toast._show.snap(1.0)
        win.celebrate(win.emblem, tone="velvet")
        app.processEvents()

        # Verify multi-scale rendering (85%, 100%, 130%) in Compact Smart-Grouped Explorer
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

        # Exercise Folder Breadcrumb Navigation + Clickable Subfolder Tiles
        win._apply_ui_scale(100, persist=False)
        win._toast.stop_all()
        win._sparkles.stop_all()
        win._navigate_to_folder("Semester_3")
        app.processEvents()
        folder_rows = [
            win.file_list.item(i) for i in range(win.file_list.count())
            if win.file_list.item(i).data(ROLE_ROW_KIND) == "folder"
        ]
        self.assertGreaterEqual(len(folder_rows), 4)
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_folder_browse_100.png"))

        # Test Back / Up, Type Chips, Needs Sorting + Cards mode & Wide Explorer toggle
        win._navigate_back()
        self.assertEqual(win._active_folder, "")
        win._select_kind_filter("pdf")
        self.assertEqual(win._active_kind, "pdf")
        win._select_kind_filter("")
        win._select_view("loose")
        win._toggle_density()  # Compact -> Cards
        app.processEvents()
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_loose_cards_100.png"))
        win._toggle_density()  # Back to Compact
        win._toggle_wide_explorer()
        self.assertFalse(win.detail_panel.isVisible())
        win._toggle_wide_explorer()
        self.assertTrue(win.detail_panel.isVisible())
        win._clear_filters()

        # Test inspector page (PDF/Admin file)
        win.open_vault_item("Semester_3/Kartu Rencana Studi Semester Gasal 2026.pdf")
        app.processEvents()
        self.assertEqual(win.detail_stack.currentIndex(), 2)
        if shot_dir:
            win.grab().save(str(Path(shot_dir) / "p3r_inspector_100.png"))

        # Open -> close -> reopen lifecycle test on ALL frameless P3R VelvetFluidDialogs
        for dlg_name, factory in (
            ("autosort", lambda: ui_dialogs.AutoSortDialog(win.settings, win.db, data_dir, ui_scale=1.0, parent=win)),
            ("move", lambda: ui_dialogs.MoveFilesDialog(win.settings, win.db, ["Semester_3/malas mode/Latihan_Routing_OSPF.pdf"], 1.0, win)),
            ("drive", lambda: ui_dialogs.DriveSyncDialog(win.settings, win.db, data_dir, 1.0, win)),
            ("morgana", lambda: ui_dialogs.MorganaBridgeDialog(win.settings, win.bridge_server, win._current_item, 1.0, win)),
            ("capture", lambda: ui_dialogs.QuickCaptureDialog(win.settings, win.db, "Semester_3/JarKom", 1.0, win)),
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
                if shot_dir and cycle == 0 and dlg_name in ("autosort", "move", "drive", "morgana", "settings"):
                    pix.save(str(Path(shot_dir) / f"p3r_dialog_{dlg_name}_100.png"))
                dlg.close()
                app.processEvents()

        win._quitting = True
        win.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
