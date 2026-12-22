package com.agupta07505.smartisland.coucou.notas

import java.io.File
import java.io.IOException

/** What the queue needs from the notes server. Calls return the HTTP status; a network failure throws IOException. */
interface NotasUploader {
    /**
     * POST /api/sesiones. `creada` is when the class was recorded (epoch seconds) and `cid` identifies this recording, so a
     * lost answer does not open a second session. Returns the new session id, or null if the server did not accept it.
     */
    fun crearSesion(materia: String, titulo: String, creada: Long, cid: String): String?
    fun subirChunk(sid: String, i: Int, pista: Int, file: File): Int
    fun marcar(sid: String, t: Int): Int
    fun terminar(sid: String): Int

    /** POST a reduced JPEG of a photo taken [t] seconds into the class; [id] makes a resend harmless. */
    fun subirFoto(sid: String, id: String, t: Int, file: File): Int
}

/**
 * Disk queue under `cola/`. One folder per session; inside it:
 *  - `NNNNNN-P.m4a`   a finished 10 s segment (index N, track P). `.part` files are still being recorded and are never touched.
 *  - `NNNNNN.mark`    a bookmark; the file holds the second.
 *  - `.terminar`      the recording ended: call /terminar once everything else is up.
 *  - `.activa`        the recorder is still writing here.
 *  - `meta.txt`/`sid.txt` (folders named `pend-*`) materia + titulo to create the session, then the id it got.
 * A file is deleted only after the server answered 200, so nothing is lost if the phone is offline or the process dies.
 */
