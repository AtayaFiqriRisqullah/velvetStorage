# Velvet Storage

Modern **Persona Velvet Room**-inspired **Second Brain & Academic Knowledge Vault** for **Windows**, designed to mount your existing local folder structure in-place (such as `D:\Kuliah\Semester_3\JarKom`) with automatic **Google Drive Sync** (user-chosen Google Account & target Drive folder) and seamless **Morgana Companion** integration.

---

## Features

- **Built-In Visual PDF Reader & Interactive Image Viewer (No External App Switching)**
  - **Chrome-Grade Visual PDF Preview (`pypdfium2`)**: Renders crisp PDF pages right inside Velvet Storage with `Prev`/`Next`, page-number jump, `Zoom -/+` & `Fit`, `Ctrl+Wheel` zoom, `Visual / Text` toggle, **1-click Copy Page Image**, **zero Windows file locking** (you can move/rename/auto-sort an open PDF immediately), and **automatic last-page memory** per PDF.
  - **Interactive Image Viewer**: EXIF auto-oriented preview for PNG/JPG/WEBP/BMP/GIF with `Zoom -/+`, `Fit`, `100%`, `Rotate 90°`, and **1-click Copy Image** to paste straight into WhatsApp, Word, or Slides.
- **Why Velvet Storage Beats Windows File Explorer Daily**
  - **Velvet Command Hub (`Ctrl+H`)**: Actionable home dashboard with a **Quick Essentials Dock** (`KTP`, `CV`, `KRS`, `Jadwal`, Pinned docs) featuring **1-click Copy File** (puts real OS file data on your clipboard so `Ctrl+V` pastes directly into WhatsApp Desktop, Chrome upload dialogs, Discord, or Gmail!), **Continue Studying** resume cards (restoring exact PDF pages), and **Course Study Readiness** progress bars.
  - **Spotlight Quick Jump (`Ctrl+P`)**: Instant full-text search across filenames, PDF/Office/Markdown contents, tags, and personal Margin Notes with `↑`/`↓` keyboard navigation, instant preview, and 1-click **Copy File**.
  - **Per-File Margin Study Notes & Study Progress Tracker**: Attach searchable personal study annotations (`Unread` → `Reading` → `Mastered`) to *any* PDF, image, slide, or Word doc without altering the original file, plus auto-discovered **Related Files** chips across folders.
  - **Duplicate File Cleaner (SHA-256)** & **1-Click Exam Cheat-Sheet Compiler**: Reclaim wasted space from duplicate downloads across messy folders, and merge all Markdown notes + PDF Margin Notes + AI Summaries for any Course or `#tag` into one clean study cheat-sheet `.md`.
- **Smart Auto-Sorting & 1-Click Undo (`Ctrl+Shift+S`)**
  - **Zero-Touch Smart Grouping**: Automatically classifies messy folders (such as root dumps or `malas mode`) into clean scannable sections (`Needs Sorting`, `Admin & Essentials`, `Academic & Courses`, `Notes & Study`, `Slides & PDFs`, `Code & Projects`, etc.) immediately on scan.
  - **Safe Physical Auto-Sort with Preview & 1-Click Undo**: Match loose files against your existing `Semester X/<Course>/` folders using both filenames and extracted text (e.g., routing `Latihan_Routing_OSPF.pdf` → `Semester_3/JarKom` and `KTP/KRS/CV` → `Admin & Essentials/...`), choose from 4 strategies (`Smart College & Second Brain`, `By File Type`, `By PARA Method`, `Tidy Current Folder Only`), customize any target folder, preserve SQLite pins/tags/PARA/Drive states across moves, and **Undo** any sort batch in 1 click (`sort_history.json`).
  - **Auto-Route on Drag-Drop & Import**: Newly dropped or imported files automatically route into their detected course or admin folder (toggleable in Settings or Auto-Sort dialog).
- **High-Density File Explorer UX**
  - Compact single-row KPI stat strip, full-height **4-Tab Sidebar (`Courses` | `Folders` | `Smart` | `Tags`)**, interactive **Breadcrumb Bar (`←` `↑` path trail)**, clickable **Subfolder Tiles**, **Wide Explorer** toggle, 1-click **Type Filter Chips** (`All`, `PDF`, `Docs`, `Notes`, `Code`, `Img`, `Loose`), **Group By / Sort By** selectors, **Compact vs. Cards** density switch, and **Multi-Select Bulk Move / Auto-Sort** bar.
- **In-Place Windows Vault Mounting (Zero Forced Migration)**
  - Point Velvet Storage straight at `D:\Kuliah` (or any folder on Windows) without moving or renaming your existing files unless you choose to Auto-Sort.
  - Auto-detects **Semesters** (`Semester 1`, `Semester 2`, `Semester_3`, `Sem 4`…) with Persona-style Roman numeral badges (`I`, `II`, `III`…) and nested **Course folders** (`AI`, `Basis Data`, `DAA`, `GrafKom`, `JarKom`, `OS`, `Metnum`, `rpkps`, etc.).
  - Auto-surfaces **Admin & Essentials** documents (`KRS`, `KUTS`, `KTP`, `CV/Resume`, `Jadwal`, `Beasiswa`, `RPKPS`, `Surat`) in a dedicated smart view.
  - Smart guardrails automatically skip executables (`*.exe`, `*.dll`), Office temp locks (`~$*`), `.git`, `node_modules`, and oversized binaries (e.g. >100 MB) from indexing & sync while gracefully handling 0-byte or unreadable PDFs.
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
