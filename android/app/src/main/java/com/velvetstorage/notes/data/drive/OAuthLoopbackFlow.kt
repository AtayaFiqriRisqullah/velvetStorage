package com.velvetstorage.notes.data.drive

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.BufferedReader
import java.io.Closeable
import java.io.IOException
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.URLDecoder
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

data class OAuthClientCredentials(
    val clientId: String,
    val clientSecret: String = "",
    val authUri: String = DEFAULT_AUTH_URI,
    val tokenUri: String = DEFAULT_TOKEN_URI,
    val clientType: String = "installed", // "installed" (Desktop — recommended!) | "web"
) {
    companion object {
        const val DEFAULT_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
        const val DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
    }
}

data class OAuthTokenPair(
    val accessToken: String,
    val refreshToken: String,
    val expiresAtMs: Long,
)

class PendingOAuthSession(
    val client: OAuthClientCredentials,
    val redirectUri: String,
    val codeVerifier: String,
    val expectedState: String,
    val authUrl: String,
    internal val serverSocket: ServerSocket,
) : Closeable {
    override fun close() {
        runCatching { serverSocket.close() }
    }
}

@Serializable
private data class OAuthTokenResponseDto(
    @SerialName("access_token")
    val accessToken: String = "",
    @SerialName("refresh_token")
    val refreshToken: String = "",
    @SerialName("expires_in")
    val expiresIn: Long = 3600L,
    val error: String = "",
    @SerialName("error_description")
    val errorDescription: String = "",
)

/**
 * Pure-Kotlin RFC 8252 Browser OAuth2 + PKCE (S256) Loopback Flow for Google Drive.
 *
 * Key Android / Xiaomi HyperOS hardening:
 * - Explicitly binds to IPv4 `127.0.0.1` via `InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1))`
 *   (zero DNS lookup AND avoids Android dual-stack IPv6 `::1` binding that caused
 *   `127.0.0.1 ERR_CONNECTION_REFUSED`!).
 * - Works seamlessly with Chrome Custom Tabs (keeps Velvet Notes in the same foreground task so
 *   HyperOS doesn't kill the socket or block DNS).
 * - Exposes [extractCodeFromCallbackInput] so the user can also paste the callback URL from
 *   the browser address bar as a 100% reliable failsafe on strict VPNs/ROMs.
 */
object OAuthLoopbackFlow {

    private val json = Json {
        ignoreUnknownKeys = true
    }

    private val secureRandom = SecureRandom()

    fun ipv4LoopbackAddress(): InetAddress = InetAddress.getByAddress("127.0.0.1", byteArrayOf(127, 0, 0, 1))

    /**
     * Parses a Google Cloud `credentials.json` (`{"installed": {...}}` or `{"web": {...}}`).
     */
    fun parseCredentialsJson(rawJson: String): Result<OAuthClientCredentials> = runCatching {
        val root = json.parseToJsonElement(rawJson.trim()).jsonObject
        val (clientType, node: JsonObject) = when {
            "installed" in root -> "installed" to root["installed"]!!.jsonObject
            "web" in root -> "web" to root["web"]!!.jsonObject
            "client_id" in root -> "installed" to root
            else -> throw IllegalArgumentException(
                "Format credentials.json tidak dikenali. Gunakan file OAuth Desktop App dari Google Cloud Console."
            )
        }
        val clientId = node["client_id"]?.jsonPrimitive?.content?.trim().orEmpty()
        val clientSecret = node["client_secret"]?.jsonPrimitive?.content?.trim().orEmpty()
        val authUri = node["auth_uri"]?.jsonPrimitive?.content?.trim().orEmpty()
            .ifBlank { OAuthClientCredentials.DEFAULT_AUTH_URI }
        val tokenUri = node["token_uri"]?.jsonPrimitive?.content?.trim().orEmpty()
            .ifBlank { OAuthClientCredentials.DEFAULT_TOKEN_URI }

        require(clientId.isNotBlank()) { "Field client_id kosong di dalam credentials.json." }
        OAuthClientCredentials(
            clientId = clientId,
            clientSecret = clientSecret,
            authUri = authUri,
            tokenUri = tokenUri,
            clientType = clientType,
        )
    }

