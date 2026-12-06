package com.velvetstorage.notes.data.drive

import com.velvetstorage.notes.data.model.AcademicFolderHelper
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

const val DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
const val DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"

data class DriveAccountInfo(
    val email: String = "",
    val displayName: String = "",
    val storageUsed: Long = 0L,
    val storageLimit: Long = 0L,
)

data class DriveFolderItem(
    val id: String,
    val name: String,
    val modifiedTime: String = "",
)

data class RemoteDriveFile(
    val id: String,
    val name: String,
    val relPath: String,
    val mimeType: String,
    val md5Checksum: String = "",
    val modifiedTime: String = "",
    val sizeBytes: Long = 0L,
    val parentId: String = "",
)

data class DriveBrowserItem(
    val id: String,
    val name: String,
    val relPath: String,
    val mimeType: String,
    val isFolder: Boolean,
    val sizeBytes: Long = 0L,
    val modifiedTime: String = "",
    val md5Checksum: String = "",
) {
    val isPdf: Boolean
        get() = !isFolder && (name.lowercase().endsWith(".pdf") || mimeType == "application/pdf")

    val isExportableGoogleDoc: Boolean
        get() = !isFolder && mimeType in EXPORTABLE_GOOGLE_MIMES

    companion object {
        val EXPORTABLE_GOOGLE_MIMES = setOf(
            "application/vnd.google-apps.document",
            "application/vnd.google-apps.presentation",
            "application/vnd.google-apps.spreadsheet",
        )
    }
}

class DriveApiException(
    val httpCode: Int,
    override val message: String,
) : IOException(message)

interface DriveClient {
    suspend fun getAccountInfo(): DriveAccountInfo
    suspend fun listFolders(parentId: String = "root"): List<DriveFolderItem>
    suspend fun listFolderContents(
        folderId: String,
        currentRelPrefix: String = "",
        includeHiddenVelvet: Boolean = false,
    ): List<DriveBrowserItem>
    suspend fun createFolder(name: String, parentId: String = "root"): DriveFolderItem
    suspend fun listTree(rootFolderId: String): List<RemoteDriveFile>
    suspend fun findOrCreateSubpath(rootFolderId: String, relDir: String): String
    suspend fun uploadNewFile(
        parentId: String,
        name: String,
        mimeType: String,
        file: File,
    ): RemoteDriveFile

    suspend fun updateFile(
        fileId: String,
        mimeType: String,
        file: File,
    ): RemoteDriveFile

    suspend fun downloadFile(fileId: String, destFile: File): Boolean
    suspend fun exportFileAsPdf(fileId: String, destFile: File): Boolean = false
}

@Serializable
private data class DriveAboutResponse(
    val user: DriveUserDto? = null,
    val storageQuota: DriveStorageQuotaDto? = null,
)

@Serializable
private data class DriveUserDto(
    val emailAddress: String = "",
    val displayName: String = "",
)

@Serializable
private data class DriveStorageQuotaDto(
    val usage: String = "0",
    val limit: String = "0",
)

@Serializable
private data class DriveFileListResponse(
    val nextPageToken: String? = null,
    val files: List<DriveFileDto> = emptyList(),
)

@Serializable
private data class DriveFileDto(
    val id: String = "",
    val name: String = "",
    val mimeType: String = "",
    val md5Checksum: String = "",
    val modifiedTime: String = "",
    val size: String = "0",
    val parents: List<String> = emptyList(),
)

@Serializable
private data class DriveCreateMetadata(
    val name: String,
    val mimeType: String? = null,
    val parents: List<String>? = null,
)

/**
 * Pure OkHttp3 Google Drive REST API v3 client (zero heavy google-api-client bloat,
 * fast multipart uploads, resumable-safe downloads, and clean folder traversal).
 */
