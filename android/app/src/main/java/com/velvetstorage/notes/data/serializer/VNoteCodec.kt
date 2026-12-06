package com.velvetstorage.notes.data.serializer

import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.VelvetIndexManifest
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.File
import java.security.MessageDigest

/**
 * Serializer for `.vnote.json` editable vector documents and `.velvet/index.json` sync manifests.
 */
object VNoteCodec {

    val json: Json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
        explicitNulls = false
        prettyPrint = false
    }

    val prettyJson: Json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
        explicitNulls = false
        prettyPrint = true
    }

    fun encodeNote(document: NoteDocument): String {
        val normalized = document.copy(
            version = NoteDocument.CURRENT_VNOTE_VERSION,
            pages = document.pages.mapIndexed { idx, p -> p.copy(index = idx) },
        )
        return json.encodeToString(normalized)
    }

    fun decodeNote(rawJson: String): NoteDocument {
        val doc = json.decodeFromString<NoteDocument>(rawJson)
        require(doc.version in 1..NoteDocument.CURRENT_VNOTE_VERSION) {
            "Unsupported .vnote.json schema version: ${doc.version}"
        }
        require(doc.noteId.isNotBlank()) { "Missing note_id in .vnote.json" }
        return if (doc.pages.isEmpty()) {
            doc.copy(pages = listOf(com.velvetstorage.notes.data.model.NotePage(index = 0)))
        } else {
            doc
        }
    }

    fun writeNoteAtomic(file: File, document: NoteDocument): String {
        file.parentFile?.mkdirs()
        val encoded = encodeNote(document)
        val tmp = File(file.parentFile, "${file.name}.tmp")
        tmp.writeText(encoded, Charsets.UTF_8)
        if (!tmp.renameTo(file)) {
            file.writeText(encoded, Charsets.UTF_8)
            tmp.delete()
        }
        return encoded
    }

    fun readNote(file: File): NoteDocument? {
        if (!file.isFile) return null
        return runCatching {
            decodeNote(file.readText(Charsets.UTF_8))
        }.getOrNull()
    }

    fun encodeIndexManifest(manifest: VelvetIndexManifest): String {
        return prettyJson.encodeToString(manifest)
    }

    fun decodeIndexManifest(rawJson: String): VelvetIndexManifest {
        return json.decodeFromString(rawJson)
    }

    fun md5Hex(bytes: ByteArray): String {
        val md = MessageDigest.getInstance("MD5")
        return md.digest(bytes).joinToString("") { "%02x".format(it) }
    }

    fun md5Hex(file: File): String {
        if (!file.isFile) return ""
        val md = MessageDigest.getInstance("MD5")
        file.inputStream().buffered().use { input ->
            val buf = ByteArray(65536)
            while (true) {
                val read = input.read(buf)
                if (read <= 0) break
                md.update(buf, 0, read)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    fun sha256Hex(file: File): String {
        if (!file.isFile) return ""
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buf = ByteArray(65536)
            while (true) {
                val read = input.read(buf)
                if (read <= 0) break
                md.update(buf, 0, read)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    fun sha256Hex(bytes: ByteArray): String {
        val md = MessageDigest.getInstance("SHA-256")
        return md.digest(bytes).joinToString("") { "%02x".format(it) }
    }
}
