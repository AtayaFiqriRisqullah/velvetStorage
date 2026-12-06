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
    fun awaitAuthorizationCode_ignoresFaviconAndExtractsCodeAndReturnsDeepLinkHtml() {
        val loopback = InetAddress.getByName("127.0.0.1")
        ServerSocket(0, 4, loopback).use { server ->
            server.soTimeout = 10_000
            val port = server.localPort
            val expectedState = "nonce-velvet-777"

            val exec = Executors.newSingleThreadExecutor()
            try {
                val future = exec.submit<String> {
                    OAuthLoopbackFlow.awaitAuthorizationCode(server, expectedState)
                }

                // 1. Simulate Chrome probing /favicon.ico first (must be skipped cleanly!)
                val favConn = (URL("http://127.0.0.1:$port/favicon.ico").openConnection() as HttpURLConnection)
                assertEquals(404, favConn.responseCode)
                favConn.disconnect()

                // 2. Simulate Google redirecting to /callback?code=...&state=...
                val cbConn = (URL("http://127.0.0.1:$port/callback?code=4%2F0AQ_test_code&state=$expectedState")
                    .openConnection() as HttpURLConnection)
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
}
