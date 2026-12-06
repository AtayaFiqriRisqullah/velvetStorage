package com.velvetstorage.notes.data.drive

import android.accounts.Account
import android.content.Context
import android.content.Intent
import com.google.android.gms.auth.GoogleAuthUtil
import com.google.android.gms.auth.UserRecoverableAuthException
import com.google.android.gms.auth.api.signin.GoogleSignIn
import com.google.android.gms.auth.api.signin.GoogleSignInAccount
import com.google.android.gms.auth.api.signin.GoogleSignInClient
import com.google.android.gms.auth.api.signin.GoogleSignInOptions
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.Scope
import com.velvetstorage.notes.data.SettingsStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

sealed class TokenFetchResult {
    data class Success(val token: String) : TokenFetchResult()
    data class NeedsConsent(val consentIntent: Intent) : TokenFetchResult()
    data class Error(val message: String) : TokenFetchResult()
}

/**
 * Unified Google Drive OAuth2 manager supporting:
 * 1. **Browser OAuth2 (PKCE Loopback) + Windows `credentials.json`** (Recommended — zero SHA-1
 *    mismatch / zero Play Services error `:10`, auto-refreshes tokens silently in WorkManager!).
 * 2. Native Android Play Services Google Sign-In (optional fallback when SHA-1 is registered).
 * 3. Manual Bearer Token (for quick testing).
 */
