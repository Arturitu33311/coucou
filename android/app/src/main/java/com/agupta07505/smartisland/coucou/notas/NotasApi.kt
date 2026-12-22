package com.agupta07505.smartisland.coucou.notas

import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class ClaseAhora(val materia: String, val fin: String?, val salon: String?)

data class SesionInfo(
    val id: String, val materia: String, val creada: String, val estado: String, val error: String?,
    /** When the class began and ended (epoch ms) and the photos the server already has; null/empty if it does not know. */
    val inicioMs: Long? = null, val finMs: Long? = null, val fotos: Set<String> = emptySet(),
)

/** HTTP client of the notes server (Tailscale). Blocking: call it from a background thread. */
class NotasApi(private val base: String = BASE, private val esperaMs: Int = 8000) : NotasUploader {

    fun materias(): List<String> {
        val arr = JSONObject(getText("$base/api/config")).optJSONArray("materias") ?: return emptyList()
        return (0 until arr.length()).mapNotNull { i ->
            // the list may hold plain names or objects carrying a name
            when (val v = arr.get(i)) {
                is String -> v
                is JSONObject -> texto(v, "nombre") ?: texto(v, "materia")
                else -> null
            }
        }
    }

    fun claseAhora(): ClaseAhora? {
        val o = JSONObject(getText("$base/api/clase-ahora"))
        val m = texto(o, "materia") ?: return null
        return ClaseAhora(m, texto(o, "fin"), texto(o, "salon"))
    }

    /** The latest recordings and how the server did with each. */
    fun sesiones(): List<SesionInfo> = leerSesiones(getText("$base/api/sesiones"))

    fun urlPdf(sid: String): String = "$base/api/sesiones/$sid/pdf"

    override fun crearSesion(materia: String, titulo: String, creada: Long, cid: String): String? {
        val body = JSONObject().put("materia", materia).put("titulo", titulo).put("creada", creada).put("cid", cid)
            .toString().toByteArray()
        val (code, text) = post("$base/api/sesiones", body, "application/json")
        return if (code == 200 || code == 201) JSONObject(text).optString("id").ifBlank { null } else null
    }

    override fun subirChunk(sid: String, i: Int, pista: Int, file: File): Int =
        post("$base/api/sesiones/$sid/chunk?i=$i&pista=$pista", file.readBytes(), "application/octet-stream").first

    override fun marcar(sid: String, t: Int): Int =
        post("$base/api/sesiones/$sid/marcar", JSONObject().put("t", t).toString().toByteArray(), "application/json").first

    override fun terminar(sid: String): Int =
        post("$base/api/sesiones/$sid/terminar", ByteArray(0), "application/json").first

    override fun subirFoto(sid: String, id: String, t: Int, file: File): Int =
        post("$base/api/sesiones/$sid/foto?id=$id&t=$t", file.readBytes(), "image/jpeg").first

    private fun getText(url: String): String {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = esperaMs
            c.readTimeout = esperaMs
            if (c.responseCode != 200) throw IOException("HTTP " + c.responseCode)
            return c.inputStream.bufferedReader().use { it.readText() }
        } finally {
            c.disconnect()
        }
    }

    private fun post(url: String, body: ByteArray, type: String): Pair<Int, String> {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.requestMethod = "POST"
            c.connectTimeout = 10000
            c.readTimeout = 30000
            c.doOutput = true
            c.setRequestProperty("Content-Type", type)
            c.setFixedLengthStreamingMode(body.size)
            c.outputStream.use { it.write(body) }
            val code = c.responseCode
            val stream = if (code in 200..299) c.inputStream else c.errorStream
            return code to (stream?.bufferedReader()?.use { it.readText() } ?: "")
        } finally {
            c.disconnect()
        }
    }

    companion object {
        /** A field's text, or null when it is missing, blank or JSON null (Android's optString gives "null" for that). */
        fun texto(o: JSONObject, clave: String): String? =
            if (o.isNull(clave)) null else o.optString(clave).ifBlank { null }

        fun leerSesiones(json: String): List<SesionInfo> {
            val arr = org.json.JSONArray(json)
            return (0 until arr.length()).map { i ->
                val o = arr.getJSONObject(i)
                SesionInfo(
                    o.optString("id"), o.optString("materia"), o.optString("creada"), o.optString("estado"),
                    if (o.isNull("error")) null else o.optString("error").ifBlank { null },
                    inicioMs = o.optLong("inicio_ms", 0).takeIf { it > 0 },
                    finMs = o.optLong("fin_ms", 0).takeIf { it > 0 },
                    fotos = o.optJSONArray("fotos")?.let { a -> (0 until a.length()).map { a.optString(it) }.toSet() }.orEmpty(),
                )
            }
        }

        const val BASE = "https://server.tail3dac6b.ts.net:5281"
    }
}