class UploadQueue(
    val root: File,
    private val uploader: NotasUploader,
    private val maxAttempts: Int = 6,
    private val baseDelayMs: Long = 1000,
    private val sleeper: (Long) -> Unit = { Thread.sleep(it) },
) {
    private val lock = Any()

    /** Everything still to send: segments, bookmarks, pending /terminar calls and sessions not created yet. */
    fun pendingCount(): Int = sessionDirs().sumOf { d ->
        val n = d.listFiles().orEmpty().count { it.name.endsWith(".m4a") || it.name.endsWith(".mark") || it.name.endsWith(".foto") || it.name == TERMINAR }
        if (n == 0 && sidOf(d) == null) 1 else n
    }

    /** The folder of a session that already has its server id. */
    fun sessionDir(sid: String): File = File(root, sid).also { it.mkdirs() }

    fun newSessionDir(): File = File(root, PEND + System.currentTimeMillis()).also { it.mkdirs() }

    /** After a crash nobody is recording any more: close the sessions that were left "active" so they get sent. */
    fun clearStale() {
        for (d in sessionDirs()) {
            val a = File(d, ACTIVA)
            if (a.exists()) { a.delete(); File(d, TERMINAR).writeText("1") }
            d.listFiles().orEmpty().filter { it.name.endsWith(".part") }.forEach { it.delete() }
        }
    }

    private class SinRed : IOException()

    /**
     * True when nothing is left to retry. One broken session never holds back the others; only a dead network stops the
     * drain. Each request is tried up to maxAttempts times with exponential backoff.
     */
    fun drain(onProgress: () -> Unit = {}): Boolean = synchronized(lock) {
        var todo = true
        for (dir in sessionDirs()) {
            try {
                val sid = sidOf(dir) ?: createRemote(dir)
                if (sid == null || !drainSession(dir, sid, onProgress)) todo = false
            } catch (_: SinRed) {
                return false
            }
        }
        todo
    }

    /** The server id of a session: the folder name, or `sid.txt` inside a `pend-*` folder once it was created. */
    private fun sidOf(dir: File): String? =
        if (!dir.name.startsWith(PEND)) dir.name else File(dir, SID).takeIf { it.exists() }?.readText()?.trim()?.ifBlank { null }

    // The folder keeps its name (the recorder is writing inside it); only sid.txt records the id.
    private fun createRemote(dir: File): String? {
        val meta = File(dir, "meta.txt").takeIf { it.exists() }?.readLines().orEmpty()
        val creada = dir.name.removePrefix(PEND).toLongOrNull()?.div(1000) ?: (dir.lastModified() / 1000)
        val sid = withRetry { uploader.crearSesion(meta.getOrElse(0) { "" }, meta.getOrElse(1) { "" }, creada, dir.name) }
        if (sid.isNullOrBlank()) return null
        File(dir, SID).writeText(sid)
        return sid
    }

    /** A 4xx will answer the same forever (except a timeout or a rate limit): do not retry it, do not block on it. */
    private fun rechazo(code: Int?) = code != null && code in 400..499 && code != 408 && code != 429

    private fun drainSession(dir: File, sid: String, onProgress: () -> Unit): Boolean {
        var todo = true
        // Looked at before listing: only a session already closed here is known to have all its segments in [files].
        // One that closes during the uploads waits for the next round, or its last segment would be deleted unsent.
        val estabaCerrada = cerrada(dir)
        val files = dir.listFiles().orEmpty()
        for (f in files.filter { it.name.endsWith(".m4a") }.sortedBy { it.name }) {
            val parsed = parseChunk(f.name)
            if (parsed == null) { f.delete(); continue }
            val code = withRetry { uploader.subirChunk(sid, parsed.first, parsed.second, f) }
            when {
                code == 200 -> f.delete()
                rechazo(code) -> f.renameTo(File(dir, f.name + RECHAZADO)) // the audio stays on the phone
                else -> return false
            }
            onProgress()
        }
        for (m in files.filter { it.name.endsWith(".mark") }.sortedBy { it.name }) {
            val t = m.readText().trim().toIntOrNull()
            if (t == null) { m.delete(); continue }
            val code = withRetry { uploader.marcar(sid, t) }
            // a bookmark is never worth holding the class back
            if (code == 200 || rechazo(code)) { m.delete(); onProgress() } else todo = false
        }
        // Photos are worth keeping but not worth holding the class back: the server accepts them after it was closed.
        for (p in files.filter { it.name.endsWith(".foto") }.sortedBy { it.name }) {
            val parsed = FotosSesion.parse(p.name)
            if (parsed == null) { p.delete(); continue }
            val code = withRetry { uploader.subirFoto(sid, parsed.first, parsed.second, p) }
            if (code == 200 || rechazo(code)) { p.delete(); onProgress() } else todo = false
        }
        // .activa: the recorder is still writing here, do not close the session under it
        if (!estabaCerrada) {
            if (cerrada(dir)) todo = false
        } else {
            val code = withRetry { uploader.terminar(sid) }
            if (code != 200 && !rechazo(code)) return false
            val sinEnviar = dir.listFiles().orEmpty()
            when {
                sinEnviar.any { it.name.endsWith(RECHAZADO) } -> File(dir, TERMINAR).delete()
                // closed on the server, but a photo is still waiting for the network: keep the folder, do not close twice
                sinEnviar.any { it.name.endsWith(".foto") } -> { File(dir, TERMINADO).writeText("1"); File(dir, TERMINAR).delete() }
                else -> dir.deleteRecursively()
            }
            onProgress()
        }
        // a class already closed whose last photos just went up has nothing left to wait for
        if (todo && dir.exists() && File(dir, TERMINADO).exists() &&
            dir.listFiles().orEmpty().none { it.name.endsWith(".foto") || it.name.endsWith(RECHAZADO) }
        ) dir.deleteRecursively()
        return todo
    }

    private fun cerrada(dir: File) = File(dir, TERMINAR).exists() && !File(dir, ACTIVA).exists()

    /** First success (HTTP 200 or a session id), else the last answer. Throws SinRed if the server never answered. */
    private fun <T> withRetry(call: () -> T?): T? {
        var last: T? = null
        var hubo = false
        for (attempt in 0 until maxAttempts) {
            if (attempt > 0) sleeper(baseDelayMs shl (attempt - 1))
            try {
                last = call()
                hubo = true
            } catch (_: IOException) {
                continue
            }
            if (last == 200 || last is String || (last is Int && rechazo(last as Int))) return last
        }
        if (!hubo) throw SinRed()
        return last
    }

    private fun sessionDirs(): List<File> =
        root.listFiles { f -> f.isDirectory }.orEmpty().sortedWith(compareBy({ it.lastModified() }, { it.name }))

    companion object {
        const val TERMINAR = ".terminar"
        const val PEND = "pend-"
        const val ACTIVA = ".activa"
        const val TERMINADO = ".terminado"
        const val SID = "sid.txt"
        const val RECHAZADO = ".rechazado"
        fun chunkName(i: Int, pista: Int) = "%06d-%d.m4a".format(i, pista)
        fun parseChunk(name: String): Pair<Int, Int>? {
            val m = Regex("""(\d+)-(\d)\.m4a""").matchEntire(name) ?: return null
            return m.groupValues[1].toInt() to m.groupValues[2].toInt()
        }
    }
}
