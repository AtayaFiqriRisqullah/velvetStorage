# Velvet Storage

Modern **Persona Velvet Room**-inspired **Second Brain & Academic Knowledge Vault** for **Windows**, designed to mount your existing local folder structure in-place (such as `D:\Kuliah\Semester_3\JarKom`) with automatic **Google Drive Sync** (user-chosen Google Account & target Drive folder) and seamless **Morgana Companion** integration.

---

## Features

- **Smart Study-Document Filter (Built for CS / Informatics Students)**
  - **Default Mode — `Dokumen Kuliah`**: Automatically focuses on **PDF, Word (`.docx`/`.doc`), PowerPoint (`.pptx`/`.ppt`), Excel, Images** (outside code repos), and your own notes inside `Velvet Notes` — automatically ignoring random OpenGL/C++/Python/Web source files (`.cpp`, `.c`, `.h`, `.glsl`, `.vert`, `.frag`, `.py`, `.js`, `.json`), build/env folders (`venv`, `.venv`, `build`, `cmake-build-*`, `obj`, `Debug`, `Release`, `node_modules`), and random repo `README.md` files!
  - **Smart Report Preservation & Code-Repo Protection**: Even inside a detected code project (`CMakeLists.txt`, `.git`, `package.json`, `requirements.txt`, `glad.c`, `*.sln`), Velvet Storage still surfaces your actual `.pdf`/`.docx`/`.pptx` reports while ignoring all source code & textures — and **Auto-Sort & Duplicate Cleaner NEVER move or touch files inside code repositories**.
  - **1-Click Filter Switcher** in the bottom status bar & Settings: `Dokumen Kuliah` (default) | `PDF, Word & PPT Saja` | `Semua File (Termasuk Coding & .md)`.
- **Calm, Guided Persona 3 Reload UI (Zero Visual Overload)**
  - **Guided `Beranda` ("Mulai Dari Sini")**: Clear 3-step visual action guide showing your connected folder, how many coding files were ignored, 1-click Auto-Sort for loose documents, and 1-click access to **Dokumen Penting** (`KTP`, `CV`, `KRS`, `Jadwal`, Pinned docs).
  - **Clean 3-Pane Layout**: Simplified top bar (`Search`, `Rapikan`, `Tools ▾`, `Drive`, `Morgana`, `⚙`, P3R Date/Moon HUD), 4-item left Camp Menu (`Beranda`, `Semua Dokumen`, `Perlu Dirapikan`, `Dokumen Penting`) + full-height `Mata Kuliah` / `Folder` tree, and 4 crisp document chips (`Semua`, `PDF`, `Word & PPT`, `Gambar`).
- **Built-In Visual PDF Reader & Interactive Image Viewer (No External App Switching)**
  - **Chrome-Grade Visual PDF Preview (`pypdfium2`)**: Spacious preview canvas (~85% of right pane) with `Prev`/`Next`, page-number jump, `Zoom -/+` & `Fit`, `Ctrl+Wheel` zoom, `Visual / Text` toggle, **1-click Copy Page Image**, **zero Windows file locking**, **automatic last-page memory**, and a **collapsible 1-line `Catatan Saya` drawer** (collapsed by default unless the file has a note).
  - **Interactive Image Viewer**: EXIF auto-oriented preview for PNG/JPG/WEBP/BMP/GIF with `Zoom -/+`, `Fit`, `100%`, `Rotate 90°`, and **1-click Copy Image**.
- **Daily Productivity Tools (Cleanly Tucked Under `Tools ▾` & `Lainnya ▾`)**
  - **1-Click `Copy File`**: Places real OS file references on the clipboard (`Ctrl+V` ready for WhatsApp Desktop, Chrome upload dialogs, Discord, or Gmail).
  - **Spotlight Quick Jump (`Ctrl+P`)**, **Duplicate File Cleaner (SHA-256)**, **1-Click Exam Cheat-Sheet Compiler**, **Per-File Searchable Margin Study Notes**, **Study Progress Tracker** (`Belum Dibaca` → `Sedang Dibaca` → `Sudah Paham`), and auto-discovered **Related Files**.
- **Smart Auto-Sorting & 1-Click Undo (`Ctrl+Shift+S`)**
  - **Safe Physical Auto-Sort with Preview & 1-Click Undo**: Matches loose files (root dumps or `malas mode`) against your existing `Semester X/<Course>/` folders using filenames + extracted text, protects all code repositories, preserves SQLite pins/notes/Drive states, and supports 1-click full **Undo** (`sort_history.json`).
  - **Auto-Route on Drag-Drop & Import**: Newly dropped or imported files automatically route into their detected course or admin folder.