class GoogleAuthHelper(
    private val context: Context,
    private val settingsStore: SettingsStore,
) {

    private val refreshMutex = Mutex()

    fun importCredentialsJson(rawJson: String): Result<OAuthClientCredentials> {
        return OAuthLoopbackFlow.parseCredentialsJson(rawJson).onSuccess { creds ->
            settingsStore.update {
                it.copy(
                    oauthClientId = creds.clientId,
                    oauthClientSecret = creds.clientSecret,
                )
            }
        }
    }

    fun saveManualOAuthClient(clientId: String, clientSecret: String) {
        settingsStore.update {
            it.copy(
                oauthClientId = clientId.trim(),
                oauthClientSecret = clientSecret.trim(),
            )
        }
    }

    /**
     * Starts an IPv4 `127.0.0.1` loopback OAuth2 PKCE session using the imported
     * `credentials.json` so the caller can open [PendingOAuthSession.authUrl] in Chrome Custom Tabs.
     */
    fun createBrowserSession(): Result<PendingOAuthSession> = runCatching {
        val current = settingsStore.current()
        require(current.oauthClientId.isNotBlank()) {
            "Import file credentials.json (sama seperti di Windows) atau isi Client ID terlebih dahulu."
        }
        val creds = OAuthClientCredentials(
            clientId = current.oauthClientId,
            clientSecret = current.oauthClientSecret,
        )
        OAuthLoopbackFlow.startSession(client = creds)
    }

    /**
     * Waits for the IPv4 `127.0.0.1` callback on [session], exchanges the authorization code
     * for access + refresh tokens, persists them, and loads the Google account info.
     */
    suspend fun completeBrowserSessionFromLoopback(
        session: PendingOAuthSession,
        foregroundState: kotlinx.coroutines.flow.StateFlow<Boolean>? = null,
        onCodeReceived: () -> Unit = {},
    ): Result<DriveAccountInfo> = runCatching {
        val tokens = OAuthLoopbackFlow.awaitAndExchangeSession(
            session = session,
            foregroundState = foregroundState,
            onCodeReceived = onCodeReceived,
        )
        persistTokensAndLoadAccount(tokens)
    }

    /**
     * Failsafe completion path: parses the authorization code from a callback URL pasted by the
     * user (`http://127.0.0.1:.../callback?code=...`), closes the loopback socket, exchanges the
     * code with the active session's PKCE verifier + redirectUri, and saves the Google account.
     */
    suspend fun completeBrowserSessionFromManualUrl(
        session: PendingOAuthSession,
        rawInput: String,
    ): Result<DriveAccountInfo> = runCatching {
        val code = OAuthLoopbackFlow.extractCodeFromCallbackInput(
            rawInput = rawInput,
            expectedState = session.expectedState,
        ).getOrThrow()
        session.close()
        val tokens = OAuthLoopbackFlow.exchangeCodeForTokensWithRetry(
            client = session.client,
            code = code,
            redirectUri = session.redirectUri,
            codeVerifier = session.codeVerifier,
        )
        persistTokensAndLoadAccount(tokens)
    }

    private suspend fun persistTokensAndLoadAccount(tokens: OAuthTokenPair): DriveAccountInfo {
        settingsStore.update {
            it.copy(
                oauthAccessToken = tokens.accessToken,
                oauthRefreshToken = tokens.refreshToken.ifBlank { it.oauthRefreshToken },
                oauthExpiresAtMs = tokens.expiresAtMs,
                manualAccessToken = "",
            )
        }

        // Fetch Google account email & display name from Drive API
        val client = DriveRestClient(accessTokenProvider = { tokens.accessToken })
        val acct = withContext(Dispatchers.IO) {
            runCatching { client.getAccountInfo() }.getOrDefault(DriveAccountInfo())
        }
        if (acct.email.isNotBlank()) {
            settingsStore.update {
                it.copy(
                    googleAccountEmail = acct.email,
                    googleAccountName = acct.displayName.ifBlank { acct.email },
                )
            }
        }
        return acct
    }

    @Suppress("DEPRECATION")
    fun buildSignInClient(): GoogleSignInClient {
        val gso = GoogleSignInOptions.Builder(GoogleSignInOptions.DEFAULT_SIGN_IN)
            .requestEmail()
            .requestScopes(Scope(DRIVE_SCOPE))
            .build()
        return GoogleSignIn.getClient(context, gso)
    }

    @Suppress("DEPRECATION")
    fun getLastSignedInAccount(): GoogleSignInAccount? {
        return GoogleSignIn.getLastSignedInAccount(context)
    }

    @Suppress("DEPRECATION")
    fun parseSignInResult(data: Intent?): Result<Pair<String, String>> {
        return runCatching {
            val task = GoogleSignIn.getSignedInAccountFromIntent(data)
            val account = task.getResult(ApiException::class.java)
            val email = account.email.orEmpty()
            val name = account.displayName.orEmpty().ifBlank { email }
            require(email.isNotBlank()) { "Akun Google tidak mengembalikan alamat email." }
            settingsStore.update {
                it.copy(
                    googleAccountEmail = email,
                    googleAccountName = name,
                )
            }
            email to name
        }
    }

    /**
     * Signs out the active Google account while preserving the imported `credentials.json`
     * client ID/secret so switching to another Google account takes only 1 tap.
     */
    fun signOut(clearOAuthClient: Boolean = false, onComplete: () -> Unit = {}) {
        settingsStore.update {
            it.copy(
                googleAccountEmail = "",
                googleAccountName = "",
                driveFolderId = "",
                driveFolderName = "",
                manualAccessToken = "",
                oauthAccessToken = "",
                oauthRefreshToken = "",
                oauthExpiresAtMs = 0L,
                oauthClientId = if (clearOAuthClient) "" else it.oauthClientId,
                oauthClientSecret = if (clearOAuthClient) "" else it.oauthClientSecret,
            )
        }
        runCatching {
            buildSignInClient().signOut().addOnCompleteListener { onComplete() }
        }.onFailure { onComplete() }
    }

    suspend fun fetchAccessToken(): TokenFetchResult = withContext(Dispatchers.IO) {
        val currentSettings = settingsStore.current()

        // 1. Manual access token override (if user entered one)
        if (currentSettings.manualAccessToken.isNotBlank()) {
            return@withContext TokenFetchResult.Success(currentSettings.manualAccessToken.trim())
        }

        // 2. Browser OAuth2 (PKCE) cached token or automatic silent refresh
        if (currentSettings.oauthAccessToken.isNotBlank() || currentSettings.oauthRefreshToken.isNotBlank()) {
            return@withContext refreshMutex.withLock {
                val latest = settingsStore.current()
                val now = System.currentTimeMillis()
                if (latest.oauthAccessToken.isNotBlank() && now < latest.oauthExpiresAtMs - 120_000L) {
                    return@withLock TokenFetchResult.Success(latest.oauthAccessToken)
                }
                if (latest.oauthRefreshToken.isNotBlank() && latest.oauthClientId.isNotBlank()) {
                    try {
                        val refreshed = OAuthLoopbackFlow.refreshAccessToken(
                            client = OAuthClientCredentials(
                                clientId = latest.oauthClientId,
                                clientSecret = latest.oauthClientSecret,
                            ),
                            refreshToken = latest.oauthRefreshToken,
                        )
                        settingsStore.update {
                            it.copy(
                                oauthAccessToken = refreshed.accessToken,
                                oauthRefreshToken = refreshed.refreshToken,
                                oauthExpiresAtMs = refreshed.expiresAtMs,
                            )
                        }
                        return@withLock TokenFetchResult.Success(refreshed.accessToken)
                    } catch (exc: Exception) {
                        return@withLock TokenFetchResult.Error(
                            exc.message ?: "Gagal memperbarui sesi Google Drive. Silakan login ulang."
                        )
                    }
                }
                if (latest.oauthAccessToken.isNotBlank()) {
                    return@withLock TokenFetchResult.Success(latest.oauthAccessToken)
                }
                TokenFetchResult.Error("Sesi Google Drive berakhir. Login ulang via Browser di Pengaturan.")
            }
        }

        // 3. Fallback: Play Services GoogleSignIn token
        val lastAcct = getLastSignedInAccount()
        val androidAccount: Account? = lastAcct?.account
            ?: currentSettings.googleAccountEmail
                .takeIf { it.isNotBlank() }
                ?.let { Account(it, "com.google") }

        if (androidAccount == null) {
            return@withContext TokenFetchResult.Error("Belum login akun Google Drive.")
        }

        try {
            val token = GoogleAuthUtil.getToken(context, androidAccount, "oauth2:$DRIVE_SCOPE")
            TokenFetchResult.Success(token)
        } catch (consent: UserRecoverableAuthException) {
            val intent = consent.intent
            if (intent != null) {
                TokenFetchResult.NeedsConsent(intent)
            } else {
                TokenFetchResult.Error("Izin Google Drive diperlukan.")
            }
        } catch (exc: Exception) {
            TokenFetchResult.Error(exc.message ?: "Gagal mengambil token Google Drive.")
        }
    }

    suspend fun requireBearerToken(): String {
        return when (val res = fetchAccessToken()) {
            is TokenFetchResult.Success -> res.token
            is TokenFetchResult.NeedsConsent -> throw DriveApiException(
                401,
                "Perlu izin akses Google Drive. Buka Pengaturan -> Login via Browser.",
            )
            is TokenFetchResult.Error -> throw DriveApiException(401, res.message)
        }
    }
}
