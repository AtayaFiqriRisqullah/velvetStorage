package com.velvetstorage.notes.data.model

/**
 * Mirrors Velvet Storage Windows (`indexer.py` & `settings_store.py`) academic
 * folder detection, ignore rules, and conflict-safe naming so Android and Windows
 * share the exact same Google Drive semester/course hierarchy.
 */
data class AcademicMeta(
    val semesterLabel: String,
    val semesterNum: Int,
    val courseName: String,
    val isAdmin: Boolean,
)

object AcademicFolderHelper {

    const val VELVET_HIDDEN_DIR = ".velvet"
    const val VELVET_STROKES_DIR = ".velvet/strokes"
    const val VELVET_ASSETS_DIR = ".velvet/assets"
    const val VELVET_PDF_ORIGINALS_DIR = ".velvet/pdf_originals"
    const val VELVET_INDEX_FILE = ".velvet/index.json"

    private val SEMESTER_RE = Regex(
        pattern = """^(?:semester|sem|smt)[\s_\-]*(\d{1,2})\b""",
        option = RegexOption.IGNORE_CASE,
    )

    private val ADMIN_KEYWORDS = listOf(
        "krs", "kartu rencana studi", "kuts", "kuas", "kartu ujian",
        "ktp", "cv", "resume", "jadwal", "beasiswa", "rapot", "rapor",
        "transkrip", "surat", "rpkps", "silabus", "sertifikat", "ijazah", "ktm",
    )

    private val IGNORED_EXACT_DIRS = setOf(
        ".git",
        "__pycache__",
        "node_modules",
        ".velvet",
        "venv",
        ".venv",
        "build",
        "bin",
        "obj",
        "debug",
        "release",
        "x64",
        ".vs",
        ".idea",
        "target",
        "dist",
        "third_party",
        "external",
        "desktop.ini",
        "thumbs.db",
    )

    private val IGNORED_EXTENSIONS = setOf(
        ".exe", ".dll", ".msi", ".iso", ".tmp", ".lnk",
        ".obj", ".o", ".pdb", ".pyc", ".class",
    )

    private val ROMAN_NUMERALS = listOf(
        10 to "X",
        9 to "IX",
        5 to "V",
        4 to "IV",
        1 to "I",
    )

    fun toRoman(num: Int): String {
        if (num <= 0 || num > 39) return ""
        var rem = num
        val sb = StringBuilder()
        for ((value, symbol) in ROMAN_NUMERALS) {
            while (rem >= value) {
                sb.append(symbol)
                rem -= value
            }
        }
        return sb.toString()
    }

    fun normalizeRelPath(path: String): String {
        return path.replace('\\', '/')
            .split('/')
            .filter { it.isNotBlank() && it != "." }
            .joinToString("/")
    }

    fun isIgnoredPath(relPosix: String): Boolean {
        val parts = normalizeRelPath(relPosix).split('/').filter { it.isNotEmpty() }
        if (parts.isEmpty()) return false
        val fileName = parts.last().lowercase()
        if (fileName.startsWith("~$")) return true
        for (ext in IGNORED_EXTENSIONS) {
            if (fileName.endsWith(ext)) return true
        }
        for (segment in parts) {
            val low = segment.lowercase()
            if (low in IGNORED_EXACT_DIRS) return true
            if (low.startsWith("cmake-build-")) return true
        }
        return false
    }

    /**
     * Only sync and surface PDFs outside ignored/build directories in the course browser.
     * Source code files (`.py`, `.cpp`, `.glsl`, `.md`, etc.) are automatically kept out of sight.
     */
    fun isAcademicPdfPath(relPosix: String): Boolean {
        val norm = normalizeRelPath(relPosix)
        if (norm.isEmpty()) return false
        if (isIgnoredPath(norm)) return false
        return norm.lowercase().endsWith(".pdf")
    }

    /**
     * Infers `(semesterLabel, semesterNum, courseName, isAdmin)` from a relative POSIX path,
     * matching Velvet Storage Windows' `detect_academic_metadata`.
     */
    fun detectAcademicMetadata(relPosix: String): AcademicMeta {
        val norm = normalizeRelPath(relPosix)
        val parts = norm.split('/').filter { it.isNotEmpty() }
        val dirs = if (parts.size > 1) parts.dropLast(1) else emptyList()
        val fname = parts.lastOrNull().orEmpty()

        var semesterLabel = ""
        var semesterNum = 0
        var courseName = ""

        for (idx in dirs.indices) {
            val match = SEMESTER_RE.find(dirs[idx].trim())
            if (match != null) {
                semesterNum = match.groupValues[1].toIntOrNull() ?: 0
                semesterLabel = if (semesterNum > 0) "Semester $semesterNum" else ""
                if (idx + 1 < dirs.size) {
                    courseName = dirs[idx + 1].trim()
                }
                break
            }
        }

        // Fallback: if no explicit Semester folder exists, use top-level folder as course/category
        // unless it's root-level or looks like an admin folder.
        if (semesterNum == 0 && dirs.isNotEmpty()) {
            val top = dirs.first().trim()
            if (!top.startsWith(".")) {
                courseName = top
            }
        }

        val lowPath = norm.lowercase()
        val lowName = fname.lowercase()
        val isAdmin = ADMIN_KEYWORDS.any { kw ->
            lowName.contains(kw) || lowPath.contains("/$kw") || lowPath.startsWith(kw)
        }

        return AcademicMeta(
            semesterLabel = semesterLabel,
            semesterNum = semesterNum,
            courseName = courseName,
            isAdmin = isAdmin,
        )
    }

    fun sanitizeFilename(raw: String): String {
        val cleaned = raw.trim()
            .replace(Regex("""[\\/:*?"<>|]+"""), "_")
            .replace(Regex("""\s+"""), " ")
            .trim('.', ' ')
        return cleaned.ifEmpty { "Catatan" }.take(96)
    }

    fun parentDirOf(relPosix: String): String {
        val norm = normalizeRelPath(relPosix)
        val idx = norm.lastIndexOf('/')
        return if (idx <= 0) "" else norm.substring(0, idx)
    }

    fun fileNameOf(relPosix: String): String {
        val norm = normalizeRelPath(relPosix)
        val idx = norm.lastIndexOf('/')
        return if (idx < 0) norm else norm.substring(idx + 1)
    }

    fun titleFromPdfPath(relPosix: String): String {
        val fileName = fileNameOf(relPosix)
        return if (fileName.lowercase().endsWith(".pdf")) {
            fileName.dropLast(4)
        } else {
            fileName
        }.replace('_', ' ').trim().ifEmpty { "Dokumen PDF" }
    }

    /**
     * Generates a conflict-safe sibling path matching Windows `drive_sync.py`:
     * `Semester_3/JarKom/Catatan_OSPF.pdf` -> `Semester_3/JarKom/Catatan_OSPF (Conflict 20261206-1430).pdf`
     */
    fun buildConflictRelPath(relPosix: String, timestamp: String): String {
        val norm = normalizeRelPath(relPosix)
        val parent = parentDirOf(norm)
        val fileName = fileNameOf(norm)
        val dotIdx = fileName.lastIndexOf('.')
        val conflictName = if (dotIdx > 0) {
            val stem = fileName.substring(0, dotIdx)
            val ext = fileName.substring(dotIdx)
            "$stem (Conflict $timestamp)$ext"
        } else {
            "$fileName (Conflict $timestamp)"
        }
        return if (parent.isEmpty()) conflictName else "$parent/$conflictName"
    }
}