    fun generateCodeVerifier(): String {
        val bytes = ByteArray(32)
        secureRandom.nextBytes(bytes)
        return base64UrlNoPad(bytes)
    }

    fun computeS256Challenge(verifier: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(verifier.toByteArray(Charsets.US_ASCII))
        return base64UrlNoPad(digest)
    }

    fun generateState(): String {
        val bytes = ByteArray(16)
        secureRandom.nextBytes(bytes)
        return base64UrlNoPad(bytes)
    }

    fun buildAuthorizationUrl(
        client: OAuthClientCredentials,
        redirectUri: String,
        codeChallenge: String,
        state: String,
    ): String {
        val base = client.authUri.ifBlank { OAuthClientCredentials.DEFAULT_AUTH_URI }
        val sep = if ('?' in base) "&" else "?"
        val params = listOf(
            "client_id" to client.clientId,
            "redirect_uri" to redirectUri,
            "response_type" to "code",
            "scope" to DRIVE_SCOPE,
            "access_type" to "offline",
            "prompt" to "select_account consent",
            "code_challenge" to codeChallenge,
            "code_challenge_method" to "S256",
            "state" to state,
        )
        val query = params.joinToString("&") { (k, v) ->
            "${urlEncode(k)}=${urlEncode(v)}"
        }
        return "$base$sep$query"
    }

    /**
     * Parses query parameters from an HTTP request line such as:
     * `GET /callback?code=abc&state=xyz HTTP/1.1`
     */
    fun parseCallbackQuery(requestLine: String): Pair<String, Map<String, String>> {
        val parts = requestLine.trim().split(' ')
        val target = parts.getOrNull(1).orEmpty()
        return parsePathAndQuery(target)
    }

    /**
     * Extracts an OAuth `code` from either:
     * - Full pasted callback URL (`http://127.0.0.1:45123/callback?state=...&code=4/0A...&scope=...`)
     * - Raw query string (`code=4/0A...&state=...`)
     * - Bare authorization code (`4/0A...`)
     */
    fun extractCodeFromCallbackInput(rawInput: String, expectedState: String? = null): Result<String> = runCatching {
        val trimmed = rawInput.trim()
        require(trimmed.isNotBlank()) { "URL / kode callback kosong." }

        if (trimmed.contains("code=") || trimmed.contains("error=")) {
            val (_, params) = parsePathAndQuery(trimmed)
            val err = params["error"]
            if (!err.isNullOrBlank()) {
                throw IllegalArgumentException("Google mengembalikan error: $err")
            }
            val state = params["state"]
            if (!expectedState.isNullOrBlank() && !state.isNullOrBlank() && state != expectedState) {
                throw IllegalArgumentException("State OAuth tidak cocok dengan sesi login saat ini. Coba ulangi Login via Browser.")
            }
            val code = params["code"]?.trim().orEmpty()
            require(code.isNotBlank()) { "Parameter 'code' tidak ditemukan pada URL yang ditempel." }
            return@runCatching code
        }

        // Bare code fallback (Google OAuth codes typically start with `4/`)
        require(trimmed.length >= 12 && !trimmed.contains(' ')) {
            "Tempel seluruh URL dari address bar browser (yang berisi ?code=...) setelah menekan Izinkan."
        }
        trimmed
    }

