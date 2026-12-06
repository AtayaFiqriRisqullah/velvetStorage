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
import kotlinx.coroutines.withContext

sealed class TokenFetchResult {
    data class Success(val token: String) : TokenFetchResult()
    data class NeedsConsent(val consentIntent: Intent) : TokenFetchResult()
    data class Error(val message: String) : TokenFetchResult()
}

/**
 * Handles Google Account sign-in, account switching, and OAuth2 Drive access token
 * acquisition via Android Play Services Auth (with optional manual token override in Settings).
 */
class GoogleAuthHelper(
    private val context: Context,
    private val settingsStore: SettingsStore,
) {

    fun buildSignInClient(): GoogleSignInClient {
        val gso = GoogleSignInOptions.Builder(GoogleSignInOptions.DEFAULT_SIGN_IN)
            .requestEmail()
            .requestScopes(Scope(DRIVE_SCOPE))
            .build()
        return GoogleSignIn.getClient(context, gso)
    }

    fun getLastSignedInAccount(): GoogleSignInAccount? {
        return GoogleSignIn.getLastSignedInAccount(context)
    }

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

    fun signOut(onComplete: () -> Unit = {}) {
        settingsStore.update {
            it.copy(
                googleAccountEmail = "",
                googleAccountName = "",
                driveFolderId = "",
                driveFolderName = "",
                manualAccessToken = "",
            )
        }
        runCatching {
            buildSignInClient().signOut().addOnCompleteListener { onComplete() }
        }.onFailure { onComplete() }
    }

    suspend fun fetchAccessToken(): TokenFetchResult = withContext(Dispatchers.IO) {
        val currentSettings = settingsStore.current()
        if (currentSettings.manualAccessToken.isNotBlank()) {
            return@withContext TokenFetchResult.Success(currentSettings.manualAccessToken.trim())
        }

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
                "Perlu izin akses Google Drive. Buka Pengaturan -> Login ulang akun Google.",
            )
            is TokenFetchResult.Error -> throw DriveApiException(401, res.message)
        }
    }
}
