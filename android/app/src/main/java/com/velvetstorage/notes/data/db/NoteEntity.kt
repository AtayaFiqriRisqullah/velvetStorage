package com.velvetstorage.notes.data.db

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

object SyncStatus {
    const val LOCAL_ONLY = "LOCAL_ONLY"
    const val PENDING = "PENDING"
    const val SYNCING = "SYNCING"
    const val SYNCED = "SYNCED"
    const val CONFLICT = "CONFLICT"
    const val ERROR = "ERROR"
}

@Entity(
    tableName = "notes",
    indices = [
        Index(value = ["linked_pdf_rel_path"], unique = true),
        Index(value = ["semester_num", "course_name"]),
        Index(value = ["updated_at_ms"]),
    ],
)
data class NoteEntity(
    @PrimaryKey
    @ColumnInfo(name = "note_id")
    val noteId: String,

    val title: String,

    @ColumnInfo(name = "linked_pdf_rel_path")
    val linkedPdfRelPath: String,

    @ColumnInfo(name = "semester_label")
    val semesterLabel: String = "",

    @ColumnInfo(name = "semester_num")
    val semesterNum: Int = 0,

    @ColumnInfo(name = "course_name")
    val courseName: String = "",

    @ColumnInfo(name = "is_admin")
    val isAdmin: Boolean = false,

    /** "PAGED" | "INFINITE" | "PDF_ANNOTATION" */
    val mode: String = "PAGED",

    /** True for imported/remote lecture PDFs that haven't been annotated yet */
    @ColumnInfo(name = "is_lecture_pdf")
    val isLecturePdf: Boolean = false,

    @ColumnInfo(name = "has_annotations")
    val hasAnnotations: Boolean = false,

    @ColumnInfo(name = "template_style")
    val templateStyle: String = "LINED",

    @ColumnInfo(name = "paper_color")
    val paperColor: String = "CREAM",

    @ColumnInfo(name = "page_count")
    val pageCount: Int = 1,

    @ColumnInfo(name = "pdf_original_sha256")
    val pdfOriginalSha256: String = "",

    @ColumnInfo(name = "drive_pdf_file_id")
    val drivePdfFileId: String = "",

    @ColumnInfo(name = "drive_vnote_file_id")
    val driveVnoteFileId: String = "",

    @ColumnInfo(name = "last_synced_pdf_md5")
    val lastSyncedPdfMd5: String = "",

    @ColumnInfo(name = "last_synced_vnote_md5")
    val lastSyncedVnoteMd5: String = "",

    @ColumnInfo(name = "is_dirty")
    val isDirty: Boolean = true,

    @ColumnInfo(name = "sync_status")
    val syncStatus: String = SyncStatus.PENDING,

    @ColumnInfo(name = "created_at_ms")
    val createdAtMs: Long = System.currentTimeMillis(),

    @ColumnInfo(name = "updated_at_ms")
    val updatedAtMs: Long = System.currentTimeMillis(),
)

@Entity(tableName = "sync_logs")
data class SyncLogEntity(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0L,
    @ColumnInfo(name = "timestamp_ms")
    val timestampMs: Long = System.currentTimeMillis(),
    val ok: Boolean,
    val uploaded: Int = 0,
    val downloaded: Int = 0,
    val conflicts: Int = 0,
    val relinked: Int = 0,
    val message: String = "",
)
