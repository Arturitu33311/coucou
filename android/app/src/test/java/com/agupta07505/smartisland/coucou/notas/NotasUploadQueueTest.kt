package com.agupta07505.smartisland.coucou.notas

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException

class NotasUploadQueueTest {
    @get:Rule val tmp = TemporaryFolder()

    private class Fake : NotasUploader {
        val log = mutableListOf<String>()
        var failChunks = 0          // how many chunk calls fail before the server answers
        var chunkCode = 200
        var down = false
        var crear: String? = "S1"
        var creadaVista = 0L
        var cidVisto = ""
        var codigoPorSesion = mapOf<String, Int>()
        var alSubir: (() -> Unit)? = null
        override fun crearSesion(materia: String, titulo: String, creada: Long, cid: String): String? {
            if (down) throw IOException("down")
            log += "crear"; creadaVista = creada; cidVisto = cid
            return crear
        }
        override fun subirChunk(sid: String, i: Int, pista: Int, file: File): Int {
            if (down) throw IOException("down")
            if (failChunks > 0) { failChunks--; throw IOException("flaky") }
            log += "chunk:$sid:$i:$pista"; alSubir?.also { alSubir = null }?.invoke(); return codigoPorSesion[sid] ?: chunkCode
        }
        override fun marcar(sid: String, t: Int): Int { if (down) throw IOException("down"); log += "marca:$sid:$t"; return 200 }
        override fun terminar(sid: String): Int { if (down) throw IOException("down"); log += "terminar:$sid"; return 200 }
        var fotoCode = 200
        override fun subirFoto(sid: String, id: String, t: Int, file: File): Int {
            if (down) throw IOException("down"); log += "foto:$sid:$id:$t"; return fotoCode
        }
    }

    private fun queue(f: Fake, sleeps: MutableList<Long> = mutableListOf()) =
        UploadQueue(tmp.newFolder("cola"), f, sleeper = { sleeps += it })

    private fun session(q: UploadQueue, sid: String = "S1", vararg names: String): File {
        val d = q.sessionDir(sid)
        names.forEach { File(d, it).writeText("x") }
        return d
    }

    @Test fun aSegmentClosedWhileUploadingIsSentBeforeTheSessionIsClosed() {
        val f = Fake(); val q = queue(f)
        val d = session(q, "S1", UploadQueue.chunkName(0, 1), UploadQueue.ACTIVA)
        // the recording stops while segment 0 is going up: last segment, then .terminar, then .activa goes
        f.alSubir = {
            File(d, UploadQueue.chunkName(1, 1)).writeText("x")
            File(d, UploadQueue.TERMINAR).writeText("1")
            File(d, UploadQueue.ACTIVA).delete()
        }
        assertFalse(q.drain())
        assertTrue(File(d, UploadQueue.chunkName(1, 1)).exists())
        assertEquals(listOf("chunk:S1:0:1"), f.log)
        assertTrue(q.drain())
        assertEquals(listOf("chunk:S1:0:1", "chunk:S1:1:1", "terminar:S1"), f.log)
        assertFalse(d.exists())
    }

    @Test fun uploadsInOrderAndDeletesOnlyOn200() {
        val f = Fake(); val q = queue(f)
        val d = session(q, "S1", UploadQueue.chunkName(1, 1), UploadQueue.chunkName(0, 1), UploadQueue.chunkName(0, 2))
        File(d, "000001.mark").writeText("42")
        File(d, UploadQueue.TERMINAR).writeText("1")
        assertEquals(5, q.pendingCount())
        assertTrue(q.drain())
        assertEquals(listOf("chunk:S1:0:1", "chunk:S1:0:2", "chunk:S1:1:1", "marca:S1:42", "terminar:S1"), f.log)
        assertEquals(0, q.pendingCount())
        assertFalse(d.exists())
    }

    @Test fun retriesWithExponentialBackoffThenSucceeds() {
        val f = Fake().apply { failChunks = 3 }; val sleeps = mutableListOf<Long>()
        val q = queue(f, sleeps)
        session(q, "S1", UploadQueue.chunkName(0, 1))
        assertTrue(q.drain())
        assertEquals(listOf(1000L, 2000L, 4000L), sleeps)
        assertEquals(0, q.pendingCount())
    }

    @Test fun sixAttemptsThenKeepsTheFileOnDisk() {
        val f = Fake().apply { down = true }; val sleeps = mutableListOf<Long>()
        val q = queue(f, sleeps)
        val d = session(q, "S1", UploadQueue.chunkName(0, 1))
        assertFalse(q.drain())
        assertEquals(listOf(1000L, 2000L, 4000L, 8000L, 16000L), sleeps) // 6 attempts = 5 waits
        assertTrue(File(d, UploadQueue.chunkName(0, 1)).exists())
        assertEquals(1, q.pendingCount())
        // the network is back: the same queue finishes the job
        f.down = false
        assertTrue(q.drain())
        assertEquals(0, q.pendingCount())
    }

