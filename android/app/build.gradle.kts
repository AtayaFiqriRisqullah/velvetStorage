import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
    id("com.google.devtools.ksp")
}

val localKeystoreProps = Properties().apply {
    val propFile = rootProject.file("keystore.properties")
    if (propFile.isFile) {
        propFile.inputStream().use { load(it) }
    }
}

fun signingProp(envKey: String, propKey: String): String {
    return System.getenv(envKey)?.takeIf { it.isNotBlank() }
        ?: localKeystoreProps.getProperty(propKey)?.takeIf { it.isNotBlank() }
        ?: ""
}

val releaseStorePath = signingProp("VELVET_KEYSTORE_PATH", "storeFile")
val releaseStoreFile = releaseStorePath.takeIf { it.isNotBlank() }?.let { rootProject.file(it) }
val hasPersistentReleaseKeystore = releaseStoreFile != null &&
    releaseStoreFile.isFile &&
    signingProp("VELVET_KEYSTORE_PASSWORD", "storePassword").isNotBlank() &&
    signingProp("VELVET_KEY_ALIAS", "keyAlias").isNotBlank() &&
    signingProp("VELVET_KEY_PASSWORD", "keyPassword").isNotBlank()

android {
    namespace = "com.velvetstorage.notes"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.velvetstorage.notes"
        minSdk = 26
        targetSdk = 35
        versionCode = (System.getenv("VELVET_VERSION_CODE")?.toIntOrNull() ?: 7)
        versionName = (System.getenv("VELVET_VERSION_NAME")?.takeIf { it.isNotBlank() } ?: "1.3.0")

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        vectorDrawables {
            useSupportLibrary = true
        }
    }

    signingConfigs {
        if (hasPersistentReleaseKeystore) {
            create("release") {
                storeFile = releaseStoreFile
                storePassword = signingProp("VELVET_KEYSTORE_PASSWORD", "storePassword")
                keyAlias = signingProp("VELVET_KEY_ALIAS", "keyAlias")
                keyPassword = signingProp("VELVET_KEY_PASSWORD", "keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = if (hasPersistentReleaseKeystore) {
                signingConfigs.getByName("release")
            } else {
                signingConfigs.getByName("debug")
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    androidTestImplementation(composeBom)

    // Core & Lifecycle
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.activity:activity-compose:1.9.3")

    // Jetpack Compose Material3 + Icons
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    debugImplementation("androidx.compose.ui:ui-tooling")

    // Room Database (Offline-First)
    val roomVersion = "2.6.1"
    implementation("androidx.room:room-runtime:$roomVersion")
    implementation("androidx.room:room-ktx:$roomVersion")
    ksp("androidx.room:room-compiler:$roomVersion")

    // WorkManager (Background Auto-Sync)
    implementation("androidx.work:work-runtime-ktx:2.10.0")

    // Networking & Serialization (Google Drive v3 REST + .vnote.json)
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    // Google Sign-In & Chrome Custom Tabs (OAuth2 Browser PKCE)
    implementation("com.google.android.gms:play-services-auth:21.2.0")
    implementation("androidx.browser:browser:1.8.0")

    // Unit Tests (JVM)
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}
