package com.velvetstorage.notes.data.model

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.FloatArraySerializer
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import java.util.UUID
import kotlin.math.roundToInt

@Serializable
enum class PageMode {
    @SerialName("paged")
    PAGED,

    @SerialName("infinite")
    INFINITE,

    @SerialName("pdf_annotation")
    PDF_ANNOTATION,
}

@Serializable
enum class PageSizePreset(
    val label: String,
    val widthPt: Float,
    val heightPt: Float,
) {
    @SerialName("a4_portrait")
    A4_PORTRAIT("A4 Portrait", 595f, 842f),

    @SerialName("a4_landscape")
    A4_LANDSCAPE("A4 Landscape", 842f, 595f),

    @SerialName("b5_portrait")
    B5_PORTRAIT("B5 Portrait", 499f, 709f),

    @SerialName("b5_landscape")
    B5_LANDSCAPE("B5 Landscape", 709f, 499f),

    @SerialName("infinite")
    INFINITE("Kanvas Bebas", 1600f, 2200f),
}

@Serializable
enum class InfiniteExportMode(val label: String) {
    @SerialName("single_page")
    SINGLE_PAGE("1 Halaman Penuh (Proporsional)"),

    @SerialName("tiled_a4")
    TILED_A4("Pecah per Halaman A4"),
}

@Serializable
enum class PenTool(val label: String) {
    @SerialName("ballpoint")
    BALLPOINT("Pulpen"),

    @SerialName("fountain")
    FOUNTAIN("Fountain"),

    @SerialName("pencil")
    PENCIL("Pensil"),

    @SerialName("highlighter")
    HIGHLIGHTER("Stabilo"),

    @SerialName("eraser_stroke")
    ERASER_STROKE("Hapus Coretan"),

    @SerialName("eraser_area")
    ERASER_AREA("Hapus Area"),
}

@Serializable
enum class PaperTemplate(val label: String) {
    @SerialName("blank")
    BLANK("Polos"),

    @SerialName("lined")
    LINED("Bergaris"),

    @SerialName("grid")
    GRID("Kotak / Grid"),

    @SerialName("dotted")
    DOTTED("Titik"),

    @SerialName("cornell")
    CORNELL("Cornell Notes"),
}

@Serializable
enum class PaperColor(
    val label: String,
    val bgArgb: Int,
    val lineArgb: Int,
    val marginArgb: Int,
    val defaultInkArgb: Int,
    val isDark: Boolean,
) {
    @SerialName("white")
    WHITE(
        label = "Putih Bersih",
        bgArgb = 0xFFFFFFFF.toInt(),
        lineArgb = 0xFFD9E2EC.toInt(),
        marginArgb = 0xFFF28B82.toInt(),
        defaultInkArgb = 0xFF102A43.toInt(),
        isDark = false,
    ),

    @SerialName("cream")
    CREAM(
        label = "Krem Eye-Care",
        bgArgb = 0xFFFAF5E8.toInt(),
        lineArgb = 0xFFE2D6BC.toInt(),
        marginArgb = 0xFFE07A5F.toInt(),
        defaultInkArgb = 0xFF231F20.toInt(),
        isDark = false,
    ),

    @SerialName("midnight")
    MIDNIGHT(
        label = "Gelap Midnight",
        bgArgb = 0xFF0B162C.toInt(),
        lineArgb = 0xFF1D355E.toInt(),
        marginArgb = 0xFF16CFFB.toInt(),
        defaultInkArgb = 0xFFF0FAFF.toInt(),
        isDark = true,
    ),
}

/**
 * Compact array serializer for [StrokePoint]: encodes as `[x, y, pressure, tilt, dtMs]`
 * with quantized decimals to keep `.vnote.json` lightweight for Google Drive sync.
 */
object CompactStrokePointSerializer : KSerializer<StrokePoint> {
    private val delegate = FloatArraySerializer()
    override val descriptor: SerialDescriptor = delegate.descriptor

    override fun serialize(encoder: Encoder, value: StrokePoint) {
        val arr = floatArrayOf(
            quantize1(value.x),
            quantize1(value.y),
            quantize3(value.pressure.coerceIn(0f, 2f)),
            quantize3(value.tilt.coerceIn(0f, 1.6f)),
            value.dtMs.coerceAtLeast(0).toFloat(),
        )
        delegate.serialize(encoder, arr)
    }

    override fun deserialize(decoder: Decoder): StrokePoint {
        val arr = delegate.deserialize(decoder)
        return StrokePoint(
            x = arr.getOrElse(0) { 0f },
            y = arr.getOrElse(1) { 0f },
            pressure = arr.getOrElse(2) { 0.5f },
            tilt = arr.getOrElse(3) { 0f },
            dtMs = arr.getOrElse(4) { 0f }.roundToInt().coerceAtLeast(0),
        )
    }

    private fun quantize1(v: Float): Float = (v * 10f).roundToInt() / 10f
    private fun quantize3(v: Float): Float = (v * 1000f).roundToInt() / 1000f
}

@Serializable(with = CompactStrokePointSerializer::class)
data class StrokePoint(
    val x: Float,
    val y: Float,
    val pressure: Float = 0.5f,
    val tilt: Float = 0f,
    val dtMs: Int = 0,
)

@Serializable
data class VectorStroke(
    val id: String = UUID.randomUUID().toString(),
    val tool: PenTool = PenTool.BALLPOINT,
    @SerialName("color")
    val colorArgb: Int = 0xFF102A43.toInt(),
    @SerialName("width")
    val baseWidth: Float = 2.8f,
    val opacity: Float = 1.0f,
    val points: List<StrokePoint> = emptyList(),
    @SerialName("auto_shape")
    val isAutoShape: Boolean = false,
)