    @Test fun nonOkStatusIsNotDeleted() {
        val f = Fake().apply { chunkCode = 500 }; val q = queue(f)
        val d = session(q, "S1", UploadQueue.chunkName(0, 1))
        assertFalse(q.drain())
        assertTrue(File(d, UploadQueue.chunkName(0, 1)).exists())
    }

    @Test fun doesNotCloseASessionThatIsStillRecording() {
        val f = Fake(); val q = queue(f)
        val d = session(q, "S1", UploadQueue.chunkName(0, 1), UploadQueue.TERMINAR, UploadQueue.ACTIVA)
        assertTrue(q.drain())
        assertEquals(listOf("chunk:S1:0:1"), f.log) // no terminar yet
        File(d, UploadQueue.ACTIVA).delete()
        assertTrue(q.drain())
        assertEquals("terminar:S1", f.log.last())
    }

    @Test fun sessionCreatedLaterWhenRecordingStartedOffline() {
        val f = Fake().apply { down = true }; val q = queue(f)
        val d = q.newSessionDir()
        File(d, "meta.txt").writeText("Fisica\nClase\n")
        File(d, UploadQueue.chunkName(0, 1)).writeText("x")
        assertFalse(q.drain())
        assertTrue(q.pendingCount() > 0)
        f.down = false
        assertTrue(q.drain())
        assertEquals(listOf("crear", "chunk:S1:0:1"), f.log)
        assertEquals("S1", File(d, UploadQueue.SID).readText())
    }

    @Test fun parsesChunkNames() {
        assertEquals(12 to 2, UploadQueue.parseChunk(UploadQueue.chunkName(12, 2)))
        assertEquals(null, UploadQueue.parseChunk("000001-1.m4a.part"))
    }

    @Test fun aRejectedChunkIsSetAsideAndNeverBlocksTheQueue() {
        val f = Fake().apply { codigoPorSesion = mapOf("A" to 409) }; val q = queue(f)
        val a = session(q, "A", UploadQueue.chunkName(0, 1), UploadQueue.TERMINAR)
        session(q, "B", UploadQueue.chunkName(0, 1))
        assertTrue(q.drain())
        assertTrue("chunk:B:0:1" in f.log)
        assertTrue(File(a, UploadQueue.chunkName(0, 1) + UploadQueue.RECHAZADO).exists()) // the audio is kept
        assertEquals(0, q.pendingCount())
    }

    @Test fun aServerErrorInOneSessionStillUploadsTheOthers() {
        val f = Fake().apply { codigoPorSesion = mapOf("A" to 500) }; val q = queue(f)
        session(q, "A", UploadQueue.chunkName(0, 1)).setLastModified(1000)
        session(q, "B", UploadQueue.chunkName(0, 1))
        assertFalse(q.drain())
        assertTrue("chunk:B:0:1" in f.log)
        assertEquals(1, q.pendingCount())
    }

    @Test fun sendsWhenTheClassWasRecordedNotWhenItWasUploaded() {
        val f = Fake(); val q = queue(f)
        val d = q.newSessionDir()
        File(d, "meta.txt").writeText("Fisica\nClase\n")
        File(d, UploadQueue.chunkName(0, 1)).writeText("x")
        assertTrue(q.drain())
        assertEquals(d.name.removePrefix(UploadQueue.PEND).toLong() / 1000, f.creadaVista)
        assertEquals(d.name, f.cidVisto)
    }

    @Test fun photosGoUpAfterTheMarksAndBeforeTheSessionIsClosed() {
        val f = Fake(); val q = queue(f)
        val d = session(q, "S1", UploadQueue.chunkName(0, 1), "f11_754.foto")
        File(d, UploadQueue.TERMINAR).writeText("1")
        assertEquals(3, q.pendingCount())   // segment + photo + the pending /terminar
        assertTrue(q.drain())
        assertEquals(listOf("chunk:S1:0:1", "foto:S1:11:754", "terminar:S1"), f.log)
        assertFalse(d.exists())
    }

    @Test fun aRejectedPhotoIsDroppedAndDoesNotBlockTheClass() {
        val f = Fake().apply { fotoCode = 400 }; val q = queue(f)
        val d = session(q, "S1", "f11_754.foto")
        File(d, UploadQueue.TERMINAR).writeText("1")
        assertTrue(q.drain())
        assertFalse(d.exists())
    }

    @Test fun aPhotoThatCouldNotGoUpIsKeptAndSentLaterWithoutClosingTheClassTwice() {
        val f = Fake().apply { fotoCode = 503 }; val q = queue(f)
        val d = session(q, "S1", "f11_754.foto")
        File(d, UploadQueue.TERMINAR).writeText("1")
        assertFalse(q.drain())
        assertTrue(File(d, "f11_754.foto").exists())          // not lost
        assertEquals(1, f.log.count { it.startsWith("terminar") })
        f.fotoCode = 200; f.log.clear()
        assertTrue(q.drain())
        assertEquals(listOf("foto:S1:11:754"), f.log)
        assertFalse(d.exists())
    }
}
