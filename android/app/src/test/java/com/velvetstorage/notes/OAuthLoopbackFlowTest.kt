package com.velvetstorage.notes

import com.velvetstorage.notes.data.drive.OAuthClientCredentials
import com.velvetstorage.notes.data.drive.OAuthLoopbackFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.ServerSocket
import java.net.URL
import java.util.concurrent.Executors

class OAuthLoopbackFlowTest {

    @Test
    fun parseCredentialsJson_supportsWindowsDesktopAndWebFormats() {
        val desktopJson = """
            {
              "installed": {
                "client_id": "123456-abc.apps.googleusercontent.com",
                "client_secret": "GOCSPX-secret-value",
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token"
              }
            }
        """.trimIndent()

        val parsed = OAuthLoopbackFlow.parseCredentialsJson(desktopJson).getOrThrow()
        assertEquals("123456-abc.apps.googleusercontent.com", parsed.clientId)
        assertEquals("GOCSPX-secret-value", parsed.clientSecret)
        assertEquals("installed", parsed.clientType)

        val bad = OAuthLoopbackFlow.parseCredentialsJson("""{"foo": "bar"}""")
        assertTrue(bad.isFailure)
    }

    @Test
    fun pkceAndAuthorizationUrl_generateValidS256AndQueryParams() {
        val verifier = OAuthLoopbackFlow.generateCodeVerifier()
        assertTrue(verifier.length >= 43)
        val challenge = OAuthLoopbackFlow.computeS256Challenge(verifier)
        assertTrue(challenge.length >= 43)
        assertTrue(!challenge.contains('=') && !challenge.contains('+') && !challenge.contains('/'))

        val creds = OAuthClientCredentials(
            clientId = "123.apps.googleusercontent.com",
            clientSecret = "sec",
        )
        val url = OAuthLoopbackFlow.buildAuthorizationUrl(
            client = creds,
            redirectUri = "http://127.0.0.1:45678/callback",
            codeChallenge = challenge,
            state = "state-xyz",
        )
        assertTrue(url.contains("client_id=123.apps.googleusercontent.com"))
        assertTrue(url.contains("code_challenge_method=S256"))
        assertTrue(url.contains("access_type=offline"))
        assertTrue(url.contains("prompt=select_account+consent"))
        assertTrue(url.contains("state=state-xyz"))
    }

    @Test
    fun startSession_bindsExplicitIpv4LoopbackAndAcceptsCallback() {
        val creds = OAuthClientCredentials(
            clientId = "123.apps.googleusercontent.com",
            clientSecret = "sec",
        )
        OAuthLoopbackFlow.startSession(client = creds, timeoutMs = 10_000).use { session ->
            assertEquals("127.0.0.1", session.serverSocket.inetAddress.hostAddress)
            assertTrue(session.redirectUri.startsWith("http://127.0.0.1:"))
            assertTrue(session.redirectUri.endsWith("/callback"))
            assertTrue(session.authUrl.contains("127.0.0.1"))

            val exec = Executors.newSingleThreadExecutor()
            try {
                val future = exec.submit<String> {
                    OAuthLoopbackFlow.awaitAuthorizationCode(session.serverSocket, session.expectedState)
                }

                // 1. Simulate Chrome probing /favicon.ico first (must be skipped cleanly!)
                val favConn = (URL("http://127.0.0.1:${session.serverSocket.localPort}/favicon.ico")
                    .openConnection() as HttpURLConnection)
                assertEquals(404, favConn.responseCode)
                favConn.disconnect()

                // 2. Simulate Google redirecting to /callback?code=...&state=...
                val cbConn = (URL(
                    "${session.redirectUri}?code=4%2F0AQ_test_code&state=${session.expectedState}"
                ).openConnection() as HttpURLConnection)
                assertEquals(200, cbConn.responseCode)
                val html = cbConn.inputStream.bufferedReader().readText()
                assertTrue(html.contains("velvetnotes://oauth-done"))
                cbConn.disconnect()

                assertEquals("4/0AQ_test_code", future.get())
            } finally {
                exec.shutdownNow()
            }
        }
    }

    @Test
    fun extractCodeFromCallbackInput_handlesFullUrlQueryBareCodeAndErrors() {
        val fullUrl = "http://127.0.0.1:45123/callback?state=st-99&code=4%2F0AQ_manual_code&scope=drive"
        assertEquals(
            "4/0AQ_manual_code",
            OAuthLoopbackFlow.extractCodeFromCallbackInput(fullUrl, expectedState = "st-99").getOrThrow(),
        )

        val queryOnly = "code=4%2F0AQ_query_code&state=st-99"
        assertEquals(
            "4/0AQ_query_code",
            OAuthLoopbackFlow.extractCodeFromCallbackInput(queryOnly, expectedState = "st-99").getOrThrow(),
        )

        val bareCode = "4/0AQ_bare_authorization_code_12345"
        assertEquals(
            bareCode,
            OAuthLoopbackFlow.extractCodeFromCallbackInput(bareCode, expectedState = "st-99").getOrThrow(),
        )

        val wrongState = OAuthLoopbackFlow.extractCodeFromCallbackInput(fullUrl, expectedState = "other-state")
        assertTrue(wrongState.isFailure)

        val denied = OAuthLoopbackFlow.extractCodeFromCallbackInput(
            "http://127.0.0.1:45123/callback?error=access_denied&state=st-99",
            expectedState = "st-99",
        )
        assertTrue(denied.isFailure)
    }
}