    private fun parsePathAndQuery(target: String): Pair<String, Map<String, String>> {
        val qIdx = target.indexOf('?')
        val path = if (qIdx >= 0) target.substring(0, qIdx) else target
        val rawQuery = if (qIdx >= 0) target.substring(qIdx + 1) else target
        val cleanQuery = rawQuery.substringBefore('#')
        val map = linkedMapOf<String, String>()
        if (cleanQuery.isNotBlank()) {
            for (pair in cleanQuery.split('&')) {
                if (pair.isBlank()) continue
                val eq = pair.indexOf('=')
                if (eq > 0) {
                    val key = URLDecoder.decode(pair.substring(0, eq), "UTF-8")
                    val value = URLDecoder.decode(pair.substring(eq + 1), "UTF-8")
                    map[key] = value
                }
            }
        }
        return path to map
    }

    /**
     * Opens a real IPv4 `127.0.0.1:<ephemeralPort>` loopback socket and constructs a
     * [PendingOAuthSession] ready to be launched in Chrome Custom Tabs.
     */
    fun startSession(
        client: OAuthClientCredentials,
        timeoutMs: Int = 240_000,
    ): PendingOAuthSession {
        val verifier = generateCodeVerifier()
        val challenge = computeS256Challenge(verifier)
        val expectedState = generateState()

        val server = ServerSocket(0, 8, ipv4LoopbackAddress()).apply {
            reuseAddress = true
            soTimeout = timeoutMs
        }
        val port = server.localPort
        val redirectUri = "http://127.0.0.1:$port/callback"
        val authUrl = buildAuthorizationUrl(
            client = client,
            redirectUri = redirectUri,
            codeChallenge = challenge,
            state = expectedState,
        )
        return PendingOAuthSession(
            client = client,
            redirectUri = redirectUri,
            codeVerifier = verifier,
            expectedState = expectedState,
            authUrl = authUrl,
            serverSocket = server,
        )
    }

    suspend fun awaitAndExchangeSession(
        session: PendingOAuthSession,
        foregroundState: StateFlow<Boolean>? = null,
        onCodeReceived: () -> Unit = {},
        httpClient: OkHttpClient = DriveRestClient.defaultHttpClient(),
    ): OAuthTokenPair = withContext(Dispatchers.IO) {
        val authCode = session.use { active ->
            awaitAuthorizationCode(active.serverSocket, active.expectedState)
        }
        onCodeReceived()
        if (foregroundState != null && !foregroundState.value) {
            withTimeoutOrNull(12_000L) {
                foregroundState.first { it }
            }
            delay(250L)
        }
        exchangeCodeForTokensWithRetry(
            client = session.client,
            code = authCode,
            redirectUri = session.redirectUri,
            codeVerifier = session.codeVerifier,
            httpClient = httpClient,
        )
    }

    suspend fun exchangeCodeForTokensWithRetry(
        client: OAuthClientCredentials,
        code: String,
        redirectUri: String,
        codeVerifier: String,
        httpClient: OkHttpClient = DriveRestClient.defaultHttpClient(),
        maxAttempts: Int = 5,
    ): OAuthTokenPair = withContext(Dispatchers.IO) {
        var lastDnsError: java.net.UnknownHostException? = null
        for (attempt in 1..maxAttempts) {
            try {
                return@withContext exchangeCodeForTokens(
                    client = client,
                    code = code,
                    redirectUri = redirectUri,
                    codeVerifier = codeVerifier,
                    httpClient = httpClient,
                )
            } catch (dnsErr: java.net.UnknownHostException) {
                lastDnsError = dnsErr
                if (attempt < maxAttempts) {
                    delay(attempt * 600L)
                }
            }
        }
        throw IOException(
            "Gagal menghubungi server Google (DNS: ${lastDnsError?.message}). " +
                "Periksa koneksi internet tablet dan matikan penghemat baterai ketat untuk Velvet Notes.",
            lastDnsError,
        )
    }

