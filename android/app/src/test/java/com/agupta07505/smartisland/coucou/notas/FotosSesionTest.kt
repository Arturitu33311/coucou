package com.agupta07505.smartisland.coucou.notas

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class FotosSesionTest {
    @get:Rule val tmp = TemporaryFolder()
    private val INI = 1_700_000_000_000L
    private val FIN = INI + 50 * 60_000L

    private class Galeria(val fotos: List<FotoToma>, val rotas: Set<String> = emptySet()) : LectorGaleria {
        var pedido: Pair<Long, Long>? = null
        override fun candidatas(desdeMs: Long, hastaMs: Long): List<FotoToma> { pedido = desdeMs to hastaMs; return fotos }
        override fun copiar(id: String, out: File): Boolean {
            if (id in rotas) return false
            out.writeText("jpg$id"); return true
        }
    }

    private fun fotosDe(d: File) = d.list()!!.filter { it.endsWith(".foto") }.sorted()

    @Test fun eachPhotoOfTheClassBecomesAFileNamedWithItsIdAndSecond() {
        val g = Galeria(listOf(FotoToma("11", INI + 754_000, 0), FotoToma("12", INI + 60_000, 0)))
        val d = tmp.newFolder("s")
        assertEquals(2, FotosSesion.preparar(d, INI, FIN, g))
        assertEquals(listOf("f11_754.foto", "f12_60.foto"), fotosDe(d))
    }

    @Test fun photosOutsideTheClassWindowAreLeftAlone() {
        val g = Galeria(listOf(FotoToma("1", INI - 3_600_000, 0), FotoToma("2", FIN + 3_600_000, 0)))
        val d = tmp.newFolder("s")
        assertEquals(0, FotosSesion.preparar(d, INI, FIN, g))
        assertTrue(fotosDe(d).isEmpty())
    }

    @Test fun aPhotoThatCannotBeCopiedIsSkippedWithoutLeavingAFile() {
        val g = Galeria(listOf(FotoToma("1", INI + 1000, 0), FotoToma("2", INI + 2000, 0)), rotas = setOf("1"))
        val d = tmp.newFolder("s")
        assertEquals(1, FotosSesion.preparar(d, INI, FIN, g))
        assertEquals(listOf("f2_2.foto"), d.list()!!.toList())
    }

    @Test fun neverMoreThanTheCapEvenIfTheGalleryHasMore() {
        val g = Galeria((1..40).map { FotoToma("$it", INI + it * 1000L, 0) })
        val d = tmp.newFolder("s")
        assertEquals(FotosSesion.MAX, FotosSesion.preparar(d, INI, FIN, g))
    }

    @Test fun theGalleryIsAskedForTheWindowWithSlackForSlowIndexing() {
        val g = Galeria(emptyList()); val d = tmp.newFolder("s")
        FotosSesion.preparar(d, INI, FIN, g)
        val (desde, hasta) = g.pedido!!
        assertTrue(desde <= INI - FotosClase.MARGEN_S * 1000L)
        assertTrue(hasta >= FIN + FotosClase.MARGEN_S * 1000L)
    }

    @Test fun fileNamesParseBackAndAnythingElseDoesNot() {
        assertEquals("11" to 754, FotosSesion.parse("f11_754.foto"))
        assertNull(FotosSesion.parse("000001-1.m4a"))
        assertNull(FotosSesion.parse("fabc_1.foto"))
        assertEquals("f7_3.foto", FotosSesion.nombre("7", 3))
    }
}