- **In-Place Windows Vault Mounting (Zero Forced Migration)**
  - Point Velvet Storage straight at `D:\Kuliah` (or any folder on Windows) without moving or renaming your existing files unless you choose to Auto-Sort.
  - Auto-detects **Semesters** (`Semester 1`, `Semester 2`, `Semester_3`, `Sem 4`…) with Persona-style Roman numeral badges (`I`, `II`, `III`…) and nested **Course folders** (excluding dump folders like `malas mode`).
  - Auto-surfaces **Admin & Essentials** documents (`KRS`, `KUTS`, `KTP`, `CV/Resume`, `Jadwal`, `Beasiswa`, `RPKPS`, `Surat`).
  - Smart guardrails automatically skip executables (`*.exe`, `*.dll`), Office temp locks (`~$*`), `.git`, `venv`, `build`, `node_modules`, and oversized binaries (e.g. >100 MB) while gracefully handling 0-byte or unreadable PDFs.
- **Instant SQLite FTS5 Full-Text Search (`Ctrl+K`)**
  - Searches across filenames, folder paths, tags, personal Margin Study Notes, Markdown notes, source code, **PDFs** (`pypdf`), and **Office Open XML** (`.docx`, `.pptx`, `.xlsx`) using incremental `(mtime, size)` caching.
- **Second Brain (CODE + PARA) Overlay**
  - Built-in split **Markdown Editor + Velvet Preview** with debounced auto-save.
  - **Quick Capture (`Ctrl+Shift+V`)** directly into any Course folder or Inbox.
  - Pin favorites, assign **PARA** buckets (`Project`, `Area`, `Resource`, `Archive`), and add `#tags` to *any* local file (PDF, Excel, Word, Image, Note) stored cleanly in local SQLite (`velvet_index.db`) without cluttering your Windows folders.
- **Automatic Google Drive Sync (User-Chosen Account & Folder)**
  - OAuth2 Desktop sign-in with explicit **Google Account Chooser** (`Sign In / Switch Account` & `Disconnect`).
  - Interactive **Google Drive Folder Picker** to browse `My Drive`, navigate subfolders, create new folders directly on Drive, and bind any target Drive folder to your local vault.
  - Supports **Two-Way Sync (Conflict-Safe)** (preserves remote collisions as `(Drive conflict YYYYMMDD-HHMM)` instead of overwriting!) and **Upload Only (Local → Drive Mirror)**, powered by MD5 checksums, configurable auto-sync interval, dry-run preview, and activity logs.
- **Morgana Companion Integration**
  - **Direct Atomic JSON Bridge**: Auto-detects or links your Morgana Companion folder (`tasks.json`, `notes.json`, `social_stats.json`, `settings.json`):
    - Send any course PDF/note straight to **Morgana Tasks** (with priority, deadline, and Social Stat).
    - Award **`+Knowledge` / `+Proficiency` Social Stat XP** in Morgana when studying or distilling notes.
    - **Promote Morgana Quick Notes** into permanent Markdown notes inside any Velvet Storage course folder.
    - **1-Click Import Gemini / OpenAI AI Settings** from Morgana Companion.
  - **Live Local Loopback HTTP Bridge (`http://127.0.0.1:47821`)**: Token-authenticated (`X-Velvet-Token` saved in `bridge_info.json`) API exposing `/api/ping`, `/api/health`, `/api/search`, `/api/recent`, `/api/courses`, `/api/capture`, and `/api/open`.
- **Opt-In AI Velvet Compendium (Gemini or Ollama / OpenAI-compatible)**
  - **Ask Your Vault (RAG)**: Ask natural-language questions grounded in your indexed PDFs, slides, and notes with clickable citations.
  - **1-Click AI Summarize → `.md`** and **AI Study Quiz Flashcards**.
