package com.agupta07505.smartisland.coucou.notas

import java.io.File

/** What [FotosSesion] needs from the phone's gallery. The real one is [FotosGaleria]; tests use a fake. */
interface LectorGaleria {
    /** Camera photos that could belong to the window (a superset: [FotosClase.ubicar] does the exact cut). */
    fun candidatas(desdeMs: Long, hastaMs: Long): List<FotoToma>

    /** Writes a reduced JPEG of photo [id] to [out]. False when it could not be read. */
    fun copiar(id: String, out: File): Boolean
}

/**
 * Turns the photos taken during a class into files of the session folder, ready for [UploadQueue]:
 * `f<id>_<second>.foto`, where the second is when in the recording the photo was taken.
 */
object FotosSesion {
    /** A board or a slide a minute for half an hour is already a lot; more is a phone full of something else. */
    const val MAX = 24
    private const val EXT = ".foto"
    private val NOMBRE = Regex("""f(\d+)_(\d+)\.foto""")

    fun nombre(id: String, offsetS: Int) = "f${id}_$offsetS$EXT"

    fun parse(name: String): Pair<String, Int>? {
        val m = NOMBRE.matchEntire(name) ?: return null
        return m.groupValues[1] to (m.groupValues[2].toIntOrNull() ?: return null)
    }

    /** How many photos were prepared. */
    fun preparar(
        dir: File, inicioMs: Long, finMs: Long, galeria: LectorGaleria, max: Int = MAX, omitir: Set<String> = emptySet(),
    ): Int {
        val holguraMs = FotosClase.MARGEN_S * 1000L
        val candidatas = galeria.candidatas(inicioMs - holguraMs - HOLGURA_INDEXADO_MS, finMs + holguraMs + HOLGURA_INDEXADO_MS)
            .filter { it.id !in omitir }
        var n = 0
        for (f in FotosClase.ubicar(inicioMs, finMs, candidatas)) {
            if (n >= max) break
            val out = File(dir, nombre(f.id, f.offsetS))
            if (out.exists()) { n++; continue }
            val tmp = File(dir, out.name + ".part")
            if (galeria.copiar(f.id, tmp) && tmp.length() > 0 && tmp.renameTo(out)) n++ else tmp.delete()
        }
        return n
    }

    /** The gallery may index a photo a little after it was taken. */
    private const val HOLGURA_INDEXADO_MS = 10 * 60_000L
}