    internal fun awaitAuthorizationCode(server: ServerSocket, expectedState: String): String {
        val deadline = System.currentTimeMillis() + server.soTimeout.coerceAtLeast(5_000)
        while (System.currentTimeMillis() < deadline) {
            val socket = try {
                server.accept()
            } catch (_: SocketTimeoutException) {
                throw IOException("Waktu login habis (timeout). Silakan tekan Login via Browser lagi.")
            } catch (_: SocketException) {
                throw IOException("Sesi login dibatalkan.")
            }

            socket.use { conn ->
                conn.soTimeout = 10_000
                val reader = BufferedReader(InputStreamReader(conn.getInputStream(), Charsets.UTF_8))
                val requestLine = reader.readLine().orEmpty()
                while (true) {
                    val line = reader.readLine()
                    if (line.isNullOrEmpty()) break
                }

                val (path, params) = parseCallbackQuery(requestLine)
                if (path == "/favicon.ico") {
                    writeHttpResponse(conn, 404, "text/plain", "Not Found")
                    return@use
                }

                val error = params["error"]
                if (!error.isNullOrBlank()) {
                    writeHttpResponse(
                        conn,
                        200,
                        "text/html; charset=utf-8",
                        buildResultHtml(
                            success = false,
                            title = "Login Dibatalkan",
                            detail = "Google mengembalikan: $error. Kamu bisa menutup tab ini dan mencoba lagi.",
                        ),
                    )
                    throw IOException("Login Google dibatalkan atau ditolak ($error).")
                }

                val returnedState = params["state"]
                val code = params["code"]
                if (code.isNullOrBlank() || returnedState != expectedState) {
                    writeHttpResponse(
                        conn,
                        400,
                        "text/html; charset=utf-8",
                        buildResultHtml(
                            success = false,
                            title = "Verifikasi Gagal",
                            detail = "State OAuth tidak cocok. Tutup tab ini dan ulangi login dari Velvet Notes.",
                        ),
                    )
                    throw IOException("Verifikasi state OAuth gagal.")
                }

                writeHttpResponse(
                    conn,
                    200,
                    "text/html; charset=utf-8",
                    buildResultHtml(
                        success = true,
                        title = "Login Google Drive Berhasil!",
                        detail = "Velvet Notes sedang menyambungkan akunmu. Tutup tab ini atau ketuk tombol di bawah.",
                    ),
                )
                return code
            }
        }
        throw IOException("Waktu login habis sebelum callback diterima.")
    }