- **Persona 3 Reload UI & Low-Latency UI Sound Effects**
  - Deep oceanic cerulean surfaces (`#020B1F` / `#071D4E`), P3R pause-menu electric cyan triad (`#16CFFB`, `#7DE6FD`, `#77FEFC`), skewed pure-white polygons with razor-sharp P3R crimson-red (`#FF1E42`) cursor highlights, underwater caustics, rising bubbles, glass-shard celebration bursts, and a live top-right **P3R Date / Time-of-Day / Moon Phase HUD**.
  - Built-in low-latency RAM-PCM sound engine (`audio_manager.py`, modeled on Morgana Companion's warm `QAudioSink`) with 9 P3R-inspired crystalline/underwater `.wav` UI cues in `assets/audio/`, 1-click mute pill in the status bar, and volume/test controls in **Settings**. You can drop your own `.wav` files into `assets/audio/` (`p3r_hover.wav`, `p3r_select.wav`, `p3r_cancel.wav`, `p3r_open.wav`, `p3r_close.wav`, `p3r_pin.wav`, `p3r_sync_done.wav`, `p3r_notify.wav`, `p3r_error.wav`) to customize any sound effect.
  - Bundled SIL OFL fonts (`Barlow Condensed`, `Anton`, `Arsenal`), Windows system tray background mode, optional Start-with-Windows registry toggle, and live **UI Scale (`85%` / `100%` / `115%` / `130%`)**.

---

## Quick Start (Windows)

```bat
pip install -r requirements.txt
python main.py
```

### Build Windows `.exe`
Run `build_exe.bat` (or `pyinstaller --noconfirm --clean VelvetStorage.spec`) to produce:
- `dist\Velvet Storage\Velvet Storage.exe`
- `dist\Velvet-Storage-win64.zip`

---

## Google Drive Auto-Sync Setup (Once Only)

1. Open [Google Cloud Console](https://console.cloud.google.com) and create a project (e.g. `Velvet Storage`).
2. Go to **APIs & Services → Library**, search **Google Drive API**, and click **Enable**.
3. Go to **Google Auth Platform → Branding & Audience**, choose **External**, and add your Google account(s) under **Test users**.
4. Go to **Clients → Create Client → Desktop app**, download the OAuth JSON file.
5. Inside **Velvet Storage**, click **Drive → Select credentials.json…**, then click **Sign In / Switch Account** to pick which Google account you want to use, and click **Choose Drive Folder…** to pick or create your sync folder.

`credentials.json`, `drive_token.json`, `settings.json`, `bridge_info.json`, `sort_history.json`, and `velvet_index.db` are all git-ignored and stored strictly locally.

---

## Project Structure

| File | Role |
|---|---|
| `app_paths.py` | PyInstaller paths, Windows Explorer/default app openers & Windows autostart |
| `settings_store.py` | Atomic JSON configuration store with validation & safe defaults (Qt-free) |
| `vault_db.py` | Thread-safe SQLite + FTS5 index, Study Progress/Margin Notes overlay & Drive ledger (Qt-free) |
| `indexer.py` | Academic Semester/Course/Admin/Messy detector & PDF/DOCX/PPTX/XLSX/MD extractor (Qt-free) |
| `auto_organizer.py` | Smart Auto-Sorter, Course/Admin matcher, Auto-Route suggester & 1-click Undo journal (Qt-free) |
| `vault_tools.py` | 2-pass SHA-256 Duplicate File Cleaner & 1-Click Exam Cheat-Sheet Compiler (Qt-free) |
| `drive_sync.py` | Google Drive OAuth2 account selector, folder picker & MD5 auto-sync engine (Qt-free) |
| `ai_service.py` | Opt-in Gemini / OpenAI-compatible RAG Vault Q&A & document distiller (Qt-free) |
| `morgana_bridge.py` | Direct Morgana Companion JSON bridge + loopback HTTP API server (Qt-free) |
| `audio_manager.py` | Low-latency RAM-PCM warm `QAudioSink` engine for Persona 3 Reload UI sound effects |
| `motion.py` | Critically-damped `Spring` physics & 0%-CPU-at-rest `FrameTicker` |
| `theme.py` | Persona 3 Reload oceanic/cyan/white/crimson palette, bundled fonts & scaled QSS |
| `velvet_widgets.py` | P3R `QPainter` widgets: Date/Moon HUD, Breadcrumb Bar, Grouped/Compact File Delegate & dialogs |
| `preview_widgets.py` | Chrome PDFium Visual PDF Reader, Interactive Image Viewer & Velvet Command Hub |
| `ui_dialogs.py` | Quick Jump (`Ctrl+P`), Duplicate Cleaner, Cheat-Sheet, Auto-Sort, Drive, Morgana & Settings dialogs |
| `main.py` | 3-pane Velvet Storage desktop window, Smart Explorer, Previewer, Study Drawer & background workers |
| `android/` | **Velvet Notes Android** — Native Kotlin + Jetpack Compose Tablet/Stylus handwriting & PDF annotator synced via Google Drive |

---

## Velvet Notes Android (Tablet + Stylus Companion)

Located in [`android/`](android/), **Velvet Notes Android** is the official handwriting & PDF annotation companion built natively in **Kotlin + Jetpack Compose** for Android tablets with stylus (e.g., Xiaomi Pad + Smart Pen, responsive on Android phones too).

### Android Features
- **Dual-File Google Drive Sync (100% Compatible with Windows Velvet Storage)**:
  - Flattened standard **`.pdf`** files are saved directly inside your course folders (`Semester_3/JarKom/Catatan_OSPF.pdf`) so Velvet Storage Windows previews them immediately via Chrome PDFium.
  - Editable vector strokes, embedded whiteboard photos, and untouched lecture PDF originals are stored inside `.velvet/` (`.velvet/strokes/*.vnote.json`, `.velvet/assets/*.webp`, `.velvet/pdf_originals/*.pdf`, `.velvet/index.json`), which Windows Velvet Storage automatically ignores.
  - **Windows Auto-Sort Relink**: Exported PDFs carry a `%VELVET_NOTE_ID:<uuid>` trailer comment so moving a handwritten PDF with Windows Auto-Sort never breaks its link to `.vnote.json`.
  - **Offline-First & Conflict-Safe**: Room DB + WorkManager background sync preserves colliding offline edits as `<Name> (Conflict YYYYMMDD-HHMM).pdf`.
- **Xiaomi Notes / Mi Canvas Writing Engine**:
  - **Native Palm Rejection** (`TOOL_TYPE_STYLUS` draws; fingers pan/pinch-zoom; `TOOL_TYPE_ERASER` erases) + toggleable finger-draw mode.
  - **2-Finger Tap = Undo**, **3-Finger Tap = Redo**, plus unlimited per-page Undo/Redo stack.
  - **5 Tools**: Ballpoint, Fountain Pen (pressure + velocity + tilt nib modulation), Pencil (graphite grain + tilt shading), Highlighter (underlay blend + auto-straight line), Stroke Eraser & Vector Area Eraser.
  - **5 Paper Templates × 3 Paper Colors**: Blank, Lined, Grid, Dotted, Cornell Notes × White (`#FFFFFF`), Cream Eye-Care (`#FAF5E8`), Midnight Dark (`#0B162C`, with optional Light-PDF export).
  - **Both Page Modes**: **Buku Berhalaman** (`A4`/`B5` Portrait & Landscape, add pages anytime) AND **Kanvas Bebas** (*Infinite Canvas* exported proportionally or tiled A4).
  - **PDF Annotator**: Open lecture PDFs straight from Google Drive or Android storage, highlight/write on top of slides, add extra derivation pages between slides, and save flattened PDFs back to Drive.
  - **Canvas Productivity**: Lasso Select (move, scale, recolor, duplicate, delete), Hold-to-Snap Auto-Shape (~400ms dwell for line, arrow, circle, ellipse, rectangle, triangle), Whiteboard Camera/Gallery image insert, and Typed Text Boxes.
- **Hybrid Persona 3 Reload + Distraction-Free Canvas UI**:
  - Oceanic P3R Home screen & automatic `Semester X / Mata Kuliah` sidebar; distraction-free full-screen canvas with collapsible floating pill toolbar when writing.

### Build Android APK & Run Unit Tests
```bash
cd android
./gradlew testDebugUnitTest assembleDebug
# APK output: android/app/build/outputs/apk/debug/app-debug.apk
```
### Google Drive Login on Android (No SHA-1 / Error `:10` Required)
1. Copy the same Desktop `credentials.json` file you use on **Velvet Storage Windows** onto your Android tablet/phone.
2. Open **Velvet Notes → Pengaturan → `1. Pilih credentials.json`**.
3. Tap **`2. Login via Browser`** (uses RFC 8252 PKCE Loopback in Chrome, auto-returns to Velvet Notes, and silently refreshes tokens in WorkManager).
4. Tap **`3. Pilih Folder Drive`** and choose the same college folder synced with Windows!
5. Open the **`Google Drive`** tab in the left sidebar to browse subfolders live, create new folders, or tap any PDF / Google Doc / Slide to download & annotate directly.

### Persistent APK Signing (Update APK Tanpa Uninstall)
To let every future GitHub Release APK update in-place without uninstalling (preserving local notes & Google Drive login), generate a permanent `.jks` keystore once and add 4 GitHub Repository Secrets (**Settings → Secrets and variables → Actions**):
```bash
keytool -genkeypair -v -keystore velvet-release.jks -alias velvet \
  -keyalg RSA -keysize 2048 -validity 10000
# Encode to single-line base64 (Linux/macOS: base64 -w 0 velvet-release.jks; Windows PowerShell: [Convert]::ToBase64String([IO.File]::ReadAllBytes("velvet-release.jks")))
```
Add these 4 repository secrets on GitHub:
- `ANDROID_KEYSTORE_BASE64`: single-line base64 of `velvet-release.jks`
- `ANDROID_KEYSTORE_PASSWORD`: keystore password
- `ANDROID_KEY_ALIAS`: `velvet`
- `ANDROID_KEY_PASSWORD`: key password



