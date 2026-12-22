package com.agupta07505.smartisland.coucou.notas

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class FotosPasadasTest {
    @get:Rule val tmp = TemporaryFolder()
    private val DIA = 86_400_000L
    private val AHORA = 1_700_000_000_000L

    private class Galeria(val fotos: List<FotoToma>) : LectorGaleria {
        override fun candidatas(desdeMs: Long, hastaMs: Long) = fotos
        override fun copiar(id: String, out: File): Boolean { out.writeText("jpg$id"); return true }
    }

    private class Subidas : NotasUploader {
        val log = mutableListOf<String>()
        override fun crearSesion(materia: String, titulo: String, creada: Long, cid: String): String? = "x"
        override fun subirChunk(sid: String, i: Int, pista: Int, file: File) = 200
        override fun marcar(sid: String, t: Int) = 200
        override fun terminar(sid: String) = 200
        override fun subirFoto(sid: String, id: String, t: Int, file: File): Int { log += "$sid:$id:$t"; return 200 }
    }

    private fun clase(id: String, ini: Long, durMin: Int, ya: Set<String> = emptySet(), estado: String = "lista") =
        SesionInfo(id, "FISICA I", "c", estado, null, inicioMs = ini, finMs = ini + durMin * 60_000L, fotos = ya)

    private fun cola(u: NotasUploader = Subidas()) = UploadQueue(tmp.newFolder("cola"), u, sleeper = {})

    @Test fun photosOfAPastClassGoToTheQueueUnderThatClassAndUploadThere() {
        val u = Subidas(); val q = cola(u)
        val ini = AHORA - 2 * DIA
        val g = Galeria(listOf(FotoToma("11", ini + 754_000, 0)))
        assertEquals(1, FotosPasadas.buscar(listOf(clase("S1", ini, 50)), g, q, AHORA))
        assertEquals(1, q.pendingCount())
        assertTrue(q.drain())
        assertEquals(listOf("S1:11:754"), u.log)
        assertEquals(0, q.pendingCount())
        assertFalse(File(q.root, "S1").exists())     // nothing is left behind once they are up
    }

    @Test fun photosTheServerAlreadyHasAreNotSentAgain() {
        val q = cola()
        val ini = AHORA - DIA
        val g = Galeria(listOf(FotoToma("11", ini + 1000, 0), FotoToma("12", ini + 2000, 0)))
        assertEquals(1, FotosPasadas.buscar(listOf(clase("S1", ini, 50, ya = setOf("11"))), g, q, AHORA))
        assertTrue(File(q.root, "S1/f12_2.foto").exists())
        assertFalse(File(q.root, "S1/f11_1.foto").exists())
    }

    @Test fun classesTooOldOrWithoutAKnownEndOrStillRecordingAreSkipped() {
        val q = cola()
        val viejo = AHORA - 30 * DIA
        val g = Galeria(listOf(FotoToma("1", viejo + 1000, 0), FotoToma("2", AHORA - DIA + 1000, 0)))
        val sinFin = SesionInfo("S3", "X", "c", "lista", null, inicioMs = AHORA - DIA, finMs = null)
        val grabando = clase("S4", AHORA - DIA, 50, estado = "grabando")
        assertEquals(0, FotosPasadas.buscar(listOf(clase("S2", viejo, 50), sinFin, grabando), g, q, AHORA))
        assertEquals(0, q.root.listFiles()!!.size)    // no empty folders either
    }

    @Test fun runningItTwiceDoesNotDuplicateWhatIsAlreadyWaiting() {
        val q = cola()
        val ini = AHORA - DIA
        val g = Galeria(listOf(FotoToma("11", ini + 1000, 0)))
        val c = listOf(clase("S1", ini, 50))
        FotosPasadas.buscar(c, g, q, AHORA); FotosPasadas.buscar(c, g, q, AHORA)
        assertEquals(1, q.pendingCount())
    }
}