class DriveRestClient(
    private val accessTokenProvider: suspend () -> String,
    private val httpClient: OkHttpClient = defaultHttpClient(),
) : DriveClient {

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = false
        explicitNulls = false
    }

    override suspend fun getAccountInfo(): DriveAccountInfo {
        val url = "$API_BASE/about?fields=user(emailAddress,displayName),storageQuota(usage,limit)"
        val body = executeString(Request.Builder().url(url).get())
        val parsed = json.decodeFromString<DriveAboutResponse>(body)
        return DriveAccountInfo(
            email = parsed.user?.emailAddress.orEmpty(),
            displayName = parsed.user?.displayName.orEmpty(),
            storageUsed = parsed.storageQuota?.usage?.toLongOrNull() ?: 0L,
            storageLimit = parsed.storageQuota?.limit?.toLongOrNull() ?: 0L,
        )
    }

    override suspend fun listFolders(parentId: String): List<DriveFolderItem> {
        val safeParent = escapeQuery(parentId.ifBlank { "root" })
        val q = "'$safeParent' in parents and mimeType='$DRIVE_FOLDER_MIME' and trashed=false"
        val out = mutableListOf<DriveFolderItem>()
        var pageToken: String? = null
        do {
            val url = buildString {
                append("$API_BASE/files?q=")
                append(urlEncode(q))
                append("&orderBy=name_natural&pageSize=200")
                append("&fields=nextPageToken,files(id,name,modifiedTime)")
                if (!pageToken.isNullOrBlank()) {
                    append("&pageToken=").append(urlEncode(pageToken!!))
                }
            }
            val body = executeString(Request.Builder().url(url).get())
            val resp = json.decodeFromString<DriveFileListResponse>(body)
            resp.files.forEach { f ->
                if (!f.name.startsWith(".")) {
                    out.add(DriveFolderItem(id = f.id, name = f.name, modifiedTime = f.modifiedTime))
                }
            }
            pageToken = resp.nextPageToken
        } while (!pageToken.isNullOrBlank())
        return out
    }

    override suspend fun createFolder(name: String, parentId: String): DriveFolderItem {
        val meta = DriveCreateMetadata(
            name = name.trim(),
            mimeType = DRIVE_FOLDER_MIME,
            parents = listOf(parentId.ifBlank { "root" }),
        )
        val payload = json.encodeToString(DriveCreateMetadata.serializer(), meta)
        val req = Request.Builder()
            .url("$API_BASE/files?fields=id,name,modifiedTime")
            .post(payload.toRequestBody(JSON_MEDIA_TYPE))
        val body = executeString(req)
        val dto = json.decodeFromString<DriveFileDto>(body)
        return DriveFolderItem(id = dto.id, name = dto.name, modifiedTime = dto.modifiedTime)
    }

    override suspend fun listTree(rootFolderId: String): List<RemoteDriveFile> {
        val result = mutableListOf<RemoteDriveFile>()
        val queue = ArrayDeque<Pair<String, String>>()
        queue.add(rootFolderId to "")
        val visited = mutableSetOf(rootFolderId)

        while (queue.isNotEmpty()) {
            val (folderId, prefix) = queue.removeFirst()
            val children = listChildrenOfFolder(folderId)
            for (child in children) {
                val rel = if (prefix.isEmpty()) child.name else "$prefix/${child.name}"
                if (child.mimeType == DRIVE_FOLDER_MIME) {
                    val isVelvetDir = rel == AcademicFolderHelper.VELVET_HIDDEN_DIR ||
                        rel.startsWith("${AcademicFolderHelper.VELVET_HIDDEN_DIR}/")
                    if (!isVelvetDir && AcademicFolderHelper.isIgnoredPath(rel)) {
                        continue
                    }
                    if (visited.add(child.id)) {
                        queue.add(child.id to rel)
                    }
                } else {
                    val isVelvetFile = rel.startsWith("${AcademicFolderHelper.VELVET_HIDDEN_DIR}/")
                    if (isVelvetFile || AcademicFolderHelper.isAcademicPdfPath(rel)) {
                        result.add(
                            RemoteDriveFile(
                                id = child.id,
                                name = child.name,
                                relPath = rel,
                                mimeType = child.mimeType,
                                md5Checksum = child.md5Checksum,
                                modifiedTime = child.modifiedTime,
                                sizeBytes = child.size.toLongOrNull() ?: 0L,
                                parentId = folderId,
                            )
                        )
                    }
                }
            }
        }
        return result
    }

    override suspend fun findOrCreateSubpath(rootFolderId: String, relDir: String): String {
        val norm = AcademicFolderHelper.normalizeRelPath(relDir)
        if (norm.isEmpty()) return rootFolderId
        var currentParent = rootFolderId
        for (segment in norm.split('/').filter { it.isNotBlank() }) {
            val existing = findFolderByName(currentParent, segment)
            currentParent = existing?.id ?: createFolder(segment, currentParent).id
        }
        return currentParent
    }

    override suspend fun uploadNewFile(
        parentId: String,
        name: String,
        mimeType: String,
        file: File,
    ): RemoteDriveFile {
        val boundary = "velvet_boundary_${System.currentTimeMillis()}"
        val meta = DriveCreateMetadata(
            name = name,
            mimeType = mimeType,
            parents = listOf(parentId),
        )
        val metaJson = json.encodeToString(DriveCreateMetadata.serializer(), meta)
        val fileBytes = file.readBytes()

        val headerPart = buildString {
            append("--$boundary\r\n")
            append("Content-Type: application/json; charset=UTF-8\r\n\r\n")
            append(metaJson)
            append("\r\n--$boundary\r\n")
            append("Content-Type: $mimeType\r\n\r\n")
        }.toByteArray(Charsets.UTF_8)
        val footerPart = "\r\n--$boundary--\r\n".toByteArray(Charsets.UTF_8)

        val combined = ByteArray(headerPart.size + fileBytes.size + footerPart.size)
        System.arraycopy(headerPart, 0, combined, 0, headerPart.size)
        System.arraycopy(fileBytes, 0, combined, headerPart.size, fileBytes.size)
        System.arraycopy(footerPart, 0, combined, headerPart.size + fileBytes.size, footerPart.size)

        val req = Request.Builder()
            .url("$UPLOAD_BASE/files?uploadType=multipart&fields=id,name,mimeType,md5Checksum,modifiedTime,size,parents")
            .post(combined.toRequestBody("multipart/related; boundary=$boundary".toMediaType()))

        val body = executeString(req)
        val dto = json.decodeFromString<DriveFileDto>(body)
        return RemoteDriveFile(
            id = dto.id,
            name = dto.name,
            relPath = name,
            mimeType = dto.mimeType,
            md5Checksum = dto.md5Checksum,
            modifiedTime = dto.modifiedTime,
            sizeBytes = dto.size.toLongOrNull() ?: file.length(),
            parentId = parentId,
        )
    }

    override suspend fun updateFile(
        fileId: String,
        mimeType: String,
        file: File,
    ): RemoteDriveFile {
        val req = Request.Builder()
            .url("$UPLOAD_BASE/files/$fileId?uploadType=media&fields=id,name,mimeType,md5Checksum,modifiedTime,size,parents")
            .patch(file.asRequestBody(mimeType.toMediaType()))
        val body = executeString(req)
        val dto = json.decodeFromString<DriveFileDto>(body)
        return RemoteDriveFile(
            id = dto.id,
            name = dto.name,
            relPath = dto.name,
            mimeType = dto.mimeType,
            md5Checksum = dto.md5Checksum,
            modifiedTime = dto.modifiedTime,
            sizeBytes = dto.size.toLongOrNull() ?: file.length(),
            parentId = dto.parents.firstOrNull().orEmpty(),
        )
    }

    override suspend fun listFolderContents(
        folderId: String,
        currentRelPrefix: String,
        includeHiddenVelvet: Boolean,
    ): List<DriveBrowserItem> {
        val children = listChildrenOfFolder(folderId.ifBlank { "root" })
        val cleanPrefix = AcademicFolderHelper.normalizeRelPath(currentRelPrefix)
        val items = children.mapNotNull { dto ->
            val isHiddenDot = dto.name.startsWith(".")
            if (isHiddenDot && !includeHiddenVelvet) return@mapNotNull null
            val rel = if (cleanPrefix.isEmpty()) dto.name else "$cleanPrefix/${dto.name}"
            val isFolder = dto.mimeType == DRIVE_FOLDER_MIME
            DriveBrowserItem(
                id = dto.id,
                name = dto.name,
                relPath = rel,
                mimeType = dto.mimeType,
                isFolder = isFolder,
                sizeBytes = dto.size.toLongOrNull() ?: 0L,
                modifiedTime = dto.modifiedTime,
                md5Checksum = dto.md5Checksum,
            )
        }
        return items.sortedWith(
            compareByDescending<DriveBrowserItem> { it.isFolder }
                .thenBy { it.name.lowercase() }
        )
    }

    override suspend fun exportFileAsPdf(fileId: String, destFile: File): Boolean {
        val token = accessTokenProvider()
        val req = Request.Builder()
            .url("$API_BASE/files/$fileId/export?mimeType=${urlEncode("application/pdf")}")
            .header("Authorization", "Bearer $token")
            .get()
            .build()

        destFile.parentFile?.mkdirs()
        val tmp = File(destFile.parentFile, "${destFile.name}.dl")
        httpClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw DriveApiException(resp.code, "Export PDF failed (${resp.code}): ${resp.message}")
            }
            val body = resp.body ?: return false
            tmp.outputStream().buffered().use { out ->
                body.byteStream().copyTo(out)
            }
        }
        if (destFile.exists()) destFile.delete()
        if (!tmp.renameTo(destFile)) {
            tmp.copyTo(destFile, overwrite = true)
            tmp.delete()
        }
        return true
    }

    override suspend fun downloadFile(fileId: String, destFile: File): Boolean {
        val token = accessTokenProvider()
        val req = Request.Builder()
            .url("$API_BASE/files/$fileId?alt=media")
            .header("Authorization", "Bearer $token")
            .get()
            .build()

        destFile.parentFile?.mkdirs()
        val tmp = File(destFile.parentFile, "${destFile.name}.dl")
        httpClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw DriveApiException(resp.code, "Download failed (${resp.code}): ${resp.message}")
            }
            val body = resp.body ?: return false
            tmp.outputStream().buffered().use { out ->
                body.byteStream().copyTo(out)
            }
        }
        if (destFile.exists()) destFile.delete()
        if (!tmp.renameTo(destFile)) {
            tmp.copyTo(destFile, overwrite = true)
            tmp.delete()
        }
        return true
    }

    private suspend fun listChildrenOfFolder(folderId: String): List<DriveFileDto> {
        val safeParent = escapeQuery(folderId)
        val q = "'$safeParent' in parents and trashed=false"
        val out = mutableListOf<DriveFileDto>()
        var pageToken: String? = null
        do {
            val url = buildString {
                append("$API_BASE/files?q=")
                append(urlEncode(q))
                append("&pageSize=500")
                append("&fields=nextPageToken,files(id,name,mimeType,md5Checksum,modifiedTime,size,parents)")
                if (!pageToken.isNullOrBlank()) {
                    append("&pageToken=").append(urlEncode(pageToken!!))
                }
            }
            val body = executeString(Request.Builder().url(url).get())
            val resp = json.decodeFromString<DriveFileListResponse>(body)
            out.addAll(resp.files)
            pageToken = resp.nextPageToken
        } while (!pageToken.isNullOrBlank())
        return out
    }

    private suspend fun findFolderByName(parentId: String, folderName: String): DriveFolderItem? {
        val q = "'${escapeQuery(parentId)}' in parents and name='${escapeQuery(folderName)}' " +
            "and mimeType='$DRIVE_FOLDER_MIME' and trashed=false"
        val url = "$API_BASE/files?q=${urlEncode(q)}&pageSize=1&fields=files(id,name,modifiedTime)"
        val body = executeString(Request.Builder().url(url).get())
        val resp = json.decodeFromString<DriveFileListResponse>(body)
        val first = resp.files.firstOrNull() ?: return null
        return DriveFolderItem(id = first.id, name = first.name, modifiedTime = first.modifiedTime)
    }

    private suspend fun executeString(builder: Request.Builder): String {
        val token = accessTokenProvider()
        var lastDns: java.net.UnknownHostException? = null
        for (attempt in 1..3) {
            val req = builder
                .header("Authorization", "Bearer $token")
                .build()
            try {
                httpClient.newCall(req).execute().use { resp ->
                    val raw = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful) {
                        throw DriveApiException(
                            resp.code,
                            "Drive API error ${resp.code}: ${raw.take(220)}",
                        )
                    }
                    return raw
                }
            } catch (dns: java.net.UnknownHostException) {
                lastDns = dns
                if (attempt < 3) {
                    kotlinx.coroutines.delay(attempt * 500L)
                }
            }
        }
        throw DriveApiException(
            0,
            "Tidak dapat menghubungi Google Drive (${lastDns?.message ?: "Unable to resolve host"}). Periksa koneksi internet.",
        )
    }

    private fun escapeQuery(text: String): String = text.replace("\\", "\\\\").replace("'", "\\'")
    private fun urlEncode(text: String): String = URLEncoder.encode(text, "UTF-8")

    companion object {
        private const val API_BASE = "https://www.googleapis.com/drive/v3"
        private const val UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"
        private val JSON_MEDIA_TYPE = "application/json; charset=UTF-8".toMediaType()

        fun defaultHttpClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(25, TimeUnit.SECONDS)
            .readTimeout(60, TimeUnit.SECONDS)
            .writeTimeout(90, TimeUnit.SECONDS)
            .build()
    }
}
