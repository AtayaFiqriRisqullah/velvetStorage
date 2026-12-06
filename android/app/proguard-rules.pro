# Keep kotlinx.serialization models for .vnote.json and Google Drive REST API
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.AnnotationsKt
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.velvetstorage.notes.data.**$$serializer { *; }
-keepclassmembers class com.velvetstorage.notes.data.** {
    *** Companion;
}
-keepclasseswithmembers class com.velvetstorage.notes.data.** {
    kotlinx.serialization.KSerializer serializer(...);
}