    fun exchangeCodeForTokens(
        client: OAuthClientCredentials,
        code: String,
        redirectUri: String,
        codeVerifier: String,
        httpClient: OkHttpClient = DriveRestClient.defaultHttpClient(),
    ): OAuthTokenPair {
        val formBuilder = FormBody.Builder()
            .add("client_id", client.clientId)
            .add("code", code)
            .add("code_verifier", codeVerifier)
            .add("grant_type", "authorization_code")
            .add("redirect_uri", redirectUri)
        if (client.clientSecret.isNotBlank()) {
            formBuilder.add("client_secret", client.clientSecret)
        }

        val req = Request.Builder()
            .url(client.tokenUri.ifBlank { OAuthClientCredentials.DEFAULT_TOKEN_URI })
            .post(formBuilder.build())
            .build()

        httpClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            val dto = runCatching { json.decodeFromString<OAuthTokenResponseDto>(raw) }.getOrNull()
            if (!resp.isSuccessful || dto == null || dto.accessToken.isBlank()) {
                val reason = dto?.errorDescription?.ifBlank { dto.error } ?: raw.take(200)
                throw IOException("Gagal menukar kode OAuth (${resp.code}): $reason")
            }
            val expiresAtMs = System.currentTimeMillis() + (dto.expiresIn.coerceAtLeast(300L) * 1000L)
            return OAuthTokenPair(
                accessToken = dto.accessToken,
                refreshToken = dto.refreshToken,
                expiresAtMs = expiresAtMs,
            )
        }
    }

    suspend fun refreshAccessToken(
        client: OAuthClientCredentials,
        refreshToken: String,
        httpClient: OkHttpClient = DriveRestClient.defaultHttpClient(),
    ): OAuthTokenPair = withContext(Dispatchers.IO) {
        val formBuilder = FormBody.Builder()
            .add("client_id", client.clientId)
            .add("refresh_token", refreshToken)
            .add("grant_type", "refresh_token")
        if (client.clientSecret.isNotBlank()) {
            formBuilder.add("client_secret", client.clientSecret)
        }

        val req = Request.Builder()
            .url(client.tokenUri.ifBlank { OAuthClientCredentials.DEFAULT_TOKEN_URI })
            .post(formBuilder.build())
            .build()

        httpClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            val dto = runCatching { json.decodeFromString<OAuthTokenResponseDto>(raw) }.getOrNull()
            if (!resp.isSuccessful || dto == null || dto.accessToken.isBlank()) {
                val reason = dto?.errorDescription?.ifBlank { dto.error } ?: raw.take(200)
                throw DriveApiException(
                    resp.code,
                    "Sesi Google Drive kedaluwarsa ($reason). Buka Pengaturan -> Login via Browser lagi.",
                )
            }
            val expiresAtMs = System.currentTimeMillis() + (dto.expiresIn.coerceAtLeast(300L) * 1000L)
            OAuthTokenPair(
                accessToken = dto.accessToken,
                refreshToken = dto.refreshToken.ifBlank { refreshToken },
                expiresAtMs = expiresAtMs,
            )
        }
    }

    private fun writeHttpResponse(
        conn: java.net.Socket,
        statusCode: Int,
        contentType: String,
        body: String,
    ) {
        val bodyBytes = body.toByteArray(Charsets.UTF_8)
        val statusText = when (statusCode) {
            200 -> "OK"
            400 -> "Bad Request"
            else -> "Not Found"
        }
        val header = buildString {
            append("HTTP/1.1 $statusCode $statusText\r\n")
            append("Content-Type: $contentType\r\n")
            append("Content-Length: ${bodyBytes.size}\r\n")
            append("Connection: close\r\n\r\n")
        }.toByteArray(Charsets.US_ASCII)
        val out = conn.getOutputStream()
        out.write(header)
        out.write(bodyBytes)
        out.flush()
    }

    private fun buildResultHtml(success: Boolean, title: String, detail: String): String {
        val accent = if (success) "#16CFFB" else "#FF1E42"
        val redirectScript = if (success) {
            "<script>setTimeout(function(){ window.location.replace('velvetnotes://oauth-done'); }, 80);</script>"
        } else ""
        val buttonHtml = if (success) {
            "<a href=\"intent://oauth-done#Intent;scheme=velvetnotes;package=com.velvetstorage.notes;end\" style=\"display:inline-block;margin-top:20px;padding:12px 24px;background:#16CFFB;color:#041029;font-weight:800;border-radius:12px;text-decoration:none;\">Kembali ke Velvet Notes</a>"
        } else ""
        return """
            <!doctype html>
            <html>
            <head>
              <meta charset="utf-8" />
              <meta name="viewport" content="width=device-width,initial-scale=1" />
              <title>Velvet Notes OAuth</title>
            </head>
            <body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#020B1F;color:#F0FAFF;font-family:sans-serif;padding:24px;box-sizing:border-box;">
              <div style="max-width:420px;width:100%;background:#071D4E;border:2px solid $accent;border-radius:18px;padding:28px;text-align:center;">
                <div style="font-size:13px;letter-spacing:2px;color:$accent;font-weight:800;">VELVET NOTES</div>
                <h2 style="margin:12px 0 8px;">$title</h2>
                <p style="margin:0;color:#9AD3F5;font-size:14px;line-height:1.5;">$detail</p>
                $buttonHtml
              </div>
              $redirectScript
            </body>
            </html>
        """.trimIndent()
    }

    private fun base64UrlNoPad(bytes: ByteArray): String {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    }

    private fun urlEncode(value: String): String = URLEncoder.encode(value, "UTF-8")
}
