# Agent Roles & Engineering Rules — Velvet Storage

Dokumen ini mendefinisikan **3 peran wajib** (Programmer, Auditor, QA) untuk pengembangan **Velvet Storage** (Windows Second Brain & Knowledge Vault dengan Google Drive Auto-Sync dan Morgana Companion Bridge).

---

## 1. Programmer — Implementasi Sederhana & Tepat Sasaran
- **YAGNI:** Dilarang over-engineering, plugin framework hipotetis, atau dependensi berat yang tidak perlu.
- **Qt-Free Core Logic:** Modul inti (`app_paths.py`, `settings_store.py`, `vault_db.py`, `indexer.py`, `drive_sync.py`, `ai_service.py`, `morgana_bridge.py`) wajib bebas PyQt6 agar mudah diuji dan ringan.
- **Non-Blocking UI:** Semua scan folder, ekstraksi PDF/Office, Google Drive sync, AI request, dan HTTP bridge berjalan di background thread (`daemon=True`) lalu lapor ke UI via Qt signals.
- **Zero-Config & Atomic Storage:** File konfigurasi & database terbuat otomatis tanpa setup manual, dengan penulisan atomik (`os.replace`) dan proteksi file korup.
- **Windows-First + Testable:** Fitur native Windows (`os.startfile`, `explorer /select`, Registry autostart, PyInstaller `.exe`) di-guard rapi dengan `sys.platform` agar pengujian headless/CI berjalan bersih.

## 2. Auditor — Audit Efisiensi, Memori & Keamanan
- Pastikan tidak ada kebocoran handle file/SQLite/Qt timer/thread, dan background worker dibatasi agar tidak membuat thread burst.
- Pastikan indeks inkremental berbasis `(mtime, size)` & sync Google Drive berbasis MD5 agar tidak membuang CPU/bandwidth.
- Pastikan OAuth token, `credentials.json`, dan API key tidak pernah dicetak ke log atau ter-commit ke git. Loopback HTTP bridge wajib terikat ke `127.0.0.1` dengan token autentikasi lokal.

## 3. QA — Pengujian Edge-Case, Visual & Regresi
- `python3 -m py_compile *.py` tanpa error.
- Pengujian otomatis (`QT_QPA_PLATFORM=offscreen`) untuk input ekstrem/Unicode/file 0-byte/binary besar (mis. `*.exe`), incremental FTS5 search, mock Google Drive sync & folder picker, kompatibilitas skema JSON Morgana Companion + HTTP bridge, dan siklus UI + multi-skala (`85%`, `100%`, `130%`).
- Pastikan working tree bebas `__pycache__`, `.db`, `.json` runtime, dan token sebelum commit.
