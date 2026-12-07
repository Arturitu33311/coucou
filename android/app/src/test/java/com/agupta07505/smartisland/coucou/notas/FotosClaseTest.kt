package com.agupta07505.smartisland.coucou.notas

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Aceptación de `FotosClase.ubicar` (escrita a mano; la obra nocturna NO puede editar este archivo).
 * Una sesión de clase empieza en `INI` y termina 50 min después. Las horas van en milisegundos desde la época.
 */
class FotosClaseTest {
    private val INI = 1_700_000_000_000L
    private val FIN = INI + 50 * 60_000L          // clase de 3000 s
    private fun foto(id: String, ms: Long?, addedS: Long = 0) = FotoToma(id, ms, addedS)

    @Test fun aPhotoInsideTheClassGetsItsOffsetInSeconds() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", INI + 754_000)))
        assertEquals(listOf(FotoEnClase("a", 754, INI + 754_000)), r)
    }

    @Test fun offsetsAreFlooredToWholeSeconds() {
        assertEquals(1, FotosClase.ubicar(INI, FIN, listOf(foto("a", INI + 1_999))).single().offsetS)
    }

    @Test fun aPhotoJustBeforeTheStartIsKeptAtOffsetZero() {
        // el margen por defecto es de 120 s: la foto del pizarrón al llegar cuenta
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", INI - 90_000)))
        assertEquals(0, r.single().offsetS)
        assertEquals(INI - 90_000, r.single().tomadaMs)        // la hora real se conserva
    }

    @Test fun aPhotoJustAfterTheEndIsKeptAtTheLastSecond() {
        assertEquals(3000, FotosClase.ubicar(INI, FIN, listOf(foto("a", FIN + 100_000))).single().offsetS)
    }

    @Test fun photosOutsideTheMarginAreDropped() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("antes", INI - 121_000), foto("despues", FIN + 121_000)))
        assertTrue(r.isEmpty())
    }

    @Test fun theMarginBoundaryIsInclusive() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", INI - 120_000), foto("b", FIN + 120_000)))
        assertEquals(listOf("a", "b"), r.map { it.id })
    }

    @Test fun aCustomMarginOfZeroKeepsOnlyPhotosDuringTheClass() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("antes", INI - 1_000), foto("dentro", INI + 5_000), foto("despues", FIN + 1_000)), margenS = 0)
        assertEquals(listOf("dentro"), r.map { it.id })
    }

    @Test fun resultsAreSortedByTimeTakenNotByInputOrder() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("c", INI + 900_000), foto("a", INI + 10_000), foto("b", INI + 300_000)))
        assertEquals(listOf("a", "b", "c"), r.map { it.id })
    }

    @Test fun twoPhotosAtTheSameInstantKeepAStableOrderById() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("b", INI + 5_000), foto("a", INI + 5_000)))
        assertEquals(listOf("a", "b"), r.map { it.id })
    }

    @Test fun duplicateIdsAreKeptOnlyOnce() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", INI + 5_000), foto("a", INI + 5_000), foto("b", INI + 6_000)))
        assertEquals(listOf("a", "b"), r.map { it.id })
    }

    @Test fun whenDateTakenIsMissingDateAddedInSecondsIsUsed() {
        val addedS = (INI + 600_000) / 1000                       // DATE_ADDED viene en SEGUNDOS, no en ms
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", null, addedS)))
        assertEquals(600, r.single().offsetS)
        assertEquals(INI + 600_000, r.single().tomadaMs)
    }

    @Test fun aZeroDateTakenCountsAsMissing() {
        val addedS = (INI + 120_000) / 1000
        assertEquals(120, FotosClase.ubicar(INI, FIN, listOf(foto("a", 0L, addedS))).single().offsetS)
    }

    @Test fun dateTakenWinsOverDateAddedWhenBothExist() {
        val r = FotosClase.ubicar(INI, FIN, listOf(foto("a", INI + 60_000, (INI + 2_000_000) / 1000)))
        assertEquals(60, r.single().offsetS)
    }

    @Test fun noPhotosGivesNoResults() = assertTrue(FotosClase.ubicar(INI, FIN, emptyList()).isEmpty())

    @Test fun anInvertedClassRangeGivesNoResults() =
        assertTrue(FotosClase.ubicar(FIN, INI, listOf(foto("a", INI + 5_000))).isEmpty())
}
