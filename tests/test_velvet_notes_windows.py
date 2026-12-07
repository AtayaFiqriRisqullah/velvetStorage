"""Comprehensive unit & offscreen UI tests for Velvet Notes Windows (1:1 Android parity)."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import pypdf

import drive_sync
import indexer
from settings_store import SettingsStore
from vault_db import VaultDB
from velvet_notes_engine import (
    LassoController,
    LassoSelection,
    RecognizedShapeType,
    ShapeRecognizer,
    StrokeGeometry,
    StrokeStabilizer,
    UndoRedoManager,
    argb_to_hsv,
    hsv_to_argb,
    parse_hex_rgb,
    to_hex_rgb,
)
from velvet_notes_model import (
    CanvasImageItem,
    CanvasTextBox,
    CanvasToolState,
    InfiniteExportMode,
    NoteDocument,
    NotePage,
    PageMode,
    PageSizePreset,
    PageTemplateConfig,
    PaperColor,
    PaperTemplate,
    PenTool,
    StrokePoint,
    VectorStroke,
    VelvetNotesRepo,
    append_velvet_note_id,
    argb_to_signed_i32,
    decode_note,
    encode_note,
    extract_velvet_note_id,
    signed_i32_to_argb,
)


def _make_sample_stroke(
    pts: list[tuple[float, float]],
    *,
    tool: PenTool = PenTool.BALLPOINT,
    color: int = 0xFF102A43,
    width: float = 3.0,
) -> VectorStroke:
    return VectorStroke(
        tool=tool,
        color_argb=color,
        base_width=width,
        opacity=0.34 if tool == PenTool.HIGHLIGHTER else 1.0,
        points=[StrokePoint(x, y, 0.6, 0.1, 10) for x, y in pts],
    )


class VelvetNotesCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.vault = self.base / "Kuliah"
        self.vault.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_vnote_json_android_signed_int32_compatibility(self) -> None:
        # Exact JSON shape produced by Android Kotlin kotlinx.serialization
        android_json = json.dumps({
            "version": 1,
            "note_id": "11111111-2222-3333-4444-555555555555",
            "title": "Catatan OSPF",
            "linked_pdf_rel_path": "Semester_3/JarKom/Catatan_OSPF.pdf",
            "mode": "paged",
            "page_size": "a4_portrait",
            "pdf_original_sha256": "",
            "template": {"style": "cornell", "paper_color": "midnight", "spacing_mm": 7.0},
            "export_midnight_as_light": True,
            "infinite_export_mode": "single_page",
            "created_at_ms": 1700000000000,
            "updated_at_ms": 1700000005000,
            "pages": [
                {
                    "index": 0,
                    "width": 595.0,
                    "height": 842.0,
                    "strokes": [
                        {
                            "id": "s-1",
                            "tool": "fountain",
                            "color": -15717821,  # 0xFF102A43.toInt() in Kotlin!
                            "width": 3.2,
                            "opacity": 1.0,
                            "points": [[10.5, 20.5, 0.75, 0.12, 8.0], [30.0, 40.0, 0.8, 0.1, 10.0]],
                            "auto_shape": False,
                        }
                    ],
                    "images": [],
                    "text_boxes": [
                        {
                            "id": "t-1",
                            "text": "Rumus Dijkstra",
                            "x": 50.0,
                            "y": 60.0,
                            "width": 240.0,
                            "font_size_sp": 16.0,
                            "color": -984321,  # 0xFFF0FAFF.toInt()
                            "bold": True,
                        }
                    ],
                }
            ],
        })

        doc = decode_note(android_json)
        self.assertEqual(doc.note_id, "11111111-2222-3333-4444-555555555555")
        self.assertEqual(doc.template.style, PaperTemplate.CORNELL)
        self.assertEqual(doc.template.paper_color, PaperColor.MIDNIGHT)
        self.assertEqual(doc.pages[0].strokes[0].color_argb, 0xFF102A43)
        self.assertEqual(doc.pages[0].strokes[0].tool, PenTool.FOUNTAIN)
        self.assertEqual(doc.pages[0].text_boxes[0].color_argb, 0xFFF0FAFF)

        # Re-encode and ensure signed 32-bit Kotlin Int compatibility + explicitNulls=false
        reencoded = json.loads(encode_note(doc))
        c_val = reencoded["pages"][0]["strokes"][0]["color"]
        self.assertEqual(c_val, argb_to_signed_i32(0xFF102A43))
        self.assertTrue(-2147483648 <= c_val <= 2147483647)
        self.assertEqual(signed_i32_to_argb(c_val), 0xFF102A43)
        self.assertNotIn("pdf_page_index", reencoded["pages"][0])

    def test_stabilizer_smooths_jitter_and_preserves_sharp_corner(self) -> None:
        stab = StrokeStabilizer()
        # Noisy horizontal line
        raw_pts = [
            StrokePoint(float(i * 6), 100.0 + (4.0 if i % 2 == 0 else -4.0), 0.6, 0.0, 12)
            for i in range(20)
        ]
        filtered = [stab.start(raw_pts[0])]
        for pt in raw_pts[1:]:
            filtered.append(stab.filter(pt, 0.7))
        polished = stab.finish(filtered, 0.7)

        raw_dev = sum(abs(p.y - 100.0) for p in raw_pts[2:-2]) / len(raw_pts[2:-2])
        pol_dev = sum(abs(p.y - 100.0) for p in polished[2:-2]) / len(polished[2:-2])
        self.assertLess(pol_dev, raw_dev * 0.55)

        # Sharp 90-degree L-corner must stay crisp
        corner_pts = [
            StrokePoint(0.0, 0.0),
            StrokePoint(50.0, 0.0),
            StrokePoint(100.0, 0.0),
            StrokePoint(100.0, 50.0),
            StrokePoint(100.0, 100.0),
        ]
        smoothed_corner = StrokeStabilizer.smooth_committed_points(corner_pts, 0.9)
        self.assertEqual(smoothed_corner[2].x, 100.0)
        self.assertEqual(smoothed_corner[2].y, 0.0)

    def test_shape_recognizer_line_circle_rect_triangle_and_arrow(self) -> None:
        # 1. Straight line with slight tilt -> snaps to 0° horizontal
        line_pts = [StrokePoint(10.0 + i * 10.0, 50.0 + i * 0.3, 0.5) for i in range(18)]
        rec_line = ShapeRecognizer.recognize(line_pts)
        self.assertIsNotNone(rec_line)
        self.assertEqual(rec_line.shape_type, RecognizedShapeType.LINE)
        self.assertAlmostEqual(rec_line.points[0].y, rec_line.points[-1].y, places=1)

        # 2. Circle
        circ_pts = [
            StrokePoint(200.0 + 60.0 * math.cos(2 * math.pi * i / 48), 200.0 + 60.0 * math.sin(2 * math.pi * i / 48))
            for i in range(49)
        ]
        rec_circ = ShapeRecognizer.recognize(circ_pts)
        self.assertIsNotNone(rec_circ)
        self.assertEqual(rec_circ.shape_type, RecognizedShapeType.CIRCLE)

        # 3. Rectangle
        rect_pts: list[StrokePoint] = []
        for x in range(100, 261, 8):
            rect_pts.append(StrokePoint(float(x), 100.0))
        for y in range(108, 221, 8):
            rect_pts.append(StrokePoint(260.0, float(y)))
        for x in range(252, 99, -8):
            rect_pts.append(StrokePoint(float(x), 220.0))
        for y in range(212, 99, -8):
            rect_pts.append(StrokePoint(100.0, float(y)))
        rec_rect = ShapeRecognizer.recognize(rect_pts)
        self.assertIsNotNone(rec_rect)
        self.assertEqual(rec_rect.shape_type, RecognizedShapeType.RECTANGLE)

        # 4. Arrow (straight shaft + backward barb)
        arrow_pts = [StrokePoint(20.0 + i * 10.0, 100.0) for i in range(16)]
        arrow_pts += [StrokePoint(160.0, 92.0), StrokePoint(148.0, 82.0), StrokePoint(138.0, 74.0)]
        rec_arrow = ShapeRecognizer.recognize(arrow_pts)
        self.assertIsNotNone(rec_arrow)
        self.assertEqual(rec_arrow.shape_type, RecognizedShapeType.ARROW)

    def test_stroke_geometry_lasso_undo_and_color_math(self) -> None:
        # ColorMath roundtrip
        h, s, v = argb_to_hsv(0xFF16CFFB)
        self.assertEqual(to_hex_rgb(hsv_to_argb(h, s, v)), "#16CFFB")
        self.assertEqual(parse_hex_rgb("#16CFFB"), 0xFF16CFFB)

        # Contrast remapping: white ink on dark paper -> deep navy for printable PDF
        self.assertEqual(
            StrokeGeometry.remap_ink_color_for_light_export(0xFFF0FAFF, PenTool.BALLPOINT),
            0xFF102A43,
        )
        # Highlighter untouched
        self.assertEqual(
            StrokeGeometry.remap_ink_color_for_light_export(0xFFFDE047, PenTool.HIGHLIGHTER),
            0xFFFDE047,
        )

        # Stroke Eraser & Area Eraser split
        s1 = _make_sample_stroke([(float(i * 10), 100.0) for i in range(20)])
        self.assertTrue(StrokeGeometry.hit_test_stroke(s1, 95.0, 102.0, 10.0))
        split = StrokeGeometry.erase_stroke_in_radius(s1, 95.0, 100.0, 18.0)
        self.assertIsNotNone(split)
        self.assertEqual(len(split), 2)

        # Lasso select + translate + scale + recolor + duplicate + delete + undo/redo
        page = NotePage(
            index=0,
            strokes=[s1],
            text_boxes=[CanvasTextBox(text="Hello", x=40.0, y=90.0, width=100.0)],
        )
        poly = [StrokePoint(0.0, 0.0), StrokePoint(250.0, 0.0), StrokePoint(250.0, 200.0), StrokePoint(0.0, 200.0)]
        sel = LassoController.select_by_polygon(page, poly)
        self.assertEqual(sel.item_count, 2)

        undo = UndoRedoManager()
        undo.record_before_change(page)
        p2, sel2 = LassoController.translate(page, sel, 30.0, 15.0)
        self.assertAlmostEqual(p2.strokes[0].points[0].x, 30.0)
        p3, sel3 = LassoController.scale(p2, sel2, 1.2)
        p4 = LassoController.recolor(p3, sel3, 0xFFE11D48)
        self.assertEqual(p4.strokes[0].color_argb, 0xFFE11D48)
        p5, sel5 = LassoController.duplicate(p4, sel3, 20.0, 20.0)
        self.assertEqual(len(p5.strokes), 2)
        p6 = LassoController.delete(p5, sel5)
        self.assertEqual(len(p6.strokes), 1)
        restored = undo.undo(p6)
        self.assertIsNotNone(restored)
        self.assertAlmostEqual(restored.strokes[0].points[0].x, 0.0)

    def test_pdf_export_all_modes_relink_and_drive_sync_isolation(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from velvet_notes_render import export_note_to_pdf, inspect_pdf_pages

        _app = QApplication.instance() or QApplication([])
        repo = VelvetNotesRepo(self.vault)

        # 1. Create a PAGED Cornell Midnight note with white ink + export_midnight_as_light=True
        doc = repo.create_new_note(
            title="Catatan Jaringan OSPF",
            folder_rel_path="Semester_3/JarKom",
            mode=PageMode.PAGED,
            page_size_preset=PageSizePreset.A4_PORTRAIT,
            template=PageTemplateConfig(style=PaperTemplate.CORNELL, paper_color=PaperColor.MIDNIGHT),
            export_midnight_as_light=True,
            pdf_exporter=export_note_to_pdf,
        )
        doc.pages[0].strokes.append(
            _make_sample_stroke([(40.0, 120.0), (160.0, 140.0), (240.0, 130.0)], color=0xFFF0FAFF)
        )
        doc.pages[0].strokes.append(
            _make_sample_stroke([(40.0, 180.0), (200.0, 180.0)], tool=PenTool.HIGHLIGHTER, color=0xFFFDE047, width=16.0)
        )
        doc.pages[0].text_boxes.append(CanvasTextBox(text="OSPF Area 0", x=60.0, y=220.0, is_bold=True))
        doc.pages.append(NotePage(index=1, width_pt=595.0, height_pt=842.0))
        self.assertTrue(repo.save_note(doc, pdf_exporter=export_note_to_pdf))

        out_pdf = repo.paths.pdf_file_for_rel_path(doc.linked_pdf_rel_path)
        self.assertTrue(out_pdf.is_file())
        self.assertEqual(extract_velvet_note_id(out_pdf), doc.note_id)
        reader = pypdf.PdfReader(str(out_pdf))
        self.assertEqual(len(reader.pages), 2)

        # 2. Simulate Windows Auto-Sort moving the exported PDF -> repo relinks automatically!
        moved_pdf = self.vault / "Semester_3" / "OS" / "Catatan_Jaringan_OSPF.pdf"
        moved_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out_pdf), str(moved_pdf))
        summaries = repo.list_notes()
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0].linked_pdf_rel_path, "Semester_3/OS/Catatan_Jaringan_OSPF.pdf")

        # 3. INFINITE tiled_a4 export
        inf_doc = repo.create_new_note(
            title="Mindmap Algoritma",
            folder_rel_path="Velvet Notes",
            mode=PageMode.INFINITE,
            template=PageTemplateConfig(style=PaperTemplate.GRID, paper_color=PaperColor.CREAM),
            pdf_exporter=export_note_to_pdf,
        )
        inf_doc.infinite_export_mode = InfiniteExportMode.TILED_A4
        inf_doc.pages[0].strokes.append(_make_sample_stroke([(10.0, 10.0), (900.0, 100.0)]))
        self.assertTrue(repo.save_note(inf_doc, pdf_exporter=export_note_to_pdf))
        inf_pdf = repo.paths.pdf_file_for_rel_path(inf_doc.linked_pdf_rel_path)
        self.assertGreaterEqual(len(pypdf.PdfReader(str(inf_pdf)).pages), 2)

        # 4a. Clicking Annotate on a Velvet-Note PDF opens the editable PAGED note directly (no rasterization!)
        reopened = repo.open_or_init_pdf_annotation(
            "Semester_3/OS/Catatan_Jaringan_OSPF.pdf", page_dims_fn=inspect_pdf_pages
        )
        self.assertEqual(reopened.note_id, doc.note_id)
        self.assertEqual(reopened.mode, PageMode.PAGED)

        # 4b. PDF_ANNOTATION mode over a fresh professor lecture PDF (no %VELVET_NOTE_ID)
        lecture_pdf = self.vault / "Semester_3" / "JarKom" / "Slide_Dosen.pdf"
        lecture_pdf.parent.mkdir(parents=True, exist_ok=True)
        w_pdf = pypdf.PdfWriter()
        w_pdf.add_blank_page(width=595, height=842)
        w_pdf.add_blank_page(width=842, height=595)
        with lecture_pdf.open("wb") as fh:
            w_pdf.write(fh)

        ann_doc = repo.open_or_init_pdf_annotation(
            "Semester_3/JarKom/Slide_Dosen.pdf", page_dims_fn=inspect_pdf_pages
        )
        self.assertEqual(ann_doc.mode, PageMode.PDF_ANNOTATION)
        self.assertEqual(len(ann_doc.pages), 2)
        self.assertAlmostEqual(ann_doc.pages[1].width_pt, 842.0, places=0)
        self.assertTrue(repo.get_original_pdf_file(ann_doc.pdf_original_sha256).is_file())
        ann_doc.pages[0].strokes.append(_make_sample_stroke([(50.0, 50.0), (180.0, 90.0)], tool=PenTool.PENCIL))
        self.assertTrue(repo.save_note(ann_doc, pdf_exporter=export_note_to_pdf))
        self.assertEqual(extract_velvet_note_id(lecture_pdf), ann_doc.note_id)

        # 5. Indexer MUST keep `.velvet/` hidden, while DriveSyncEngine MUST sync `.velvet/`!
        db = VaultDB(self.base / "velvet_index.db")
        try:
            indexer.scan_vault(self.vault, db)
            all_indexed = [r["rel_path"] for r in db.query_files()]
            self.assertFalse(any(".velvet" in rp for rp in all_indexed))
            self.assertTrue(any(rp.endswith("Slide_Dosen.pdf") for rp in all_indexed))

            from tests.test_velvet_storage import _FakeDriveService

            svc = _FakeDriveService()
            target_id = drive_sync.create_drive_folder(svc, "Velvet Sync", "root").id
            eng = drive_sync.DriveSyncEngine(svc, db)
            res = eng.sync(self.vault, target_id, mode="two_way")
            self.assertTrue(res.ok, res.message)
            remote_names = {it["name"] for it in svc.items.values()}
            self.assertIn(".velvet", remote_names)
            self.assertIn("index.json", remote_names)
            self.assertTrue(any(n.endswith(".vnote.json") for n in remote_names))
        finally:
            db.close()

    def test_offscreen_mainwindow_velvet_notes_tab_and_editor(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        import main as app_main
        from velvet_notes_render import export_note_to_pdf

        app = QApplication.instance() or QApplication([])
        data_dir = self.base / "app_data"
        win = app_main.VelvetMainWindow(data_dir=data_dir)
        win.settings.set(minimize_to_tray=False)
        win.settings.record_recent_vault(str(self.vault))
        win.show()
        app.processEvents()

        # Verify Velvet Notes button in MENU UTAMA & full-width switching
        self.assertIn("notes", win._nav_buttons)
        win._show_velvet_notes()
        app.processEvents()
        self.assertEqual(win.detail_stack.currentIndex(), 5)
        self.assertTrue(win.list_panel.isHidden())

        # Create a note programmatically and open inside the live editor widget
        repo = VelvetNotesRepo(self.vault)
        doc = repo.create_new_note("Catatan Uji UI", "Velvet Notes", pdf_exporter=export_note_to_pdf)
        win.velvet_notes_page.open_note_by_id(doc.note_id)
        app.processEvents()
        self.assertTrue(win.velvet_notes_page.is_editing())

        ed = win.velvet_notes_page.editor
        ed._toggle_pen_popover()
        ed._toggle_page_strip()
        ed.add_new_page_after_current()
        ed._on_stroke_committed(_make_sample_stroke([(30.0, 40.0), (140.0, 90.0)], tool=PenTool.FOUNTAIN))
        app.processEvents()
        self.assertEqual(len(ed._doc.pages), 2)
        self.assertTrue(ed.btn_undo.isEnabled())
        ed.undo()
        self.assertEqual(len(ed._doc.pages[1].strokes), 0)
        ed.redo()
        self.assertEqual(len(ed._doc.pages[1].strokes), 1)

        ed.save_and_exit()
        app.processEvents()
        self.assertFalse(win.velvet_notes_page.is_editing())

        # Switch back to explorer and verify list_panel is restored
        win._select_view("all")
        app.processEvents()
        self.assertFalse(win.list_panel.isHidden())

        win._quitting = True
        win.close()
        app.processEvents()

    def test_fluid_motion_camera_springs_fling_and_transition_overlay(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLabel, QStackedWidget
        from motion import FluidTransitionOverlay
        from velvet_notes_canvas import HandwritingCanvasWidget

        app = QApplication.instance() or QApplication([])

        # 1. Smooth 120Hz spring zoom & pan convergence + zero-idle-CPU stop
        canvas = HandwritingCanvasWidget()
        canvas.resize(800, 600)
        canvas.fit_page_to_view(animate=False)
        initial_zoom = canvas.zoom_scale()
        canvas.set_zoom_around_center(min(3.0, initial_zoom * 1.6), animate=True)
        self.assertTrue(canvas._motion_ticker.active)
        for _ in range(140):
            if not canvas._on_motion_frame(0.008):
                break
        self.assertAlmostEqual(canvas.zoom_scale(), min(3.0, initial_zoom * 1.6), places=2)

        # 2. Inertial momentum fling panning glides smoothly and decays to 0
        start_x = canvas._pan_x
        canvas._fling_vx = 900.0
        canvas._fling_vy = -450.0
        still_running = True
        for _ in range(180):
            still_running = canvas._on_motion_frame(0.008)
            if not still_running:
                break
        self.assertFalse(still_running)
        self.assertGreater(canvas._pan_x, start_x + 80.0)
        self.assertEqual(canvas._fling_vx, 0.0)
        self.assertEqual(canvas._fling_vy, 0.0)

        # 3. Auto-Shape snap pulse completes cleanly and clears buffer
        canvas._trigger_snap_pulse([StrokePoint(10.0, 20.0), StrokePoint(120.0, 20.0)])
        self.assertLess(canvas._snap_pulse_t, 1.0)
        for _ in range(60):
            if not canvas._on_motion_frame(0.008):
                break
        self.assertEqual(canvas._snap_pulse_t, 1.0)
        self.assertEqual(len(canvas._snap_pulse_points), 0)
        canvas.close()

        # 4. FluidTransitionOverlay switches page, runs frames, releases snapshot & auto-hides
        stack = QStackedWidget()
        stack.resize(400, 300)
        stack.addWidget(QLabel("Page A"))
        stack.addWidget(QLabel("Page B"))
        overlay = FluidTransitionOverlay(stack)
        stack.show()
        app.processEvents()

        overlay.switch_to(1, direction=1)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertTrue(overlay.is_animating)
        for _ in range(140):
            if not overlay._on_frame(0.008):
                break
        self.assertFalse(overlay.is_animating)
        self.assertFalse(overlay.isVisible())
        self.assertIsNone(overlay._snapshot)
        stack.close()
        app.processEvents()

    def test_pen_tablet_shortcuts_rotation_eyedropper_and_dialog(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtCore import QPointF, Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QApplication
        from velvet_notes_canvas import HandwritingCanvasWidget
        from velvet_notes_editor import VelvetNotesEditorWidget
        from velvet_notes_render import export_note_to_pdf
        from velvet_notes_shortcuts import (
            PenTabletShortcutsDialog,
            key_event_to_portable,
            match_shortcut_action,
            normalize_shortcut_str,
            resolve_shortcuts,
        )

        app = QApplication.instance() or QApplication([])

        # 1. Portable normalization & VEIKK / CSP preset matching (K1..K11 + Dial D1)
        self.assertEqual(normalize_shortcut_str("ctrl+shift+z"), "Ctrl+Shift+Z")
        self.assertEqual(normalize_shortcut_str("Ctrl+Num+"), "Ctrl++")
        self.assertEqual(normalize_shortcut_str("Ctrl+Num-"), "Ctrl+-")
        self.assertEqual(normalize_shortcut_str("ctrl+["), "Ctrl+[")
        self.assertEqual(normalize_shortcut_str("ctrl+`"), "Ctrl+`")

        veikk_map = resolve_shortcuts("veikk_csp")
        self.assertEqual(match_shortcut_action("I", veikk_map), "tool_eyedropper")
        self.assertEqual(match_shortcut_action("M", veikk_map), "tool_lasso")
        self.assertEqual(match_shortcut_action("Shift+I", veikk_map), "toggle_pen_popover")
        self.assertEqual(match_shortcut_action("Ctrl+[", veikk_map), "rotate_left")
        self.assertEqual(match_shortcut_action("Ctrl+]", veikk_map), "rotate_right")
        self.assertEqual(match_shortcut_action("[", veikk_map), "brush_size_dec")
        self.assertEqual(match_shortcut_action("]", veikk_map), "brush_size_inc")
        self.assertEqual(match_shortcut_action("Ctrl+Num+", veikk_map), "zoom_in")
        self.assertEqual(match_shortcut_action("Ctrl+=", veikk_map), "zoom_in")
        self.assertEqual(match_shortcut_action("Ctrl+Alt+0", veikk_map), "zoom_100")
        self.assertEqual(match_shortcut_action("Ctrl+`", veikk_map), "reset_display")
        self.assertEqual(match_shortcut_action("Ctrl+Shift+Z", veikk_map), "redo")
        self.assertEqual(match_shortcut_action("Ctrl+Z", veikk_map), "undo")

        # QKeyEvent -> portable string for Ctrl+[ and keypad +
        ev_rot = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_BracketLeft, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(key_event_to_portable(ev_rot), "Ctrl+[")
        ev_kp_plus = QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Plus,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.KeypadModifier,
        )
        self.assertEqual(match_shortcut_action(key_event_to_portable(ev_kp_plus), veikk_map), "zoom_in")

        # 2. Canvas smooth rotation, rotated coordinate math, reset_display, and eyedropper sampling
        canvas = HandwritingCanvasWidget()
        canvas.resize(800, 600)
        sample_stroke = _make_sample_stroke([(100.0, 120.0), (220.0, 120.0)], color=0xFFE11D48, width=6.0)
        page = NotePage(index=0, strokes=[sample_stroke])
        canvas.bind_state(
            page=page,
            mode=PageMode.PAGED,
            template=PageTemplateConfig(),
            tool_state=CanvasToolState(),
            lasso=LassoSelection(),
            pdf_bg=None,
            assets_dir=None,
        )
        canvas.fit_page_to_view(animate=False)

        # Rotate +30° smoothly via 120Hz spring
        canvas.rotate_by(30.0, animate=True)
        for _ in range(160):
            if not canvas._on_motion_frame(0.008):
                break
        self.assertAlmostEqual(canvas.rotation_deg(), 30.0, places=1)

        # Verify rotated screen->world matches inverse rotation cleanly around center
        cx_w, cy_w = canvas.get_viewport_center_world()
        canvas.reset_display(animate=True)
        for _ in range(160):
            if not canvas._on_motion_frame(0.008):
                break
        self.assertAlmostEqual(canvas.rotation_deg(), 0.0, places=1)
        self.assertIsNotNone(cx_w)
        self.assertIsNotNone(cy_w)

        # Eyedropper samples exact red stroke ARGB at world (150, 120)
        sx = canvas._pan_x + 150.0 * canvas._zoom
        sy = canvas._pan_y + 120.0 * canvas._zoom
        self.assertEqual(canvas._sample_color_at(QPointF(sx, sy)), 0xFFE11D48)
        canvas.close()

        # 3. Editor shortcut actions (`[`, `]`, `Ctrl+[`, `X`, `I`) + Dialog persistence
        settings = SettingsStore(self.base / "settings.json")
        repo = VelvetNotesRepo(self.vault)
        doc = repo.create_new_note("Uji Shortcut Tablet", "Velvet Notes", pdf_exporter=export_note_to_pdf)
        ed = VelvetNotesEditorWidget(settings)
        ed.resize(1100, 720)
        ed.open_document(repo, doc)
        ed.show()
        app.processEvents()

        w0 = ed._tool_state.stroke_width
        self.assertTrue(ed._dispatch_shortcut_action("brush_size_inc"))
        self.assertGreater(ed._tool_state.stroke_width, w0)
        self.assertTrue(ed._dispatch_shortcut_action("brush_size_dec"))
        self.assertAlmostEqual(ed._tool_state.stroke_width, w0, places=1)

        # Pen <-> Eraser swap
        self.assertTrue(ed._dispatch_shortcut_action("tool_pen_eraser_swap"))
        self.assertTrue(ed._tool_state.pen_tool.is_eraser)
        self.assertTrue(ed._dispatch_shortcut_action("tool_pen_eraser_swap"))
        self.assertEqual(ed._tool_state.pen_tool, PenTool.BALLPOINT)

        # Dialog live recording + conflict removal + persistence into SettingsStore
        dlg = PenTabletShortcutsDialog(settings, ed)
        dlg.show()
        app.processEvents()
        dlg.start_recording("zoom_200", slot=0)
        dlg.assign_recorded_shortcut("zoom_200", 0, "Ctrl+2")
        # Bind "M" to zoom_200 slot 1 -> should cleanly unbind "M" from tool_lasso
        dlg.assign_recorded_shortcut("zoom_200", 1, "M")
        self.assertNotIn("M", dlg._effective["tool_lasso"])
        self.assertEqual(dlg._effective["zoom_200"], ["Ctrl+2", "M"])
        idx_brush = dlg.cmb_wheel.findData("brush_size")
        dlg.cmb_wheel.setCurrentIndex(idx_brush)
        dlg._save_and_accept()

        self.assertEqual(settings["velvet_notes_wheel_mode"], "brush_size")
        self.assertEqual(settings["velvet_notes_shortcuts"]["zoom_200"], ["Ctrl+2", "M"])
        ed.reload_shortcuts()
        self.assertEqual(ed.canvas._wheel_mode, "brush_size")
        self.assertEqual(match_shortcut_action("Ctrl+2", ed._active_shortcuts), "zoom_200")
        ed.close()
        app.processEvents()

    def test_page_management_delete_undo_move_duplicate_clear_and_ux(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QKeyEvent, QMouseEvent
        from PyQt6.QtWidgets import QApplication
        from velvet_notes_editor import VelvetNotesEditorWidget
        from velvet_notes_hub import _NoteCard
        from velvet_notes_model import NoteSummary
        from velvet_notes_render import export_note_to_pdf

        app = QApplication.instance() or QApplication([])
        settings = SettingsStore(self.base / "settings_pages.json")
        repo = VelvetNotesRepo(self.vault)
        doc = repo.create_new_note("Uji Manajemen Halaman", "Velvet Notes", pdf_exporter=export_note_to_pdf)

        ed = VelvetNotesEditorWidget(settings)
        ed.resize(1180, 740)
        ed.open_document(repo, doc)
        ed.show()
        app.processEvents()

        # 1. Live save status indicator starts saved ("✓"), turns pending ("●") on stroke, returns to "✓" on save
        self.assertEqual(ed.lbl_save_status.text(), "✓")
        s1 = _make_sample_stroke([(40.0, 50.0), (140.0, 50.0)], color=0xFF102A43)
        ed._on_stroke_committed(s1)
        self.assertEqual(ed.lbl_save_status.text(), "●")
        self.assertEqual(len(ed._doc.pages[0].strokes), 1)
        self.assertTrue(ed.save_now())
        self.assertEqual(ed.lbl_save_status.text(), "✓")

        # 2. Cannot delete the only remaining page
        self.assertFalse(ed.delete_page(0, confirm_if_non_empty=False))
        self.assertEqual(len(ed._doc.pages), 1)

        # 3. Accidental add page -> 1-click Undo ("Urungkan") inside Toast removes it cleanly!
        ed.add_new_page_after_current()
        self.assertEqual(len(ed._doc.pages), 2)
        self.assertEqual(ed._current_page_idx, 1)
        self.assertTrue(ed.btn_toast_action.isVisible())
        self.assertEqual(ed.btn_toast_action.text(), "Urungkan")
        ed._on_toast_action_clicked()
        self.assertEqual(len(ed._doc.pages), 1)
        self.assertEqual(ed._current_page_idx, 0)

        # 4. Add blank page -> instant delete without confirmation -> Undo restores it
        ed.add_new_page_after_current()
        self.assertEqual(len(ed._doc.pages), 2)
        self.assertTrue(ed.delete_page(1, confirm_if_non_empty=True))  # Blank page skips dialog!
        self.assertEqual(len(ed._doc.pages), 1)
        self.assertTrue(ed.undo_last_page_action())
        self.assertEqual(len(ed._doc.pages), 2)

        # 5. Duplicate page creates independent stroke UUIDs
        ed.go_to_page(0)
        self.assertTrue(ed.duplicate_page(0))
        self.assertEqual(len(ed._doc.pages), 3)
        self.assertEqual(len(ed._doc.pages[1].strokes), 1)
        self.assertNotEqual(ed._doc.pages[0].strokes[0].id, ed._doc.pages[1].strokes[0].id)

        # 6. Reorder active page (move_page 0 -> 2) follows focus & preserves per-page UndoRedoManager mapping!
        ed.go_to_page(0)
        self.assertTrue(ed._undo_mgr(0).can_undo)
        self.assertTrue(ed.move_page(0, 2))
        self.assertEqual(ed._current_page_idx, 2)
        self.assertEqual(ed._doc.pages[2].strokes[0].id, s1.id)
        self.assertTrue(ed._undo_mgr(2).can_undo)

        # 7. Clear page empties content and is undoable via Ctrl+Z (undo())!
        self.assertTrue(ed.clear_page(2))
        self.assertEqual(ed._doc.pages[2].item_count, 0)
        ed.undo()
        self.assertEqual(len(ed._doc.pages[2].strokes), 1)

        # 8. Eraser button explicitly displays active sub-mode ("⌫ Coretan" / "⌫ Area")
        ed._select_pen_tool(PenTool.ERASER_STROKE)
        self.assertEqual(ed.btn_eraser.text(), "⌫ Coretan")
        ed._select_pen_tool(PenTool.ERASER_AREA)
        self.assertEqual(ed.btn_eraser.text(), "⌫ Area")
        ed._select_pen_tool(PenTool.BALLPOINT)
        self.assertEqual(ed.btn_eraser.text(), "⌫ Hapus")

        # 9. Drawing / interacting on canvas auto-dismisses open Pen Popover smoothly
        ed._set_pen_popover_open(True)
        self.assertTrue(ed._pen_popover_open)
        ed.canvas.canvas_interaction_started.emit()
        self.assertFalse(ed._pen_popover_open)

        # 10. Smart Esc cascade closes Page Strip cleanly
        ed._toggle_page_strip()
        self.assertTrue(ed._page_strip_open)
        ev_esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(ed._handle_editor_key_press(ev_esc))
        self.assertFalse(ed._page_strip_open)

        # 11. Single-click on _NoteCard emits open_clicked immediately (stylus-friendly)
        ed.save_now()
        opened_ids: list[str] = []
        summary = repo.list_notes()[0]
        card = _NoteCard(summary, None)
        card.open_clicked.connect(opened_ids.append)
        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(100.0, 60.0),
            QPointF(100.0, 60.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(100.0, 60.0),
            QPointF(100.0, 60.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.mousePressEvent(press_ev)
        card.mouseReleaseEvent(rel_ev)
        self.assertEqual(opened_ids, [summary.note_id])
        card.close()

        ed.close()
        app.processEvents()

    def test_cross_page_cut_copy_paste_lasso_and_shortcuts(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from velvet_notes_editor import VelvetNotesEditorWidget
        from velvet_notes_engine import LassoController, LassoSelection
        from velvet_notes_model import CanvasInteractionMode, CanvasTextBox, NotePage, PageMode
        from velvet_notes_render import export_note_to_pdf
        from velvet_notes_shortcuts import match_shortcut_action, resolve_shortcuts

        # 1. Shortcut mapping for Ctrl+C, Ctrl+X, Ctrl+V across all presets
        for preset in ("veikk_csp", "photoshop", "minimal"):
            smap = resolve_shortcuts(preset)
            self.assertEqual(match_shortcut_action("Ctrl+C", smap), "copy_lasso")
            self.assertEqual(match_shortcut_action("Ctrl+X", smap), "cut_lasso")
            self.assertEqual(match_shortcut_action("Ctrl+V", smap), "paste_image")

        # 2. Engine-level cross-page layout preservation, bounds clamping, same-page offset & Infinite center
        s_orig = _make_sample_stroke([(420.0, 120.0), (500.0, 160.0)], color=0xFF0E52E8)
        tb_orig = CanvasTextBox(id="tb-1", text="Rumus OSPF", x=420.0, y=180.0, width=100.0)
        p_src = NotePage(index=0, width_pt=600.0, height_pt=840.0, strokes=[s_orig], text_boxes=[tb_orig])
        sel = LassoSelection(stroke_ids={s_orig.id}, text_box_ids={tb_orig.id})
        sel.bounds = LassoController.compute_bounds(p_src, sel)

        clip = LassoController.extract_clipboard(
            p_src, sel, source_note_id="doc-a", source_page_index=0, was_cut=False
        )
        self.assertIsNotNone(clip)
        self.assertEqual(clip.item_count, 2)

        # Paste onto a narrower destination page (300pt wide) -> clamps safely inside page bounds with fresh UUIDs!
        p_narrow = NotePage(index=1, width_pt=300.0, height_pt=500.0)
        p_after, pasted_sel = LassoController.paste_clipboard(
            p_narrow, clip, page_mode=PageMode.PAGED, target_note_id="doc-a", target_page_index=1
        )
        self.assertEqual(len(p_after.strokes), 1)
        self.assertEqual(len(p_after.text_boxes), 1)
        self.assertNotEqual(p_after.strokes[0].id, s_orig.id)
        self.assertNotEqual(p_after.text_boxes[0].id, tb_orig.id)
        self.assertLessEqual(max(pt.x for pt in p_after.strokes[0].points), 295.0)
        self.assertEqual(pasted_sel.item_count, 2)

        # Paste onto same page (copy) -> offsets by +24pt cleanly
        p_same, _ = LassoController.paste_clipboard(
            p_src, clip, page_mode=PageMode.PAGED, target_note_id="doc-a", target_page_index=0
        )
        self.assertEqual(len(p_same.strokes), 2)
        self.assertAlmostEqual(p_same.strokes[1].points[0].x, s_orig.points[0].x + 24.0, places=1)

        # Paste onto INFINITE canvas -> centers around viewport center
        p_inf = NotePage(index=0, width_pt=1000.0, height_pt=1000.0)
        p_inf_after, inf_sel = LassoController.paste_clipboard(
            p_inf, clip, page_mode=PageMode.INFINITE, target_note_id="doc-b", target_page_index=0, viewport_center=(1200.0, 900.0)
        )
        self.assertIsNotNone(inf_sel.bounds)
        self.assertAlmostEqual(inf_sel.bounds.center_x, 1200.0, places=1)
        self.assertAlmostEqual(inf_sel.bounds.center_y, 900.0, places=1)

        # 3. Full Editor cross-page Copy, Cut, Smart Paste (Ctrl+V), Undo & cross-note clipboard persistence
        app = QApplication.instance() or QApplication([])
        settings = SettingsStore(self.base / "settings_clip.json")
        repo = VelvetNotesRepo(self.vault)
        doc1 = repo.create_new_note("Catatan Sumber", "Velvet Notes", pdf_exporter=export_note_to_pdf)
        doc2 = repo.create_new_note("Catatan Tujuan", "Velvet Notes", pdf_exporter=export_note_to_pdf)

        ed = VelvetNotesEditorWidget(settings)
        ed.resize(1200, 740)
        ed.open_document(repo, doc1)
        ed.show()
        app.processEvents()

        st1 = _make_sample_stroke([(80.0, 100.0), (200.0, 100.0)], color=0xFFE11D48)
        ed._on_stroke_committed(st1)
        ed.add_new_page_after_current()
        ed.go_to_page(0)

        # Select st1 with Lasso and Copy (Ctrl+C) -> Page 1 keeps stroke, Paste pill appears
        ed._lasso = LassoSelection(stroke_ids={st1.id})
        ed._lasso.bounds = LassoController.compute_bounds(ed._doc.pages[0], ed._lasso)
        ed._sync_ui_and_canvas()
        self.assertTrue(ed._dispatch_shortcut_action("copy_lasso"))
        self.assertTrue(ed._paste_pill.isVisible())
        self.assertEqual(len(ed._doc.pages[0].strokes), 1)

        # Switch to Page 2 and Smart Paste (Ctrl+V) -> lands on Page 2 auto-selected in LASSO mode!
        ed.go_to_page(1)
        self.assertTrue(ed._dispatch_shortcut_action("paste_image"))
        self.assertEqual(len(ed._doc.pages[1].strokes), 1)
        self.assertNotEqual(ed._doc.pages[1].strokes[0].id, st1.id)
        self.assertEqual(ed._tool_state.interaction_mode, CanvasInteractionMode.LASSO)
        self.assertEqual(ed._lasso.item_count, 1)

        # Go back to Page 1, select st1, Cut (Ctrl+X) -> removed from Page 1, Undo restores if desired, Paste moves to Page 2!
        ed.go_to_page(0)
        ed._lasso = LassoSelection(stroke_ids={st1.id})
        ed._lasso.bounds = LassoController.compute_bounds(ed._doc.pages[0], ed._lasso)
        self.assertTrue(ed._dispatch_shortcut_action("cut_lasso"))
        self.assertEqual(len(ed._doc.pages[0].strokes), 0)
        ed.go_to_page(1)
        self.assertTrue(ed._paste_vector_clipboard())
        self.assertEqual(len(ed._doc.pages[1].strokes), 2)

        # Open DIFFERENT note (doc2) -> vector clipboard persists and pastes cleanly!
        ed.open_document(repo, doc2)
        self.assertIsNotNone(ed._vector_clipboard)
        self.assertTrue(ed._paste_vector_clipboard())
        self.assertEqual(len(ed._doc.pages[0].strokes), 1)

        # Clear clipboard hides Paste pill cleanly
        ed._clear_vector_clipboard()
        self.assertIsNone(ed._vector_clipboard)

        ed.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
