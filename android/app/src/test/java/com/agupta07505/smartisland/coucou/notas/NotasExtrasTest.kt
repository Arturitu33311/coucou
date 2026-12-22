package com.agupta07505.smartisland.coucou.notas

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NotasExtrasTest {
    @Test fun warnsOnceAfterAMinuteOfSilenceAndRearmsWithSound() {
        val d = DetectorSilencio(umbral = 300, segundos = 60)
        repeat(59) { assertFalse(d.muestra(10)) }
        assertTrue(d.muestra(0))
        assertFalse(d.muestra(0))
        assertTrue(d.mudo)
        assertFalse(d.muestra(5000))
        assertFalse(d.mudo)
        repeat(59) { assertFalse(d.muestra(0)) }
        assertTrue(d.muestra(0))
    }

    @Test fun picksASubjectEvenWithoutNetwork() {
        assertEquals("FISICA I", NotasArranque.materiaInicial(null, "FISICA I", listOf("BIOLOGIA I", "FISICA I")))
        assertEquals("BIOLOGIA I", NotasArranque.materiaInicial(null, null, listOf("BIOLOGIA I")))
        assertEquals("HISTORIA", NotasArranque.materiaInicial(ClaseAhora("HISTORIA", null, null), "FISICA I", emptyList()))
        assertEquals(NotasArranque.SIN_MATERIA, NotasArranque.materiaInicial(null, null, emptyList()))
    }

    @Test fun readsWhenAClassBeganAndEndedAndWhichPhotosTheServerHas() {
        val r = NotasApi.leerSesiones(
            """[{"id":"a","materia":"X","creada":"c","estado":"lista","error":null,"inicio_ms":1000,"fin_ms":5000,"fotos":["11","7"]},
            {"id":"b","materia":"X","creada":"c","estado":"grabando","error":null}]""",
        )
        assertEquals(1000L, r[0].inicioMs); assertEquals(5000L, r[0].finMs); assertEquals(setOf("11", "7"), r[0].fotos)
        assertEquals(null, r[1].finMs); assertEquals(emptySet<String>(), r[1].fotos)
    }

    @Test fun readsTheSessionList() {
        val r = NotasApi.leerSesiones(
            """[{"id":"a","materia":"FISICA I","creada":"2026-12-03 10:37","estado":"lista","error":null},
            {"id":"b","materia":"X","creada":"c","estado":"error","error":"sin audio"}]""",
        )
        assertEquals(listOf("a", "b"), r.map { it.id })
        assertEquals(null, r[0].error)
        assertEquals("sin audio", r[1].error)
    }
}
