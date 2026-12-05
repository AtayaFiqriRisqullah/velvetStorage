---
name: dev_cycle
description: Jalankan siklus pengembangan 3 peran berurutan (Programmer -> Auditor -> QA) sesuai aturan di .agents/agents.md.
---

# Workflow `/dev_cycle`

1. **Tahap 1 — Programmer:** Implementasi minimal, bersih, Qt-free core logic, non-blocking background workers, dan atomic persistence.
2. **Tahap 2 — Auditor:** Audit memori, handle, kompleksitas, YAGNI, dan keamanan (token/API key/loopback). Jika ada temuan, kembali ke Tahap 1.
3. **Tahap 3 — QA:** `py_compile`, uji unit & edge-case (`QT_QPA_PLATFORM=offscreen`), verifikasi visual multi-skala (`85%`, `100%`, `130%`), dan cek kebersihan repo sebelum commit konvensional.
