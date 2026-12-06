package com.velvetstorage.notes.data.db

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow

@Dao
interface NoteDao {

    @Query("SELECT * FROM notes ORDER BY updated_at_ms DESC")
    fun observeAllNotes(): Flow<List<NoteEntity>>

    @Query("SELECT * FROM notes ORDER BY updated_at_ms DESC LIMIT :limit")
    fun observeRecentNotes(limit: Int = 12): Flow<List<NoteEntity>>

    @Query(
        """
        SELECT * FROM notes
        WHERE title LIKE '%' || :query || '%'
           OR course_name LIKE '%' || :query || '%'
           OR semester_label LIKE '%' || :query || '%'
           OR linked_pdf_rel_path LIKE '%' || :query || '%'
        ORDER BY updated_at_ms DESC
        """
    )
    fun searchNotes(query: String): Flow<List<NoteEntity>>

    @Query("SELECT * FROM notes ORDER BY updated_at_ms DESC")
    suspend fun getAllNotes(): List<NoteEntity>

    @Query("SELECT * FROM notes WHERE note_id = :noteId LIMIT 1")
    suspend fun getById(noteId: String): NoteEntity?

    @Query("SELECT * FROM notes WHERE linked_pdf_rel_path = :relPath LIMIT 1")
    suspend fun getByLinkedPdfRelPath(relPath: String): NoteEntity?

    @Query("SELECT * FROM notes WHERE is_dirty = 1")
    suspend fun getDirtyNotes(): List<NoteEntity>

    @Query("SELECT COUNT(*) FROM notes WHERE is_dirty = 1")
    fun observePendingCount(): Flow<Int>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(note: NoteEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(notes: List<NoteEntity>)

    @Query("DELETE FROM notes WHERE note_id = :noteId")
    suspend fun deleteById(noteId: String)

    @Query(
        """
        UPDATE notes
        SET sync_status = :status, is_dirty = :dirty
        WHERE note_id = :noteId
        """
    )
    suspend fun updateSyncState(noteId: String, status: String, dirty: Boolean)

    @Insert
    suspend fun insertSyncLog(log: SyncLogEntity)

    @Query("SELECT * FROM sync_logs ORDER BY timestamp_ms DESC LIMIT 20")
    fun observeSyncLogs(): Flow<List<SyncLogEntity>>
}