@Serializable
data class CanvasImageItem(
    val id: String = UUID.randomUUID().toString(),
    @SerialName("asset_sha256")
    val assetSha256: String,
    @SerialName("local_rel_path")
    val localRelPath: String = "",
    val x: Float,
    val y: Float,
    val width: Float,
    val height: Float,
    @SerialName("rotation_deg")
    val rotationDeg: Float = 0f,
)

@Serializable
data class CanvasTextBox(
    val id: String = UUID.randomUUID().toString(),
    val text: String,
    val x: Float,
    val y: Float,
    val width: Float = 240f,
    @SerialName("font_size_sp")
    val fontSizeSp: Float = 16f,
    @SerialName("color")
    val colorArgb: Int = 0xFF102A43.toInt(),
    @SerialName("bold")
    val isBold: Boolean = false,
)

@Serializable
data class PageTemplateConfig(
    val style: PaperTemplate = PaperTemplate.LINED,
    @SerialName("paper_color")
    val paperColor: PaperColor = PaperColor.CREAM,
    @SerialName("spacing_mm")
    val spacingMm: Float = 7f,
)

@Serializable
data class NotePage(
    val index: Int = 0,
    @SerialName("width")
    val widthPt: Float = PageSizePreset.A4_PORTRAIT.widthPt,
    @SerialName("height")
    val heightPt: Float = PageSizePreset.A4_PORTRAIT.heightPt,
    @SerialName("pdf_page_index")
    val pdfPageIndex: Int? = null,
    val strokes: List<VectorStroke> = emptyList(),
    val images: List<CanvasImageItem> = emptyList(),
    @SerialName("text_boxes")
    val textBoxes: List<CanvasTextBox> = emptyList(),
)

@Serializable
data class NoteDocument(
    val version: Int = CURRENT_VNOTE_VERSION,
    @SerialName("note_id")
    val noteId: String = UUID.randomUUID().toString(),
    val title: String = "Catatan Baru",
    @SerialName("linked_pdf_rel_path")
    val linkedPdfRelPath: String = "",
    val mode: PageMode = PageMode.PAGED,
    @SerialName("page_size")
    val pageSizePreset: PageSizePreset = PageSizePreset.A4_PORTRAIT,
    @SerialName("pdf_original_sha256")
    val pdfOriginalSha256: String = "",
    val template: PageTemplateConfig = PageTemplateConfig(),
    @SerialName("export_midnight_as_light")
    val exportMidnightAsLight: Boolean = false,
    @SerialName("infinite_export_mode")
    val infiniteExportMode: InfiniteExportMode = InfiniteExportMode.SINGLE_PAGE,
    @SerialName("created_at_ms")
    val createdAtMs: Long = System.currentTimeMillis(),
    @SerialName("updated_at_ms")
    val updatedAtMs: Long = System.currentTimeMillis(),
    val pages: List<NotePage> = listOf(NotePage(index = 0)),
) {
    companion object {
        const val CURRENT_VNOTE_VERSION = 1

        fun createNew(
            title: String,
            folderRelPath: String,
            mode: PageMode,
            pageSizePreset: PageSizePreset,
            template: PageTemplateConfig,
            exportMidnightAsLight: Boolean = false,
        ): NoteDocument {
            val cleanTitle = title.trim().ifEmpty { "Catatan Baru" }
            val safeFile = AcademicFolderHelper.sanitizeFilename(cleanTitle) + ".pdf"
            val cleanFolder = folderRelPath.replace('\\', '/').trim('/')
            val linkedRel = if (cleanFolder.isEmpty()) safeFile else "$cleanFolder/$safeFile"
            val preset = if (mode == PageMode.INFINITE) PageSizePreset.INFINITE else pageSizePreset
            val now = System.currentTimeMillis()
            return NoteDocument(
                version = CURRENT_VNOTE_VERSION,
                noteId = UUID.randomUUID().toString(),
                title = cleanTitle,
                linkedPdfRelPath = linkedRel,
                mode = mode,
                pageSizePreset = preset,
                template = template,
                exportMidnightAsLight = exportMidnightAsLight,
                createdAtMs = now,
                updatedAtMs = now,
                pages = listOf(
                    NotePage(
                        index = 0,
                        widthPt = preset.widthPt,
                        heightPt = preset.heightPt,
                    )
                ),
            )
        }
    }
}

/**
 * Manifest stored at `.velvet/index.json` on Google Drive so Android devices can
 * track `note_id <-> linked_pdf_rel_path` even after Windows Auto-Sort moves PDFs.
 */
@Serializable
data class VelvetIndexEntry(
    @SerialName("note_id")
    val noteId: String,
    val title: String,
    @SerialName("linked_pdf_rel_path")
    val linkedPdfRelPath: String,
    val mode: PageMode = PageMode.PAGED,
    @SerialName("pdf_original_sha256")
    val pdfOriginalSha256: String = "",
    @SerialName("updated_at_ms")
    val updatedAtMs: Long = 0L,
    @SerialName("vnote_md5")
    val vnoteMd5: String = "",
    @SerialName("pdf_md5")
    val pdfMd5: String = "",
)

@Serializable
data class VelvetIndexManifest(
    val version: Int = 1,
    @SerialName("updated_at_ms")
    val updatedAtMs: Long = System.currentTimeMillis(),
    val notes: List<VelvetIndexEntry> = emptyList(),
)
