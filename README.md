# Velvet Storage

Modern **Persona Velvet Room**-inspired **Second Brain & Academic Knowledge Vault** for **Windows**, designed to mount your existing local folder structure in-place (such as `D:\Kuliah\Semester_3\JarKom`) with automatic **Google Drive Sync** (user-chosen Google Account & target Drive folder) and seamless **Morgana Companion** integration.

---

## Features

- **In-Place Windows Vault Mounting (Zero Forced Migration)**
  - Point Velvet Storage straight at `D:\Kuliah` (or any folder on Windows) without moving or renaming your existing files.
  - Auto-detects **Semesters** (`Semester 1`, `Semester 2`, `Semester_3`, `Sem 4`…) with Persona-style Roman numeral badges (`I`, `II`, `III`…) and nested **Course folders** (`AI`, `Basis Data`, `DAA`, `GrafKom`, `JarKom`, `OS`, `Metnum`, `rpkps`, etc.).
  - Auto-surfaces **Admin & Essentials** documents (`KRS`, `KUTS`, `KTP`, `CV/Resume`, `Jadwal`, `Beasiswa`, `RPKPS`, `Surat`) in a dedicated smart view.
  - Smart guardrails automatically skip executables (`*.exe`, `*.dll`), Office temp locks (`~$*`), `.git`, `node_modules`, and oversized binaries (e.g. >100 MB) from indexing & sync while gracefully handling 0-byte or unreadable PDFs.
- **Instant SQLite FTS5 Full-Text Search (`Ctrl+K`)**
  - Searches across filenames, folder paths, tags, Markdown notes, source code, **PDFs** (`pypdf`), and **Office Open XML** (`.docx`, `.pptx`, `.xlsx`) using incremental `(mtime, size)` caching.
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
- **Modern Persona Velvet Room UI**
  - Deep midnight velvet surfaces, luminous electric cobalt & cyan highlights, antique gold hairlines, bundled SIL OFL fonts (`Arsenal`, `Barlow Condensed`), Windows system tray background mode, optional Start-with-Windows registry toggle, and live **UI Scale (`85%` / `100%` / `115%` / `130%`)**.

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
5. Inside **Velvet Storage**, click **Drive Sync → Select credentials.json…**, then click **Sign In / Switch Account** to pick which Google account you want to use, and click **Choose Drive Folder…** to pick or create your sync folder.

`credentials.json`, `drive_token.json`, `settings.json`, `bridge_info.json`, and `velvet_index.db` are all git-ignored and stored strictly locally.

---

## Project Structure

| File | Role |
|---|---|
| `app_paths.py` | PyInstaller paths, Windows Explorer/default app openers & Windows autostart |
| `settings_store.py` | Atomic JSON configuration store with validation & safe defaults (Qt-free) |
| `vault_db.py` | Thread-safe SQLite + FTS5 index, PARA/tags/pins overlay & Drive sync ledger (Qt-free) |
| `indexer.py` | Academic Semester/Course/Admin detector & PDF/DOCX/PPTX/XLSX/MD extractor (Qt-free) |
| `drive_sync.py` | Google Drive OAuth2 account selector, folder picker & MD5 auto-sync engine (Qt-free) |
| `ai_service.py` | Opt-in Gemini / OpenAI-compatible RAG Vault Q&A & document distiller (Qt-free) |
| `morgana_bridge.py` | Direct Morgana Companion JSON bridge + loopback HTTP API server (Qt-free) |
| `theme.py` | Modern Velvet Room palette, bundled fonts, custom `QPainter` emblems & scaled QSS |
| `ui_dialogs.py` | Drive Sync, Drive Folder Picker, Morgana Link, Quick Capture, AI Q&A & Settings dialogs |
| `main.py` | 3-pane Velvet Storage desktop window, Markdown editor, inspector, tray & background workers |
